from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.core.exceptions import ValidationError
from django.db import models

from .roles import BRANCH_ROLES, ROLE_MODULES, Role


class UserManager(DjangoUserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        # `manage.py createsuperuser` creates the platform Root admin.
        extra_fields.setdefault("role", Role.ROOT)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CASHIER, db_index=True)
    phone = models.CharField(max_length=20, blank=True)
    restaurant = models.ForeignKey(
        "tenants.Restaurant", null=True, blank=True, on_delete=models.PROTECT, related_name="users"
    )
    branch = models.ForeignKey(
        "tenants.Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="users",
        help_text="Empty = works for all branches (owner, accountant, HR).",
    )
    pos_pin = models.CharField(max_length=128, blank=True, help_text="Hashed PIN for quick POS login.")

    class Language(models.TextChoices):
        ENGLISH = "en", "English"
        BANGLA = "bn", "বাংলা"

    language = models.CharField(max_length=5, choices=Language.choices, default=Language.ENGLISH,
                                help_text="Language of the web and app screens, reports and emails for this person.")

    objects = UserManager()

    class Meta:
        ordering = ["username"]

    @property
    def is_root(self):
        return self.role == Role.ROOT

    def set_pos_pin(self, raw_pin):
        self.pos_pin = make_password(raw_pin) if raw_pin else ""

    def check_pos_pin(self, raw_pin):
        return bool(self.pos_pin) and check_password(raw_pin, self.pos_pin)

    def allowed_modules(self):
        """Modules this user can open = (plan + Root-given modules) ∩ role modules."""
        if self.is_root or not self.restaurant_id:
            return []
        plan_modules = set(self.restaurant.modules())
        return sorted(m for m in ROLE_MODULES.get(self.role, set()) if m in plan_modules)

    def clean(self):
        super().clean()
        if self.is_root:
            if self.restaurant_id or self.branch_id:
                raise ValidationError("Root admin cannot belong to a restaurant or branch.")
            return
        if not self.restaurant_id:
            raise ValidationError({"restaurant": "Restaurant users must belong to a restaurant."})
        if self.branch_id and self.branch.restaurant_id != self.restaurant_id:
            raise ValidationError({"branch": "Branch belongs to another restaurant."})
        if self.role == Role.OWNER and self.branch_id:
            raise ValidationError({"branch": "Owner works for all branches; leave branch empty."})
        if self.role in BRANCH_ROLES and not self.branch_id:
            raise ValidationError({"branch": f"A {self.get_role_display()} must be assigned to a branch."})
