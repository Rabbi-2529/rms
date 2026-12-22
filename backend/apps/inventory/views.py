from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import AuditMixin, log_action
from apps.core.mixins import BranchScopedMixin, TenantScopedMixin, get_active_branch
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.menu.models import MenuCategory, MenuItem, Modifier
from apps.users.roles import INVENTORY_ROLES, SUPERVISORS

from . import services
from .models import (
    BranchStock, CategoryIngredient, DocumentCounter, RecipeLine, StockCount, StockItem, StockMovement, StockTransfer, Unit,
)
from .serializers import (
    AdjustSerializer, CategoryIngredientSerializer, CategoryIngredientSetSerializer, CountEntrySerializer,
    RecipeLineSerializer, RecipeSetSerializer, StartCountSerializer,
    StockCountSerializer, StockItemSerializer, StockMovementSerializer, StockTransferSerializer,
    UnitSerializer, units_for,
)

WRITES = ("create", "update", "partial_update", "destroy")


class InventoryMixin:
    permission_classes = [TenantAccess]
    required_module = "inventory"
    default_roles = INVENTORY_ROLES


def branch_costs(branch):
    if branch is None:
        return {}
    return dict(BranchStock.objects.filter(branch=branch).values_list("item_id", "avg_cost"))


# ------------------------------------------------------------------ units --
class UnitViewSet(InventoryMixin, ProtectedDestroyMixin, AuditMixin, viewsets.ModelViewSet):
    """Built-in units (g, kg, ml, l, pcs, dozen) plus the restaurant's own (e.g. "sack 25 kg")."""

    serializer_class = UnitSerializer
    action_roles = {a: SUPERVISORS for a in WRITES}
    filterset_fields = ["kind"]
    protected_message = "This unit is used by stock items or recipes."

    queryset = Unit.objects.all()

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Unit.objects.none()
        return units_for(self.request.user.restaurant_id)

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant}

    def check_object_permissions(self, request, obj):
        super().check_object_permissions(request, obj)
        if request.method not in ("GET", "HEAD", "OPTIONS") and obj.restaurant_id is None:
            raise PermissionDenied("Built-in units cannot be changed.")


# ------------------------------------------------------------ stock items --
class StockItemViewSet(InventoryMixin, TenantScopedMixin, ProtectedDestroyMixin, AuditMixin, viewsets.ModelViewSet):
    """Raw materials. The list carries the stock of the chosen branch
    (``X-Branch-ID``; branch staff: their branch; no branch = all branches together)."""

    serializer_class = StockItemSerializer
    queryset = StockItem.objects.select_related("unit", "purchase_unit")
    branch_field = None
    filterset_fields = ["category", "is_active", "track_expiry"]
    search_fields = ["name", "sku", "category"]
    protected_message = "This item has stock history or is used in recipes. Deactivate it instead."

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant}

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        user = self.request.user
        if not user.is_authenticated or not user.restaurant_id:
            return ctx
        branch = get_active_branch(self.request)
        rows = BranchStock.objects.filter(restaurant_id=user.restaurant_id)
        if branch is not None:
            rows = rows.filter(branch=branch)
        stock = {}
        for row in rows:
            s = stock.setdefault(row.item_id, {"quantity": Decimal("0"), "value": Decimal("0"), "avg_cost": None})
            s["quantity"] += row.quantity
            s["value"] += row.value
        for s in stock.values():
            s["avg_cost"] = (s["value"] / s["quantity"]).quantize(Decimal("0.0001")) if s["quantity"] > 0 else None
        ctx["stock"] = stock
        return ctx

    @extend_schema(responses={200: dict})
    @action(detail=False)
    def categories(self, request):
        cats = (self.get_queryset().exclude(category="").values_list("category", flat=True).distinct().order_by("category"))
        return Response({"categories": list(cats)})


class StockMovementViewSet(InventoryMixin, BranchScopedMixin, viewsets.ReadOnlyModelViewSet):
    """The stock ledger: every purchase, sale, wastage, transfer and count."""

    serializer_class = StockMovementSerializer
    queryset = StockMovement.objects.select_related("item__unit", "branch", "created_by")
    filterset_fields = {"item": ["exact"], "type": ["exact", "in"], "created_at": ["date__gte", "date__lte"],
                        "order": ["exact"]}
    search_fields = ["reference", "note", "item__name"]


