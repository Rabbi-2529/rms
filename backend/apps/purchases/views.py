from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.audit import AuditMixin, log_action
from apps.core.mixins import BranchScopedMixin, TenantScopedMixin, get_active_branch
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.core.signals import document_done
from apps.inventory.models import ZERO, DocumentCounter
from apps.users.roles import INVENTORY_ROLES, SUPERVISORS

from . import services
from .models import GoodsReceipt, PurchaseOrder, PurchaseReturn, Supplier, SupplierPayment
from .serializers import (
    GoodsReceiptSerializer, PurchaseOrderSerializer, PurchaseReturnSerializer, ReceivePOSerializer,
    SupplierPaymentSerializer, SupplierSerializer,
)


class PurchasingMixin:
    permission_classes = [TenantAccess]
    required_module = "inventory"
    default_roles = INVENTORY_ROLES


def _sums(model, field, rid):
    return dict(model.objects.filter(restaurant_id=rid).values("supplier").annotate(t=Sum(field))
                .values_list("supplier", "t"))


class SupplierViewSet(PurchasingMixin, TenantScopedMixin, ProtectedDestroyMixin, AuditMixin, viewsets.ModelViewSet):
    """Suppliers with what the restaurant owes each one (``balance``)."""

    serializer_class = SupplierSerializer
    queryset = Supplier.objects.all()
    branch_field = None
    filterset_fields = ["is_active"]
    search_fields = ["name", "contact_person", "phone", "email"]
    protected_message = "This supplier has purchases. Deactivate it instead."

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant}

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        user = self.request.user
        if user.is_authenticated and user.restaurant_id:
            rid = user.restaurant_id
            received = _sums(GoodsReceipt, "total", rid)
            returned = _sums(PurchaseReturn, "total", rid)
            paid = _sums(SupplierPayment, "amount", rid)
            ctx["balances"] = {
                s.id: s.opening_balance + (received.get(s.id) or ZERO) - (returned.get(s.id) or ZERO)
                - (paid.get(s.id) or ZERO)
                for s in Supplier.objects.filter(restaurant_id=rid)
            }
        return ctx

    @extend_schema(responses={200: dict})
    @action(detail=True)
    def statement(self, request, pk=None):
        """Goods received, returns and payments with a running balance."""
        supplier = self.get_object()
        return Response({"supplier": supplier.name, **services.supplier_statement(supplier)})


