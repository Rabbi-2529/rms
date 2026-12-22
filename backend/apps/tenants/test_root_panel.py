"""Root panel: restaurant details, Root-given modules, owner password, subscriptions list, platform settings."""
import io
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from apps.core.models import PlatformSettings
from apps.core.testing import PASSWORD, RMSTestCase
from apps.subscriptions.models import Subscription
from apps.tenants.models import Restaurant


class RootPanelTests(RMSTestCase):
    def setUp(self):
        super().setUp()
        self.rid, self.owner = self.create_restaurant("Cafe One", plan=self.basic)
        self.restaurant = Restaurant.objects.get(pk=self.rid)
        self.sub = Subscription.objects.get(restaurant=self.restaurant)

    # ------------------------------------------------------- restaurants --
    def test_edit_details_and_modules(self):
        self.auth(self.root)
        r = self.client.patch(f"/api/root/restaurants/{self.rid}/", {"name": "Cafe Uno", "phone": "01700000000",
                                                                     "extra_modules": ["api"]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["name"], r.data["extra_modules"]), ("Cafe Uno", []))  # modules only through their action
        self.assertNotIn("hrm", r.data["modules"])
        r = self.client.post(f"/api/root/restaurants/{self.rid}/modules/", {"extra_modules": ["hrm", "hrm", "website"]}, format="json")
        self.assertEqual(r.data["extra_modules"], ["hrm", "website"])
        self.assertIn("hrm", r.data["modules"])
        self.auth(self.owner)
        self.assertEqual(self.client.get("/api/hrm/employees/").status_code, 200)  # a module outside the plan now works

    def test_owner_password(self):
        self.auth(self.root)
        url = f"/api/root/restaurants/{self.rid}/owner-password/"
        self.assertEqual(self.client.post(url, {"password": "123"}, format="json").status_code, 400)  # too weak
        old = self.client.post("/api/auth/login/", {"username": self.owner.username, "password": PASSWORD}, format="json").data
        self.assertEqual(self.client.post(url, {"password": "N3w-strong-pass"}, format="json").status_code, 204)
        self.logout()
        self.assertEqual(self.client.post("/api/auth/login/", {"username": self.owner.username, "password": PASSWORD},
                                          format="json").status_code, 401)
        self.assertEqual(self.client.post("/api/auth/login/", {"username": self.owner.username, "password": "N3w-strong-pass"},
                                          format="json").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/refresh/", {"refresh": old["refresh"]}, format="json").status_code, 401)
        self.auth(self.owner)
        self.assertEqual(self.client.post(url, {"password": "An0ther-pass-1"}, format="json").status_code, 403)

    # ----------------------------------------------------- subscriptions --
    def test_subscriptions(self):
        self.auth(self.owner)
        self.assertEqual(self.client.get("/api/root/subscriptions/").status_code, 403)
        self.auth(self.root)
        rows = self.client.get("/api/root/subscriptions/").data["results"]
        self.assertEqual([(s["restaurant_name"], s["plan_name"]) for s in rows], [("Cafe One", "Basic")])
        sid = rows[0]["id"]

        # nearly over: found by "ending within 7 days"
        self.sub.current_period_end = timezone.now() + timedelta(days=3)
        self.sub.save()
        self.assertEqual(self.client.get("/api/root/subscriptions/?ending_within=7").data["count"], 1)
        self.assertEqual(self.client.get("/api/root/subscriptions/?ending_within=2").data["count"], 0)

        # over and past the grace days: the list shows it expired; extending re-opens it
        self.sub.current_period_end = timezone.now() - timedelta(days=30)
        self.sub.save()
        row = self.client.get(f"/api/root/subscriptions/?search=cafe").data["results"][0]
        self.assertEqual(row["status"], "expired")
        self.assertLess(row["days_left"], 0)
        self.assertEqual(self.client.post(f"/api/root/subscriptions/{sid}/extend/", {"days": 0}, format="json").status_code, 400)
        r = self.client.post(f"/api/root/subscriptions/{sid}/extend/", {"days": 30, "note": "Promise to pay"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["status"], "active")
        self.assertGreaterEqual(r.data["days_left"], 29)
        self.restaurant.refresh_from_db()
        self.assertTrue(self.restaurant.subscription_is_usable())

        # cancel stops it; re-open works while paid time is left
        self.assertEqual(self.client.post(f"/api/root/subscriptions/{sid}/reopen/").status_code, 400)
        self.assertEqual(self.client.post(f"/api/root/subscriptions/{sid}/cancel/").data["status"], "cancelled")
        self.restaurant.refresh_from_db()
        self.assertFalse(self.restaurant.subscription_is_usable())
        self.assertEqual(self.client.post(f"/api/root/subscriptions/{sid}/reopen/").data["status"], "active")
        self.sub.refresh_from_db()
        self.sub.status = Subscription.Status.CANCELLED
        self.sub.current_period_end = timezone.now() - timedelta(days=60)
        self.sub.save()
        self.assertEqual(self.client.post(f"/api/root/subscriptions/{sid}/reopen/").status_code, 400)

    # ---------------------------------------------------------- settings --
    def test_platform_settings(self):
        self.auth(self.owner)
        self.assertEqual(self.client.get("/api/root/settings/").status_code, 403)
        self.auth(self.root)
        data = self.client.get("/api/root/settings/").data
        self.assertEqual(data["name"], "RMS")
        self.assertIn("payment_gateway", data["server"])
        self.assertNotIn("SSLCOMMERZ_STORE_PASSWORD", str(data))
        for bad in ({"default_currency": "TAKA"}, {"default_timezone": "Mars/Base"}, {"grace_days": 99}):
            self.assertEqual(self.client.patch("/api/root/settings/", bad, format="json").status_code, 400, bad)
        r = self.client.patch("/api/root/settings/", {"name": "Khabar Cloud", "default_currency": "bdt",
                                                      "default_timezone": "Asia/Dhaka", "grace_days": 3, "self_signup": False,
                                                      "payment_instructions": "bKash 01700000000 (merchant)"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["default_currency"], "BDT")
        self.assertEqual(self.client.patch("/api/root/settings/", {"panel_style": "fancy"}, format="json").status_code, 400)
        r = self.client.patch("/api/root/settings/", {"panel_style": "topnav", "panel_color": "teal"}, format="json")
        self.assertEqual((r.data["panel_style"], r.data["panel_color"]), ("topnav", "teal"))

        # the settings take effect
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.grace_ends_at - self.sub.current_period_end, timedelta(days=3))
        rid, _ = self.create_restaurant("Cafe Two", plan=self.basic)
        two = Restaurant.objects.get(pk=rid)
        self.assertEqual((two.currency, two.timezone), ("BDT", "Asia/Dhaka"))
        self.logout()
        self.assertFalse(self.client.get("/api/public/plans/").data["signup_open"])
        login = self.client.get("/app/login/").content.decode()
        self.assertIn("Khabar Cloud", login)
        self.assertIn('class="ui-topnav tint-teal"', login)

        # the public part; the payment instructions only for signed-in restaurants
        info = self.client.get("/api/platform/").data
        self.assertEqual(info["name"], "Khabar Cloud")
        self.assertNotIn("payment_instructions", info)
        self.auth(self.owner)
        self.assertEqual(self.client.get("/api/platform/").data["payment_instructions"], "bKash 01700000000 (merchant)")
        self.assertEqual(PlatformSettings.objects.count(), 1)

    def test_logo_and_plan_counts(self):
        buf = io.BytesIO()
        Image.new("RGB", (64, 64), "teal").save(buf, "PNG")
        self.auth(self.owner)
        self.assertEqual(self.client.post("/api/root/settings/logo/", {"image": SimpleUploadedFile("l.png", buf.getvalue(), "image/png")},
                                          format="multipart").status_code, 403)
        self.auth(self.root)
        fake = SimpleUploadedFile("l.png", b"<svg onload=x>", content_type="image/png")
        self.assertEqual(self.client.post("/api/root/settings/logo/", {"image": fake}, format="multipart").status_code, 400)
        r = self.client.post("/api/root/settings/logo/", {"image": SimpleUploadedFile("l.png", buf.getvalue(), "image/png")},
                             format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("/media/platform/logo", r.data["logo"])
        self.logout()
        self.assertIn('class="brand-logo big"', self.client.get("/app/login/").content.decode())
        self.assertIn("/media/platform/logo", self.client.get("/api/platform/").data["logo"])
        self.auth(self.root)
        self.assertEqual(self.client.delete("/api/root/settings/logo/").data["logo"], None)
        self.logout()
        self.assertNotIn("brand-logo", self.client.get("/app/login/").content.decode())

        self.auth(self.root)
        plans = {p["code"]: p["restaurants"] for p in self.client.get("/api/root/plans/").data["results"]}
        self.assertEqual((plans["basic"], plans["pro"]), (1, 0))
