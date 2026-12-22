import datetime
from decimal import Decimal

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import JournalEntry
from apps.crm.models import Coupon
from apps.orders.models import Order
from apps.orders.tests import OmsTestCase
from apps.store.models import BranchStore, DeliveryZone, OnlineStore, WebOrder
from apps.store.tests import ALL_DAY

from .engine import Unit, evaluate
from .models import Offer, OfferUse

D = Decimal


def unit(k, item, price, cat=1, name="x"):
    return Unit(k, item, cat, D(price), name)


class EngineTests(OmsTestCase):
    """The pure rules, without orders."""

    def offer(self, **kw):
        return Offer(id=kw.pop("id", 1), restaurant=self.restaurant, name=kw.pop("name", "Deal"), **kw)

    def test_buy_one_get_one_same_items(self):
        o = self.offer(kind="buy_get", buy_items=[1])
        burgers = [unit(i, 1, 200) for i in range(4)]
        self.assertEqual(evaluate([o], burgers[:1], D(200)), [])
        self.assertEqual(evaluate([o], burgers[:3], D(600))[0]["amount"], "200.00")
        self.assertEqual(evaluate([o], burgers, D(800))[0]["amount"], "400.00")
        o.repeat = False
        self.assertEqual(evaluate([o], burgers, D(800))[0]["amount"], "200.00")
        # the cheaper of each pair is free; half price instead of free
        o.repeat, o.get_percent = True, D(50)
        mixed = [unit(0, 1, 300), unit(1, 1, 200)]
        self.assertEqual(evaluate([o], mixed, D(500))[0]["amount"], "100.00")

    def test_buy_pizza_get_cheapest_drink_free(self):
        o = self.offer(kind="buy_get", buy_items=[2], get_categories=[9], repeat=False)
        basket = [unit(0, 2, 450), unit(1, 3, 50, cat=9), unit(2, 4, 80, cat=9)]
        line = evaluate([o], basket, D(580))[0]
        self.assertEqual(line["amount"], "50.00")
        self.assertEqual(evaluate([o], basket[1:], D(130)), [])  # no pizza, no free drink

    def test_combo_and_best_offer_wins_each_item(self):
        combo = self.offer(id=1, kind="combo", combo_items=[{"item": 1, "qty": 1}, {"item": 3, "qty": 1}],
                           combo_price=D("220"))
        bogo = self.offer(id=2, kind="buy_get", buy_items=[1])
        basket = [unit(0, 1, 200), unit(1, 3, 50)]
        self.assertEqual(evaluate([combo], basket, D(250))[0]["amount"], "30.00")
        two = [unit(0, 1, 200), unit(1, 1, 200), unit(2, 3, 50)]
        lines = evaluate([combo, bogo], two, D(450))
        self.assertEqual([(x["offer"], x["amount"]) for x in lines], [(2, "200.00")])  # burgers used once only
        combo.combo_price = D("260")  # dearer than the items: no deal
        self.assertEqual(evaluate([combo], basket, D(250)), [])

    def test_item_and_bill_offers(self):
        drinks = self.offer(id=1, kind="item", buy_categories=[9], discount_type="percent", value=D(10))
        basket = [unit(0, 1, 200), unit(1, 3, 50, cat=9), unit(2, 3, 50, cat=9)]
        self.assertEqual(evaluate([drinks], basket, D(300))[0]["amount"], "10.00")
        bill = self.offer(id=2, kind="bill", discount_type="flat", value=D(50), min_order=D(500))
        self.assertEqual(evaluate([bill], basket, D(300)), [])  # under the minimum
        delivery = self.offer(id=3, kind="bill", free_delivery=True, min_order=D(250))
        lines = evaluate([drinks, bill, delivery], basket, D(300), delivery_fee=D(60))
        self.assertEqual([(x["offer"], x["amount"], x["delivery"]) for x in lines],
                         [(1, "10.00", "0.00"), (3, "0.00", "60.00")])


