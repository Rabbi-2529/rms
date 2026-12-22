from django.conf import settings
from django.db import models
from django.utils.text import slugify

from apps.core.models import TimeStampedModel


def _default_currency():
    from apps.core.models import PlatformSettings

    return PlatformSettings.get().default_currency or settings.RMS["DEFAULT_CURRENCY"]


def _default_timezone():
    from apps.core.models import PlatformSettings

    return PlatformSettings.get().default_timezone or settings.TIME_ZONE


class Restaurant(TimeStampedModel):
    """A tenant. Created by Root, who also controls how many branches it may open."""

    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=170, unique=True, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="owned_restaurants"
    )
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    currency = models.CharField(max_length=3, default=_default_currency)
    timezone = models.CharField(max_length=50, default=_default_timezone)
    vat_number = models.CharField(max_length=50, blank=True)

    is_active = models.BooleanField(default=True, help_text="Off = suspended by Root; nobody can log in.")
    suspended_reason = models.CharField(max_length=255, blank=True)

    # --- Branch / user access, controlled by Root ---
    can_create_branch = models.BooleanField(
        default=True, help_text="Root switch: may the owner create branches at all?"
    )
    extra_branch_limit = models.PositiveIntegerField(
        default=0, help_text="Branches allowed on top of the plan limit (Root override / custom deal)."
    )
    extra_user_limit = models.PositiveIntegerField(
        default=0, help_text="Users allowed on top of the plan limit."
    )
    extra_modules = models.JSONField(
        default=list, blank=True, help_text="Modules Root turned on for this restaurant on top of its plan (e.g. website)."
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:150] or "restaurant"
            slug, n = base, 2
            while Restaurant.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)

    # --- Subscription helpers ---
    @property
    def plan(self):
        sub = getattr(self, "subscription", None)
        return sub.plan if sub else None

    def plan_modules(self):
        plan = self.plan
        return list(plan.modules) if plan else []

    def modules(self):
        """Plan modules + the ones Root turned on for this restaurant."""
        return sorted(set(self.plan_modules()) | set(self.extra_modules or []))

    def has_module(self, module):
        return module in self.modules()

    def subscription_is_usable(self):
        sub = getattr(self, "subscription", None)
        return bool(sub and sub.is_usable)

    # --- Limits ---
    def branch_limit(self):
        """Allowed active branches. ``None`` = unlimited."""
        plan = self.plan
        if plan is None:
            return 0
        if plan.max_branches is None:
            return None
        return plan.max_branches + self.extra_branch_limit

    def user_limit(self):
        """Allowed active users (owner included). ``None`` = unlimited."""
        plan = self.plan
        if plan is None:
            return 0
        if plan.max_users is None:
            return None
        return plan.max_users + self.extra_user_limit

    def active_branch_count(self):
        return self.branches.filter(is_active=True).count()

    def active_user_count(self):
        return self.users.filter(is_active=True).count()

    def branch_block(self):
        """Why a new (or re-activated) branch is not allowed; ``None`` if it is.

        Returned as kwargs for ``PlanLimitExceeded``.
        """
        if not self.is_active:
            return {"detail": "Restaurant is suspended.", "code": "restaurant_suspended"}
        if not self.subscription_is_usable():
            return {"detail": "Subscription is not active. Please renew.", "code": "subscription_inactive"}
        if not self.can_create_branch:
            return {"detail": "Branch creation is disabled for your account. Contact support.",
                    "code": "branch_creation_disabled"}
        limit, used = self.branch_limit(), self.active_branch_count()
        if limit is not None and used >= limit:
            return {"detail": f"Your {self.plan.name} plan allows {limit} branch(es). "
                              f"Upgrade your plan to add more.",
                    "code": "branch_limit_reached", "limit": limit, "used": used}
        return None

    def can_add_branch(self):
        return self.branch_block() is None

    def user_block(self):
        if not self.subscription_is_usable():
            return {"detail": "Subscription is not active. Please renew.", "code": "subscription_inactive"}
        limit, used = self.user_limit(), self.active_user_count()
        if limit is not None and used >= limit:
            return {"detail": f"Your {self.plan.name} plan allows {limit} user(s). "
                              f"Upgrade your plan to add more.",
                    "code": "user_limit_reached", "limit": limit, "used": used}
        return None

    def usage(self):
        return {
            "branches": {"used": self.active_branch_count(), "limit": self.branch_limit(),
                         "can_add": self.can_add_branch()},
            "users": {"used": self.active_user_count(), "limit": self.user_limit(),
                      "can_add": self.user_block() is None},
        }


class Branch(TimeStampedModel):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.PROTECT, related_name="branches")
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=20, blank=True, help_text="Short code, e.g. MAIN, GUL-01. Auto if empty.")
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    is_main = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["restaurant", "-is_main", "name"]
        verbose_name_plural = "branches"
        constraints = [
            models.UniqueConstraint(fields=["restaurant", "code"], name="unique_branch_code_per_restaurant"),
        ]

    def __str__(self):
        return f"{self.restaurant.name} - {self.name}"

    def save(self, *args, **kwargs):
        if not self.code:
            n = Branch.objects.filter(restaurant=self.restaurant).count() + 1
            code = f"BR-{n:02d}"
            while Branch.objects.filter(restaurant=self.restaurant, code=code).exists():
                n += 1
                code = f"BR-{n:02d}"
            self.code = code
        super().save(*args, **kwargs)
