from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import User
from .roles import BRANCH_ROLES, Role, manageable_roles


def ensure_can_login(user):
    """Block login for users of a suspended restaurant."""
    if not user.is_active:
        raise AuthenticationFailed("This account is disabled.")
    if user.is_root:
        return
    if not user.restaurant_id:
        raise AuthenticationFailed("This account is not linked to a restaurant.")
    if not user.restaurant.is_active:
        raise AuthenticationFailed("This restaurant is suspended. Please contact support.")
    if user.branch_id and not user.branch.is_active:
        raise AuthenticationFailed("Your branch is inactive.")


class UserProfileSerializer(serializers.ModelSerializer):
    role_display = serializers.CharField(source="get_role_display", read_only=True)
    restaurant = serializers.SerializerMethodField()
    branch = serializers.SerializerMethodField()
    modules = serializers.SerializerMethodField()
    has_pin = serializers.SerializerMethodField()
    is_root = serializers.BooleanField(read_only=True)
    employee_id = serializers.SerializerMethodField(help_text="Own employee profile (HRM self-service), if any")
    reports = serializers.SerializerMethodField(help_text="Reports this user can open (plan and role), for the Reports menu")

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "first_name", "last_name", "phone",
            "role", "role_display", "is_root", "restaurant", "branch", "modules", "has_pin", "employee_id", "reports",
            "language",
        ]
        read_only_fields = ["id", "username", "role", "role_display", "is_root", "restaurant", "branch",
                            "modules", "has_pin", "employee_id", "reports"]

    def get_restaurant(self, obj) -> dict | None:
        if not obj.restaurant_id:
            return None
        r = obj.restaurant
        plan = r.plan
        return {"id": r.id, "name": r.name, "plan": plan.name if plan else None,
                "subscription_status": r.subscription.status if hasattr(r, "subscription") else None}

    def get_branch(self, obj) -> dict | None:
        return {"id": obj.branch_id, "name": obj.branch.name} if obj.branch_id else None

    def get_modules(self, obj) -> list[str]:
        return obj.allowed_modules()

    def get_employee_id(self, obj) -> int | None:
        if not obj.restaurant_id or not obj.restaurant.has_module("hrm"):
            return None
        emp = getattr(obj, "employee", None)  # reverse one-to-one from hrm.Employee
        return emp.id if emp else None

    def get_reports(self, obj) -> list[dict]:
        if not obj.restaurant_id or "reports" not in obj.allowed_modules():
            return []
        from apps.reports.services import available

        return [{"key": x["key"], "label": x["label"], "group": x["group"]} for x in available(obj)]

    def get_has_pin(self, obj) -> bool:
        return bool(obj.pos_pin)


class RMSTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["role"] = user.role
        token["restaurant_id"] = user.restaurant_id
        token["branch_id"] = user.branch_id
        return token

    def validate(self, attrs):
        # sign in with the email instead of the username (when exactly one account has it)
        name = (attrs.get("username") or "").strip()
        if "@" in name:
            found = list(User.objects.filter(email__iexact=name).values_list("username", flat=True)[:2])
            if len(found) == 1:
                attrs["username"] = found[0]
        data = super().validate(attrs)
        ensure_can_login(self.user)
        data["user"] = UserProfileSerializer(self.user).data
        return data


class PinLoginSerializer(serializers.Serializer):
    username = serializers.CharField()
    pin = serializers.RegexField(r"^\d{4,6}$")


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Current password is wrong.")
        return value

    def validate_new_password(self, value):
        validate_password(value, self.context["request"].user)
        return value


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        try:
            user = User.objects.get(pk=force_str(urlsafe_base64_decode(attrs["uid"])), is_active=True)
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            raise serializers.ValidationError({"uid": "Invalid reset link."})
        if not default_token_generator.check_token(user, attrs["token"]):
            raise serializers.ValidationError({"token": "Reset link is invalid or expired."})
        validate_password(attrs["new_password"], user)
        attrs["user"] = user
        return attrs


class SetPinSerializer(serializers.Serializer):
    pin = serializers.RegexField(r"^\d{4,6}$", help_text="4-6 digits")


class AdminResetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True)

    def validate_password(self, value):
        validate_password(value)
        return value


class UserSerializer(serializers.ModelSerializer):
    """Restaurant staff accounts, managed by the owner or a branch manager."""

    password = serializers.CharField(write_only=True, required=False, style={"input_type": "password"})
    role_display = serializers.CharField(source="get_role_display", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "first_name", "last_name", "phone",
            "role", "role_display", "branch", "branch_name", "is_active",
            "last_login", "date_joined", "password", "language",
        ]
        read_only_fields = ["id", "is_active", "last_login", "date_joined"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request and request.user.is_authenticated and request.user.restaurant_id:
            from apps.tenants.models import Branch

            self.fields["branch"].queryset = Branch.objects.filter(
                restaurant_id=request.user.restaurant_id, is_active=True
            )

    def validate(self, attrs):
        actor = self.context["request"].user
        instance = self.instance

        if instance is None and not attrs.get("password"):
            raise serializers.ValidationError({"password": "Password is required."})
        if instance is not None and "password" in attrs:
            raise serializers.ValidationError({"password": "Use the reset-password action to change a password."})
        if attrs.get("password"):
            validate_password(attrs["password"])

        role = attrs.get("role", instance.role if instance else None)
        if role is None:
            raise serializers.ValidationError({"role": "Role is required."})
        if role not in manageable_roles(actor.role):
            raise serializers.ValidationError({"role": f"You cannot assign the role '{role}'."})

        branch = attrs["branch"] if "branch" in attrs else (instance.branch if instance else None)
        if actor.branch_id:  # branch manager: everything stays in their branch
            if branch is None:
                branch = actor.branch
                attrs["branch"] = branch
            elif branch.pk != actor.branch_id:
                raise serializers.ValidationError({"branch": "You can only manage staff of your own branch."})
        if role in BRANCH_ROLES and branch is None:
            raise serializers.ValidationError({"branch": f"Role '{role}' needs a branch."})
        if role == Role.OWNER:
            raise serializers.ValidationError({"role": "Owners are assigned by the platform admin."})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User(restaurant=self.context["request"].user.restaurant, **validated_data)
        user.set_password(password)
        user.save()
        return user
