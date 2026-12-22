"""CRM & loyalty tests. Exit criterion of Phase 6: a customer earns points at the POS and redeems
them on the next order."""
import datetime
from decimal import Decimal as D

from django.utils import timezone

from apps.accounts.models import JournalEntry
from apps.accounts.tests import AccountsBase
from apps.hrm.services import local_now
from apps.tables.models import Table
from apps.users.models import User

from . import services
from .models import Coupon, CrmSettings, Customer, Feedback, Message, PointsEntry, Tier

PHONE = "01711-000111"


class CrmBase(AccountsBase):
    def setUp(self):
        super().setUp()
        CrmSettings.objects.create(restaurant=self.restaurant, spend_per_point=D("100"), point_value=D("1"),
                                   min_redeem_points=50, max_redeem_percent=50)

    def attach(self, order, phone=PHONE, name="Rina"):
        return self.ok(self.api("post", f"/orders/{order['id']}/customer/", {"phone": phone, "name": name},
                                user=self.cashier))

    def pay(self, order):
        self.shift()
        fresh = self.ok(self.api("get", f"/orders/{order['id']}/", user=self.cashier))
        self.ok(self.api("post", f"/orders/{order['id']}/pay/", {"method": "cash", "amount": fresh["due_amount"]},
                         user=self.cashier))
        return self.ok(self.api("get", f"/orders/{order['id']}/", user=self.cashier))

    def customer(self, phone=PHONE):
        return Customer.objects.get(restaurant=self.restaurant, phone=phone.replace("-", ""))


class LoyaltyExitCriteriaTests(CrmBase):
    def test_earn_at_pos_and_redeem_on_next_order(self):
        # 1st visit: 20 burgers = 7,000 before VAT -> 70 points
        first = self.order(20)
        first = self.attach(first)
        self.assertEqual(first["customer_info"]["points"], 0)
        first = self.pay(first)
        self.assertEqual(first["status"], "completed")
        self.assertEqual(first["points_earned"], 70)
        c = self.customer()
        self.assertEqual((c.points, c.visits, c.total_spend, c.name), (70, 1, D("7350.00"), "Rina"))
        receipt = self.ok(self.api("get", f"/orders/{first['id']}/receipt/", user=self.cashier))["text"]
        self.assertIn("Points earned", receipt)
        self.assertIn("+70", receipt)

        # 2nd visit: the phone on the new order finds the customer; use 60 points
        second = self.order(1, customer_phone="01711000111")
        self.assertEqual(second["customer"], c.id)
        offers = self.ok(self.api("get", f"/orders/{second['id']}/offers/", user=self.cashier))
        self.assertEqual(offers["max_points"], 70)
        too_many = self.api("post", f"/orders/{second['id']}/redeem/", {"points": 80}, user=self.cashier)
        self.assertEqual(too_many.status_code, 400)
        second = self.ok(self.api("post", f"/orders/{second['id']}/redeem/", {"points": 60}, user=self.cashier))
        self.assertEqual((D(second["points_discount"]), D(second["discount_amount"])), (D("60"), D("60")))
        self.assertEqual(D(second["total"]), D("304.50"))  # (350 - 60) + 5% VAT
        self.assertEqual(self.customer().points, 70)  # taken only when the order completes
        second = self.pay(second)
        c = self.customer()
        self.assertEqual(c.points, 70 - 60 + 2)
        self.assertEqual(list(PointsEntry.objects.filter(customer=c).order_by("id").values_list("kind", "points")),
                         [("earn", 70), ("redeem", -60), ("earn", 2)])
        receipt = self.ok(self.api("get", f"/orders/{second['id']}/receipt/", user=self.cashier))["text"]
        self.assertIn("Loyalty points", receipt)
        # the books: points are part of the sales discount, the entry balances
        self.assertEqual(self.bal("sales_discounts"), D("-60"))  # contra-income: 60 debited
        entry = JournalEntry.objects.get(source_type="order", source_id=second["id"])
        lines = entry.lines.all()
        self.assertEqual(sum(x.debit for x in lines), sum(x.credit for x in lines))

    def test_points_are_not_spent_when_order_is_cancelled(self):
        self.pay(self.attach(self.order(20)))
        o = self.attach(self.order(1))
        self.ok(self.api("post", f"/orders/{o['id']}/redeem/", {"points": 50}, user=self.cashier))
        self.ok(self.api("post", f"/orders/{o['id']}/cancel/", {"reason": "left"}, user=self.manager))
        self.assertEqual(self.customer().points, 70)

    def test_tiers_multiply_points(self):
        self.ok(self.api("post", "/crm/tiers/", {"name": "Silver", "min_spend": "0"}), 201)
        self.ok(self.api("post", "/crm/tiers/", {"name": "Gold", "min_spend": "5000", "earn_multiplier": "2"}), 201)
        self.pay(self.attach(self.order(20)))  # 7,350 spent -> Gold
        c = self.customer()
        self.assertEqual((c.tier.name, c.points), ("Gold", 70))
        self.pay(self.attach(self.order(2)))  # 700 -> 7 points x 2
        self.assertEqual(self.customer().points, 84)


