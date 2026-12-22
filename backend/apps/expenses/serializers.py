from rest_framework import serializers

from apps.accounts.models import Account
from apps.inventory.serializers import ScopedMixin
from apps.tenants.models import Branch
from apps.users.models import User

from .models import Expense

EXPENSE_ACCOUNTS = lambda rid: Account.objects.filter(  # noqa: E731
    restaurant_id=rid, is_active=True, type__in=[Account.Type.EXPENSE, Account.Type.ASSET]
).exclude(kind__in=Account.MONEY_KINDS)
MONEY_ACCOUNTS = lambda rid: Account.objects.filter(  # noqa: E731
    restaurant_id=rid, is_active=True, kind__in=Account.MONEY_KINDS)
BRANCHES = lambda rid: Branch.objects.filter(restaurant_id=rid)  # noqa: E731
PEOPLE = lambda rid: User.objects.filter(restaurant_id=rid)  # noqa: E731


class ExpenseSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"account": EXPENSE_ACCOUNTS, "payment_account": MONEY_ACCOUNTS, "branch": BRANCHES, "paid_person": PEOPLE}
    paid_person_name = serializers.SerializerMethodField()
    account_name = serializers.CharField(source="account.name", read_only=True)
    payment_account_name = serializers.CharField(source="payment_account.name", read_only=True, default=None)
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    total = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)
    approved_by_name = serializers.CharField(source="approved_by.username", read_only=True, default=None)
    approve_now = serializers.BooleanField(write_only=True, required=False, default=False,
                                           help_text="Owner / accountant: approve and post at once")

    class Meta:
        model = Expense
        fields = ["id", "number", "branch", "branch_name", "date", "account", "account_name", "amount", "vat_amount",
                  "total", "payee", "paid_to", "paid_person", "paid_person_name", "description", "reference",
                  "on_credit", "payment_account",
                  "payment_account_name", "paid_on", "status", "created_by_name", "approved_by_name", "approved_at",
                  "reject_reason", "created_at", "approve_now"]
        read_only_fields = ["number", "paid_on", "status", "approved_at", "reject_reason"]

    def get_paid_person_name(self, obj) -> str | None:
        u = obj.paid_person
        return (u.get_full_name() or u.username) if u else None

    def validate(self, attrs):
        inst = self.instance
        on_credit = attrs.get("on_credit", inst.on_credit if inst else False)
        payment = attrs.get("payment_account", inst.payment_account if inst else None)
        paid_to = attrs.get("paid_to", inst.paid_to if inst else Expense.PaidTo.SHOP)
        person = attrs.get("paid_person", inst.paid_person if inst else None)
        if paid_to == Expense.PaidTo.PERSON:
            if person is None:
                raise serializers.ValidationError({"paid_person": "Choose who was paid."})
            attrs["payee"] = (person.get_full_name() or person.username)[:150]
        else:
            attrs["paid_person"] = None
            if inst and inst.paid_to == Expense.PaidTo.PERSON and "payee" not in attrs:
                attrs["payee"] = ""
        if on_credit:
            attrs["payment_account"] = None
        elif payment is None:
            raise serializers.ValidationError({"payment_account": "Choose the cash or bank account it was paid from, "
                                                                  "or mark it as not paid yet."})
        return attrs


class RejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255)


class PaySerializer(ScopedMixin, serializers.Serializer):
    scoped = {"account": MONEY_ACCOUNTS}
    account = serializers.PrimaryKeyRelatedField(queryset=Account.objects.none())
    paid_on = serializers.DateField()
