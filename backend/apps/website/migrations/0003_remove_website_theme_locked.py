# Root now sets each website's theme (no owner choice, so no lock), and the website is a module Root turns on
# per restaurant. Restaurants that already have a website keep it switched on.

from django.db import migrations


def keep_existing_on(apps, schema_editor):
    Website = apps.get_model("website", "Website")
    Restaurant = apps.get_model("tenants", "Restaurant")
    for r in Restaurant.objects.filter(pk__in=Website.objects.values("restaurant_id")):
        mods = set(r.extra_modules or [])
        if "website" not in mods:
            r.extra_modules = sorted(mods | {"website"})
            r.save(update_fields=["extra_modules"])


class Migration(migrations.Migration):

    dependencies = [
        ('website', '0002_default_themes'),
        ('tenants', '0003_restaurant_extra_modules'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='website',
            name='theme_locked',
        ),
        migrations.RunPython(keep_existing_on, migrations.RunPython.noop),
    ]
