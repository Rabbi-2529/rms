import datetime

from django.db import transaction
from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import log_action
from apps.core.mixins import TenantScopedMixin, filter_branch, get_active_branch
from apps.core.mixins_extra import ProtectedDestroyMixin
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.hrm.services import local_now, tz_of
from apps.orders.models import Order, OrderItem
from apps.users.roles import CRM_ADMINS, CRM_ROLES

from . import services
from .models import Campaign, Coupon, CrmSettings, Customer, Feedback, Message, Reservation, Tier
from .serializers import (
    AdjustPointsSerializer, CampaignSerializer, CouponSerializer, CrmSettingsSerializer, CustomerSerializer,
    FeedbackSerializer, MessageSerializer, PointsEntrySerializer, PublicFeedbackSerializer, ReservationSerializer,
    ReservationStatusSerializer, ScheduleSerializer, TierSerializer,
)

WRITES = ("create", "update", "partial_update", "destroy")


class CrmMixin:
    permission_classes = [TenantAccess]
    required_module = "crm"
    default_roles = CRM_ROLES


# ------------------------------------------------------------------ customers --
class CustomerViewSet(CrmMixin, TenantScopedMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    """Customers (one per phone number per restaurant). ``search`` matches name, phone, email;
    ``tier``; ``lookup?phone=`` finds one exactly (POS)."""

    serializer_class = CustomerSerializer
    queryset = Customer.objects.select_related("tier")
    branch_field = None
    filterset_fields = ["tier", "marketing_opt_in"]
    search_fields = ["name", "phone", "email"]
    ordering_fields = ["name", "total_spend", "visits", "last_visit_at", "points", "created_at"]
    action_roles = {"destroy": CRM_ADMINS, "adjust_points": CRM_ADMINS}

    def perform_create(self, serializer):
        c = serializer.save(restaurant=self.request.user.restaurant, created_by=self.request.user,
                            branch=self.request.user.branch)
        services.set_tier(c)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=c, description=f"Customer {c.phone}")

    @extend_schema(parameters=[OpenApiParameter("phone", str)], responses=CustomerSerializer)
    @action(detail=False, methods=["get"])
    def lookup(self, request):
        c = services.find_customer(request.user.restaurant, request.query_params.get("phone", ""))
        if c is None:
            raise NotFound("No customer with this phone yet.")
        return Response(CustomerSerializer(c, context={"request": request}).data)

    @extend_schema(responses={200: dict})
    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        """Orders, favourite items and points history of a customer."""
        c = self.get_object()
        orders = Order.objects.filter(customer=c).select_related("branch").order_by("-created_at")
        done = orders.filter(status=Order.Status.COMPLETED)
        favourites = (OrderItem.objects.filter(order__in=done).exclude(kitchen_status="void")
                      .values("menu_item", "name").annotate(qty=Sum("quantity"), times=Count("order", distinct=True))
                      .order_by("-qty")[:8])
        avg = done.aggregate(a=Avg("total"))["a"]
        return Response({
            "orders": [{"id": o.id, "number": o.number, "date": o.business_date, "branch": o.branch.name,
                        "status": o.status, "total": str(o.total), "points_earned": o.points_earned,
                        "points_discount": str(o.points_discount), "coupon_discount": str(o.coupon_discount)}
                       for o in orders[:50]],
            "favourites": [{"name": f["name"], "quantity": f["qty"], "orders": f["times"]} for f in favourites],
            "average_bill": str(round(avg, 2)) if avg else "0.00",
            "points": PointsEntrySerializer(c.points_entries.select_related("order", "created_by")[:50], many=True).data,
            "feedback": FeedbackSerializer(c.feedback.filter(submitted_at__isnull=False)[:10], many=True).data,
        })

    @extend_schema(request=AdjustPointsSerializer, responses=CustomerSerializer)
    @action(detail=True, methods=["post"], url_path="adjust-points")
    def adjust_points(self, request, pk=None):
        c = self.get_object()
        s = AdjustPointsSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.adjust_points(c, s.validated_data["points"], s.validated_data["note"], request.user)
        log_action(AuditLog.Action.ACTION, request=request, instance=c,
                   description=f"Points {s.validated_data['points']:+d}: {s.validated_data['note']}")
        c.refresh_from_db()
        return Response(CustomerSerializer(c, context={"request": request}).data)


