"""Optional AI helpers (TB6), using Claude through the official ``anthropic`` SDK.

Off unless the SDK is installed (``pip install -r requirements-ai.txt``) and ``ANTHROPIC_API_KEY`` is set.
Nothing is saved by these calls: the owner reads the text and decides what to keep.
"""
import datetime
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Sum
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.permissions import TenantAccess
from apps.users.roles import Role

LANGS = {"en": "English", "bn": "Bangla (Bengali script)"}


class AiUnavailable(APIException):
    status_code = 503
    default_detail = "The AI helper is not available right now."


def _sdk():
    try:
        import anthropic
    except ImportError:
        return None
    return anthropic


def enabled():
    return bool(_sdk() and settings.RMS.get("ANTHROPIC_API_KEY"))


def ask(system, prompt, max_tokens=2000):
    """One short request. Returns the reply text; raises AiUnavailable with a readable reason."""
    anthropic = _sdk()
    if not enabled():
        raise AiUnavailable("AI helpers are off: install requirements-ai.txt and set ANTHROPIC_API_KEY.")
    client = anthropic.Anthropic(api_key=settings.RMS["ANTHROPIC_API_KEY"], timeout=60, max_retries=2)
    try:
        response = client.beta.messages.create(
            model=settings.RMS.get("AI_MODEL") or "claude-opus-5-5",
            max_tokens=max_tokens,
            system=system,
            output_config={"effort": "low"},  # short marketing / summary text: low effort is plenty
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.RateLimitError:
        raise AiUnavailable("The AI service is busy. Try again in a minute.")
    except anthropic.AuthenticationError:
        raise AiUnavailable("The AI key was refused. Check ANTHROPIC_API_KEY.")
    except anthropic.APIStatusError as e:
        raise AiUnavailable(f"The AI service answered with an error ({e.status_code}).")
    except anthropic.APIConnectionError:
        raise AiUnavailable("Could not reach the AI service.")
    if response.stop_reason == "refusal":
        raise AiUnavailable("The AI helper declined this request.")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        raise AiUnavailable("The AI helper gave no answer. Try again.")
    return text


class AiView(APIView):
    permission_classes = [TenantAccess]
    default_roles = {Role.OWNER, Role.MANAGER}
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "ai"


class AiStatusView(AiView):
    """Whether the AI helpers are switched on for this server."""

    throttle_classes = []

    @extend_schema(responses=dict)
    def get(self, request):
        return Response({"enabled": enabled()})


class DescribeInput(serializers.Serializer):
    item = serializers.IntegerField()
    language = serializers.ChoiceField(choices=[("en", "English"), ("bn", "বাংলা")], default="en")
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="",
                                  help_text="Anything to mention: ingredients, taste, portion")


class MenuDescriptionView(AiView):
    """Suggest a short menu description for an item, in English or Bangla."""

    required_module = "oms"

    @extend_schema(request=DescribeInput, responses=dict)
    def post(self, request):
        from apps.menu.models import MenuItem

        s = DescribeInput(data=request.data)
        s.is_valid(raise_exception=True)
        item = MenuItem.objects.filter(pk=s.validated_data["item"], restaurant=request.user.restaurant) \
            .select_related("category").prefetch_related("variants").first()
        if item is None:
            raise ValidationError({"item": "Unknown item."})
        lang = LANGS[s.validated_data["language"]]
        sizes = ", ".join(v.name for v in item.variants.all() if v.is_active)
        facts = [f"Dish: {item.name}", f"Category: {item.category.name}", f"Restaurant: {request.user.restaurant.name}"]
        if sizes:
            facts.append(f"Sizes: {sizes}")
        if item.tags:
            facts.append(f"Tags: {', '.join(item.tags)}")
        if s.validated_data["notes"]:
            facts.append(f"Owner's notes: {s.validated_data['notes']}")
        if item.description:
            facts.append(f"Current description: {item.description}")
        text = ask(
            system=("You write menu descriptions for restaurants in Bangladesh. Write one appetising description of "
                    f"20 to 35 words in {lang}. Use only the facts given; do not invent ingredients, prices, awards or "
                    "health claims. Reply with the description only, no quotes or headings."),
            prompt="\n".join(facts), max_tokens=1500)
        return Response({"text": text[:500], "language": s.validated_data["language"]})