class CouponTests(CrmBase):
    def test_coupon_rules(self):
        self.ok(self.api("post", "/crm/coupons/", {"code": "save 10", "name": "10% off", "discount_type": "percent",
                                                   "value": "10", "max_discount": "50", "min_order": "300",
                                                   "max_uses_per_customer": 1}), 201)
        o = self.order(1)
        no_customer = self.api("post", f"/orders/{o['id']}/coupon/", {"code": "SAVE10"}, user=self.cashier)
        self.assertEqual(no_customer.status_code, 400)
        self.attach(o)
        o = self.ok(self.api("post", f"/orders/{o['id']}/coupon/", {"code": "save10"}, user=self.cashier))
        self.assertEqual((o["coupon_code"], D(o["coupon_discount"])), ("SAVE10", D("35")))
        # the cashier's own 10% still fits their limit: coupons do not count against it
        o = self.ok(self.api("post", f"/orders/{o['id']}/discount/", {"discount_type": "percent", "value": "10"},
                             user=self.cashier))
        self.assertEqual(D(o["discount_amount"]), D("70"))
        o = self.pay(o)
        self.assertEqual(Coupon.objects.get(code="SAVE10").used_count, 1)
        again = self.attach(self.order(1))
        self.assertEqual(self.api("post", f"/orders/{again['id']}/coupon/", {"code": "SAVE10"},
                                  user=self.cashier).status_code, 400)
        small = self.ok(self.api("post", "/crm/coupons/", {"code": "BIG", "name": "Big", "discount_type": "flat",
                                                           "value": "100", "min_order": "1000"}), 201)
        self.assertEqual(self.api("post", f"/orders/{again['id']}/coupon/", {"code": "BIG"},
                                  user=self.cashier).status_code, 400)
        self.assertEqual(self.api("delete", f"/crm/coupons/{small['id']}/").status_code, 204)

    def test_offers_by_weekday(self):
        today = local_now(self.restaurant).weekday()
        self.ok(self.api("post", "/crm/coupons/", {"code": "", "name": "Today deal", "discount_type": "flat",
                                                   "value": "50", "weekdays": [today]}), 201)
        self.ok(self.api("post", "/crm/coupons/", {"code": "", "name": "Tomorrow deal", "discount_type": "flat",
                                                   "value": "80", "weekdays": [(today + 1) % 7]}), 201)
        o = self.order(1)
        offers = self.ok(self.api("get", f"/orders/{o['id']}/offers/", user=self.cashier))["offers"]
        self.assertEqual([x["name"] for x in offers], ["Today deal"])
        o = self.ok(self.api("post", f"/orders/{o['id']}/coupon/", {"offer": offers[0]["id"]}, user=self.cashier))
        self.assertEqual(D(o["coupon_discount"]), D("50"))
        o = self.ok(self.api("post", f"/orders/{o['id']}/coupon/", {}, user=self.cashier))
        self.assertIsNone(o["coupon"])

    def test_cashier_and_manager_limits(self):
        self.assertEqual(self.api("post", "/crm/coupons/", {"code": "X", "name": "x", "value": "5"},
                                  user=self.cashier).status_code, 403)
        made = self.ok(self.api("post", "/crm/coupons/", {"code": "MGR", "name": "Branch deal", "value": "5",
                                                          "branch": self.branch2.id}, user=self.manager), 201)
        self.assertEqual(made["branch"], self.branch.id)
        cust = self.ok(self.api("post", "/crm/customers/", {"phone": "01800 123456", "name": "Walk-in"},
                                user=self.cashier), 201)
        self.assertEqual(cust["phone"], "01800123456")
        self.ok(self.api("get", "/crm/customers/lookup/?phone=01800-123456", user=self.cashier))
        self.assertEqual(self.api("post", f"/crm/customers/{cust['id']}/adjust-points/", {"points": 10, "note": "x"},
                                  user=self.cashier).status_code, 403)
        self.ok(self.api("post", f"/crm/customers/{cust['id']}/adjust-points/", {"points": 10, "note": "Welcome"}))
        self.assertEqual(self.api("post", "/crm/customers/", {"phone": "01800123456"}, user=self.cashier).status_code, 400)

    def test_without_crm_module(self):
        plan = self.restaurant.subscription.plan
        plan.modules = ["oms", "inventory", "accounts"]
        plan.save()
        owner = User.objects.get(pk=self.owner.pk)
        self.assertEqual(self.api("get", "/crm/customers/", user=owner).status_code, 403)
        o = self.order(1, user=User.objects.get(pk=self.cashier.pk), customer_phone=PHONE)
        self.assertIsNone(o["customer"])
        self.assertEqual(self.api("post", f"/orders/{o['id']}/customer/", {"phone": PHONE},
                                  user=User.objects.get(pk=self.cashier.pk)).status_code, 400)
        self.pay(o)
        self.assertFalse(Customer.objects.exists())


