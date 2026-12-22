from django.db import migrations


def backfill(apps, schema_editor):
    """Open delivery orders from before TB3 get a delivery record (finished ones count as delivered)."""
    Order = apps.get_model("orders", "Order")
    Delivery = apps.get_model("delivery", "Delivery")
    have = set(Delivery.objects.values_list("order_id", flat=True))
    rows = []
    for o in Order.objects.filter(order_type="delivery").exclude(pk__in=have).exclude(status="cancelled"):
        done = o.status == "completed"
        rows.append(Delivery(restaurant_id=o.restaurant_id, branch_id=o.branch_id, order_id=o.pk,
                             status="delivered" if done else "waiting", delivered_at=o.completed_at if done else None))
    Delivery.objects.bulk_create(rows)


class Migration(migrations.Migration):
    dependencies = [("delivery", "0001_initial"), ("orders", "0009_alter_order_source_alter_payment_method")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
