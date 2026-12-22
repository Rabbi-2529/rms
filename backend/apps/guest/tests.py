"""Guests ordering from the table QR code."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.utils import timezone

from apps.orders.models import Order, OrderItem, PosSettings
from apps.orders.tests import OmsTestCase
from apps.subscriptions.models import Subscription
from apps.tables.models import Table

from .models import GuestOrder, TableCall


class GuestOrderingTests(OmsTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()  # rate limits
        self.url = f"/api/public/table/{self.t1.qr_token}"

    def guest(self, method, path="/", data=None):
        self.client.logout()
        self.client.credentials()
        fn = getattr(self.client, method)
        return fn(self.url + path, data, format="json") if data is not None else fn(self.url + path)

    def basket(self):
        return {"name": "Rina", "note": "Window seat", "items": [
            {"menu_item": self.burger.id, "quantity": 2, "modifiers": [self.cheese.id], "notes": "no onion"},
            {"menu_item": self.pizza.id, "variant": self.pizza_large.id},
        ]}

    def test_menu_and_table_info_without_sign_in(self):
        resp = self.guest("get")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["table"]["name"], "T1")
        self.assertEqual(resp.data["mode"], "order")
        names = [i["name"] for c in resp.data["menu"] for i in c["items"]]
        self.assertIn("Burger", names)
        self.assertEqual(self.client.get("/api/public/table/nope/").status_code, 404)
        self.t1.is_active = False
        self.t1.save()
        self.assertEqual(self.guest("get").status_code, 404)

    def test_order_waits_for_staff_then_goes_to_kitchen(self):
        resp = self.guest("post", "/orders/", self.basket())
        self.assertEqual(resp.status_code, 201, resp.data)
        ref = resp.data["ref"]
        go = GuestOrder.objects.get(ref=ref)
        self.assertEqual((go.status, go.estimated_total), ("pending", Decimal("910.00")))  # 2 x 230 + 450
        self.assertFalse(Order.objects.filter(table=self.t1).exists())

        self.auth(self.waiter)
        pending = self.client.get("/api/guest-orders/", {"status": "pending"}).data["results"]
        self.assertEqual([g["id"] for g in pending], [go.id])
        resp = self.client.post(f"/api/guest-orders/{go.id}/accept/")
        self.assertEqual(resp.status_code, 200, resp.data)
        order = Order.objects.get(table=self.t1)
        self.assertEqual((order.source, order.customer_name), ("qr", "Rina"))
        items = list(order.items.order_by("id"))
        self.assertEqual(len(items), 2)
        self.assertTrue(all(i.kitchen_status == "new" and i.kot_id for i in items))
        self.assertEqual(items[0].notes, "no onion")
        # accepting twice is refused
        self.assertEqual(self.client.post(f"/api/guest-orders/{go.id}/accept/").status_code, 400)

        status = self.guest("get", f"/orders/?refs={ref}").data
        self.assertEqual(status["orders"][0]["status"], "accepted")
        self.assertEqual([line["state"] for line in status["orders"][0]["lines"]], ["received", "received"])

    def test_second_order_joins_the_open_bill_and_only_new_items_go_to_kitchen(self):
        staff_order = self.new_order()  # waiter's order on T1, items not sent yet
        self.guest("post", "/orders/", {"items": [{"menu_item": self.cola.id}]})
        go = GuestOrder.objects.get()
        self.auth(self.waiter)
        self.client.post(f"/api/guest-orders/{go.id}/accept/")
        order = Order.objects.get(pk=staff_order["id"])
        self.assertEqual(order.items.count(), 3)
        self.assertEqual(order.items.filter(kitchen_status="pending").count(), 2)  # the waiter's own lines wait
        self.assertEqual(order.items.get(kitchen_status="new").name, "Cola")

    def test_reject_with_reason_and_auto_send(self):
        self.guest("post", "/orders/", self.basket())
        go = GuestOrder.objects.get()
        self.auth(self.cashier)
        self.client.post(f"/api/guest-orders/{go.id}/reject/", {"reason": "Pizza is finished"}, format="json")
        status = self.guest("get", f"/orders/?refs={go.ref}").data["orders"][0]
        self.assertEqual((status["status"], status["reason"]), ("rejected", "Pizza is finished"))

        PosSettings.objects.filter(restaurant=self.restaurant).update(qr_auto_send=True)
        resp = self.guest("post", "/orders/", self.basket())
        self.assertEqual(resp.data["status"], "accepted")
        self.assertEqual(OrderItem.objects.filter(order__table=self.t1, kitchen_status="new").count(), 2)

    def test_bad_baskets_are_refused(self):
        other_id, _ = self.create_restaurant("Other", plan=self.pro)
        from apps.menu.models import MenuCategory, MenuItem

        cat = MenuCategory.objects.create(restaurant_id=other_id, name="X")
        foreign = MenuItem.objects.create(restaurant_id=other_id, category=cat, name="Foreign", price=1)
        for items in ([], [{"menu_item": foreign.id}], [{"menu_item": self.pizza.id}],  # pizza needs a size
                      [{"menu_item": self.burger.id, "quantity": 50}], "nope"):
            resp = self.guest("post", "/orders/", {"items": items})
            self.assertEqual(resp.status_code, 400, (items, resp.data))
        self.burger.is_active = False
        self.burger.save()
        self.assertEqual(self.guest("post", "/orders/", {"items": [{"menu_item": self.burger.id}]}).status_code, 400)
        self.assertFalse(GuestOrder.objects.exists())

    def test_modes_spam_limit_and_expired_plan(self):
        for _ in range(5):
            self.assertEqual(self.guest("post", "/orders/", {"items": [{"menu_item": self.cola.id}]}).status_code, 201)
        self.assertEqual(self.guest("post", "/orders/", {"items": [{"menu_item": self.cola.id}]}).status_code, 400)
        GuestOrder.objects.all().delete()

        PosSettings.objects.filter(restaurant=self.restaurant).update(qr_mode="menu")
        self.assertEqual(self.guest("get").data["mode"], "menu")
        self.assertEqual(self.guest("post", "/orders/", {"items": [{"menu_item": self.cola.id}]}).status_code, 400)
        PosSettings.objects.filter(restaurant=self.restaurant).update(qr_mode="off")
        info = self.guest("get").data
        self.assertEqual((info["mode"], info["menu"], info["waiter_calls"]), ("off", [], False))

        PosSettings.objects.filter(restaurant=self.restaurant).update(qr_mode="order")
        sub = Subscription.objects.get(restaurant=self.restaurant)
        sub.status = Subscription.Status.EXPIRED
        sub.current_period_end = timezone.now() - timedelta(days=60)
        sub.save()
        self.assertEqual(self.guest("get").data["mode"], "menu")

    def test_call_waiter_and_bill(self):
        resp = self.guest("post", "/call/", {"kind": "waiter"})
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(self.guest("post", "/call/", {"kind": "waiter"}).data["already"], True)
        self.guest("post", "/call/", {"kind": "bill"})
        self.assertEqual(sorted(self.guest("get", "/orders/").data["open_calls"]), ["bill", "waiter"])
        self.assertEqual(self.guest("post", "/call/", {"kind": "dance"}).status_code, 400)
        call = TableCall.objects.get(kind="waiter")
        self.auth(self.waiter)
        self.assertEqual(self.client.post(f"/api/table-calls/{call.id}/done/").data["status"], "done")
        self.assertEqual(self.guest("get", "/orders/").data["open_calls"], ["bill"])

    def test_staff_only_see_their_branch_and_others_cannot_act(self):
        t_b2 = Table.objects.create(restaurant=self.restaurant, branch=self.branch2, name="X1")
        self.client.post(f"/api/public/table/{t_b2.qr_token}/orders/", {"items": [{"menu_item": self.cola.id}]},
                         format="json")
        go = GuestOrder.objects.get()
        self.auth(self.waiter)  # main branch
        self.assertEqual(self.client.get("/api/guest-orders/").data["count"], 0)
        self.assertEqual(self.client.post(f"/api/guest-orders/{go.id}/accept/").status_code, 404)
        self.auth(self.chef)
        self.assertEqual(self.client.get("/api/guest-orders/").status_code, 403)
        self.auth(self.cashier2)
        self.assertEqual(self.client.post(f"/api/guest-orders/{go.id}/accept/").status_code, 200)

    def test_table_qr_codes_and_new_link(self):
        self.auth(self.manager)
        data = self.client.get("/api/tables/qr-codes/").data
        self.assertEqual({t["name"] for t in data["tables"]}, {"T1", "T2"})
        self.assertTrue(data["tables"][0]["svg"].startswith("<svg"))
        self.assertIn(f"/app/t/{self.t1.qr_token}/", self.client.get(f"/api/tables/{self.t1.id}/").data["qr_url"])
        old = self.t1.qr_token
        self.client.post(f"/api/tables/{self.t1.id}/new-qr/")
        self.t1.refresh_from_db()
        self.assertNotEqual(self.t1.qr_token, old)
        self.assertEqual(self.client.get(f"/api/public/table/{old}/").status_code, 404)
        self.auth(self.waiter)
        self.assertEqual(self.client.post(f"/api/tables/{self.t1.id}/new-qr/").status_code, 403)
        self.assertEqual(self.client.get("/app/t/abc/").status_code, 200)  # the guest page itself
