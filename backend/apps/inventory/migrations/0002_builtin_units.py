from decimal import Decimal

from django.db import migrations

UNITS = [
    ("Gram", "g", "mass", "1"), ("Kilogram", "kg", "mass", "1000"),
    ("Millilitre", "ml", "volume", "1"), ("Litre", "l", "volume", "1000"),
    ("Piece", "pcs", "count", "1"), ("Dozen", "dozen", "count", "12"),
]


def add_units(apps, schema_editor):
    Unit = apps.get_model("inventory", "Unit")
    for name, symbol, kind, factor in UNITS:
        Unit.objects.get_or_create(restaurant=None, symbol=symbol,
                                   defaults={"name": name, "kind": kind, "factor": Decimal(factor)})


def remove_units(apps, schema_editor):
    apps.get_model("inventory", "Unit").objects.filter(restaurant=None, symbol__in=[u[1] for u in UNITS]).delete()


class Migration(migrations.Migration):
    dependencies = [("inventory", "0001_initial")]
    operations = [migrations.RunPython(add_units, remove_units)]