class AdjustStockView(InventoryMixin, BranchScopedMixin, APIView):
    """Opening stock, +/- adjustment, or wastage (spoiled, dropped, expired) for the active branch."""

    @extend_schema(request=AdjustSerializer, responses=StockMovementSerializer)
    def post(self, request):
        branch = self.require_branch()
        s = AdjustSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        d = s.validated_data
        move = services.adjust(branch, d["item"], request.user, d["type"], d["quantity"], d["reason"],
                               unit=d.get("unit"), unit_cost=d.get("unit_cost"))
        log_action(AuditLog.Action.UPDATE, request=request, instance=move.item, branch=branch,
                   description=f"Stock {move.get_type_display().lower()}: {move.quantity} {move.item.unit.symbol}",
                   changes={"type": d["type"], "quantity": str(d["quantity"]), "reason": d["reason"]})
        return Response(StockMovementSerializer(move).data, status=status.HTTP_201_CREATED)


class InventorySummaryView(InventoryMixin, BranchScopedMixin, APIView):
    """Stock value, low-stock and expiry alerts for the dashboard."""

    @extend_schema(parameters=[OpenApiParameter("days", int, description="Expiry window, default 7")],
                   responses={200: dict})
    def get(self, request):
        branch = get_active_branch(request)
        try:
            days = max(0, min(int(request.query_params.get("days", 7)), 365))
        except ValueError:
            days = 7
        restaurant = request.user.restaurant
        stock = BranchStock.objects.filter(restaurant=restaurant)
        if branch is not None:
            stock = stock.filter(branch=branch)
        value = sum((s.value for s in stock if s.quantity > 0), Decimal("0"))
        data = services.alerts(restaurant, branch, days)
        return Response({
            "branch": branch.id if branch else None,
            "stock_value": value,
            "items": StockItem.objects.filter(restaurant=restaurant, is_active=True).count(),
            **data,
        })


# ---------------------------------------------------------------- recipes --
class RecipeLineViewSet(InventoryMixin, TenantScopedMixin, AuditMixin, viewsets.ModelViewSet):
    """Ingredients per menu item (``?menu_item=``) or add-on (``?modifier=``)."""

    serializer_class = RecipeLineSerializer
    queryset = RecipeLine.objects.select_related("stock_item__unit", "unit", "variant")
    branch_field = None
    filterset_fields = ["menu_item", "modifier", "stock_item"]
    action_roles = {**{a: SUPERVISORS for a in WRITES}, "set_recipe": SUPERVISORS}

    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant}

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if self.request.user.is_authenticated and self.request.user.restaurant_id:
            ctx["costs"] = branch_costs(get_active_branch(self.request))
        return ctx

    @extend_schema(request=RecipeSetSerializer, responses=RecipeLineSerializer(many=True))
    @action(detail=False, methods=["post"], url_path="set")
    @transaction.atomic
    def set_recipe(self, request):
        """Replace the whole recipe of one menu item or add-on."""
        s = RecipeSetSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        rid = request.user.restaurant_id
        if bool(d.get("menu_item")) == bool(d.get("modifier")):
            raise ValidationError("Send either menu_item or modifier.")
        target = {}
        if d.get("menu_item"):
            target["menu_item"] = MenuItem.objects.filter(restaurant_id=rid, pk=d["menu_item"]).first()
        else:
            target["modifier"] = Modifier.objects.filter(group__restaurant_id=rid, pk=d["modifier"]).first()
        if not next(iter(target.values())):
            raise ValidationError("Unknown menu item or add-on.")
        RecipeLine.objects.filter(restaurant_id=rid, **target).delete()
        created = []
        for line in d["lines"]:
            payload = {**{k: v.pk for k, v in target.items()}, "stock_item": line["stock_item"],
                       "quantity": line["quantity"], "variant": line.get("variant")}
            if line.get("unit"):
                payload["unit"] = line["unit"]
            else:
                item = StockItem.objects.filter(restaurant_id=rid, pk=line["stock_item"]).first()
                if item is None:
                    raise ValidationError({"lines": "Unknown stock item."})
                payload["unit"] = item.unit_id
            ls = RecipeLineSerializer(data=payload, context=self.get_serializer_context())
            ls.is_valid(raise_exception=True)
            created.append(ls.save(restaurant=request.user.restaurant))
        log_action(AuditLog.Action.UPDATE, request=request, instance=next(iter(target.values())),
                   description=f"Recipe set ({len(created)} ingredients)")
        return Response(RecipeLineSerializer(created, many=True, context=self.get_serializer_context()).data)


