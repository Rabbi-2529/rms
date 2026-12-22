"""Online payment of subscription invoices (test gateway and SSLCommerz, with the gateway's server faked)."""
from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from apps.core.testing import RMSTestCase
from apps.users.models import User

from . import gateways
from .models import Invoice, OnlinePayment, Subscription
from .services import check_subscriptions

SSL = {"GATEWAY": "sslcommerz", "CURRENCY": "BDT", "SSLCOMMERZ_STORE_ID": "teststore",
       "SSLCOMMERZ_STORE_PASSWORD": "x", "SSLCOMMERZ_SANDBOX": True, "SITE_URL": "https://rms.example.com"}


def rms(**payments):
    from django.conf import settings

    return {**settings.RMS, "PAYMENTS": {**settings.RMS["PAYMENTS"], **payments}}


@override_settings(DEBUG=True)
class OnlinePaymentTests(RMSTestCase):
    def setUp(self):
        super().setUp()
        self.rid, self.owner = self.create_restaurant(plan=self.basic)
        self.invoice = Invoice.objects.get(restaurant_id=self.rid)

    def start(self, user=None):
        self.auth(user or self.owner)
        return self.client.post(f"/api/invoices/{self.invoice.id}/pay-online/", {}, format="json")

    @override_settings(RMS=rms(GATEWAY="test"))
    def test_test_gateway_pays_and_renews(self):
        self.auth(self.owner)
        self.assertTrue(self.client.get("/api/invoices/payment-options/").data["enabled"])
        resp = self.start()
        self.assertEqual(resp.status_code, 200, resp.data)
        tran = resp.data["tran_id"]
        self.assertIn(f"/api/payments/test-checkout/{tran}/", resp.data["redirect_url"])
        self.client.logout()
        self.assertEqual(self.client.get(f"/api/payments/test-checkout/{tran}/").status_code, 200)
        end_before = Subscription.objects.get(restaurant_id=self.rid).current_period_end
        resp = self.client.post(f"/api/payments/return/{tran}/success/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], "/app/settings/?payment=paid#billing")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")
        self.assertTrue(self.invoice.payment_method.startswith("Test gateway"))
        self.assertGreaterEqual(Subscription.objects.get(restaurant_id=self.rid).current_period_end, end_before)
        # twice is harmless; a paid invoice cannot be started again
        self.client.post(f"/api/payments/return/{tran}/success/")
        self.assertEqual(OnlinePayment.objects.filter(status="paid").count(), 1)
        self.assertEqual(self.start().status_code, 400)

    @override_settings(RMS=rms(GATEWAY="test"))
    def test_cancel_leaves_invoice_unpaid_and_only_owner_starts(self):
        accountant = User.objects.create_user("acc1", password="x-Pass-12345", role="accountant",
                                              restaurant_id=self.rid)
        self.assertEqual(self.start(accountant).status_code, 403)
        tran = self.start().data["tran_id"]
        resp = self.client.post(f"/api/payments/return/{tran}/cancel/")
        self.assertEqual(resp["Location"], "/app/settings/?payment=cancelled#billing")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "unpaid")
        # another restaurant cannot see or pay this invoice
        _, other = self.create_restaurant("Other", plan=self.basic, owner_username="other_owner")
        self.auth(other)
        self.assertEqual(self.client.post(f"/api/invoices/{self.invoice.id}/pay-online/").status_code, 404)

    @override_settings(RMS=rms(GATEWAY="test"))
    def test_expired_restaurant_can_still_pay(self):
        sub = Subscription.objects.get(restaurant_id=self.rid)
        sub.current_period_end = timezone.now() - timedelta(days=60)
        sub.save()
        check_subscriptions()
        self.auth(self.owner)
        self.assertEqual(self.client.post("/api/branches/", {"name": "B2"}, format="json").status_code, 403)
        self.assertEqual(self.start().status_code, 200)

    @override_settings(RMS=rms(GATEWAY="test"), DEBUG=False)
    def test_test_gateway_is_off_in_production(self):
        self.assertEqual(gateways.active_gateway(), "")
        self.assertEqual(self.start().status_code, 400)

    @override_settings(RMS=rms(**SSL))
    def test_sslcommerz_only_trusts_its_validation_server(self):
        calls = []

        def fake_http(url, data=None, timeout=30):
            calls.append(url)
            if "gwprocess" in url:
                self.assertEqual(data["total_amount"], str(self.invoice.amount))
                self.assertEqual(data["ipn_url"], "https://rms.example.com/api/payments/ipn/")
                return {"status": "SUCCESS", "GatewayPageURL": "https://sandbox.sslcommerz.com/pay/abc"}
            if "val_id=FORGED" in url:
                return {"status": "INVALID_TRANSACTION"}
            if "val_id=CHEAP" in url:
                return {"status": "VALID", "tran_id": tran, "currency_amount": "1.00", "currency_type": "BDT"}
            return {"status": "VALID", "tran_id": tran, "currency_amount": str(self.invoice.amount),
                    "currency_type": "BDT", "bank_tran_id": "BANK123", "card_type": "BKASH-BKash"}

        with mock.patch.object(gateways, "_http", side_effect=fake_http):
            resp = self.start()
            self.assertEqual(resp.data["redirect_url"], "https://sandbox.sslcommerz.com/pay/abc")
            tran = resp.data["tran_id"]
            self.client.logout()
            # a forged "success" post is checked with the gateway and refused
            self.client.post(f"/api/payments/return/{tran}/success/", {"val_id": "FORGED", "tran_id": tran})
            self.invoice.refresh_from_db()
            self.assertEqual(self.invoice.status, "unpaid")
            # less money than the invoice: refused
            tran = self.start().data["tran_id"]
            self.client.post("/api/payments/ipn/", {"tran_id": tran, "val_id": "CHEAP", "status": "VALID"})
            self.invoice.refresh_from_db()
            self.assertEqual(self.invoice.status, "unpaid")
            # the real thing, by IPN
            tran = self.start().data["tran_id"]
            resp = self.client.post("/api/payments/ipn/", {"tran_id": tran, "val_id": "GOOD", "status": "VALID"})
            self.assertEqual(resp.content, b"paid")
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, "paid")
        self.assertEqual(self.invoice.payment_reference, "BANK123")
        self.assertEqual(self.invoice.payment_method, "SSLCommerz (BKASH-BKash)")
        self.assertTrue(any("validationserverAPI" in c for c in calls))
        self.auth(self.root)
        tries = self.client.get(f"/api/root/invoices/{self.invoice.id}/online-payments/").data
        self.assertEqual(sorted(t["status"] for t in tries), ["failed", "failed", "paid"])

    @override_settings(RMS=rms(GATEWAY="sslcommerz", SSLCOMMERZ_STORE_ID=""))
    def test_sslcommerz_without_credentials_is_off(self):
        self.auth(self.owner)
        self.assertFalse(self.client.get("/api/invoices/payment-options/").data["enabled"])
