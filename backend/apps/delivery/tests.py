"""TB3: delivery riders, statuses, cash on delivery and riders handing cash in."""
from decimal import Decimal

from apps.accounts.models import JournalLine
from apps.accounts.services import account
from apps.orders.models import Order
from apps.orders.tests import OmsTestCase

from .models import Delivery


class DeliveryTests(OmsTestCase):
    def setUp(self):
        super().setUp()
        self.rider = self.make_user("ride1", "rider")
        self.rider2 = self.make_user("ride2", "rider")
        self.rider_b2 = self.make_user("ride3", "rider", branch=self.branch2)

    def delivery_order(self, user=None):
        self.auth(user or self.cashier)
        resp = self.client.post("/api/orders/", {
            "order_type": "delivery", "customer_name": "Rina", "customer_phone": "01711000000",
            "delivery_address": "House 5, Gulshan", "items": [{"menu_item": self.cola.id, "quantity": 2}]}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        order = Order.objects.get(pk=resp.data["id"])
        self.client.post(f"/api/orders/{order.id}/send-kot/")
        return order

    def bal(self, key):
        lines = JournalLine.objects.filter(account=account(self.restaurant, key))
        return sum((x.debit - x.credit for x in lines), Decimal("0"))

    def test_full_cash_on_delivery_flow(self):
        order = self.delivery_order()
        d = Delivery.objects.get(order=order)
        self.assertEqual(d.status, "waiting")
        self.assertEqual(self.client.get("/api/deliveries/", {"board": 1}).data[0]["kitchen"], "cooking")

        self.assertEqual(self.client.post(f"/api/deliveries/{d.id}/picked-up/").status_code, 400)  # no rider yet
        self.assertEqual(self.client.post(f"/api/deliveries/{d.id}/assign/", {"rider": self.rider_b2.id},
                                          format="json").status_code, 400)  # other branch
        resp = self.client.post(f"/api/deliveries/{d.id}/assign/", {"rider": self.rider.id}, format="json")
        self.assertEqual((resp.status_code, resp.data["status"], resp.data["rider_name"]), (200, "assigned", "ride1"))

        # the rider sees only their own deliveries and moves them along
        self.auth(self.rider2)
        self.assertEqual(self.client.get("/api/deliveries/").data, [])
        self.assertEqual(self.client.post(f"/api/deliveries/{d.id}/picked-up/").status_code, 404)
        self.auth(self.rider)
        self.assertEqual(len(self.client.get("/api/deliveries/").data), 1)
        self.assertEqual(self.client.post(f"/api/deliveries/{d.id}/assign/", {"rider": None}, format="json").status_code, 403)
        self.assertEqual(self.client.post(f"/api/deliveries/{d.id}/picked-up/").data["status"], "picked_up")
        resp = self.client.post(f"/api/deliveries/{d.id}/delivered/")
        self.assertEqual(resp.status_code, 200, resp.data)
        order.refresh_from_db()
        total = order.total
        self.assertEqual((order.status, order.payment_status, resp.data["cod_amount"]), ("completed", "paid", str(total)))
        pay = order.payments.get()
        self.assertEqual((pay.method, pay.received_by_id, pay.shift_id), ("cod", self.rider.id, None))
        self.assertEqual(self.client.get("/api/deliveries/mine/").data["cash_held"], str(total))
        self.assertEqual(self.bal("rider_cash"), total)

        # handing the cash in at the counter: into the cashier's drawer and out of 'cash with riders'
        self.auth(self.cashier)
        self.assertEqual(self.client.post("/api/deliveries/settle/", {"rider": self.rider.id, "amount": "10"},
                                          format="json").status_code, 400)  # no open shift
        shift = self.open_shift(self.cashier)
        too_much = self.client.post("/api/deliveries/settle/", {"rider": self.rider.id, "amount": str(total + 1)}, format="json")
        self.assertEqual(too_much.status_code, 400)
        ok = self.client.post("/api/deliveries/settle/", {"rider": self.rider.id, "amount": str(total)}, format="json")
        self.assertEqual(ok.status_code, 201, ok.data)
        riders = {x["name"]: x for x in self.client.get("/api/deliveries/riders/").data}
        self.assertEqual((riders["ride1"]["cash_held"], riders["ride1"]["delivered_today"]), ("0.00", 1))
        cash = self.client.get(f"/api/shifts/{shift['id']}/report/").data["cash"]
        self.assertEqual(Decimal(cash["rider_cash"]), total)
        self.assertEqual(Decimal(cash["expected"]), Decimal("1000") + total)
        self.assertEqual(self.bal("rider_cash"), Decimal("0"))

        self.auth(self.manager)
        rep = self.client.get("/api/reports/delivery-riders/")
        self.assertEqual(rep.status_code, 200, rep.data)
        row = rep.data["tables"][0]["rows"][0]
        self.assertEqual((row["rider"], row["delivered"]), ("ride1", 1))

    def test_prepaid_order_is_closed_on_delivery_and_failed_ones_stay_open(self):
        order = self.delivery_order()
        self.open_shift(self.cashier)
        self.client.post(f"/api/orders/{order.id}/pay/", {"method": "card", "amount": str(order.total)}, format="json")
        order.refresh_from_db()
        self.assertEqual(order.status, "completed")  # paid at the counter
        d = Delivery.objects.get(order=order)
        self.client.post(f"/api/deliveries/{d.id}/assign/", {"rider": self.rider.id}, format="json")
        self.client.post(f"/api/deliveries/{d.id}/picked-up/")
        self.assertEqual(self.client.post(f"/api/deliveries/{d.id}/delivered/").data["cod_amount"], "0.00")

        order2 = self.delivery_order()
        d2 = Delivery.objects.get(order=order2)
        self.client.post(f"/api/deliveries/{d2.id}/assign/", {"rider": self.rider.id}, format="json")
        self.client.post(f"/api/deliveries/{d2.id}/picked-up/")
        self.assertEqual(self.client.post(f"/api/deliveries/{d2.id}/failed/", {"reason": ""}, format="json").status_code, 400)
        resp = self.client.post(f"/api/deliveries/{d2.id}/failed/", {"reason": "Nobody home"}, format="json")
        self.assertEqual(resp.data["status"], "failed")
        order2.refresh_from_db()
        self.assertEqual(order2.status, "open")
        self.assertEqual(self.client.post(f"/api/deliveries/{d2.id}/picked-up/").data["status"], "picked_up")  # try again

    def test_dine_in_has_no_delivery_and_waiters_cannot_dispatch(self):
        self.new_order()
        self.assertFalse(Delivery.objects.exists())
        self.delivery_order()
        self.auth(self.waiter)
        self.assertEqual(self.client.get("/api/deliveries/").status_code, 403)
        self.auth(self.owner)
        self.assertEqual(self.client.post("/api/users/", {"username": "newrider", "password": "Secret-pass-123",
                                                          "role": "rider", "branch": self.branch.id},
                                          format="json").status_code, 201)
