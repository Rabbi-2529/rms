from datetime import timedelta

from django.utils import timezone

from apps.core.testing import PASSWORD, RMSTestCase
from apps.subscriptions.models import Invoice, Subscription, add_months
from apps.subscriptions.services import check_subscriptions
from apps.tenants.models import Restaurant


class PlanChangeTests(RMSTestCase):
    def test_upgrade_then_blocked_downgrade(self):
        rid, owner = self.create_restaurant(plan=self.starter)
        self.auth(self.root)
        resp = self.client.post(f"/api/root/restaurants/{rid}/change-plan/", {"plan": self.basic.id}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["subscription"]["plan"]["code"], "basic")

        self.auth(owner)
        self.assertEqual(self.client.post("/api/branches/", {"name": "B2"}, format="json").status_code, 201)

        self.auth(self.root)
        resp = self.client.post(f"/api/root/restaurants/{rid}/change-plan/", {"plan": self.starter.id},
                                format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Restaurant.objects.get(pk=rid).plan, self.basic)

    def test_owner_sees_plans_and_own_invoices_only(self):
        rid_a, owner_a = self.create_restaurant("A")
        self.create_restaurant("B")
        self.auth(owner_a)
        plans = self.client.get("/api/plans/").data["results"]
        self.assertEqual([p["code"] for p in plans], ["starter", "basic", "pro", "enterprise"])
        invoices = self.client.get("/api/invoices/").data["results"]
        self.assertEqual({i["restaurant"] for i in invoices}, {rid_a})


class BillingTests(RMSTestCase):
    def test_renew_and_mark_paid_extends_period(self):
        rid, _ = self.create_restaurant(plan=self.basic)
        sub = Subscription.objects.get(restaurant_id=rid)
        end_before = sub.current_period_end

        self.auth(self.root)
        resp = self.client.post(f"/api/root/restaurants/{rid}/renew/", {}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["amount"], "79.00")
        invoice_id = resp.data["id"]

        resp = self.client.post(f"/api/root/invoices/{invoice_id}/mark-paid/",
                                {"payment_method": "bank", "payment_reference": "TX-1"}, format="json")
        self.assertEqual(resp.status_code, 200)
        sub.refresh_from_db()
        self.assertEqual(sub.current_period_end, add_months(end_before, 1))

    def test_paying_expired_subscription_reactivates(self):
        rid, owner = self.create_restaurant(plan=self.basic)
        sub = Subscription.objects.get(restaurant_id=rid)
        sub.current_period_end = timezone.now() - timedelta(days=40)
        sub.save()
        check_subscriptions()
        sub.refresh_from_db()
        self.assertEqual(sub.status, Subscription.Status.EXPIRED)

        self.auth(self.root)
        invoice_id = self.client.post(f"/api/root/restaurants/{rid}/renew/", {}, format="json").data["id"]
        self.client.post(f"/api/root/invoices/{invoice_id}/mark-paid/", {}, format="json")
        sub.refresh_from_db()
        self.assertEqual(sub.status, Subscription.Status.ACTIVE)
        self.assertGreater(sub.current_period_end, timezone.now())

        self.auth(owner)
        self.assertEqual(self.client.post("/api/branches/", {"name": "B2"}, format="json").status_code, 201)

    def test_void_invoice_cannot_be_paid(self):
        rid, _ = self.create_restaurant(plan=self.basic)
        invoice = Invoice.objects.get(restaurant_id=rid)
        self.auth(self.root)
        self.assertEqual(self.client.post(f"/api/root/invoices/{invoice.id}/void/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/root/invoices/{invoice.id}/mark-paid/", {}, format="json")
                         .status_code, 400)

    def test_trial_expires_without_grace(self):
        rid, _ = self.create_restaurant(plan=self.basic, start_trial=True)
        sub = Subscription.objects.get(restaurant_id=rid)
        sub.current_period_end = timezone.now() - timedelta(hours=1)
        sub.save()
        self.assertEqual(check_subscriptions(), {"expired": 1})

    def test_plan_in_use_is_deactivated_not_deleted(self):
        self.create_restaurant(plan=self.basic)
        self.auth(self.root)
        self.assertEqual(self.client.delete(f"/api/root/plans/{self.basic.id}/").status_code, 204)
        self.basic.refresh_from_db()
        self.assertFalse(self.basic.is_active)

    def test_root_stats(self):
        self.create_restaurant("A", plan=self.basic)
        self.create_restaurant("B", plan=self.pro)
        self.auth(self.root)
        resp = self.client.get("/api/root/stats/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["restaurants"]["total"], 2)
        self.assertEqual(resp.data["monthly_recurring_revenue"], "278.00")

    def test_audit_log_records_actions(self):
        rid, owner = self.create_restaurant(plan=self.basic)
        self.auth(owner)
        self.client.post("/api/branches/", {"name": "B2"}, format="json")
        logs = self.client.get("/api/audit-logs/").data["results"]
        self.assertTrue(any(log["target_type"] == "tenants.Branch" and log["action"] == "create" for log in logs))
        # passwords never stored in audit logs
        self.auth(self.root)
        for log in self.client.get("/api/root/audit-logs/").data["results"]:
            self.assertNotIn(PASSWORD, str(log["changes"]))
