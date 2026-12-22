"""TB2: the restaurant's online order site."""
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from apps.accounts.services import account
from apps.orders.models import Order, PosSettings
from apps.orders.tests import OmsTestCase

from . import services
from .models import BranchClosure, BranchStore, DeliveryZone, OnlineStore, WebOrder

ALL_DAY = [{"open": "00:00", "close": "00:00", "closed": False} for _ in range(7)]


@override_settings(DEBUG=True)  # the test payment gateway only runs in development
class OnlineStoreTests(OmsTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        PosSettings.objects.filter(restaurant=self.restaurant).update(service_charge_dine_in_only=True)
        self.store = OnlineStore.for_restaurant(self.restaurant)
        self.store.is_enabled = True
        self.store.pay_online = True
        self.store.save()
        bs = BranchStore.for_branch(self.branch)
        bs.hours = ALL_DAY
        bs.save()
        self.zone = DeliveryZone.objects.create(restaurant=self.restaurant, branch=self.branch, name="Gulshan",
                                                fee=Decimal("60"), eta_minutes=30)
        self.api = f"/api/public/store/{self.restaurant.slug}"

    def public(self, method, path="/", data=None):
        self.client.logout()
        self.client.credentials()
        fn = getattr(self.client, method)
        return fn(self.api + path, data, format="json") if data is not None else fn(self.api + path)

    def basket(self, **extra):
        return {"branch": self.branch.id, "order_type": "delivery", "zone": self.zone.id,
                "name": "Rina", "phone": "01711-000000", "address": "House 5, Road 12, Gulshan 1",
                "payment": "cod", "items": [
                    {"menu_item": self.burger.id, "quantity": 2, "modifiers": [self.cheese.id]},
                    {"menu_item": self.pizza.id, "variant": self.pizza_large.id}], **extra}

    # ------------------------------------------------------------------ public
    def test_info_menu_and_quote(self):
        info = self.public("get").data
        self.assertTrue(info["accepting"])
        self.assertEqual(info["restaurant"]["name"], "Bistro")
        main = next(b for b in info["branches"] if b["id"] == self.branch.id)
        self.assertTrue(main["open"] and main["delivery"] and main["takeaway"])
        self.assertEqual([z["name"] for z in main["zones"]], ["Gulshan"])
        second = next(b for b in info["branches"] if b["id"] == self.branch2.id)
        self.assertFalse(second["delivery"])  # no delivery areas there
        self.assertNotIn("sslcommerz_store_password", str(info))

        names = [i["name"] for c in self.public("get", f"/menu/?branch={self.branch.id}").data["menu"] for i in c["items"]]
        self.assertIn("Burger", names)
        q = self.public("post", "/quote/", self.basket()).data
        # 2 x (200 + 30) + 450 = 910; VAT 5% = 45.50; no service charge (dine-in only); delivery 60
        self.assertEqual((q["subtotal"], q["tax_amount"], q["service_charge_amount"], q["delivery_fee"], q["total"]),
                         ("910.00", "45.50", "0.00", "60.00", "1015.50"))
        self.assertEqual(self.client.get("/api/public/store/nope/").status_code, 404)
        self.assertEqual(self.client.get(f"/r/{self.restaurant.slug}/").status_code, 200)

    def test_cash_order_accepted_becomes_a_delivery_order(self):
        resp = self.public("post", "/orders/", self.basket(note="Ring twice"))
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertIsNone(resp.data["redirect_url"])
        wo = WebOrder.objects.get(ref=resp.data["ref"])
        self.assertEqual((wo.status, wo.total, wo.code), ("pending", Decimal("1015.50"), f"W-{1000 + wo.pk}"))
        self.assertEqual(self.public("get", f"/orders/{wo.ref}/").data["step"], "waiting")

        self.auth(self.cashier)
        self.assertEqual([o["id"] for o in self.client.get("/api/web-orders/", {"status": "pending"}).data["results"]],
                         [wo.id])
        self.assertEqual(self.client.post(f"/api/web-orders/{wo.id}/accept/").status_code, 200)
        order = Order.objects.get(source="web")
        self.assertEqual((order.order_type, order.customer_phone, order.delivery_fee, order.total, order.status),
                         ("delivery", "01711-000000", Decimal("60.00"), Decimal("1015.50"), "open"))
        self.assertIn("Ring twice", order.notes)
        self.assertTrue(all(i.kot_id for i in order.items.all()))
        track = self.public("get", f"/orders/{wo.ref}/").data
        self.assertEqual((track["step"], track["total"]), ("preparing", "1015.50"))
        self.assertIsNotNone(track["eta"])
        self.auth(self.cashier)
        self.assertEqual(self.client.post(f"/api/web-orders/{wo.id}/accept/").status_code, 400)  # already handled

        # the cashier takes the cash at the door: the fee goes to other income in the books
        self.open_shift(self.cashier)
        resp = self.client.post(f"/api/orders/{order.id}/pay/", {"method": "cash", "tendered": "1100"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        order.refresh_from_db()
        self.assertEqual(order.status, "completed")
        from apps.accounts.models import JournalLine

        fee = JournalLine.objects.filter(account=account(self.restaurant, "other_income"), memo="Delivery fee")
        self.assertEqual(sum(line.credit for line in fee), Decimal("60.00"))

    def test_online_payment_then_auto_accept(self):
        self.store.auto_accept = True
        self.store.save()
        resp = self.public("post", "/orders/", self.basket(payment="online"))
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertIn("/api/public/store-pay/test/", resp.data["redirect_url"])
        wo = WebOrder.objects.get(ref=resp.data["ref"])
        self.assertEqual(wo.status, "awaiting_payment")
        self.auth(self.cashier)
        self.assertEqual(self.client.get("/api/web-orders/").data["count"], 0)  # not shown before paying

        self.client.logout()
        self.assertEqual(self.client.get(f"/api/public/store-pay/test/{wo.tran_id}/").status_code, 200)
        back = self.client.post(f"/api/public/store-pay/return/{wo.tran_id}/success/")
        self.assertRedirects(back, f"/r/{self.restaurant.slug}/order/{wo.ref}/?payment=success",
                             fetch_redirect_response=False)
        wo.refresh_from_db()
        self.assertEqual((wo.status, wo.payment_status), ("accepted", "paid"))
        # ordered on the restaurant's website: the guest comes back to the website after paying
        resp = self.public("post", "/orders/", self.basket(payment="online", site=True, phone="01711-000001"))
        site_wo = WebOrder.objects.get(ref=resp.data["ref"])
        self.assertEqual(site_wo.back, f"/site/{self.restaurant.slug}/order/")
        back = self.client.post(f"/api/public/store-pay/return/{site_wo.tran_id}/cancel/")
        self.assertRedirects(back, f"/site/{self.restaurant.slug}/order/{site_wo.ref}/?payment=cancel",
                             fetch_redirect_response=False)
        order = wo.order
        self.assertEqual((order.payment_status, order.paid_amount, order.status), ("paid", Decimal("1015.50"), "open"))
        self.assertEqual(order.payments.get().method, "online")
        # still open to be cooked and handed over; the cashier closes it with nothing to pay
        self.open_shift(self.cashier)
        self.assertEqual(self.client.post(f"/api/orders/{order.id}/complete/", {}, format="json").data["status"], "completed")
        self.client.logout()
        self.client.credentials()
        # paying again changes nothing
        self.client.post(f"/api/public/store-pay/return/{wo.tran_id}/success/")
        self.assertEqual(Order.objects.filter(source="web").count(), 1)

    def test_cancelled_payment_and_rejecting_a_paid_order(self):
        resp = self.public("post", "/orders/", self.basket(payment="online"))
        wo = WebOrder.objects.get(ref=resp.data["ref"])
        self.client.post(f"/api/public/store-pay/return/{wo.tran_id}/cancel/")
        self.assertEqual(self.public("get", f"/orders/{wo.ref}/").data["step"], "cancelled")

        resp = self.public("post", "/orders/", self.basket(payment="online"))
        wo = WebOrder.objects.get(ref=resp.data["ref"])
        self.client.post(f"/api/public/store-pay/return/{wo.tran_id}/success/")
        self.auth(self.manager)
        self.client.post(f"/api/web-orders/{wo.id}/reject/", {"reason": "Rider not available"}, format="json")
        wo.refresh_from_db()
        self.assertEqual((wo.status, wo.payment_status), ("rejected", "refund_due"))
        self.assertEqual(self.public("get", f"/orders/{wo.ref}/").data["reject_reason"], "Rider not available")
        self.auth(self.cashier)
        self.assertEqual(self.client.post(f"/api/web-orders/{wo.id}/refunded/").status_code, 403)
        self.auth(self.manager)
        self.assertEqual(self.client.post(f"/api/web-orders/{wo.id}/refunded/").data["payment_status"], "refunded")

    def test_rules_refuse_bad_orders(self):
        cases = [
            (self.basket(zone=None), "zone"),
            (self.basket(address="x"), "address"),
            (self.basket(phone="12"), "phone"),
            (self.basket(name=""), "name"),
            (self.basket(items=[]), "items"),
            (self.basket(items=[{"menu_item": self.pizza.id}]), "items"),  # size not chosen
            (self.basket(branch=self.branch2.id, order_type="delivery"), "order_type"),
        ]
        for body, field in cases:
            resp = self.public("post", "/orders/", body)
            self.assertEqual(resp.status_code, 400, (field, resp.data))
        self.zone.min_order = Decimal("2000")
        self.zone.save()
        self.assertEqual(self.public("post", "/orders/", self.basket()).status_code, 400)
        self.zone.min_order = 0
        self.zone.save()
        self.store.pay_on_delivery = False
        self.store.save()
        self.assertEqual(self.public("post", "/orders/", self.basket()).status_code, 400)
        self.store.pay_on_delivery = True
        self.store.save()
        for _ in range(3):
            self.assertEqual(self.public("post", "/orders/", self.basket()).status_code, 201)
        self.assertEqual(self.public("post", "/orders/", self.basket()).status_code, 400)  # too many waiting
        self.store.is_enabled = False
        self.store.save()
        self.assertFalse(self.public("get").data["accepting"])
        self.assertEqual(self.public("post", "/orders/", self.basket(phone="01800000000")).status_code, 400)

    def test_opening_hours_holidays_and_pause(self):
        bs = BranchStore.for_branch(self.branch)
        bs.hours = [{"open": "18:00", "close": "02:00", "closed": False} for _ in range(7)]
        bs.hours[6] = {"open": "10:00", "close": "22:00", "closed": True}  # Sunday closed
        bs.save()
        tz = ZoneInfo(self.restaurant.timezone)

        def at(y, m, d, hh, mm=0):
            return services.branch_status(self.branch, bs, now=datetime(y, m, d, hh, mm, tzinfo=tz))

        # 2026-12-21 is a Monday
        self.assertTrue(at(2026, 12, 21, 19)["open"])
        self.assertTrue(at(2026, 12, 22, 1, 30)["open"])  # after midnight, still Monday's opening
        st = at(2026, 12, 21, 12)
        self.assertEqual((st["open"], st["next_open"]), (False, "18:00"))
        self.assertFalse(at(2026, 12, 27, 19)["open"])  # Sunday
        BranchClosure.objects.create(restaurant=self.restaurant, branch=self.branch, date="2026-12-23", reason="Repairs")
        st = at(2026, 12, 23, 19)
        self.assertEqual((st["open"], st["reason"]), (False, "Closed today: Repairs"))

        bs.hours = ALL_DAY
        bs.save()
        self.auth(self.cashier)
        self.client.post("/api/store/branch/", {"minutes": 30}, format="json")
        self.assertFalse(self.public("get").data["branches"][0]["open"])
        self.assertEqual(self.public("post", "/orders/", self.basket()).status_code, 400)
        self.auth(self.cashier)
        self.client.post("/api/store/branch/", {"minutes": 0}, format="json")
        self.assertTrue(self.public("get").data["branches"][0]["open"])

    def test_staff_settings_and_access(self):
        self.auth(self.owner)
        resp = self.client.patch("/api/store/settings/", {"tagline": "Best burgers", "brand_color": "#ff5500",
                                                           "sslcommerz_store_id": "bistro01",
                                                           "sslcommerz_store_password": "s3cret"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["sslcommerz_password_set"])
        self.assertNotIn("sslcommerz_store_password", resp.data)
        self.assertEqual(resp.data["gateway"], "SSLCommerz")
        self.client.patch("/api/store/settings/", {"tagline": "x", "sslcommerz_store_password": ""}, format="json")
        self.store.refresh_from_db()
        self.assertEqual(self.store.sslcommerz_store_password, "s3cret")  # empty keeps it
        self.assertEqual(self.client.patch("/api/store/settings/", {"brand_color": "red"}, format="json").status_code, 400)

        self.auth(self.manager)
        self.assertEqual(self.client.patch("/api/store/settings/", {"tagline": "y"}, format="json").status_code, 403)
        bad = self.client.patch("/api/store/branch/", {"hours": ALL_DAY[:3]}, format="json")
        self.assertEqual(bad.status_code, 400)
        ok = self.client.patch("/api/store/branch/", {"delivery": False}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        z = self.client.post("/api/store/zones/", {"name": "Banani", "fee": "80"}, format="json")
        self.assertEqual(z.status_code, 201, z.data)
        self.assertEqual(self.client.post("/api/store/zones/", {"name": "banani", "fee": "80"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/store/closures/", {"date": "2027-03-26", "reason": "Holiday"},
                                          format="json").status_code, 201)

        self.auth(self.make_user("mgr2", "manager", branch=self.branch2))  # other branch
        self.assertEqual(self.client.get("/api/store/zones/").data, [])
        self.auth(self.waiter)
        self.assertEqual(self.client.post("/api/store/zones/", {"name": "X", "fee": "1"}, format="json").status_code, 403)

    def test_old_unpaid_orders_expire(self):
        resp = self.public("post", "/orders/", self.basket(payment="online"))
        WebOrder.objects.filter(ref=resp.data["ref"]).update(created_at=timezone.now() - timedelta(hours=1))
        self.assertEqual(self.public("get", f"/orders/{resp.data['ref']}/").data["step"], "cancelled")