class TierViewSet(CrmMixin, TenantScopedMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    """Membership tiers by total spend; saving one re-sorts every customer."""

    serializer_class = TierSerializer
    queryset = Tier.objects.all()
    branch_field = None
    pagination_class = None
    action_roles = {a: CRM_ADMINS for a in WRITES}

    def _resort(self):
        for c in Customer.objects.filter(restaurant=self.request.user.restaurant):
            services.set_tier(c)

    def perform_create(self, serializer):
        serializer.save(restaurant=self.request.user.restaurant)
        self._resort()

    def perform_update(self, serializer):
        serializer.save()
        self._resort()

    def perform_destroy(self, instance):
        instance.delete()
        self._resort()


# ------------------------------------------------------------------ coupons --
class CouponViewSet(CrmMixin, TenantScopedMixin, ProtectedDestroyMixin, viewsets.ModelViewSet):
    """Coupons (with a code) and offers (no code, picked at the POS: happy hour, weekday deals...).
    ``kind=coupon|offer|personal``, ``active=true``."""

    serializer_class = CouponSerializer
    queryset = Coupon.objects.select_related("branch", "customer")
    branch_field = None
    search_fields = ["code", "name"]
    action_roles = {a: CRM_ADMINS for a in WRITES}

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        kind = p.get("kind")
        if kind == "offer":
            qs = qs.filter(code="")
        elif kind == "coupon":
            qs = qs.exclude(code="").filter(customer__isnull=True)
        elif kind == "personal":
            qs = qs.filter(customer__isnull=False)
        if p.get("active") == "true":
            qs = qs.filter(is_active=True)
        if self.request.user.branch_id:
            qs = qs.filter(Q(branch__isnull=True) | Q(branch_id=self.request.user.branch_id))
        return qs

    def _check_branch(self, serializer):
        user = self.request.user
        if user.branch_id:  # managers make coupons for their own branch only
            serializer.validated_data["branch"] = user.branch

    def perform_create(self, serializer):
        self._check_branch(serializer)
        c = serializer.save(restaurant=self.request.user.restaurant)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=c, description=f"Coupon {c}")

    def perform_update(self, serializer):
        if self.request.user.branch_id and serializer.instance.branch_id != self.request.user.branch_id:
            raise PermissionDenied("This coupon is for the whole restaurant; ask the owner.")
        self._check_branch(serializer)
        serializer.save()

    def perform_destroy(self, instance):
        if instance.used_count:
            raise ValidationError("This coupon has been used. Turn it off instead.")
        if self.request.user.branch_id and instance.branch_id != self.request.user.branch_id:
            raise PermissionDenied("This coupon is for the whole restaurant; ask the owner.")
        instance.delete()