class SupplierPaymentViewSet(PurchasingMixin, TenantScopedMixin, mixins.CreateModelMixin, mixins.ListModelMixin,
                             mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Money paid to suppliers (lowers what is owed)."""

    serializer_class = SupplierPaymentSerializer
    queryset = SupplierPayment.objects.select_related("supplier", "created_by")
    branch_field = None
    filterset_fields = ["supplier", "method"]
    action_roles = {"create": SUPERVISORS}

    def perform_create(self, serializer):
        payment = serializer.save(restaurant=self.request.user.restaurant, created_by=self.request.user,
                                  branch=get_active_branch(self.request))
        log_action(AuditLog.Action.CREATE, request=self.request, instance=payment,
                   description=f"Paid {payment.amount} to {payment.supplier.name}")
        document_done.send(sender=SupplierPayment, kind="supplier_payment", instance=payment)


class PurchaseOrderViewSet(PurchasingMixin, BranchScopedMixin, AuditMixin, viewsets.ModelViewSet):
    """Purchase orders of a branch. Draft = requisition (anyone in stores); a manager approves;
    receiving creates a GRN and adds the stock."""

    serializer_class = PurchaseOrderSerializer
    queryset = PurchaseOrder.objects.select_related("supplier", "branch", "created_by", "approved_by") \
        .prefetch_related("lines__item__unit", "lines__unit")
    filterset_fields = {"status": ["exact", "in"], "supplier": ["exact"], "order_date": ["gte", "lte"]}
    search_fields = ["number", "supplier__name", "note"]
    action_roles = {"approve": SUPERVISORS}

    @transaction.atomic
    def perform_create(self, serializer):
        branch = self.require_branch()
        lines = serializer.validated_data.pop("lines")
        po = serializer.save(restaurant=self.request.user.restaurant, branch=branch, created_by=self.request.user,
                             number=DocumentCounter.next(self.request.user.restaurant, "PO"),
                             order_date=serializer.validated_data.get("order_date") or timezone.localdate())
        services.set_po_lines(po, lines)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=po)

    @transaction.atomic
    def perform_update(self, serializer):
        if serializer.instance.status != PurchaseOrder.Status.DRAFT:
            raise ValidationError("Only draft purchase orders can be changed.")
        lines = serializer.validated_data.pop("lines", None)
        po = serializer.save()
        if lines is not None:
            services.set_po_lines(po, lines)
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=po)

    def perform_destroy(self, instance):
        if instance.status != PurchaseOrder.Status.DRAFT:
            raise ValidationError("Only drafts can be deleted. Cancel it instead.")
        super().perform_destroy(instance)

    def _fresh(self, po):
        return Response(self.get_serializer(self.get_queryset().get(pk=po.pk)).data)

    @extend_schema(request=None, responses=PurchaseOrderSerializer)
    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        po = services.approve_po(self.get_object(), request.user)
        log_action(AuditLog.Action.UPDATE, request=request, instance=po, description="Purchase order approved")
        return self._fresh(po)

    @extend_schema(request=None, responses=PurchaseOrderSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        po = self.get_object()
        if po.receipts.exists():
            raise ValidationError("Goods were already received on this order.")
        po = services.cancel_po(po)
        log_action(AuditLog.Action.UPDATE, request=request, instance=po, description="Purchase order cancelled")
        return self._fresh(po)

    @extend_schema(request=ReceivePOSerializer, responses=GoodsReceiptSerializer)
    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        """Receive some or all of the ordered goods (creates a GRN)."""
        po = self.get_object()
        s = ReceivePOSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        po_lines = {l.id: l for l in po.lines.select_related("item__unit", "unit")}
        lines = []
        for entry in d["lines"]:
            po_line = po_lines.get(entry["line"])
            if po_line is None:
                raise ValidationError({"lines": f"Line {entry['line']} is not on {po.number}."})
            lines.append({"po_line": po_line, "item": po_line.item, "unit": po_line.unit, "quantity": entry["quantity"],
                          "unit_price": entry.get("unit_price", po_line.unit_price),
                          "expiry_date": entry.get("expiry_date")})
        grn = services.receive_goods(branch=po.branch, supplier=po.supplier, user=request.user, lines=lines,
                                     purchase_order=po, received_on=d.get("received_on"),
                                     supplier_invoice=d["supplier_invoice"], note=d["note"])
        log_action(AuditLog.Action.CREATE, request=request, instance=grn, description=f"Received on {po.number}")
        return Response(GoodsReceiptSerializer(grn, context=self.get_serializer_context()).data,
                        status=status.HTTP_201_CREATED)


class GoodsReceiptViewSet(PurchasingMixin, BranchScopedMixin, mixins.CreateModelMixin, mixins.ListModelMixin,
                          mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Goods received notes. Create one directly for purchases made without an order."""

    serializer_class = GoodsReceiptSerializer
    queryset = GoodsReceipt.objects.select_related("supplier", "branch", "purchase_order", "created_by") \
        .prefetch_related("lines__item", "lines__unit")
    filterset_fields = {"supplier": ["exact"], "purchase_order": ["exact"], "received_on": ["gte", "lte"]}
    search_fields = ["number", "supplier__name", "supplier_invoice"]

    def create(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        grn = services.receive_goods(branch=self.require_branch(), supplier=d["supplier"], user=request.user,
                                     lines=d["lines"], received_on=d.get("received_on"),
                                     supplier_invoice=d.get("supplier_invoice", ""), note=d.get("note", ""))
        log_action(AuditLog.Action.CREATE, request=request, instance=grn)
        return Response(self.get_serializer(grn).data, status=status.HTTP_201_CREATED)


class PurchaseReturnViewSet(PurchasingMixin, BranchScopedMixin, mixins.CreateModelMixin, mixins.ListModelMixin,
                            mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Goods sent back to a supplier: stock goes out, the amount owed goes down."""

    serializer_class = PurchaseReturnSerializer
    queryset = PurchaseReturn.objects.select_related("supplier", "branch", "goods_receipt", "created_by") \
        .prefetch_related("lines__item", "lines__unit")
    filterset_fields = {"supplier": ["exact"], "returned_on": ["gte", "lte"]}
    search_fields = ["number", "supplier__name", "reason"]

    def create(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if not d.get("supplier") and not d.get("goods_receipt"):
            raise ValidationError({"supplier": "Choose the supplier or the goods receipt."})
        ret = services.return_goods(branch=self.require_branch(), supplier=d.get("supplier"), user=request.user,
                                    lines=d["lines"], reason=d["reason"], goods_receipt=d.get("goods_receipt"),
                                    returned_on=d.get("returned_on"))
        log_action(AuditLog.Action.CREATE, request=request, instance=ret)
        return Response(self.get_serializer(ret).data, status=status.HTTP_201_CREATED)
