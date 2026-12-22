from django.db import migrations

THEMES = [
    # name, description, layout, font, primary, accent, background, surface, text, radius
    ("Luxe", "Dark and gold, serif letters, fine lines. Fine dining and steak houses.", "luxe", "serif",
     "#c9a24b", "#e7d3a1", "#0d0c0a", "#1a1815", "#f3eee4", 4),
    ("Fresh", "Soft green and peach, round shapes. Cafés, bakeries and juice bars.", "fresh", "rounded",
     "#2f9e6e", "#ff9f6b", "#fbfdf9", "#eef7ef", "#1d3b2f", 24),
    ("Urban", "Black and loud yellow, tilted blocks. Burgers, wings and street food.", "urban", "condensed",
     "#111111", "#ffd400", "#ffffff", "#f4f4f0", "#111111", 6),
    ("Family", "Warm red and mustard, friendly and calm. Bangladeshi home cooking and biryani.", "family", "sans",
     "#b3261e", "#e3a008", "#fffaf2", "#fbefdc", "#3b2418", 16),
]


def add(apps, schema_editor):
    Theme = apps.get_model("website", "WebsiteTheme")
    for n, (name, desc, layout, font, primary, accent, bg, surface, text, radius) in enumerate(THEMES):
        Theme.objects.get_or_create(name=name, defaults=dict(
            description=desc, layout=layout, font=font, primary=primary, accent=accent, background=bg,
            surface=surface, text=text, radius=radius, sort_order=10 + n, is_active=True))


class Migration(migrations.Migration):
    dependencies = [("website", "0004_builder_team_posts")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