# ------------------------------------------------------------------ feedback --
class FeedbackViewSet(CrmMixin, TenantScopedMixin, mixins.ListModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Ratings given after orders. ``branch``, ``rating``, ``date_from``/``date_to``, ``low=true`` (1-2 stars).
    PATCH ``on_website`` hides a rating from (or shows it again on) the restaurant's website."""
    http_method_names = ["get", "patch", "head", "options"]

    serializer_class = FeedbackSerializer
    queryset = Feedback.objects.filter(submitted_at__isnull=False).select_related("order", "branch", "customer")
    default_roles = CRM_ADMINS
    filterset_fields = ["rating"]

    def get_queryset(self):
        qs = filter_branch(self.request, super().get_queryset())
        p = self.request.query_params
        if p.get("low") == "true":
            qs = qs.filter(rating__lte=2)
        if p.get("date_from"):
            qs = qs.filter(submitted_at__date__gte=p["date_from"])
        if p.get("date_to"):
            qs = qs.filter(submitted_at__date__lte=p["date_to"])
        return qs

    @extend_schema(responses={200: dict})
    @action(detail=False, methods=["get"])
    def summary(self, request):
        qs = self.get_queryset()
        agg = qs.aggregate(n=Count("id"), avg=Avg("rating"), food=Avg("food_rating"), service=Avg("service_rating"))
        stars = {str(i): qs.filter(rating=i).count() for i in range(1, 6)}
        sent = filter_branch(request, Feedback.objects.filter(restaurant_id=request.user.restaurant_id)).count()
        return Response({"count": agg["n"], "average": round(agg["avg"] or 0, 2), "food": round(agg["food"] or 0, 2),
                         "service": round(agg["service"] or 0, 2), "stars": stars, "links_given": sent})


class PublicFeedbackView(APIView):
    """The customer's rating page (no login): the token comes from the receipt link."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def _get(self, token):
        fb = Feedback.objects.select_related("order", "branch", "restaurant").filter(token=token).first()
        if fb is None:
            raise NotFound("This link is not valid.")
        return fb

    @extend_schema(responses={200: dict})
    def get(self, request, token):
        fb = self._get(token)
        return Response({"restaurant": fb.restaurant.name, "branch": fb.branch.name, "order": fb.order.number,
                         "date": fb.order.business_date, "submitted": fb.submitted_at is not None,
                         "rating": fb.rating})

    @extend_schema(request=PublicFeedbackSerializer, responses={200: dict})
    def post(self, request, token):
        fb = self._get(token)
        if fb.submitted_at:
            raise ValidationError("Thank you, your rating is already in.")
        s = PublicFeedbackSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        for k, v in s.validated_data.items():
            setattr(fb, k, v)
        fb.submitted_at = timezone.now()
        fb.save()
        return Response({"ok": True})


# ------------------------------------------------------------------ campaigns --
class CampaignViewSet(CrmMixin, TenantScopedMixin, viewsets.ModelViewSet):
    """SMS / email campaigns to a customer group. ``preview`` counts the audience;
    ``send`` sends now or schedules (``run_crm_jobs`` sends scheduled ones)."""

    serializer_class = CampaignSerializer
    queryset = Campaign.objects.select_related("tier", "coupon")
    branch_field = None
    default_roles = CRM_ADMINS

    def perform_create(self, serializer):
        serializer.save(restaurant=self.request.user.restaurant, created_by=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.status == Campaign.Status.SENT:
            raise ValidationError("A sent campaign cannot change. Copy it into a new one.")
        serializer.save()

    @extend_schema(responses={200: dict})
    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        c = self.get_object()
        people = list(services.audience(c)[:3])
        code = c.coupon.code if c.coupon_id else ""
        return Response({"recipients": services.audience(c).count(),
                         "samples": [{"to": p.email if c.channel == "email" else p.phone,
                                      "text": services.fill(c.message, c.restaurant, p, code=code)} for p in people]})

    @extend_schema(request=ScheduleSerializer, responses=CampaignSerializer)
    @action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        c = self.get_object()
        if c.status == Campaign.Status.SENT:
            raise ValidationError("This campaign has already been sent.")
        s = ScheduleSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        when = s.validated_data.get("scheduled_at")
        if when and when > timezone.now():
            c.status, c.scheduled_at = Campaign.Status.SCHEDULED, when
            c.save(update_fields=["status", "scheduled_at", "updated_at"])
        else:
            c = services.send_campaign(c)
        log_action(AuditLog.Action.ACTION, request=request, instance=c,
                   description=f"Campaign {c.name} {'scheduled' if c.status == 'scheduled' else 'sent'}")
        return Response(CampaignSerializer(c, context={"request": request}).data)

    @extend_schema(request=None, responses=CampaignSerializer)
    @action(detail=True, methods=["post"])
    def unschedule(self, request, pk=None):
        c = self.get_object()
        if c.status != Campaign.Status.SCHEDULED:
            raise ValidationError("This campaign is not scheduled.")
        c.status, c.scheduled_at = Campaign.Status.DRAFT, None
        c.save(update_fields=["status", "scheduled_at", "updated_at"])
        return Response(CampaignSerializer(c, context={"request": request}).data)


class MessageViewSet(CrmMixin, TenantScopedMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Every SMS / email sent: ``campaign``, ``customer``, ``kind``, ``ok``."""

    serializer_class = MessageSerializer
    queryset = Message.objects.select_related("customer")
    branch_field = None
    default_roles = CRM_ADMINS
    filterset_fields = ["campaign", "customer", "kind", "ok", "channel"]


# ------------------------------------------------------------------ reservations --
class ReservationViewSet(CrmMixin, TenantScopedMixin, viewsets.ModelViewSet):
    """Table bookings of a branch (``date=YYYY-MM-DD``, ``status``). The customer is found or added
    by phone; a table cannot be double-booked. ``status`` moves it to confirmed / seated / completed /
    cancelled / no-show."""

    serializer_class = ReservationSerializer
    queryset = Reservation.objects.select_related("table", "branch", "customer")
    filterset_fields = ["status", "table"]
    search_fields = ["name", "phone"]

    def get_queryset(self):
        qs = super().get_queryset()
        branch = get_active_branch(self.request)
        if branch is not None:
            qs = qs.filter(branch=branch)
        d = self.request.query_params.get("date")
        if d:
            try:
                day = datetime.date.fromisoformat(d)
            except ValueError:
                raise ValidationError({"date": "Use YYYY-MM-DD."})
            tz = tz_of(self.request.user.restaurant)
            start = datetime.datetime.combine(day, datetime.time(0), tzinfo=tz)
            qs = qs.filter(starts_at__gte=start, starts_at__lt=start + datetime.timedelta(days=1))
        return qs

    def _save(self, serializer, **extra):
        user = self.request.user
        branch = extra.get("branch") or (serializer.instance.branch if serializer.instance else None)
        data = serializer.validated_data
        phone = data.get("phone") or (serializer.instance.phone if serializer.instance else "")
        name = data.get("name") or (serializer.instance.name if serializer.instance else "")
        customer = services.get_or_create_customer(user.restaurant, phone, name, branch=branch, user=user)
        res = serializer.save(customer=customer, phone=customer.phone, **extra)
        services.check_reservation(res)
        return res

    def perform_create(self, serializer):
        branch = get_active_branch(self.request)
        if branch is None:
            raise ValidationError("Choose the branch (X-Branch-ID) for the booking.")
        table = serializer.validated_data.get("table")
        if table and table.branch_id != branch.id:
            raise ValidationError({"table": "This table is in another branch."})
        if serializer.validated_data["starts_at"] < timezone.now() - datetime.timedelta(minutes=30):
            raise ValidationError({"starts_at": "This time has passed."})
        with transaction.atomic():
            res = self._save(serializer, branch=branch, restaurant=self.request.user.restaurant,
                             created_by=self.request.user)
        log_action(AuditLog.Action.CREATE, request=self.request, instance=res,
                   description=f"Booking {res.name} x{res.party_size}")

    def perform_update(self, serializer):
        from django.db import transaction

        if serializer.instance.status not in Reservation.ACTIVE:
            raise ValidationError("This booking is closed.")
        with transaction.atomic():
            self._save(serializer)

    @extend_schema(request=ReservationStatusSerializer, responses=ReservationSerializer)
    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request, pk=None):
        res = self.get_object()
        s = ReservationStatusSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        new = s.validated_data["status"]
        if res.status not in Reservation.ACTIVE:
            raise ValidationError("This booking is closed.")
        res.status = new
        res.save(update_fields=["status", "updated_at"])
        if new == Reservation.Status.SEATED and res.table_id and hasattr(res.table, "refresh_status"):
            res.table.refresh_status()
        return Response(ReservationSerializer(res, context={"request": request}).data)


