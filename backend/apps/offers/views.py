from django.db.models import Count, Sum
from django.utils.text import slugify
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from apps.core.audit import log_action
from apps.core.mixins import TenantScopedMixin
from apps.core.models import AuditLog
from apps.users.roles import OMS_ROLES, SUPERVISORS

from .models import Offer, OfferUse
from .serializers import OfferSerializer, OfferUseSerializer

WRITES = ("create", "update", "partial_update", "destroy", "photo")


class OfferViewSet(TenantScopedMixin, viewsets.ModelViewSet):
    """Automatic offers: buy X get Y, combos, item / category discounts, bill offers and free delivery.
    Staff can see them; owners and managers change them. ``active=true``; ``kind``."""

    serializer_class = OfferSerializer
    queryset = Offer.objects.all()
    branch_field = None
    required_module = "oms"
    default_roles = OMS_ROLES
    action_roles = {a: SUPERVISORS for a in WRITES}
    filterset_fields = ["kind", "is_active", "featured"]
    search_fields = ["name", "badge"]

    def perform_create(self, serializer):
        o = serializer.save(restaurant=self.request.user.restaurant)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=o, description=f"Offer {o.name}")

    def perform_update(self, serializer):
        o = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=o, description=f"Offer {o.name}")

    def perform_destroy(self, instance):
        log_action(AuditLog.Action.DELETE, request=self.request, instance=instance, description=f"Offer {instance.name}")
        if instance.uses.exists():  # keep the history for the report
            instance.is_active = False
            instance.save(update_fields=["is_active", "updated_at"])
        else:
            instance.delete()

    @extend_schema(request={"multipart/form-data": {"type": "object", "properties": {
        "image": {"type": "string", "format": "binary"}}}}, responses=OfferSerializer)
    @action(detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser])
    def photo(self, request, pk=None):
        """POST ``image`` (JPG/PNG/WebP, at most 2 MB) for banners and the offers page; DELETE removes it."""
        from apps.core.uploads import IMAGE_TYPES, check_upload
        from apps.menu.tools import _image_ok

        offer = self.get_object()
        if request.method == "DELETE":
            if offer.image:
                offer.image.delete(save=True)
            return Response(self.get_serializer(offer).data)
        f = request.FILES.get("image")
        if f is None:
            raise ValidationError({"image": "Choose a picture."})
        check_upload(f, IMAGE_TYPES, max_mb=2, message="Upload a JPG, PNG or WebP picture of at most 2 MB.")
        problem = _image_ok(f)
        if problem:
            raise ValidationError({"image": problem[:1].upper() + problem[1:] + "."})
        if offer.image:
            offer.image.delete(save=False)
        offer.image.save(f"{slugify(offer.name) or offer.pk}{f.name[f.name.rfind('.'):].lower()}", f, save=True)
        return Response(self.get_serializer(offer).data)

    @extend_schema(responses=OfferUseSerializer(many=True))
    @action(detail=True, methods=["get"])
    def uses(self, request, pk=None):
        """The last 100 bills that used this offer."""
        offer = self.get_object()
        qs = offer.uses.select_related("order", "customer")
        if request.user.branch_id:
            qs = qs.filter(order__branch_id=request.user.branch_id)
        return Response(OfferUseSerializer(qs[:100], many=True).data)

    @action(detail=False, methods=["get"])
    def stats(self, request):
        """Per offer: times used, discount given and sales of those bills."""
        qs = OfferUse.objects.filter(offer__restaurant_id=request.user.restaurant_id)
        if request.user.branch_id:
            qs = qs.filter(order__branch_id=request.user.branch_id)
        rows = qs.values("offer").annotate(n=Count("id"), given=Sum("amount"), sales=Sum("sales"))
        return Response({str(r["offer"]): {"uses": r["n"], "given": r["given"], "sales": r["sales"]} for r in rows})
