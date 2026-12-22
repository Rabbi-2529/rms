"""Phase 9: upload checks, shift colours, health check, security headers, production settings guard."""
import os
import subprocess
import sys
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import serializers

from apps.core.uploads import DOCUMENT_TYPES, RECEIPT_TYPES, check_upload
from apps.hrm.tests import HrmBase

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64


class UploadCheckTests(HrmBase):
    def test_check_upload(self):
        self.assertTrue(check_upload(SimpleUploadedFile("r.pdf", PDF), RECEIPT_TYPES))
        self.assertTrue(check_upload(SimpleUploadedFile("photo.PNG", PNG), RECEIPT_TYPES))
        webp = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 20
        self.assertTrue(check_upload(SimpleUploadedFile("a.webp", webp), RECEIPT_TYPES))
        for name, content in [("page.html", b"<html><script>alert(1)</script>"), ("x.svg", b"<svg onload=alert(1)>"),
                              ("fake.pdf", b"<html>not a pdf</html>"), ("noext", PDF), ("a.webp", b"RIFF0000AVI ")]:
            with self.assertRaises(serializers.ValidationError, msg=name):
                check_upload(SimpleUploadedFile(name, content), DOCUMENT_TYPES)
        with self.assertRaises(serializers.ValidationError):
            check_upload(SimpleUploadedFile("big.pdf", PDF + b"0" * (2 * 1024 * 1024)), RECEIPT_TYPES, max_mb=1)

    def test_hr_documents_only_take_real_documents(self):
        emp = self.employee("Rahim")
        url = f"/api/hrm/employees/{emp.id}/documents/"
        self.auth(self.hr)
        bad = self.client.post(url, {"title": "Script", "file": SimpleUploadedFile("cv.pdf", b"<script>x</script>")},
                               format="multipart")
        self.assertEqual(bad.status_code, 400)
        html = self.client.post(url, {"title": "Page", "file": SimpleUploadedFile("cv.html", b"<p>hi</p>")}, format="multipart")
        self.assertEqual(html.status_code, 400)
        ok = self.client.post(url, {"title": "NID", "file": SimpleUploadedFile("nid.pdf", PDF)}, format="multipart")
        self.assertEqual(ok.status_code, 201, ok.data)

    def test_shift_colour_must_be_a_colour(self):
        self.auth(self.hr)
        bad = self.client.patch(f"/api/hrm/shifts/{self.morning.id}/", {"color": "red;background:url(x)"}, format="json")
        self.assertEqual(bad.status_code, 400)
        good = self.ok(self.client.patch(f"/api/hrm/shifts/{self.morning.id}/", {"color": "#22C55E"}, format="json"))
        self.assertEqual(good["color"], "#22c55e")

    def test_health_and_headers(self):
        r = self.client.get("/api/health/")
        self.assertEqual((r.status_code, r.json()), (200, {"status": "ok"}))
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["X-Frame-Options"], "DENY")
        self.assertEqual(page["X-Content-Type-Options"], "nosniff")
        self.assertEqual(page["Referrer-Policy"], "same-origin")
        self.assertContains(page, "landing.js")

    def test_production_refuses_the_default_secret_key(self):
        backend = Path(__file__).resolve().parents[2]
        # set (not removed) so a key in backend/.env cannot take its place
        env = {**os.environ, "DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "dev-insecure-key-change-me-in-production"}
        r = subprocess.run([sys.executable, "-c", "import django, os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', "
                            "'config.settings'); django.setup()"], cwd=backend, env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", r.stderr)