# ------------------------------------------------------------------ settings & overview --
class CrmSettingsView(CrmMixin, APIView):
    action_roles = {"get": CRM_ADMINS, "patch": {"owner"}}

    @extend_schema(responses=CrmSettingsSerializer)
    def get(self, request):
        return Response(CrmSettingsSerializer(CrmSettings.for_restaurant(request.user.restaurant)).data)

    @extend_schema(request=CrmSettingsSerializer, responses=CrmSettingsSerializer)
    def patch(self, request):
        s = CrmSettingsSerializer(CrmSettings.for_restaurant(request.user.restaurant), data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        log_action(AuditLog.Action.UPDATE, request=request, instance=request.user.restaurant,
                   description="CRM settings", changes=request.data)
        return Response(s.data)


class CrmOverviewView(CrmMixin, APIView):
    default_roles = CRM_ADMINS

    @extend_schema(responses={200: dict})
    def get(self, request):
        r = request.user.restaurant
        customers = Customer.objects.filter(restaurant=r)
        now = timezone.now()
        month = local_now(r).date().replace(day=1)
        fb = Feedback.objects.filter(restaurant=r, submitted_at__isnull=False)
        top = customers.order_by("-total_spend")[:8]
        orders = Order.objects.filter(restaurant=r, status="completed", business_date__gte=month)
        return Response({
            "customers": customers.count(),
            "new_this_month": customers.filter(created_at__date__gte=month).count(),
            "active_90_days": customers.filter(last_visit_at__gte=now - datetime.timedelta(days=90)).count(),
            "points_outstanding": customers.aggregate(p=Sum("points"))["p"] or 0,
            "orders_with_customer": orders.filter(customer__isnull=False).count(),
            "orders_this_month": orders.count(),
            "points_discount_month": str(orders.aggregate(v=Sum("points_discount"))["v"] or 0),
            "coupon_discount_month": str(orders.aggregate(v=Sum("coupon_discount"))["v"] or 0),
            "rating": round(fb.aggregate(a=Avg("rating"))["a"] or 0, 2), "ratings": fb.count(),
            "birthdays_this_month": customers.filter(birthday__month=month.month).count(),
            "tiers": [{"name": t.name, "color": t.color, "customers": t.n}
                      for t in Tier.objects.filter(restaurant=r).annotate(n=Count("customers"))],
            "top_customers": CustomerSerializer(top, many=True, context={"request": request}).data,
            "upcoming_bookings": Reservation.objects.filter(restaurant=r, status__in=Reservation.ACTIVE,
                                                            starts_at__gte=now - datetime.timedelta(hours=1)).count(),
        })


class RunJobsView(CrmMixin, APIView):
    """Run the scheduled CRM work now (normally ``manage.py run_crm_jobs`` does it)."""

    default_roles = CRM_ADMINS

    @extend_schema(request=None, responses={200: dict})
    def post(self, request):
        return Response(services.run_jobs(request.user.restaurant))

