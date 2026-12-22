from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.utils.decorators import method_decorator
from django.utils.html import escape
from django.views import View
from django.views.decorators.csrf import csrf_exempt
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

from . import gateways
from .models import Invoice, OnlinePayment, Plan, Subscription
from .serializers import (
    ExtendSerializer,
    InvoiceSerializer,
    MarkPaidSerializer,
    OnlinePaymentSerializer,
    PlanSerializer,
    RootSubscriptionSerializer,
)
from .services import extend_subscription, mark_invoice_paid


class RootPlanViewSet(AuditMixin, viewsets.ModelViewSet):
    """Root: manage plans. DELETE deactivates a plan that is in use."""

    permission_classes = [IsRoot]
    serializer_class = PlanSerializer
    filterset_fields = ["is_active"]
    search_fields = ["name", "code"]

    def get_queryset(self):
        from django.db.models import Count

        return Plan.objects.annotate(n_restaurants=Count("subscriptions")).order_by("sort_order", "price_monthly")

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


class RootSubscriptionViewSet(viewsets.ReadOnlyModelViewSet):
    """Root: every restaurant's subscription, with free extensions, cancelling and re-opening."""

    permission_classes = [IsRoot]
    serializer_class = RootSubscriptionSerializer
    filterset_fields = ["status", "plan", "billing_cycle"]
    search_fields = ["restaurant__name", "restaurant__phone", "restaurant__owner__username"]
    ordering_fields = ["current_period_end", "started_at", "restaurant__name"]
    ordering = ["current_period_end"]

    def get_queryset(self):
        from datetime import timedelta

        from django.db.models import Count, Q
        from django.utils import timezone

        for sub in Subscription.objects.filter(status__in=Subscription.USABLE, current_period_end__lt=timezone.now()):
            sub.refresh_status()  # the list shows today's status, not last night's
        qs = Subscription.objects.select_related("plan", "restaurant__owner").annotate(
            unpaid_invoices=Count("restaurant__invoices", filter=Q(restaurant__invoices__status=Invoice.Status.UNPAID)))
        ending = self.request.query_params.get("ending_within")
        if ending and ending.isdigit():
            qs = qs.filter(current_period_end__lte=timezone.now() + timedelta(days=int(ending)),
                           status__in=Subscription.USABLE)
        return qs

    def _respond(self, sub):
        return Response(self.get_serializer(self.get_queryset().get(pk=sub.pk)).data)

    @extend_schema(request=ExtendSerializer, responses=RootSubscriptionSerializer)
    @action(detail=True, methods=["post"])
    def extend(self, request, pk=None):
        """Add free days to the paid time (also re-opens an expired or cancelled subscription)."""
        sub = self.get_object()
        data = ExtendSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        old_end = sub.current_period_end
        sub = extend_subscription(sub.restaurant, data.validated_data["days"])
        log_action(AuditLog.Action.ACTION, request=request, instance=sub.restaurant, description="Extended subscription",
                   changes={"days": data.validated_data["days"], "from": old_end.isoformat(),
                            "to": sub.current_period_end.isoformat(), "note": data.validated_data["note"]})
        return self._respond(sub)

    @extend_schema(request=None, responses=RootSubscriptionSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """Stop the subscription now: the restaurant can no longer work until it is re-opened."""
        sub = self.get_object()
        sub.status = Subscription.Status.CANCELLED
        sub.save(update_fields=["status", "updated_at"])
        log_action(AuditLog.Action.ACTION, request=request, instance=sub.restaurant, description="Cancelled subscription")
        return self._respond(sub)

    @extend_schema(request=None, responses=RootSubscriptionSerializer)
    @action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        """Undo a cancel while paid time is left."""
        sub = self.get_object()
        if sub.status != Subscription.Status.CANCELLED:
            raise ValidationError("Only a cancelled subscription can be re-opened.")
        sub.status = Subscription.Status.ACTIVE
        sub.refresh_status(save=False)
        if sub.status == Subscription.Status.EXPIRED:
            raise ValidationError("Its paid time is over: extend it or mark an invoice paid instead.")
        sub.save(update_fields=["status", "updated_at"])
        log_action(AuditLog.Action.ACTION, request=request, instance=sub.restaurant, description="Re-opened subscription")
        return self._respond(sub)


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

    @extend_schema(request=None, responses=dict)
    @action(detail=False, methods=["get"], url_path="payment-options")
    def payment_options(self, request):
        """Which online gateway is switched on (set in the server's environment)."""
        return Response(gateways.status())

    @extend_schema(responses=OnlinePaymentSerializer(many=True))
    @action(detail=True, methods=["get"], url_path="online-payments")
    def online_payments(self, request, pk=None):
        """Online payment attempts for this invoice (gateway, status, transaction ids)."""
        return Response(OnlinePaymentSerializer(self.get_object().online_payments.all(), many=True).data)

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
    action_roles = {"pay_online": {Role.OWNER}}
    filterset_fields = ["status"]
    allowed_when_expired = True  # an expired restaurant must still be able to pay to renew

    @extend_schema(request=None, responses=dict)
    @action(detail=False, methods=["get"], url_path="payment-options")
    def payment_options(self, request):
        """Whether invoices can be paid online here, and through which gateway."""
        return Response(gateways.status())

    @extend_schema(request=None, responses=dict)
    @action(detail=True, methods=["post"], url_path="pay-online")
    def pay_online(self, request, pk=None):
        """Owner: start paying this invoice online. Send the browser to ``redirect_url``."""
        invoice = self.get_object()
        out = gateways.start(invoice, request)
        log_action(AuditLog.Action.ACTION, request=request, instance=invoice, description="Online payment started",
                   changes={"tran_id": out["tran_id"]})
        return Response(out)

    @extend_schema(responses=OnlinePaymentSerializer(many=True))
    @action(detail=True, methods=["get"], url_path="online-payments")
    def online_payments(self, request, pk=None):
        return Response(OnlinePaymentSerializer(self.get_object().online_payments.all(), many=True).data)


# ---------------------------------------------------------------------------
# Gateway callbacks: no sign-in (the gateway / payer's browser calls them). Nothing posted is trusted:
# gateways.confirm() asks the gateway's own server before an invoice is marked paid.
# ---------------------------------------------------------------------------
def _back_to_billing(pay, result):
    state = pay.status if pay else "failed"
    return HttpResponseRedirect(f"/app/settings/?payment={state}#billing")


@method_decorator(csrf_exempt, name="dispatch")
class PaymentReturnView(View):
    """The payer's browser comes back here from the gateway (success / fail / cancel)."""

    def get(self, request, tran_id, result):
        return self.post(request, tran_id, result)

    def post(self, request, tran_id, result):
        if result not in ("success", "fail", "cancel"):
            raise Http404
        try:
            pay = gateways.confirm(tran_id, result, request.POST.dict() or request.GET.dict())
        except ValidationError:
            pay = OnlinePayment.objects.filter(tran_id=tran_id).first()
        return _back_to_billing(pay, result)


@method_decorator(csrf_exempt, name="dispatch")
class PaymentIpnView(View):
    """Server-to-server notice from SSLCommerz (IPN). Answers 200 so it is not repeated needlessly."""

    def post(self, request):
        tran_id = request.POST.get("tran_id", "")
        posted_status = request.POST.get("status", "")
        result = "success" if posted_status in ("VALID", "VALIDATED") else "cancel" if posted_status == "CANCELLED" else "fail"
        try:
            pay = gateways.confirm(tran_id, result, request.POST.dict())
        except ValidationError as exc:
            return HttpResponse(f"not settled: {exc.detail}", status=200, content_type="text/plain")
        return HttpResponse(pay.status, content_type="text/plain")


class TestCheckoutView(View):
    """Pretend checkout page for the ``test`` gateway (development only)."""

    def get(self, request, tran_id):
        pay = OnlinePayment.objects.select_related("invoice", "restaurant").filter(tran_id=tran_id, gateway="test").first()
        if pay is None or not settings.DEBUG:
            raise Http404
        back = f"/api/payments/return/{escape(tran_id)}"
        html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Test payment</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{{font-family:system-ui,sans-serif;background:#f4f6f8;display:grid;place-items:center;min-height:100vh;margin:0}}
.box{{background:#fff;border-radius:12px;padding:28px;box-shadow:0 4px 24px #0001;max-width:380px;width:90%}}
h1{{font-size:18px;margin:0 0 4px}}p{{color:#555}}.amt{{font-size:28px;font-weight:700;margin:14px 0}}
.row{{display:flex;gap:10px}}button{{flex:1;padding:11px;border:0;border-radius:8px;font-size:15px;cursor:pointer}}
.ok{{background:#16a34a;color:#fff}}.no{{background:#e5e7eb}}.warn{{background:#fef3c7;color:#92400e;padding:8px 10px;border-radius:8px;font-size:13px}}</style>
</head><body><div class="box"><div class="warn">Test gateway: no real money moves.</div>
<h1>{escape(pay.restaurant.name)}</h1><p>Invoice {escape(pay.invoice.number)}</p>
<div class="amt">{escape(pay.currency)} {pay.amount}</div>
<div class="row"><form method="post" action="{back}/success/" style="flex:1;display:flex"><button class="ok">Pay</button></form>
<form method="post" action="{back}/cancel/" style="flex:1;display:flex"><button class="no">Cancel</button></form></div>
</div></body></html>"""
        return HttpResponse(html)
