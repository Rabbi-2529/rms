from django.conf import settings
from django.contrib.auth.models import update_last_login
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from drf_spectacular.utils import extend_schema
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.core.audit import AuditMixin, log_action
from apps.core.exceptions import PlanLimitExceeded
from apps.core.mixins import TenantScopedMixin
from apps.core.models import AuditLog

from . import demo
from .models import User
from .roles import ALL_MODULES, ROLE_MODULES, USER_ADMIN_ROLES, Role, manageable_roles
from .serializers import (
    AdminResetPasswordSerializer,
    ChangePasswordSerializer,
    LogoutSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    PinLoginSerializer,
    RMSTokenObtainPairSerializer,
    SetPinSerializer,
    UserProfileSerializer,
    UserSerializer,
    ensure_can_login,
)


class AuthThrottleMixin:
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
class LoginView(AuthThrottleMixin, TokenObtainPairView):
    """Username + password -> access & refresh JWT, plus the user's profile and modules."""

    serializer_class = RMSTokenObtainPairSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        log_action(AuditLog.Action.LOGIN, request=request, actor=serializer.user, instance=serializer.user,
                   description="Password login")
        return Response(serializer.validated_data, status=status.HTTP_200_OK)


class RefreshView(TokenRefreshView):
    pass


class PinLoginView(AuthThrottleMixin, APIView):
    """Quick POS login with username + 4-6 digit PIN."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get_authenticate_header(self, request):
        return 'Bearer realm="api"'  # so a wrong PIN answers 401, not 403

    @extend_schema(request=PinLoginSerializer, responses={200: dict})
    def post(self, request):
        serializer = PinLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(username=serializer.validated_data["username"]).first()
        if user is None or not user.check_pos_pin(serializer.validated_data["pin"]):
            raise AuthenticationFailed("Invalid username or PIN.")
        ensure_can_login(user)
        refresh = RMSTokenObtainPairSerializer.get_token(user)
        update_last_login(None, user)
        log_action(AuditLog.Action.LOGIN, request=request, actor=user, instance=user, description="PIN login")
        return Response({
            "refresh": str(refresh),
            "access": str(refresh.access_token),
            "user": UserProfileSerializer(user).data,
        })


class LogoutView(APIView):
    """Blacklists the refresh token."""

    @extend_schema(request=LogoutSerializer, responses={205: None})
    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            RefreshToken(serializer.validated_data["refresh"]).blacklist()
        except TokenError:
            raise ValidationError({"refresh": "Invalid or expired token."})
        return Response(status=status.HTTP_205_RESET_CONTENT)


class MeView(generics.RetrieveUpdateAPIView):
    """Current user's profile, restaurant, branch and the modules they can open."""

    serializer_class = UserProfileSerializer
    http_method_names = ["get", "patch"]

    def get_object(self):
        return self.request.user

    def perform_update(self, serializer):
        email = serializer.validated_data.get("email")
        if email is not None and email != self.request.user.email:
            demo.guard(self.request.user)
        super().perform_update(serializer)