class FeedbackCampaignReservationTests(CrmBase):
    def test_feedback_link(self):
        o = self.pay(self.attach(self.order(1)))
        self.assertTrue(o["feedback_url"].endswith("/"))
        token = Feedback.objects.get(order_id=o["id"]).token
        receipt = self.ok(self.api("get", f"/orders/{o['id']}/receipt/", user=self.cashier))["text"]
        self.assertIn(token, receipt)
        self.logout()
        page = self.client.get(f"/api/public/feedback/{token}/")
        self.assertEqual((page.status_code, page.data["submitted"]), (200, False))
        self.assertEqual(self.client.post(f"/api/public/feedback/{token}/", {"rating": 6}, format="json").status_code, 400)
        self.assertEqual(self.client.post(f"/api/public/feedback/{token}/", {"rating": 4, "comment": "Tasty"},
                                          format="json").status_code, 200)
        self.assertEqual(self.client.post(f"/api/public/feedback/{token}/", {"rating": 1}, format="json").status_code, 400)
        self.assertEqual(self.client.get("/api/public/feedback/nope/").status_code, 404)
        summary = self.ok(self.api("get", "/crm/feedback/summary/?branch=all"))
        self.assertEqual((summary["count"], summary["average"], summary["stars"]["4"]), (1, 4.0, 1))
        CrmSettings.objects.filter(restaurant=self.restaurant).update(feedback_enabled=False)
        o2 = self.pay(self.attach(self.order(1)))
        self.assertIsNone(o2["feedback_url"])

    def test_campaign_and_birthday(self):
        a = services.get_or_create_customer(self.restaurant, "01711000001", "Asif")
        services.get_or_create_customer(self.restaurant, "01711000002", "Bela")
        Customer.objects.filter(pk=a.pk).update(marketing_opt_in=False)
        coupon = self.ok(self.api("post", "/crm/coupons/", {"code": "COMEBACK", "name": "Come back", "value": "15"}), 201)
        camp = self.ok(self.api("post", "/crm/campaigns/", {"name": "We miss you", "audience": "all",
                                                            "message": "Hi {name}, use {code} for 15% off at {restaurant}",
                                                            "coupon": coupon["id"]}), 201)
        prev = self.ok(self.api("get", f"/crm/campaigns/{camp['id']}/preview/"))
        self.assertEqual(prev["recipients"], 1)
        self.assertIn("Hi Bela, use COMEBACK", prev["samples"][0]["text"])
        sent = self.ok(self.api("post", f"/crm/campaigns/{camp['id']}/send/", {}))
        self.assertEqual((sent["status"], sent["recipients"]), ("sent", 1))
        self.assertEqual(self.api("post", f"/crm/campaigns/{camp['id']}/send/", {}).status_code, 400)
        later = self.ok(self.api("post", "/crm/campaigns/", {"name": "Later", "message": "Hello"}), 201)
        soon = timezone.now() + datetime.timedelta(minutes=5)
        self.assertEqual(self.ok(self.api("post", f"/crm/campaigns/{later['id']}/send/",
                                          {"scheduled_at": soon.isoformat()}))["status"], "scheduled")
        self.assertEqual(services.run_jobs(self.restaurant)["campaigns"], 0)
        self.assertEqual(services.run_jobs(self.restaurant, now=soon + datetime.timedelta(minutes=1))["campaigns"], 1)
        # birthday coupon, once a year
        CrmSettings.objects.filter(restaurant=self.restaurant).update(birthday_offer=True)
        today = local_now(self.restaurant).date()
        Customer.objects.filter(phone="01711000002").update(birthday=today.replace(year=1995))
        self.assertEqual(services.birthday_offers(self.restaurant), 1)
        self.assertEqual(services.birthday_offers(self.restaurant), 0)
        bday = Coupon.objects.get(customer__phone="01711000002")
        self.assertEqual((bday.max_uses, bday.value), (1, D("10")))
        self.assertTrue(Message.objects.filter(kind="birthday", body__contains=bday.code).exists())

    def test_reservations(self):
        t1 = Table.objects.create(restaurant=self.restaurant, branch=self.branch, name="R1", capacity=4)
        t2 = Table.objects.create(restaurant=self.restaurant, branch=self.branch, name="R2", capacity=4)
        at = timezone.now() + datetime.timedelta(hours=2)
        res = self.ok(self.api("post", "/crm/reservations/", {"name": "Karim", "phone": "01999-000000", "party_size": 4,
                                                              "starts_at": at.isoformat(), "table": t1.id},
                               user=self.cashier), 201)
        self.assertEqual(res["branch"], self.branch.id)
        self.assertIsNotNone(res["customer"])
        clash = self.api("post", "/crm/reservations/", {"name": "Nila", "phone": "01999000001", "party_size": 2,
                                                        "starts_at": (at + datetime.timedelta(minutes=30)).isoformat(),
                                                        "table": t1.id}, user=self.cashier)
        self.assertEqual(clash.status_code, 400)
        self.ok(self.api("post", "/crm/reservations/", {"name": "Nila", "phone": "01999000001", "party_size": 2,
                                                        "starts_at": (at + datetime.timedelta(minutes=30)).isoformat(),
                                                        "table": t2.id}, user=self.cashier), 201)
        self.assertEqual(self.api("post", "/crm/reservations/", {"name": "Old", "phone": "01999000002",
                                                                 "starts_at": "2020-01-01T10:00:00Z"},
                                  user=self.cashier).status_code, 400)
        day = timezone.localtime(at, services.tz_of(self.restaurant)).date()
        listed = self.ok(self.api("get", f"/crm/reservations/?date={day}", user=self.cashier))["results"]
        self.assertEqual(len(listed), 2)
        self.assertEqual(services.reservation_reminders(self.restaurant), 2)  # within the 3-hour window
        self.assertEqual(services.reservation_reminders(self.restaurant), 0)
        self.ok(self.api("post", f"/crm/reservations/{res['id']}/status/", {"status": "seated"}, user=self.cashier))
        done = self.ok(self.api("post", f"/crm/reservations/{res['id']}/status/", {"status": "completed"},
                                user=self.cashier))
        self.assertEqual(done["status"], "completed")
        self.assertEqual(self.api("post", f"/crm/reservations/{res['id']}/status/", {"status": "seated"},
                                  user=self.cashier).status_code, 400)

    def test_customer_history_and_overview(self):
        self.pay(self.attach(self.order(3)))
        c = self.customer()
        h = self.ok(self.api("get", f"/crm/customers/{c.id}/history/"))
        self.assertEqual(h["favourites"][0]["quantity"], 3)
        self.assertEqual(len(h["orders"]), 1)
        ov = self.ok(self.api("get", "/crm/overview/"))
        self.assertEqual((ov["customers"], ov["orders_with_customer"]), (1, 1))
        self.assertEqual(Tier.objects.count(), 0)
