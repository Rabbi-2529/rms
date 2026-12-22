"""The panel's "Logo colour" (taken from the platform logo)."""
import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from apps.core.colors import _lum, _rgb, logo_color, tint_css
from apps.core.models import PlatformSettings


def png(colour):
    im = Image.new("RGBA", (40, 40), (255, 255, 255, 0))
    for x in range(8, 32):
        for y in range(8, 32):
            im.putpixel((x, y), colour)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf


class LogoColourTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.delete(PlatformSettings.CACHE_KEY)   # a row cached by an earlier test is gone after its rollback

    def test_main_colour_and_readable_shades(self):
        self.assertEqual(logo_color(png((139, 92, 248, 255))), "#8b5cf8")
        self.assertEqual(logo_color(png((250, 250, 250, 255))), "")          # white only: no colour
        css = dict(part.split(":", 1) for part in tint_css("#8b5cf8").split(";"))
        primary = _rgb(css["--primary"])
        self.assertGreaterEqual(1.05 / (_lum(primary) + 0.05), 4.5)           # white text on buttons reads well
        self.assertEqual(css["--brand"], "#8b5cf8")

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="rms-test-media-"))
    def test_panel_uses_the_logo_colour(self):
        p = PlatformSettings.objects.get(pk=PlatformSettings.get().pk)
        p.panel_color = "logo"
        p.save()
        page = self.client.get("/").content.decode()
        self.assertIn("tint-blue", page)                                       # no logo yet: the default colour
        p.logo.save("logo.png", SimpleUploadedFile("logo.png", png((5, 150, 105, 255)).read()), save=False)
        p.logo_color = ""
        p.save()
        try:
            page = self.client.get("/").content.decode()
            self.assertIn("tint-logo", page)
            self.assertIn("html.tint-logo{", page)
            self.assertIn("--brand:#059669", page)
        finally:
            p.logo.delete(save=False)
