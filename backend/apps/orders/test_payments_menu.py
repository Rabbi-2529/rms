"""Payments menu (all payments, totals per way of paying, due bills) and the waiter request history."""
from datetime import timedelta

from django.utils import timezone

from apps.guest.models import TableCall
from apps.orders.models import PosSettings
from apps.orders.tests import OmsTestCase


class PaymentsMenuTests(OmsTestCase):
    def paid_order(self):
        order = self.new_order()  # 591.50
        self.auth(self.cashier)
        pay = f"/api/orders/{order['id']}/pay/"
        self.client.post(pay, {"method": "card", "amount": "200", "reference": "SLIP1"}, format="json")
        resp = self.client.post(pay, {"method": "cash", "tendered": "500"}, format="json")
        self.assertEqual(resp.data["status"], "completed", resp.data)
        return order

    def test_list_summary_filters_and_roles(self):
        self.open_shift(self.cashier)
        order = self.paid_order()
        self.auth(self.cashier)
        rows = self.client.get("/api/order-payments/").data["results"]
        self.assertEqual(sorted(r["amount"] for r in rows), ["200.00", "391.50"])
        self.assertEqual({r["order_number"] for r in rows}, {order["number"]})
        card = self.client.get("/api/order-payments/", {"method": "card"}).data["results"]
        self.assertEqual([(r["method_name"], r["reference"]) for r in card], [("Card", "SLIP1")])
        s = self.client.get("/api/order-payments/summary/").data
        self.assertEqual((s["received"], s["payments"], s["refunded"], s["net"]), ("591.50", 2, "0.00", "591.50"))
        self.assertEqual({m["name"]: m["total"] for m in s["methods"]}, {"Cash": "391.50", "Card": "200.00"})
        # other days, bad dates
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertEqual(self.client.get("/api/order-payments/", {"from": tomorrow}).data["count"], 0)
        self.assertEqual(self.client.get("/api/order-payments/", {"from": "13/01"}).status_code, 400)
        # waiters and chefs do not see the money; the other branch's cashier sees nothing of this branch
        self.auth(self.waiter)
        self.assertEqual(self.client.get("/api/order-payments/").status_code, 403)
        self.auth(self.cashier2)
        self.assertEqual(self.client.get("/api/order-payments/").data["count"], 0)

    def test_dues_lists_bills_closed_on_credit(self):
        PosSettings.objects.filter(restaurant=self.restaurant).update(allow_credit_sales=True)
        self.open_shift(self.cashier)
        owed = self.new_order(customer_name="Rahim", customer_phone="0123")
        self.paid_order()
        self.auth(self.cashier)
        self.client.post(f"/api/orders/{owed['id']}/pay/", {"method": "cash", "amount": "100"}, format="json")
        resp = self.client.post(f"/api/orders/{owed['id']}/complete/", {"credit": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        rows = self.client.get("/api/order-payments/dues/").data["results"]
        self.assertEqual([(r["number"], r["customer_name"], r["due"]) for r in rows],
                         [(owed["number"], "Rahim", "491.50")])
        self.assertEqual(self.client.get("/api/order-payments/dues/", {"search": "nobody"}).data["count"], 0)
        self.assertEqual(self.client.get("/api/order-payments/dues/", {"search": "0123"}).data["count"], 1)
        self.auth(self.cashier2)
        self.assertEqual(self.client.get("/api/order-payments/dues/").data["count"], 0)


class WaiterRequestHistoryTests(OmsTestCase):
    def test_history_by_day_and_who_answered(self):
        old = TableCall.objects.create(restaurant=self.restaurant, branch=self.branch, table=self.t1, kind="waiter")
        TableCall.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=3))
        new = TableCall.objects.create(restaurant=self.restaurant, branch=self.branch, table=self.t2, kind="bill")
        self.auth(self.waiter)
        self.assertEqual(self.client.post(f"/api/table-calls/{new.id}/done/").status_code, 200)
        today = timezone.localdate().isoformat()
        rows = self.client.get("/api/table-calls/", {"from": today, "to": today}).data["results"]
        self.assertEqual([(r["table_name"], r["kind"], r["status"], r["done_by_name"]) for r in rows],
                         [("T2", "bill", "done", "wait")])
        self.assertEqual(self.client.get("/api/table-calls/").data["count"], 2)
        self.assertEqual(self.client.get("/api/table-calls/", {"to": "nope"}).status_code, 400)
        self.auth(self.chef)
        self.assertEqual(self.client.get("/api/table-calls/").status_code, 403)