def week_numbers(restaurant, branch=None, today=None):
    from apps.hrm.services import tz_of
    from apps.orders.models import Order, OrderItem, Payment, Refund

    today = today or timezone.localtime(timezone.now(), tz_of(restaurant)).date()
    start, prev = today - datetime.timedelta(days=6), today - datetime.timedelta(days=13)

    def orders(a, b):
        qs = Order.objects.filter(restaurant=restaurant, status=Order.Status.COMPLETED, business_date__gte=a, business_date__lte=b)
        return qs.filter(branch=branch) if branch else qs

    def total(qs):
        t = qs.aggregate(n=Count("id"), v=Sum("total"))
        return t["n"] or 0, t["v"] or Decimal("0")

    n, v = total(orders(start, today))
    pn, pv = total(orders(prev, start - datetime.timedelta(days=1)))
    this = orders(start, today)
    top = (OrderItem.objects.filter(order__in=this).exclude(kitchen_status="void").values("name")
           .annotate(q=Sum("quantity"), v=Sum("line_total")).order_by("-v")[:5])
    by_day = this.values("business_date").annotate(v=Sum("total")).order_by("business_date")
    pays = Payment.objects.filter(order__in=this, amount__gt=0).values("method").annotate(v=Sum("amount")).order_by("-v")
    refunds = Refund.objects.filter(restaurant=restaurant, created_at__date__gte=start)
    if branch:
        refunds = refunds.filter(branch=branch)
    return {
        "period": f"{start:%d %b} - {today:%d %b %Y}", "currency": restaurant.currency,
        "orders": n, "sales": str(v), "avg_bill": str((v / n).quantize(Decimal("0.01"))) if n else "0",
        "previous_week": {"orders": pn, "sales": str(pv)},
        "by_day": [{"date": f"{d['business_date']:%a %d}", "sales": str(d["v"])} for d in by_day],
        "top_items": [{"name": t["name"], "qty": str(t["q"]), "sales": str(t["v"])} for t in top],
        "payments": [{"method": p["method"], "amount": str(p["v"])} for p in pays],
        "refunds": str(refunds.aggregate(v=Sum("amount"))["v"] or 0),
        "cancelled": (Order.objects.filter(restaurant=restaurant, status=Order.Status.CANCELLED, business_date__gte=start)
                      .filter(**({"branch": branch} if branch else {})).count()),
    }


class SummaryInput(serializers.Serializer):
    language = serializers.ChoiceField(choices=list(LANGS), default="en")
    branch = serializers.IntegerField(required=False, allow_null=True, default=None)


class WeeklySummaryView(AiView):
    """A plain-language summary of the last 7 days' sales (with the numbers it is based on)."""

    required_module = "reports"

    @extend_schema(request=SummaryInput, responses=dict)
    def post(self, request):
        import json

        from apps.tenants.models import Branch

        s = SummaryInput(data=request.data)
        s.is_valid(raise_exception=True)
        r = request.user.restaurant
        branch = request.user.branch
        if branch is None and s.validated_data["branch"]:
            branch = Branch.objects.filter(pk=s.validated_data["branch"], restaurant=r).first()
        nums = week_numbers(r, branch)
        text = ask(
            system=("You are a helpful analyst for a restaurant owner. From the JSON numbers, write a short weekly "
                    f"summary in {LANGS[s.validated_data['language']]}: 3 to 5 bullet points (sales vs last week, best "
                    "day, best sellers, anything unusual such as refunds or cancellations) and one practical suggestion. "
                    "Use only these numbers; do not invent any. Plain text, bullets start with '- '."),
            prompt=json.dumps({"restaurant": r.name, "branch": branch.name if branch else "All branches", **nums}),
            max_tokens=2500)
        return Response({"text": text[:3000], "numbers": nums, "language": s.validated_data["language"]})
