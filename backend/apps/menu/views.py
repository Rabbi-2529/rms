from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import AuditMixin
from apps.core.mixins import BranchScopedMixin, TenantScopedMixin
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.core.permissions import TenantAccess
from apps.users.roles import OMS_ROLES, SUPERVISORS, Role

from .models import BranchMenuItem, MenuCategory, MenuItem, ModifierGroup
from .serializers import (
    BranchMenuItemSerializer,
    MenuCategorySerializer,
    MenuItemSerializer,
    ModifierGroupSerializer,
)
from .services import branch_menu, branch_overrides, item_available, item_price

OWNER_WRITES = {a: {Role.OWNER} for a in ("create", "update", "partial_update", "destroy")}


class MenuBaseViewSet(TenantScopedMixin, ProtectedDestroyMixin, AuditMixin, viewsets.ModelViewSet):
    """Menu is shared by all branches: everyone in OMS reads it, the owner edits it."""

    required_module = "oms"
    branch_field = None
    default_roles = OMS_ROLES
    action_roles = OWNER_WRITES

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant}


class MenuCategoryViewSet(MenuBaseViewSet):
    serializer_class = MenuCategorySerializer
    queryset = MenuCategory.objects.all()
    filterset_fields = ["is_active"]
    search_fields = ["name"]


class ModifierGroupViewSet(MenuBaseViewSet):
    serializer_class = ModifierGroupSerializer
    queryset = ModifierGroup.objects.prefetch_related("modifiers")
    filterset_fields = ["is_active"]
    search_fields = ["name"]


class MenuItemViewSet(MenuBaseViewSet):
    serializer_class = MenuItemSerializer
    queryset = MenuItem.objects.select_related("category").prefetch_related("variants", "modifier_groups")
    filterset_fields = ["category", "is_active", "kitchen_station"]
    search_fields = ["name", "code", "description"]
    action_roles = {**OWNER_WRITES, "branch_setting": SUPERVISORS, "photo": {Role.OWNER}}

    @extend_schema(request={"multipart/form-data": {"type": "object", "properties": {
        "image": {"type": "string", "format": "binary"}}}}, responses=MenuItemSerializer)
    @action(detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser])
    def photo(self, request, pk=None):
        """POST ``image`` (JPG/PNG/WebP, at most 2 MB) to set the item's photo; DELETE removes it."""
        from django.utils.text import slugify
        from rest_framework.exceptions import ValidationError

        from apps.core.uploads import IMAGE_TYPES, check_upload

        from .tools import _image_ok

        item = self.get_object()
        if request.method == "DELETE":
            if item.image:
                item.image.delete(save=True)
            return Response(self.get_serializer(item).data)
        f = request.FILES.get("image")
        if f is None:
            raise ValidationError({"image": "Choose a photo."})
        check_upload(f, IMAGE_TYPES, max_mb=2, message="Upload a JPG, PNG or WebP photo of at most 2 MB.")
        problem = _image_ok(f)
        if problem:
            raise ValidationError({"image": problem[:1].upper() + problem[1:] + "."})
        if item.image:
            item.image.delete(save=False)
        item.image.save(f"{slugify(item.name) or item.pk}{f.name[f.name.rfind('.'):].lower()}", f, save=True)
        return Response(self.get_serializer(item).data)

    @extend_schema(request=BranchMenuItemSerializer, responses=BranchMenuItemSerializer)
    @action(detail=True, methods=["post"], url_path="branch-setting")
    def branch_setting(self, request, pk=None):
        """Set this item's price / availability for one branch (manager: own branch,
        owner: X-Branch-ID). Send ``price: null`` to use the normal price."""
        from apps.core.mixins import get_active_branch
        from rest_framework.exceptions import ValidationError

        item = self.get_object()
        branch = get_active_branch(request)
        if branch is None:
            raise ValidationError({"X-Branch-ID": "Choose a branch: send the X-Branch-ID header."})
        serializer = BranchMenuItemSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        override, _ = BranchMenuItem.objects.update_or_create(
            branch=branch, item=item, defaults=serializer.validated_data
        )
        return Response(BranchMenuItemSerializer(override).data)


class BranchMenuItemViewSet(BranchScopedMixin, mixins.ListModelMixin, mixins.DestroyModelMixin,
                            viewsets.GenericViewSet):
    """Branch price / availability overrides. DELETE resets the item to normal."""

    required_module = "oms"
    restaurant_field = "branch__restaurant"
    serializer_class = BranchMenuItemSerializer
    queryset = BranchMenuItem.objects.select_related("item", "branch")
    default_roles = OMS_ROLES
    action_roles = {"destroy": SUPERVISORS}
    filterset_fields = ["branch", "item", "is_available"]


class PosMenuView(BranchScopedMixin, APIView):
    """Everything the POS / waiter app needs to show the menu of one branch:
    active categories -> items with the branch price, availability, variants and modifiers."""

    permission_classes = [TenantAccess]
    required_module = "oms"
    default_roles = OMS_ROLES

    @extend_schema(responses={200: dict})
    def get(self, request):
        branch = self.require_branch()
        result = branch_menu(branch, request.build_absolute_uri)
        return Response({"branch": {"id": branch.id, "name": branch.name}, "categories": result})