class CategoryIngredientViewSet(InventoryMixin, TenantScopedMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Default ingredients per menu category (``?category=``). New dishes in the category start with them."""

    serializer_class = CategoryIngredientSerializer
    queryset = CategoryIngredient.objects.select_related("stock_item__unit", "unit")
    branch_field = None
    filterset_fields = ["category", "stock_item"]
    pagination_class = None
    action_roles = {"set_ingredients": SUPERVISORS}

    @extend_schema(request=CategoryIngredientSetSerializer, responses=CategoryIngredientSerializer(many=True))
    @action(detail=False, methods=["post"], url_path="set")
    @transaction.atomic
    def set_ingredients(self, request):
        """Replace the default ingredients of one menu category."""
        s = CategoryIngredientSetSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        rid = request.user.restaurant_id
        category = MenuCategory.objects.filter(restaurant_id=rid, pk=s.validated_data["category"]).first()
        if category is None:
            raise ValidationError({"category": "Unknown menu category."})
        seen = set()
        CategoryIngredient.objects.filter(restaurant_id=rid, category=category).delete()
        created = []
        for order, line in enumerate(s.validated_data["lines"]):
            if line["stock_item"] in seen:
                raise ValidationError({"lines": "Each ingredient can be listed once."})
            seen.add(line["stock_item"])
            ls = CategoryIngredientSerializer(data={
                "category": category.pk, "stock_item": line["stock_item"],
                "quantity": line.get("quantity"), "unit": line.get("unit"),
            }, context=self.get_serializer_context())
            ls.is_valid(raise_exception=True)
            created.append(ls.save(restaurant=request.user.restaurant, sort_order=order))
        log_action(AuditLog.Action.UPDATE, request=request, instance=category,
                   description=f"Default ingredients set ({len(created)})")
        return Response(CategoryIngredientSerializer(created, many=True, context=self.get_serializer_context()).data)


class FoodCostView(InventoryMixin, BranchScopedMixin, APIView):
    """Ingredient cost and food cost % of every active menu item (and size) at the active branch."""

    @extend_schema(responses={200: dict})
    def get(self, request):
        rid = request.user.restaurant_id
        branch = get_active_branch(request)
        costs = branch_costs(branch)
        lines = list(RecipeLine.objects.filter(restaurant_id=rid, menu_item__isnull=False)
                     .select_related("stock_item__unit", "unit"))
        by_item = {}
        for line in lines:
            by_item.setdefault(line.menu_item_id, []).append(line)

        def cost_of(item_lines, variant_id=None):
            total = Decimal("0")
            for line in item_lines:
                if line.variant_id and line.variant_id != variant_id:
                    continue
                total += line.stock_quantity * (costs.get(line.stock_item_id) or line.stock_item.last_purchase_price)
            return total.quantize(Decimal("0.01"))

        rows = []
        items = MenuItem.objects.filter(restaurant_id=rid, is_active=True).select_related("category") \
            .prefetch_related("variants").order_by("category__sort_order", "category__name", "sort_order", "name")
        for item in items:
            item_lines = by_item.get(item.id, [])
            variants = [v for v in item.variants.all() if v.is_active]
            for variant in variants or [None]:
                price = variant.price if variant else item.price
                vid = variant.id if variant else None
                cost = cost_of(item_lines, vid)
                rows.append({
                    "menu_item": item.id, "name": item.name, "category": item.category.name,
                    "category_id": item.category_id,
                    "variant": variant.id if variant else None, "variant_name": variant.name if variant else "",
                    "price": price, "cost": cost, "has_recipe": bool(item_lines),
                    "ingredients": sum(1 for line in item_lines if not line.variant_id or line.variant_id == vid),
                    "food_cost_percent": (cost / price * 100).quantize(Decimal("0.1")) if price else None,
                    "margin": price - cost,
                })
        return Response({"branch": branch.id if branch else None, "items": rows})


# -------------------------------------------------------------- transfers --
class StockTransferViewSet(InventoryMixin, TenantScopedMixin, AuditMixin, mixins.CreateModelMixin,
                           mixins.RetrieveModelMixin, mixins.UpdateModelMixin, mixins.ListModelMixin,
                           viewsets.GenericViewSet):
    """Branch -> branch transfers. The sending branch creates and sends; the receiving branch receives."""

    serializer_class = StockTransferSerializer
    queryset = StockTransfer.objects.select_related("from_branch", "to_branch", "created_by") \
        .prefetch_related("lines__item__unit")
    branch_field = None
    filterset_fields = ["status", "from_branch", "to_branch"]
    search_fields = ["number", "note"]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        branch = user.branch if user.branch_id else get_active_branch(self.request)
        if branch is not None:
            qs = qs.filter(Q(from_branch=branch) | Q(to_branch=branch))
        return qs

    def perform_create(self, serializer):
        branch = get_active_branch(self.request)
        if branch is None:
            raise ValidationError({"X-Branch-ID": "Choose the sending branch."})
        if serializer.validated_data["to_branch"].id == branch.id:
            raise ValidationError({"to_branch": "Choose another branch."})
        serializer.save(restaurant=self.request.user.restaurant, from_branch=branch, created_by=self.request.user,
                        number=DocumentCounter.next(self.request.user.restaurant, "TRF"))
        log_action(AuditLog.Action.CREATE, request=self.request, instance=serializer.instance, branch=branch)

    def perform_update(self, serializer):
        transfer = serializer.instance
        if transfer.status != StockTransfer.Status.DRAFT:
            raise ValidationError("Only draft transfers can be changed.")
        self._check_side(transfer.from_branch_id)
        to_branch = serializer.validated_data.get("to_branch")
        if to_branch and to_branch.id == transfer.from_branch_id:
            raise ValidationError({"to_branch": "Choose another branch."})
        super().perform_update(serializer)

    def _check_side(self, branch_id):
        user = self.request.user
        if user.branch_id and user.branch_id != branch_id:
            raise PermissionDenied("Only that branch can do this.")

    def _do(self, fn, side):
        transfer = self.get_object()
        self._check_side(getattr(transfer, side))
        transfer = fn(transfer, self.request.user)
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=transfer,
                   description=f"Transfer {transfer.get_status_display().lower()}")
        return Response(self.get_serializer(self.get_queryset().get(pk=transfer.pk)).data)

    @extend_schema(request=None, responses=StockTransferSerializer)
    @action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        """Take the stock out of the sending branch."""
        return self._do(services.send_transfer, "from_branch_id")

    @extend_schema(request=None, responses=StockTransferSerializer)
    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        """Add the stock to the receiving branch at the sending branch's cost."""
        return self._do(services.receive_transfer, "to_branch_id")

    @extend_schema(request=None, responses=StockTransferSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self._do(services.cancel_transfer, "from_branch_id")


# ----------------------------------------------------------------- counts --
class StockCountViewSet(InventoryMixin, BranchScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                        viewsets.GenericViewSet):
    """Physical stock count: start -> enter counts -> finalise (posts the variance)."""

    serializer_class = StockCountSerializer
    queryset = StockCount.objects.select_related("branch", "created_by").prefetch_related("lines__item__unit")
    filterset_fields = ["status"]
    action_roles = {"finalize": SUPERVISORS, "cancel": SUPERVISORS}

    @extend_schema(request=StartCountSerializer, responses=StockCountSerializer)
    def create(self, request):
        """Start a count for the active branch (all active items, or the ones listed)."""
        s = StartCountSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        count = services.start_count(self.require_branch(), request.user, s.validated_data.get("items"),
                                     s.validated_data["note"])
        log_action(AuditLog.Action.CREATE, request=request, instance=count)
        return Response(self.get_serializer(self.get_queryset().get(pk=count.pk)).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=CountEntrySerializer, responses=StockCountSerializer)
    @action(detail=True, methods=["post"])
    def entries(self, request, pk=None):
        """Save counted quantities (can be sent many times while counting)."""
        count = self.get_object()
        if count.status != StockCount.Status.DRAFT:
            raise ValidationError("This count is closed.")
        s = CountEntrySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        lines = {l.id: l for l in count.lines.all()}
        for entry in s.validated_data["lines"]:
            line = lines.get(entry["id"])
            if line is None:
                raise ValidationError({"lines": f"Line {entry['id']} is not in this count."})
            line.counted_quantity = entry["counted_quantity"]
            line.save(update_fields=["counted_quantity"])
        return Response(self.get_serializer(self.get_queryset().get(pk=count.pk)).data)

    @extend_schema(request=None, responses=StockCountSerializer)
    @action(detail=True, methods=["post"])
    def finalize(self, request, pk=None):
        count = services.finalize_count(self.get_object(), request.user)
        log_action(AuditLog.Action.UPDATE, request=request, instance=count, description="Stock count finalised")
        return Response(self.get_serializer(self.get_queryset().get(pk=count.pk)).data)

    @extend_schema(request=None, responses=StockCountSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        count = self.get_object()
        if count.status != StockCount.Status.DRAFT:
            raise ValidationError("Only counts in progress can be cancelled.")
        count.status = StockCount.Status.CANCELLED
        count.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(count).data)


class TransferBranchesView(InventoryMixin, APIView):
    """Active branches stock can be sent to (branch staff cannot list branches otherwise)."""

    @extend_schema(responses={200: dict})
    def get(self, request):
        from apps.tenants.models import Branch

        rows = Branch.objects.filter(restaurant_id=request.user.restaurant_id, is_active=True).order_by("-is_main", "name")
        return Response({"branches": [{"id": b.id, "name": b.name, "is_main": b.is_main} for b in rows]})
