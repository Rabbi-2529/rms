from django.db import migrations

THEMES = [
    # name, description, layout, font, primary, accent, background, surface, text, radius
    ("Spice", "Warm orange and saffron. Big photo, centred title.", "classic", "sans",
     "#c2410c", "#f59e0b", "#ffffff", "#fff7ed", "#1f2937", 14),
    ("Garden", "Fresh greens, text beside the photo. Good for cafés and healthy food.", "modern", "rounded",
     "#15803d", "#facc15", "#ffffff", "#f0fdf4", "#14532d", 18),
    ("Royal", "Deep maroon and gold, serif letters. Fine dining and biryani houses.", "elegant", "serif",
     "#7f1d1d", "#d4a017", "#fffdf8", "#faf3e6", "#2b1d16", 6),
    ("Street", "Loud red and yellow blocks. Burgers, pizza, fast food.", "bold", "condensed",
     "#dc2626", "#fde047", "#ffffff", "#fef2f2", "#111827", 10),
    ("Ocean", "Calm blue, lots of white space. Seafood and modern kitchens.", "minimal", "sans",
     "#0e7490", "#f97316", "#ffffff", "#ecfeff", "#0f172a", 12),
    ("Night", "Dark background with amber light. Lounges and grills.", "modern", "sans",
     "#b45309", "#fbbf24", "#111827", "#1f2937", "#f3f4f6", 14),
]


def add(apps, schema_editor):
    Theme = apps.get_model("website", "WebsiteTheme")
    for n, (name, desc, layout, font, primary, accent, bg, surface, text, radius) in enumerate(THEMES):
        Theme.objects.get_or_create(name=name, defaults=dict(
            description=desc, layout=layout, font=font, primary=primary, accent=accent, background=bg,
            surface=surface, text=text, radius=radius, sort_order=n, is_default=(n == 0), is_active=True))


class Migration(migrations.Migration):
    dependencies = [("website", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
