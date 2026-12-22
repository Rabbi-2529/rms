from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.users.roles import Role

from .audit import log_action
from .mixins import TenantScopedMixin
from .models import AuditLog, PlatformSettings
from .permissions import IsRoot
from .serializers import AuditLogSerializer, PlatformSettingsSerializer

AUDIT_FILTERS = ["action", "target_type", "actor", "branch"]


class RootAuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """Root: audit trail of the whole platform."""

    permission_classes = [IsRoot]
    serializer_class = AuditLogSerializer
    queryset = AuditLog.objects.select_related("actor", "restaurant", "branch")
    filterset_fields = AUDIT_FILTERS + ["restaurant"]
    search_fields = ["target_repr", "description", "actor__username"]


class AuditLogViewSet(TenantScopedMixin, viewsets.ReadOnlyModelViewSet):
    """Owner: audit trail of their own restaurant."""

    serializer_class = AuditLogSerializer
    queryset = AuditLog.objects.select_related("actor", "restaurant", "branch")
    branch_field = None
    default_roles = {Role.OWNER}
    filterset_fields = AUDIT_FILTERS
    search_fields = ["target_repr", "description", "actor__username"]


def _server_info():
    """Settings that live in the server's .env (shown read-only; secrets are never sent)."""
    pay = settings.RMS["PAYMENTS"]
    return {
        "payment_gateway": pay["GATEWAY"] or "",
        "payment_gateway_ready": bool(pay["GATEWAY"] == "test" or (pay["SSLCOMMERZ_STORE_ID"] and pay["SSLCOMMERZ_STORE_PASSWORD"])),
        "payment_currency": pay["CURRENCY"],
        "website_base_domain": getattr(settings, "WEBSITE_BASE_DOMAIN", ""),
        "site_url": settings.RMS.get("SITE_URL", ""),
        "email_ready": settings.EMAIL_BACKEND != "django.core.mail.backends.console.EmailBackend",
        "ai_ready": bool(settings.RMS.get("ANTHROPIC_API_KEY")),
        "debug": settings.DEBUG,
    }


class RootPlatformSettingsView(APIView):
    """Root: the platform's own settings (name, support contacts, sign-up, grace days, how to pay)."""

    permission_classes = [IsRoot]

    @extend_schema(responses=PlatformSettingsSerializer)
    def get(self, request):
        return Response({**PlatformSettingsSerializer(PlatformSettings.get()).data, "server": _server_info()})

    @extend_schema(request=PlatformSettingsSerializer, responses=PlatformSettingsSerializer)
    def patch(self, request):
        obj = PlatformSettings.objects.get(pk=PlatformSettings.get().pk)
        s = PlatformSettingsSerializer(obj, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        log_action(AuditLog.Action.UPDATE, request=request, instance=obj, description="Changed platform settings",
                   changes={k: str(v)[:80] for k, v in s.validated_data.items()})
        return Response({**PlatformSettingsSerializer(obj).data, "server": _server_info()})


class RootPlatformLogoView(APIView):
    """Root: POST image = the software's logo (JPG, PNG or WebP, 1 MB); DELETE removes it."""

    permission_classes = [IsRoot]
    parser_classes = [MultiPartParser]

    def _out(self, request, obj):
        data = PlatformSettingsSerializer(obj, context={"request": request}).data
        return Response({**data, "server": _server_info()})

    @extend_schema(request={"multipart/form-data": {"type": "object", "properties": {"image": {"type": "string", "format": "binary"}}}},
                   responses=PlatformSettingsSerializer)
    def post(self, request):
        from apps.menu.tools import _image_ok

        from .uploads import IMAGE_TYPES, check_upload

        f = request.FILES.get("image")
        if f is None:
            raise ValidationError({"image": "Choose a picture."})
        check_upload(f, IMAGE_TYPES, max_mb=1, message="Upload a JPG, PNG or WebP picture of at most 1 MB.")
        problem = _image_ok(f)
        if problem:
            raise ValidationError({"image": problem[:1].upper() + problem[1:] + "."})
        obj = PlatformSettings.objects.get(pk=PlatformSettings.get().pk)
        obj.logo.delete(save=False)
        obj.logo.save(f"logo{f.name[f.name.rfind('.'):].lower()}", f, save=False)
        obj.logo_color = ""   # worked out again from the new logo
        obj.save()
        log_action(AuditLog.Action.UPDATE, request=request, instance=obj, description="Changed the platform logo")
        return self._out(request, obj)

    @extend_schema(responses=PlatformSettingsSerializer)
    def delete(self, request):
        obj = PlatformSettings.objects.get(pk=PlatformSettings.get().pk)
        obj.logo.delete(save=False)
        obj.save()
        return self._out(request, obj)


class PlatformInfoView(APIView):
    """Public: platform name and support contacts. Signed-in users also get the payment instructions."""

    permission_classes = [AllowAny]

    @extend_schema(responses=dict)
    def get(self, request):
        p = PlatformSettings.get()
        out = {"name": p.name, "logo": p.logo.url if p.logo else "", "support_email": p.support_email, "support_phone": p.support_phone,
               "support_address": p.support_address, "self_signup": p.self_signup}
        if request.user.is_authenticated and not request.user.is_root:
            out["payment_instructions"] = p.payment_instructions
        return Response(out)


def health(request):
    """Load balancer / container health check: the app runs and the database answers. No sign-in."""
    from django.db import connection
    from django.http import JsonResponse

    try:
        with connection.cursor() as c:
            c.execute("SELECT 1")
        return JsonResponse({"status": "ok"})
    except Exception:  # noqa: BLE001 - any database error means "not healthy"
        return JsonResponse({"status": "database unavailable"}, status=503)
