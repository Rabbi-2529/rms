"""TB6: sign-up, lifetime plans, manual payments, webhooks, messaging, print queue, data export, storage, AI."""
import base64
import hashlib
import hmac
import io
import json
import zipfile
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from apps.core.testing import PASSWORD
from apps.inventory.tests import InventoryBase
from apps.orders.models import Kot, KitchenStation, Order
from apps.subscriptions.models import Invoice, PaymentRequest, Subscription
from apps.users.models import User

from . import messaging, webhooks
from .models import MessagingSettings, PrintAgent, PrintJob, WebhookDelivery

D = Decimal


class SignupAndBillingTests(InventoryBase):
    def test_public_plans_and_self_signup_trial(self):
        self.logout()
        plans = self.ok(self.client.get("/api/public/plans/"))
        self.assertTrue(plans["signup_open"])
        code = plans["plans"][0]["code"]
        data = {"restaurant_name": "Dhaka Grill", "phone": "01711000000", "email": "owner@dhakagrill.test",
                "owner_name": "Rahim Uddin", "username": "dhakagrill", "password": PASSWORD, "plan": code}
        # spam trap and weak password are refused
        self.assertEqual(self.client.post("/api/public/signup/", {**data, "website": "x"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/public/signup/", {**data, "password": "12345678"}, format="json").status_code, 400)
        out = self.ok(self.client.post("/api/public/signup/", data, format="json"), 201)
        self.assertTrue(out["access"] and out["refresh"])
        owner = User.objects.get(username="dhakagrill")
        self.assertEqual(owner.role, "owner")
        sub = owner.restaurant.subscription
        self.assertEqual(sub.status, Subscription.Status.TRIAL)
        self.assertTrue(owner.restaurant.branches.filter(is_main=True).exists())
        # the new tokens work
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {out['access']}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)
        self.client.credentials()
        # same username again
        self.assertEqual(self.client.post("/api/public/signup/", data, format="json").status_code, 400)

    def test_lifetime_plan_and_manual_payment_approval(self):
        self.pro.price_lifetime = D("99000")
        self.pro.save()
        # owner sends "I paid by bKash" for a lifetime period
        self.auth(self.owner)
        r = self.client.post("/api/payment-requests/", {"plan": self.pro.id, "billing_cycle": "lifetime", "method": "bkash",
                                                         "reference": "8N7A6B5C4D", "paid_from": "01700000000",
                                                         "paid_on": timezone.localdate().isoformat()}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(D(r.data["amount"]), D("99000"))
        dup = self.client.post("/api/payment-requests/", {"plan": self.pro.id, "billing_cycle": "monthly", "method": "bkash",
                                                           "reference": "8n7a6b5c4d", "paid_on": timezone.localdate().isoformat()},
                               format="multipart")
        self.assertEqual(dup.status_code, 400)
        # a plan without a lifetime price cannot be asked for
        bad = self.client.post("/api/payment-requests/", {"plan": self.starter.id, "billing_cycle": "lifetime", "method": "bank",
                                                           "reference": "X1", "paid_on": timezone.localdate().isoformat()},
                               format="multipart")
        self.assertEqual(bad.status_code, 400)
        # cashier cannot send one; manager cannot see them
        self.auth(self.cashier)
        self.assertEqual(self.client.get("/api/payment-requests/").status_code, 403)
        # Root: reject needs a note; approve extends for life
        self.auth(self.root)
        pr = PaymentRequest.objects.get(reference="8N7A6B5C4D")
        self.assertEqual(self.client.post(f"/api/root/payment-requests/{pr.id}/reject/", {}, format="json").status_code, 400)
        out = self.ok(self.client.post(f"/api/root/payment-requests/{pr.id}/approve/", {"note": "Found in statement"}, format="json"))
        self.assertEqual(out["status"], "approved")
        sub = Subscription.objects.get(restaurant=self.restaurant)
        self.assertEqual(sub.status, Subscription.Status.ACTIVE)
        self.assertEqual(sub.billing_cycle, "lifetime")
        self.assertGreater(sub.current_period_end.year, timezone.now().year + 50)
        self.assertEqual(Invoice.objects.get(pk=out["invoice"]).status, Invoice.Status.PAID)
        self.assertEqual(self.client.post(f"/api/root/payment-requests/{pr.id}/approve/", {}, format="json").status_code, 400)


class WebhookMessagingPrintTests(InventoryBase):
    def setUp(self):
        super().setUp()
        self.single = self.burger.variants.get(name="Single")

    def sell(self, order_type="takeaway", phone=""):
        self.auth(self.manager)
        if not self.client.get("/api/shifts/current/").data["shift"]:
            self.ok(self.client.post("/api/shifts/open/", {"opening_cash": "0"}, format="json"), 201)
        with self.captureOnCommitCallbacks(execute=True):
            order = self.ok(self.client.post("/api/orders/", {"order_type": order_type, "customer_phone": phone, "items": [
                {"menu_item": self.burger.id, "variant": self.single.id, "quantity": 1}]}, format="json"), 201)
        return order

    def test_webhooks_signed_and_retried(self):
        self.auth(self.owner)
        bad = self.client.post("/api/webhooks/", {"url": "ftp://x.test/", "events": ["order.paid"]}, format="json")
        self.assertEqual(bad.status_code, 400)
        ep = self.ok(self.client.post("/api/webhooks/", {"url": "https://hooks.example.com/rms", "events": ["order.created", "order.paid"]},
                                      format="json"), 201)
        secret = ep["secret"]
        self.assertEqual(len(secret), 48)
        listed = self.ok(self.client.get("/api/webhooks/"))
        self.assertTrue(listed[0]["secret"].endswith("…"))  # not shown again
        calls = []

        def fake_post(url, body, headers, timeout=8):
            calls.append((url, body, headers))
            return (500, "down") if len(calls) == 1 else (200, "ok")

        with mock.patch.object(webhooks, "http_post", fake_post), mock.patch.object(webhooks, "check_url", lambda u: ""):
            order = self.sell()
            self.assertEqual(len(calls), 1)
            d = WebhookDelivery.objects.get(event="order.created")
            self.assertEqual(d.status, "pending")
            self.assertIsNotNone(d.next_try_at)
            url, body, headers = calls[0]
            expected = hmac.new(secret.encode(), f"{headers['X-RMS-Timestamp']}.".encode() + body, hashlib.sha256).hexdigest()
            self.assertEqual(headers["X-RMS-Signature"], "sha256=" + expected)
            self.assertEqual(json.loads(body)["data"]["order"]["number"], order["number"])
            # retry job
            self.assertEqual(webhooks.retry_due(now=timezone.now() + timezone.timedelta(minutes=2)), 1)
            d.refresh_from_db()
            self.assertEqual(d.status, "success")
            # paid -> order.paid once
            with self.captureOnCommitCallbacks(execute=True):
                self.ok(self.client.post(f"/api/orders/{order['id']}/pay/", {"method": "cash", "amount": order["total"]}, format="json"))
            self.assertTrue(WebhookDelivery.objects.filter(event="order.paid", status="success").exists())
            # order.ready was not subscribed: nothing queued
            self.assertFalse(WebhookDelivery.objects.filter(event="order.ready").exists())
        # manager cannot manage webhooks
        self.auth(self.manager)
        self.assertEqual(self.client.get("/api/webhooks/").status_code, 403)

    def test_private_addresses_refused_when_not_allowed(self):
        with self.settings(RMS={**__import__("django.conf").conf.settings.RMS, "WEBHOOK_ALLOW_PRIVATE": False}):
            self.assertIn("private", webhooks.check_url("https://127.0.0.1/hook"))
            self.assertIn("https", webhooks.check_url("http://example.com/hook"))

    def test_messaging_providers_and_receipt(self):
        self.auth(self.owner)
        out = self.ok(self.client.patch("/api/messaging/", {"sms_provider": "ssl_wireless", "sms_sender_id": "DEMOBRAND",
                                                            "sms_api_key": "secret-token", "send_receipt": True, "send_ready": True},
                                        format="json"))
        self.assertTrue(out["has_sms_key"])
        self.assertNotIn("sms_api_key", out)
        s = MessagingSettings.objects.get(restaurant=self.restaurant)
        self.assertNotIn("secret-token", s.sms_api_key_enc)  # stored encrypted
        self.assertEqual(s.sms_api_key, "secret-token")
        sent = []

        def fake_http(method, url, data=None, headers=None):
            sent.append((url, json.loads(data)))
            return 200, json.dumps({"status": "SUCCESS", "smsinfo": [{"reference_id": "R1"}]})

        with mock.patch.object(messaging, "http", fake_http):
            r = self.ok(self.client.post("/api/messaging/", {"to": "01711222333", "channel": "sms"}, format="json"))
            self.assertTrue(r["ok"])
            self.assertEqual(sent[0][1]["msisdn"], "8801711222333")
            self.assertEqual(sent[0][1]["api_token"], "secret-token")
            order = self.sell(phone="01711222333")
            o = Order.objects.get(pk=order["id"])
            # kitchen ready -> "ready to collect" text
            self.auth(self.manager)
            with self.captureOnCommitCallbacks(execute=True):
                self.ok(self.client.post(f"/api/orders/{o.id}/send-kot/", {}, format="json"), 201)
            kot = Kot.objects.get(order=o)
            from apps.orders.services import update_kot_status

            with self.captureOnCommitCallbacks(execute=True):
                update_kot_status(kot, "preparing", self.manager)
                update_kot_status(Kot.objects.get(pk=kot.pk), "ready", self.manager)
            self.assertIn("ready to collect", sent[-1][1]["sms"])
            with self.captureOnCommitCallbacks(execute=True):
                self.ok(self.client.post(f"/api/orders/{o.id}/pay/", {"method": "cash", "amount": order["total"]}, format="json"))
            self.assertIn("Thank you", sent[-1][1]["sms"])
        from apps.crm.models import Message

        self.assertTrue(Message.objects.filter(restaurant=self.restaurant, kind="receipt", ok=True).exists())
        # BulkSMSBD failure is logged, not raised
        s.sms_provider = "bulksmsbd"
        s.save()
        with mock.patch.object(messaging, "http", lambda *a, **k: (200, json.dumps({"response_code": 1007, "error_message": "Balance low"}))):
            ok, err = messaging.send(self.restaurant, "sms", "01711222333", "hi")
        self.assertFalse(ok)
        self.assertIn("Balance", err)

    def test_print_queue_and_agent(self):
        KitchenStation.objects.create(restaurant=self.restaurant, branch=self.branch, code="kitchen", name="Kitchen",
                                      printer_host="192.168.1.50", print_copies=2)
        KitchenStation.objects.create(restaurant=self.restaurant, branch=self.branch, code="receipt", name="Front",
                                      printer_device="usb1")
        order = self.sell()
        self.auth(self.manager)
        with self.captureOnCommitCallbacks(execute=True):
            self.ok(self.client.post(f"/api/orders/{order['id']}/send-kot/", {}, format="json"), 201)
        job = PrintJob.objects.get(kind="kot")
        self.assertEqual((job.printer_host, job.copies), ("192.168.1.50", 2))
        raw = base64.b64decode(job.data)
        self.assertTrue(raw.startswith(b"\x1b@"))
        self.assertIn(b"Burger", raw)
        r = self.ok(self.client.post("/api/print-jobs/receipt/", {"order": order["id"], "open_drawer": True}, format="json",
                                     headers={"X-Branch-ID": str(self.branch.id)}), 201)
        self.assertEqual(r["printer_device"], "usb1")
        # agent: add (token once), take jobs, report
        added = self.ok(self.client.post("/api/print-agents/", {"name": "Counter PC"}, format="json",
                                         headers={"X-Branch-ID": str(self.branch.id)}), 201)
        token = added["token"]
        self.logout()
        self.assertEqual(self.client.get("/api/print-agent/jobs/", HTTP_AUTHORIZATION="Agent pa_wrong").status_code, 401)
        got = self.ok(self.client.get("/api/print-agent/jobs/", HTTP_AUTHORIZATION=f"Agent {token}"))
        self.assertEqual(len(got["jobs"]), 2)
        self.assertEqual(self.ok(self.client.get("/api/print-agent/jobs/", HTTP_AUTHORIZATION=f"Agent {token}"))["jobs"], [])
        first, second = got["jobs"]
        self.ok(self.client.post(f"/api/print-agent/jobs/{first['id']}/result/", {"ok": True}, format="json",
                                 HTTP_AUTHORIZATION=f"Agent {token}"))
        self.ok(self.client.post(f"/api/print-agent/jobs/{second['id']}/result/", {"ok": False, "error": "paper out"},
                                 format="json", HTTP_AUTHORIZATION=f"Agent {token}"))
        self.assertEqual(PrintJob.objects.get(pk=first["id"]).status, "done")
        self.assertEqual(PrintJob.objects.get(pk=second["id"]).status, "queued")  # tried again later
        self.assertIsNotNone(PrintAgent.objects.get().last_seen_at)
        # the agent script prints to a network printer
        import sys
        from pathlib import Path

        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
        import print_agent

        with mock.patch.object(print_agent, "send_network") as net:
            print_agent.print_job({"data": base64.b64encode(b"x").decode(), "host": "10.0.0.9", "port": 9100, "copies": 2}, {})
            net.assert_called_once_with("10.0.0.9", 9100, b"xx")
        with self.assertRaises(RuntimeError):
            print_agent.print_job({"data": "eA==", "device": "usb9"}, {"usb1": "/dev/usb/lp0"})


class ExportStorageAiTests(InventoryBase):
    def test_data_export_storage_and_ai_off(self):
        self.auth(self.owner)
        r = self.client.get("/api/data-export/")
        self.assertEqual(r.status_code, 200)
        z = zipfile.ZipFile(io.BytesIO(r.content))
        names = set(z.namelist())
        self.assertTrue({"README.txt", "menu_items.csv", "orders.csv", "users.csv"} <= names)
        self.assertIn("Burger", z.read("menu_items.csv").decode("utf-8-sig"))
        self.auth(self.manager)
        self.assertEqual(self.client.get("/api/data-export/").status_code, 403)
        self.auth(self.root)
        rep = self.ok(self.client.get("/api/root/storage/"))
        self.assertTrue(any(x["name"] == "Grill House" for x in rep["restaurants"]))
        self.auth(self.owner)
        self.assertEqual(self.client.get("/api/root/storage/").status_code, 403)
        self.assertFalse(self.ok(self.client.get("/api/ai/status/"))["enabled"])
        r = self.client.post("/api/ai/menu-description/", {"item": self.burger.id}, format="json")
        self.assertEqual(r.status_code, 503)

    def test_ai_calls_claude_with_facts_only(self):
        from . import ai

        captured = {}

        def fake_ask(system, prompt, max_tokens=2000):
            captured.update(system=system, prompt=prompt)
            return "Juicy grilled burger."

        self.auth(self.owner)
        with mock.patch.object(ai, "ask", fake_ask):
            r = self.ok(self.client.post("/api/ai/menu-description/", {"item": self.burger.id, "language": "bn"}, format="json"))
            self.assertEqual(r["text"], "Juicy grilled burger.")
            self.assertIn("Bangla", captured["system"])
            self.assertIn("Dish: Burger", captured["prompt"])
            r = self.ok(self.client.post("/api/ai/weekly-summary/", {}, format="json"))
            self.assertIn("orders", r["numbers"])
