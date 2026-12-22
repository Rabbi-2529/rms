"""Public API for websites / delivery platforms, authenticated with an ``X-API-Key`` header.

GET  /api/integrations/menu/                 menu of the key's branch
POST /api/integrations/orders/               push an order (lands in the POS as "online")
GET  /api/integrations/orders/<external_ref>/ order status
"""
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.menu.models import MenuItem
from apps.menu.services import branch_overrides, item_available, item_price

from . import services
from .models import IntegrationKey, Order, Payment
from .serializers import OnlineOrderSerializer


class IntegrationKeyAuthentication(BaseAuthentication):
    def authenticate(self, request):
        raw = request.headers.get("X-API-Key")
        if not raw:
            return None
        key = (IntegrationKey.objects.select_related("restaurant", "branch")
               .filter(key_hash=IntegrationKey.hash_key(raw), is_active=True).first())
        if key is None:
            raise AuthenticationFailed("Invalid API key.")
        r = key.restaurant
        if not (r.is_active and r.subscription_is_usable() and r.has_module("api") and key.branch.is_active):
            raise AuthenticationFailed("This API key's restaurant or branch is not active for integrations.")
        IntegrationKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
        return AnonymousUser(), key

    def authenticate_header(self, request):
        return "X-API-Key"


class IntegrationKeyScheme(OpenApiAuthenticationExtension):
    target_class = "apps.orders.integrations.IntegrationKeyAuthentication"
    name = "IntegrationApiKey"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "header", "name": "X-API-Key"}


class HasIntegrationKey(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.auth, IntegrationKey)


class IntegrationView(APIView):
    authentication_classes = [IntegrationKeyAuthentication]
    permission_classes = [HasIntegrationKey]

    @property
    def key(self):
        return self.request.auth


def _order_status(order):
    return {"id": order.id, "number": order.number, "external_ref": order.external_ref, "status": order.status,
            "payment_status": order.payment_status, "total": str(order.total),
            "kitchen": [{"number": k.number, "status": k.status} for k in order.kots.all()]}


class IntegrationMenuView(IntegrationView):
    @extend_schema(responses={200: dict})
    def get(self, request):
        branch = self.key.branch
        items = list(MenuItem.objects.filter(restaurant=branch.restaurant, is_active=True, category__is_active=True)
                     .select_related("category").prefetch_related("variants", "modifier_groups__modifiers"))
        overrides = branch_overrides(branch, items)
        return Response({
            "branch": {"id": branch.id, "name": branch.name},
            "currency": branch.restaurant.currency,
            "items": [
                {"id": i.id, "name": i.name, "category": i.category.name, "description": i.description,
                 "price": str(item_price(i, branch, overrides)),
                 "variants": [{"id": v.id, "name": v.name, "price": str(v.price)}
                              for v in i.variants.all() if v.is_active],
                 "modifier_groups": [
                     {"id": g.id, "name": g.name, "min_select": g.min_select, "max_select": g.max_select,
                      "modifiers": [{"id": m.id, "name": m.name, "price": str(m.price)}
                                    for m in g.modifiers.all() if m.is_active]}
                     for g in i.modifier_groups.all() if g.is_active]}
                for i in items if item_available(i, branch, overrides)
            ],
        })


class IntegrationOrderView(IntegrationView):
    @extend_schema(request=OnlineOrderSerializer, responses={201: dict})
    def post(self, request):
        branch = self.key.branch
        serializer = OnlineOrderSerializer(data=request.data, context={"restaurant_id": branch.restaurant_id})
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        if Order.objects.filter(branch=branch, external_ref=data["external_ref"]).exists():
            raise ValidationError({"external_ref": "This order was already received."})
        paid_online = data.pop("paid_online")
        reference = data.pop("payment_reference")
        order = services.create_order(branch, None, data, source=Order.Source.ONLINE)
        if paid_online and order.total > 0:
            services.add_payment(order, None, Payment.Method.ONLINE, amount=order.total, reference=reference)
            order.refresh_from_db()
        return Response(_order_status(order), status=status.HTTP_201_CREATED)


class IntegrationOrderStatusView(IntegrationView):
    @extend_schema(responses={200: dict})
    def get(self, request, external_ref):
        order = Order.objects.filter(branch=self.key.branch, external_ref=external_ref).first()
        if order is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(_order_status(order))
