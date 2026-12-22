from decimal import Decimal

from rest_framework import serializers

from apps.inventory.serializers import ScopedMixin

from .models import Account, BooksSettings, DueCollection, JournalEntry, JournalLine

ACCOUNTS = lambda rid: Account.objects.filter(restaurant_id=rid)  # noqa: E731
MONEY_ACCOUNTS = lambda rid: Account.objects.filter(restaurant_id=rid, kind__in=Account.MONEY_KINDS)  # noqa: E731
AMOUNT = {"max_digits": 14, "decimal_places": 2}


class AccountSerializer(serializers.ModelSerializer):
    is_system = serializers.SerializerMethodField()

    class Meta:
        model = Account
        fields = ["id", "code", "name", "type", "kind", "group", "cash_flow", "system_key", "is_system", "bank_name",
                  "bank_account_number", "description", "is_active"]
        read_only_fields = ["system_key"]

    def get_is_system(self, obj) -> bool:
        return bool(obj.system_key)

    def validate(self, attrs):
        inst = self.instance
        type_ = attrs.get("type", inst.type if inst else None)
        kind = attrs.get("kind", inst.kind if inst else Account.Kind.GENERAL)
        if kind in Account.MONEY_KINDS and type_ != Account.Type.ASSET:
            raise serializers.ValidationError({"kind": "Cash, bank and wallet accounts are assets."})
        if inst and inst.system_key:
            if "type" in attrs and attrs["type"] != inst.type:
                raise serializers.ValidationError({"type": "System accounts keep their type."})
            if attrs.get("is_active") is False:
                raise serializers.ValidationError({"is_active": "System accounts are used by automatic postings."})
        if inst and "type" in attrs and attrs["type"] != inst.type and inst.lines.exists():
            raise serializers.ValidationError({"type": "This account has entries; its type cannot change."})
        request = self.context.get("request")
        code = attrs.get("code")
        if code and request:
            clash = Account.objects.filter(restaurant_id=request.user.restaurant_id, code=code)
            if inst:
                clash = clash.exclude(pk=inst.pk)
            if clash.exists():
                raise serializers.ValidationError({"code": "Another account has this code."})
        return attrs


class JournalLineSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"account": ACCOUNTS}
    account_code = serializers.CharField(source="account.code", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)

    class Meta:
        model = JournalLine
        fields = ["id", "account", "account_code", "account_name", "debit", "credit", "memo", "cleared_on"]
        read_only_fields = ["cleared_on"]


class JournalEntrySerializer(serializers.ModelSerializer):
    lines = JournalLineSerializer(many=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, default=None)
    is_auto = serializers.BooleanField(read_only=True)
    reversed_by = serializers.SerializerMethodField()
    reverses_number = serializers.CharField(source="reverses.number", read_only=True, default=None)

    class Meta:
        model = JournalEntry
        fields = ["id", "number", "date", "voucher_type", "memo", "reference", "branch", "branch_name", "total",
                  "source_type", "source_id", "is_auto", "reverses", "reverses_number", "reversed_by", "lines",
                  "created_by_name", "created_at"]
        read_only_fields = ["number", "total", "source_type", "source_id", "reverses", "branch"]

    def get_reversed_by(self, obj) -> dict | None:
        rev = getattr(obj, "reversed_by", None)
        return {"id": rev.id, "number": rev.number} if rev else None

    def validate_voucher_type(self, value):
        if value not in JournalEntry.MANUAL:
            raise serializers.ValidationError("Choose journal, payment, receipt or contra.")
        return value


class JournalEntryListSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True, default=None)
    is_auto = serializers.BooleanField(read_only=True)
    accounts = serializers.SerializerMethodField()

    class Meta:
        model = JournalEntry
        fields = ["id", "number", "date", "voucher_type", "memo", "reference", "branch", "branch_name", "total",
                  "source_type", "is_auto", "reverses", "accounts"]

    def get_accounts(self, obj) -> str:
        names = []
        for line in obj.lines.all():
            if line.account.name not in names:
                names.append(line.account.name)
        return ", ".join(names[:4]) + (" …" if len(names) > 4 else "")


class BooksSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = BooksSettings
        fields = ["locked_until", "fiscal_year_start_month"]

    def validate_fiscal_year_start_month(self, value):
        if not 1 <= value <= 12:
            raise serializers.ValidationError("Month must be 1 to 12.")
        return value


class CloseYearSerializer(serializers.Serializer):
    year_end = serializers.DateField()


class ReverseSerializer(serializers.Serializer):
    date = serializers.DateField(required=False)


class DueCollectionSerializer(ScopedMixin, serializers.ModelSerializer):
    scoped = {"account": MONEY_ACCOUNTS}
    order_number = serializers.CharField(source="order.number", read_only=True)
    customer_name = serializers.CharField(source="order.customer_name", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)
    entry_number = serializers.CharField(source="entry.number", read_only=True, default=None)

    class Meta:
        model = DueCollection
        fields = ["id", "order", "order_number", "customer_name", "branch", "amount", "account", "account_name", "date",
                  "reference", "entry", "entry_number", "created_at"]
        read_only_fields = ["branch", "entry", "order"]


class CollectDueSerializer(ScopedMixin, serializers.Serializer):
    scoped = {"account": MONEY_ACCOUNTS}
    order = serializers.IntegerField()
    amount = serializers.DecimalField(min_value=Decimal("0.01"), **AMOUNT)
    account = serializers.PrimaryKeyRelatedField(queryset=Account.objects.none())
    date = serializers.DateField()
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class ReconcileSerializer(serializers.Serializer):
    account = serializers.IntegerField()
    lines = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)
    cleared_on = serializers.DateField(allow_null=True)
