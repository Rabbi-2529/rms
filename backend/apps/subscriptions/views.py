from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.audit import AuditMixin, log_action
from apps.core.mixins import TenantScopedMixin
from apps.core.models import AuditLog
from apps.core.permissions import IsRoot
from apps.users.roles import Role

from .models import Invoice, Plan
from .serializers import InvoiceSerializer, MarkPaidSerializer, PlanSerializer
from .services import mark_invoice_paid


class RootPlanViewSet(AuditMixin, viewsets.ModelViewSet):
    """Root: manage plans. DELETE deactivates a plan that is in use."""

    permission_classes = [IsRoot]
    serializer_class = PlanSerializer
    queryset = Plan.objects.all()
    filterset_fields = ["is_active"]
    search_fields = ["name", "code"]

    def perform_destroy(self, instance):
        if instance.subscriptions.exists() or instance.invoices.exists():
            instance.is_active = False
            instance.save(update_fields=["is_active", "updated_at"])
            log_action(AuditLog.Action.ACTION, request=self.request, instance=instance,
                       description="Deactivated plan (in use, not deleted)")
            return
        super().perform_destroy(instance)


class PlanViewSet(viewsets.ReadOnlyModelViewSet):
    """Any signed-in user: available plans (for the "Upgrade plan" screen)."""

    serializer_class = PlanSerializer
    queryset = Plan.objects.filter(is_active=True)


class RootInvoiceViewSet(viewsets.ReadOnlyModelViewSet):
    """Root: all subscription invoices. Mark paid to extend the subscription."""

    permission_classes = [IsRoot]
    serializer_class = InvoiceSerializer
    queryset = Invoice.objects.select_related("restaurant", "plan")
    filterset_fields = ["status", "restaurant", "plan", "billing_cycle"]
    search_fields = ["number", "restaurant__name", "payment_reference"]

    @extend_schema(request=MarkPaidSerializer, responses=InvoiceSerializer)
    @action(detail=True, methods=["post"], url_path="mark-paid")
    def mark_paid(self, request, pk=None):
        invoice = self.get_object()
        serializer = MarkPaidSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        mark_invoice_paid(invoice, serializer.validated_data["payment_method"],
                          serializer.validated_data["payment_reference"])
        log_action(AuditLog.Action.ACTION, request=request, instance=invoice, description="Invoice marked paid",
                   changes=serializer.validated_data)
        return Response(InvoiceSerializer(invoice).data)

    @extend_schema(request=None, responses=InvoiceSerializer)
    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        invoice = self.get_object()
        if invoice.status == Invoice.Status.PAID:
            raise ValidationError("A paid invoice cannot be voided.")
        invoice.status = Invoice.Status.VOID
        invoice.save(update_fields=["status", "updated_at"])
        log_action(AuditLog.Action.ACTION, request=request, instance=invoice, description="Invoice voided")
        return Response(InvoiceSerializer(invoice).data)


class InvoiceViewSet(TenantScopedMixin, viewsets.ReadOnlyModelViewSet):
    """Owner / accountant: your restaurant's subscription invoices."""

    serializer_class = InvoiceSerializer
    queryset = Invoice.objects.select_related("restaurant", "plan")
    branch_field = None
    default_roles = {Role.OWNER, Role.ACCOUNTANT}
    filterset_fields = ["status"]