class OfferOrderTests(OmsTestCase):
    def setUp(self):
        super().setUp()
        self.bogo = Offer.objects.create(restaurant=self.restaurant, name="Burger BOGO", badge="Buy 1 Get 1",
                                         kind="buy_get", buy_items=[self.burger.id])

    def two_burgers(self, **extra):
        return self.new_order(items=[{"menu_item": self.burger.id, "quantity": 2}, {"menu_item": self.cola.id}], **extra)

    def test_order_gets_offer_staff_can_take_it_off_and_it_counts(self):
        o = self.two_burgers()
        self.assertEqual(o["offer_discount"], "200.00")
        self.assertEqual(o["offer_lines"][0]["items"], ["2 × Burger"])
        # 450 - 200 = 250; VAT: burger 400*5%*250/450 + cola 50*15%*250/450 = 11.11 + 4.17; service 25
        self.assertEqual((o["discount_amount"], o["total"]), ("200.00", "290.28"))

        url = f"/api/orders/{o['id']}/offer/"
        self.assertEqual(self.client.post(url, {"offer": self.bogo.id}, format="json").status_code, 403)  # waiter
        self.auth(self.cashier)
        self.assertEqual(self.client.post(url, {"offer": self.bogo.id}, format="json").status_code, 400)  # no reason
        off = self.client.post(url, {"offer": self.bogo.id, "reason": "Guest asked"}, format="json").data
        self.assertEqual((off["offer_discount"], off["offers_off"][0]["by"]), ("0.00", "cash"))
        back = self.client.post(url, {"offer": self.bogo.id, "off": False}, format="json").data
        self.assertEqual(back["offer_discount"], "200.00")
        receipt = self.client.get(f"/api/orders/{o['id']}/receipt/").data
        self.assertIn("Offer: Buy 1 Get 1", receipt["text"])

        self.open_shift(self.cashier)
        done = self.client.post(f"/api/orders/{o['id']}/pay/", {"method": "cash", "amount": back["total"]},
                                format="json").data
        self.assertEqual(done["status"], "completed")
        use = OfferUse.objects.get()
        self.assertEqual((use.amount, use.sales), (D("200"), D("450")))
        self.bogo.refresh_from_db()
        self.assertEqual(self.bogo.used_count, 1)
        self.auth(self.owner)
        rep = self.client.get("/api/reports/sales-offers/").data
        self.assertEqual((rep["tables"][0]["rows"][0]["offer"], rep["tables"][0]["rows"][0]["discount"]),
                         ("Burger BOGO", D("200")))
        self.auth(self.cashier)
        entry = JournalEntry.objects.get(source_type="order", source_id=o["id"])
        self.assertEqual(sum(x.debit for x in entry.lines.all()), sum(x.credit for x in entry.lines.all()))

        # used up: the next bill has no offer; closed bills keep theirs
        Offer.objects.filter(pk=self.bogo.pk).update(max_uses=1)
        self.assertEqual(self.two_burgers(table=self.t2.id)["offer_discount"], "0.00")
        self.assertEqual(Order.objects.get(pk=o["id"]).offer_discount, D("200"))

    def test_when_where_and_who(self):
        today = timezone.localdate()
        Offer.objects.filter(pk=self.bogo.pk).update(weekdays=[(today.weekday() + 1) % 7])
        self.assertEqual(self.two_burgers()["offer_discount"], "0.00")
        Offer.objects.filter(pk=self.bogo.pk).update(weekdays=[], branches=[self.branch2.id])
        self.assertEqual(self.two_burgers(table=self.t2.id)["offer_discount"], "0.00")
        Offer.objects.filter(pk=self.bogo.pk).update(branches=[], channels=["web"])
        o = self.two_burgers(table=self.t2.id)
        self.assertEqual(o["offer_discount"], "0.00")
        Offer.objects.filter(pk=self.bogo.pk).update(channels=["pos"], ends_on=today - datetime.timedelta(days=1))
        self.auth(self.cashier)
        self.assertEqual(self.client.post(f"/api/orders/{o['id']}/add-items/", {"items": [{"menu_item": self.cola.id}]},
                                          format="json").data["offer_discount"], "0.00")
        Offer.objects.filter(pk=self.bogo.pk).update(ends_on=None, new_customers_only=True)
        self.assertEqual(self.client.get(f"/api/orders/{o['id']}/").data["offer_discount"], "0.00")  # unchanged till recalc
        Order.objects.filter(pk=o["id"]).update(customer_phone="01700000001")
        self.assertEqual(self.client.post(f"/api/orders/{o['id']}/add-items/", {"items": [{"menu_item": self.cola.id}]},
                                          format="json").data["offer_discount"], "200.00")  # a new customer

    def test_manage_offers(self):
        api = "/api/offers/"
        self.auth(self.cashier)
        self.assertEqual(self.client.get(api).status_code, 200)
        self.assertEqual(self.client.post(api, {"name": "x"}, format="json").status_code, 403)
        self.auth(self.manager)
        bad = self.client.post(api, {"name": "Combo", "kind": "combo", "combo_items": [{"item": self.burger.id}],
                                     "combo_price": "300"}, format="json")
        self.assertIn("combo_items", bad.data)
        other_rid, _ = self.create_restaurant("Other", plan=self.pro)
        from apps.menu.models import MenuItem
        foreign = MenuItem.objects.filter(restaurant_id=other_rid).first()
        if foreign:
            r = self.client.post(api, {"name": "X", "buy_items": [foreign.id]}, format="json")
            self.assertEqual(r.status_code, 400)
        self.auth(self.manager)
        r = self.client.post(api, {"name": "Meal deal", "kind": "combo", "channels": ["pos", "web"],
                                   "combo_items": [{"item": self.burger.id, "qty": 1}, {"item": self.cola.id, "qty": 1}],
                                   "combo_price": "220"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["summary"], "Combo for 220")
        self.assertEqual(self.client.post(api, {"name": "Bad", "kind": "item", "value": "0"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(api, {"name": "Bad", "channels": ["tv"]}, format="json").status_code, 400)
        self.assertEqual(self.client.get(api + "stats/").data, {})


@override_settings(DEBUG=True)
class OfferStoreTests(OmsTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        store = OnlineStore.for_restaurant(self.restaurant)
        store.is_enabled = True
        store.save()
        bs = BranchStore.for_branch(self.branch)
        bs.hours = ALL_DAY
        bs.save()
        self.zone = DeliveryZone.objects.create(restaurant=self.restaurant, branch=self.branch, name="Gulshan",
                                                fee=D("60"), eta_minutes=30)
        Offer.objects.create(restaurant=self.restaurant, name="BOGO", kind="buy_get", buy_items=[self.burger.id],
                             channels=["web"])
        Offer.objects.create(restaurant=self.restaurant, name="Free delivery", kind="bill", free_delivery=True,
                             min_order=D("300"))
        Coupon.objects.create(restaurant=self.restaurant, code="SAVE10", name="10 off", discount_type="flat",
                              value=D("10"))

    def test_quote_place_and_accept_match(self):
        api = f"/api/public/store/{self.restaurant.slug}"
        basket = {"branch": self.branch.id, "order_type": "delivery", "zone": self.zone.id, "items": [
            {"menu_item": self.burger.id, "quantity": 2}, {"menu_item": self.cola.id}]}
        q = self.client.post(api + "/quote/", basket, format="json").data
        self.assertEqual((q["subtotal"], q["discount"], q["delivery_discount"]), ("450.00", "200.00", "60.00"))
        self.assertEqual([x["name"] for x in q["offers"]], ["BOGO", "Free delivery"])
        bad = self.client.post(api + "/quote/", {**basket, "coupon": "NOPE"}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("coupon", bad.data)
        q = self.client.post(api + "/quote/", {**basket, "coupon": "save10"}, format="json").data
        self.assertEqual((q["discount"], q["coupon"]["amount"]), ("210.00", "10.00"))

        placed = self.client.post(api + "/orders/", {**basket, "coupon": "SAVE10", "name": "Rina", "phone": "01711000000",
                                                    "address": "House 5, Road 12, Gulshan 1", "payment": "cod"},
                                  format="json")
        self.assertEqual(placed.status_code, 201, placed.data)
        wo = WebOrder.objects.get(ref=placed.data["ref"])
        self.assertEqual((wo.total, wo.coupon_code), (D(q["total"]), "SAVE10"))
        self.auth(self.cashier)
        self.assertEqual(self.client.post(f"/api/web-orders/{wo.id}/accept/").status_code, 200)
        order = WebOrder.objects.get(pk=wo.pk).order
        self.assertEqual((order.total, order.offer_discount, order.coupon_discount, order.delivery_discount),
                         (wo.total, D("200"), D("10"), D("60")))
        track = self.client.get(f"{api}/orders/{wo.ref}/").data
        self.assertEqual(len(track["offers"]), 2)

    def test_order_site_and_website_show_offers(self):
        from apps.website.models import Website

        api = f"/api/public/store/{self.restaurant.slug}"
        bogo = Offer.objects.get(name="BOGO")
        Offer.objects.filter(pk=bogo.pk).update(badge="Buy 1 Get 1", featured=True, ends_on=timezone.localdate())
        info = self.client.get(api + "/").data
        o = next(x for x in info["offers"] if x["id"] == bogo.id)
        self.assertEqual((o["summary"], o["running"], o["add"]), ("Buy 1 get 1 free", True, [{"item": self.burger.id, "qty": 2}]))
        self.assertIsNotNone(o["ends_at"])
        menu = self.client.get(f"{api}/menu/?branch={self.branch.id}").data
        self.assertEqual(menu["ribbons"][str(self.burger.id)], "Buy 1 Get 1")

        self.restaurant.extra_modules = ["website"]
        self.restaurant.save()
        site = Website.for_restaurant(self.restaurant)
        site.is_published = True
        site.save()
        base = f"/site/{self.restaurant.slug}"
        home = self.client.get(base + "/").content.decode()
        self.assertIn("Today's offers", home)
        self.assertIn(f"/site/{self.restaurant.slug}/order/?offer={bogo.id}", home)
        self.assertIn('class="w-popup"', home)
        page = self.client.get(base + "/offers/").content.decode()
        self.assertIn("Buy 1 get 1 free", page)
        self.assertIn("data-ends=", page)
        self.assertIn('<em class="w-ribbon">Buy 1 Get 1</em>', self.client.get(base + "/menu/").content.decode())
        site.language = "bn"
        site.save()
        self.assertIn("1টি কিনলে 1টি ফ্রি", self.client.get(base + "/offers/").content.decode())
        Offer.objects.update(show_on_website=False)
        self.assertNotIn("/offers/", self.client.get(base + "/").content.decode().split("<main>")[0])