class ChangePasswordView(APIView):
    @extend_schema(request=ChangePasswordSerializer, responses={204: None})
    def post(self, request):
        demo.guard(request.user)
        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        log_action(AuditLog.Action.ACTION, request=request, instance=request.user, description="Changed password")
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyPinView(APIView):
    """Set your own POS PIN."""

    @extend_schema(request=SetPinSerializer, responses={204: None})
    def post(self, request):
        serializer = SetPinSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request.user.set_pos_pin(serializer.validated_data["pin"])
        request.user.save(update_fields=["pos_pin"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetRequestView(AuthThrottleMixin, APIView):
    """Emails a reset link. Always answers 200 so emails cannot be discovered."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=PasswordResetRequestSerializer, responses={200: dict})
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        base_url = settings.RMS["PASSWORD_RESET_URL"]
        for user in User.objects.filter(email__iexact=serializer.validated_data["email"], is_active=True):
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            token = default_token_generator.make_token(user)
            send_mail(
                subject="RMS password reset",
                message=f"Hello {user.get_username()},\n\nReset your password here:\n"
                        f"{base_url}?uid={uid}&token={token}\n\nIf you did not ask for this, ignore this email.",
                from_email=None,
                recipient_list=[user.email],
            )
        return Response({"detail": "If the email exists, a reset link has been sent."})


class PasswordResetConfirmView(AuthThrottleMixin, APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=PasswordResetConfirmSerializer, responses={204: None})
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Roles & staff accounts
# ---------------------------------------------------------------------------
class RolesView(APIView):
    """Roles, the modules each role can open, and which roles you can assign."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: dict})
    def get(self, request):
        can_assign = manageable_roles(request.user.role)
        roles = [
            {
                "value": role.value,
                "label": role.label,
                "modules": sorted(ROLE_MODULES.get(role, set())),
                "can_assign": role in can_assign,
            }
            for role in Role if role != Role.ROOT
        ]
        return Response({"modules": ALL_MODULES, "roles": roles})


class UserViewSet(TenantScopedMixin, AuditMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                  mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Staff accounts of your restaurant. Owner manages everyone; a manager manages
    cashiers, waiters, chefs and storekeepers of their own branch. Users are never
    deleted, only deactivated (history stays intact)."""

    serializer_class = UserSerializer
    queryset = User.objects.select_related("branch")
    default_roles = USER_ADMIN_ROLES
    filterset_fields = ["role", "branch", "is_active"]
    search_fields = ["username", "first_name", "last_name", "email", "phone"]
    ordering_fields = ["username", "date_joined", "last_login"]

    def _ensure_can_manage(self, target):
        actor = self.request.user
        if target.pk == actor.pk or target.role not in manageable_roles(actor.role):
            raise PermissionDenied("You cannot manage this user.")

    def _check_user_limit(self):
        from apps.tenants.models import Restaurant

        restaurant = Restaurant.objects.select_for_update().get(pk=self.request.user.restaurant_id)
        block = restaurant.user_block()
        if block:
            raise PlanLimitExceeded(**block)

    def perform_create(self, serializer):
        with transaction.atomic():
            self._check_user_limit()
            super().perform_create(serializer)

    def perform_update(self, serializer):
        self._ensure_can_manage(serializer.instance)
        user, data = serializer.instance, serializer.validated_data
        if any(k in data and data[k] != getattr(user, k) for k in ("username", "email", "is_active")):
            demo.guard(user)
        super().perform_update(serializer)

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        user = self.get_object()
        self._ensure_can_manage(user)
        if not user.is_active:
            with transaction.atomic():
                self._check_user_limit()
                user.is_active = True
                user.save(update_fields=["is_active"])
            log_action(AuditLog.Action.ACTION, request=request, instance=user, description="Activated user")
        return Response(self.get_serializer(user).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        user = self.get_object()
        self._ensure_can_manage(user)
        demo.guard(user)
        if user.is_active:
            user.is_active = False
            user.save(update_fields=["is_active"])
            log_action(AuditLog.Action.ACTION, request=request, instance=user, description="Deactivated user")
        return Response(self.get_serializer(user).data)

    @extend_schema(request=AdminResetPasswordSerializer, responses={204: None})
    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        user = self.get_object()
        self._ensure_can_manage(user)
        demo.guard(user)
        serializer = AdminResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["password"])
        user.save(update_fields=["password"])
        log_action(AuditLog.Action.ACTION, request=request, instance=user, description="Reset password")
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=SetPinSerializer, responses={204: None})
    @action(detail=True, methods=["post"], url_path="set-pin")
    def set_pin(self, request, pk=None):
        user = self.get_object()
        self._ensure_can_manage(user)
        demo.guard(user)
        serializer = SetPinSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.set_pos_pin(serializer.validated_data["pin"])
        user.save(update_fields=["pos_pin"])
        log_action(AuditLog.Action.ACTION, request=request, instance=user, description="Set POS PIN")
        return Response(status=status.HTTP_204_NO_CONTENT)
