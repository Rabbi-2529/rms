"""TB4: counter screens: settings, the self-order kiosk and the order-ready board."""
from apps.orders.models import Kot, Order

from .tests import OmsTestCase


class ScreenTests(OmsTestCase):
    def kiosk_order(self, **extra):
        return self.client.post("/api/screens/kiosk/", {"items": [{"menu_item": self.cola.id, "quantity": 2}], **extra},
                                format="json")

    def test_settings_and_kiosk_order_paid_at_the_counter(self):
        self.auth(self.cashier)
        self.assertEqual(self.client.get("/api/screens/settings/").data["kiosk_enabled"], False)
        self.assertEqual(self.client.patch("/api/screens/settings/", {"kiosk_enabled": True}, format="json").status_code, 403)
        self.assertEqual(self.kiosk_order().status_code, 400)  # kiosk is off

        self.auth(self.manager)
        resp = self.client.patch("/api/screens/settings/", {"kiosk_enabled": True, "kiosk_eat_in": False,
                                                            "display_message": "Welcome to Demo"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)

        self.auth(self.cashier)
        menu = self.client.get("/api/screens/kiosk/")
        self.assertEqual(menu.status_code, 200, menu.data)
        self.assertFalse(menu.data["eat_in"])
        self.assertTrue(any(i["id"] == self.cola.id for c in menu.data["menu"] for i in c["items"]))
        self.assertEqual(self.kiosk_order(eat_in=True).status_code, 400)  # takeaway only
        self.assertEqual(self.client.post("/api/screens/kiosk/", {"items": [{"menu_item": self.cola.id, "quantity": 99}]},
                                          format="json").status_code, 400)
        resp = self.kiosk_order(name="Rafi Khan")
        self.assertEqual(resp.status_code, 201, resp.data)
        order = Order.objects.get(pk=resp.data["id"])
        self.assertEqual((order.source, order.order_type, order.customer_name, order.status),
                         ("kiosk", "takeaway", "Rafi Khan", "open"))
        self.assertFalse(order.kots.exists())  # not cooked before it is paid
        self.assertEqual(self.client.get("/api/screens/ready-board/").data, {"preparing": [], "ready": []})

        # paid at the counter: it goes to the kitchen and onto the board
        self.open_shift(self.cashier)
        pay = self.client.post(f"/api/orders/{order.id}/pay/", {"method": "cash", "amount": str(order.total)}, format="json")
        self.assertEqual(pay.status_code, 200, pay.data)
        board = self.client.get("/api/screens/ready-board/").data
        self.assertEqual([(x["number"], x["name"]) for x in board["preparing"]], [(order.number, "Rafi")])

        kot = Kot.objects.get(order=order)
        self.auth(self.chef)
        self.client.post(f"/api/kots/{kot.id}/status/", {"status": "ready"}, format="json")
        board = self.client.get("/api/screens/ready-board/").data
        self.assertEqual(([x["number"] for x in board["ready"]], board["preparing"]), ([order.number], []))
        self.assertEqual(self.client.post("/api/screens/ready-board/", {"order": order.id}, format="json").status_code, 403)

        self.auth(self.cashier)
        resp = self.client.post("/api/screens/ready-board/", {"order": order.id}, format="json")
        self.assertEqual((resp.status_code, resp.data["ready"]), (200, []))
        kot.refresh_from_db()
        self.assertEqual(kot.status, "served")

    def test_table_and_delivery_orders_stay_off_the_board(self):
        self.auth(self.cashier)
        table_order = self.new_order()  # dine-in at a table
        self.client.post(f"/api/orders/{table_order['id']}/send-kot/")
        takeaway = self.client.post("/api/orders/", {"order_type": "takeaway", "items": [{"menu_item": self.cola.id}]},
                                    format="json").data
        self.client.post(f"/api/orders/{takeaway['id']}/send-kot/")
        board = self.client.get("/api/screens/ready-board/").data
        self.assertEqual([x["number"] for x in board["preparing"]], [takeaway["number"]])
        self.auth(self.chef)
        self.assertEqual(self.client.get("/api/screens/kiosk/").status_code, 403)
