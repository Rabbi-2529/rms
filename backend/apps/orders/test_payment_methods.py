"""Payment methods: the restaurant's own list (Cash, Card, bKash...), used at the POS, in shifts, books and reports."""
from decimal import Decimal

from apps.accounts.models import Account, JournalLine
from apps.orders.models import Payment, PaymentMethod
from apps.tenants.models import Restaurant

from .tests import OmsTestCase


class PaymentMethodTests(OmsTestCase):
    def methods(self, user=None):
        self.auth(user or self.owner)
        resp = self.client.get("/api/payment-methods/")
        self.assertEqual(resp.status_code, 200, resp.data)
        return {m["name"]: m for m in resp.data}

    def paid_order(self, pay):
        """New order paid by the cashier with ``pay`` (dict for /pay/); returns the order."""
        order = self.new_order()
        self.open_shift(self.cashier)
        resp = self.client.post(f"/api/orders/{order['id']}/pay/", {"amount": order["total"], **pay}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data

    def test_defaults_and_who_can_change_them(self):
        names = self.methods(self.cashier)
        self.assertEqual(list(names), ["Cash", "Card", "bKash", "Nagad", "Rocket", "Bank transfer"])
        self.assertTrue(names["bKash"]["needs_reference"])
        self.assertEqual(names["bKash"]["kind"], "mobile")

        self.auth(self.cashier)
        self.assertEqual(self.client.post("/api/payment-methods/", {"name": "Upay", "kind": "mobile"}).status_code, 403)
        self.auth(self.owner)
        resp = self.client.post("/api/payment-methods/", {"name": "Upay", "kind": "mobile", "needs_reference": True})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(self.client.post("/api/payment-methods/", {"name": "upay", "kind": "mobile"}).status_code, 400)
        # a method nobody used can be deleted
        self.assertEqual(self.client.delete(f"/api/payment-methods/{resp.data['id']}/").status_code, 204)

    def test_account_must_be_own_money_account(self):
        self.methods()
        other_id, _ = self.create_restaurant("Other", plan=self.pro)
        other = Restaurant.objects.get(pk=other_id)
        PaymentMethod.ensure_defaults(other)
        from apps.accounts.services import account

        foreign = account(other, "bank")
        sales = account(self.restaurant, "sales")
        self.auth(self.owner)
        for acc in (foreign, sales):
            resp = self.client.post("/api/payment-methods/", {"name": f"X{acc.pk}", "kind": "card", "account": acc.pk})
            self.assertEqual(resp.status_code, 400, resp.data)
        # nor can a cashier pay with another restaurant's method
        theirs = PaymentMethod.objects.filter(restaurant=other).first()
        order = self.new_order()
        self.open_shift(self.cashier)
        resp = self.client.post(f"/api/orders/{order['id']}/pay/", {"payment_method": theirs.id, "amount": "1"}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_pay_with_bkash_needs_transaction_id(self):
        bkash = self.methods()["bKash"]
        order = self.new_order()
        self.open_shift(self.cashier)
        url = f"/api/orders/{order['id']}/pay/"
        resp = self.client.post(url, {"payment_method": bkash["id"], "amount": order["total"]}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("transaction / slip id", str(resp.data))
        resp = self.client.post(url, {"payment_method": bkash["id"], "amount": order["total"], "reference": "8N7A6B5C"},
                                format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "completed")
        p = resp.data["payments"][0]
        self.assertEqual((p["method"], p["method_name"], p["reference"]), ("mobile", "bKash", "8N7A6B5C"))
        text = self.client.get(f"/api/orders/{order['id']}/receipt/").data["text"]
        self.assertIn("Paid - bKash", text)
        self.assertIn("Ref: 8N7A6B5C", text)
        # used: can only be turned off, then the POS refuses it
        self.auth(self.owner)
        self.assertEqual(self.client.delete(f"/api/payment-methods/{bkash['id']}/").status_code, 400)
        self.client.patch(f"/api/payment-methods/{bkash['id']}/", {"is_active": False}, format="json")
        order2 = self.new_order()
        self.auth(self.cashier)
        resp = self.client.post(f"/api/orders/{order2['id']}/pay/", {"payment_method": bkash["id"], "amount": "1",
                                                                     "reference": "X"}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_old_apps_sending_only_a_kind_still_work(self):
        order = self.paid_order({"method": "card"})
        p = order["payments"][0]
        self.assertEqual((p["method"], p["method_name"]), ("card", "Card"))
        self.assertIsNotNone(p["payment_method"])

    def test_shift_lists_each_method_and_drawer_counts_only_cash(self):
        names = self.methods()
        order = self.new_order()
        self.open_shift(self.cashier, cash="500")
        url = f"/api/orders/{order['id']}/pay/"
        self.client.post(url, {"payment_method": names["Cash"]["id"], "amount": "100"}, format="json")
        self.client.post(url, {"payment_method": names["Nagad"]["id"], "amount": str(Decimal(order["total"]) - 100),
                               "reference": "NG1"}, format="json")
        report = self.client.get("/api/shifts/current/").data["report"]
        by_name = {x["name"]: x["amount"] for x in report["payment_methods"]}
        self.assertEqual(by_name, {"Cash": "100.00", "Nagad": f"{Decimal(order['total']) - 100:.2f}"})
        self.assertEqual(report["cash"]["expected"], "600.00")

    def test_method_money_goes_to_its_account_in_the_books(self):
        if not self.restaurant.has_module("accounts"):
            self.skipTest("plan without accounts")
        self.auth(self.owner)
        resp = self.client.post("/api/accounts/chart/", {"code": "1170", "name": "City Bank card settlements",
                                                         "type": "asset", "kind": "wallet", "group": "Cash and bank"},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        acc = Account.objects.get(pk=resp.data["id"])
        resp = self.client.post("/api/payment-methods/", {"name": "Visa / Master", "kind": "card", "account": acc.pk},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        visa = resp.data
        order = self.paid_order({"payment_method": visa["id"]})
        line = JournalLine.objects.get(account=acc)
        self.assertEqual(line.debit, Decimal(order["total"]))
        self.assertIn("Visa / Master", line.memo)

    def test_payment_report_names_each_method(self):
        names = self.methods()
        self.paid_order({"payment_method": names["Rocket"]["id"], "reference": "RK1"})
        self.auth(self.owner)
        resp = self.client.get("/api/reports/sales-payments/")
        self.assertEqual(resp.status_code, 200, resp.data)
        rows = next(t for t in resp.data["tables"] if t["key"] == "methods")["rows"]
        self.assertEqual([(r["method"], r["kind"]) for r in rows], [("Rocket", "Mobile wallet")])
        self.assertEqual(Payment.objects.get().payment_method.name, "Rocket")
