"""Reports & dashboards (Phase 8): the numbers match the sales, stock and books they come from,
access follows plan, role and branch, Excel files open, scheduled emails go out once a period."""
import datetime
import io
import zipfile
from decimal import Decimal as D
from xml.dom import minidom

from django.core import mail
from django.utils import timezone

from apps.accounts.tests import AccountsBase
from apps.hrm.services import local_now
from apps.users.models import User

from . import emails
from .models import ReportSchedule


class ReportsBase(AccountsBase):
    def setUp(self):
        super().setUp()
        self.opening(self.bun, 50, "10")          # 10 a bun
        self.opening(self.patty, 5000, "0.8")     # 150 g = 120
        self.opening(self.cheese, 1000, "1.2")    # 20 g = 24  -> 154 a burger
        self.day = local_now(self.restaurant).date()
        self.sell(1)
        self.sell(2, method="card")

    def report(self, key, user=None, code=200, **params):
        query = "&".join(f"{k}={v}" for k, v in {"from": self.day, "to": self.day, **params}.items())
        resp = self.api("get", f"/reports/{key}/?{query}", user=user)
        self.assertEqual(resp.status_code, code, getattr(resp, "data", resp))
        return resp.data

    @staticmethod
    def figure(rep, label):
        return next(s["value"] for s in rep["summary"] if s["label"] == label)


class SalesReportTests(ReportsBase):
    def test_sales_summary_matches_the_orders(self):
        rep = self.report("sales-summary")
        self.assertEqual(self.figure(rep, "Orders"), 2)
        self.assertEqual(D(self.figure(rep, "Net sales")), D("1102.50"))   # 1050 + 5% VAT
        self.assertEqual(D(self.figure(rep, "Average bill")), D("551.25"))
        daily = rep["tables"][0]
        self.assertEqual(D(daily["totals"]["gross"]), D("1050.00"))
        self.assertEqual(sum(D(r["net"]) for r in daily["rows"]), D("1102.50"))

    def test_items_with_recipe_cost(self):
        rep = self.report("sales-items")
        row = rep["tables"][0]["rows"][0]
        self.assertEqual((row["item"], row["qty"], D(row["sales"])), ("Burger (Single)", 3, D("1050.00")))
        self.assertEqual(D(row["cost"]), D("462.00"))
        self.assertEqual(row["food_cost"], 44.0)
        self.assertEqual(rep["tables"][1]["rows"][0]["category"], "Mains")

    def test_hours_payments_staff(self):
        hours = self.report("sales-hours")
        self.assertEqual(sum(D(r["net"]) for r in hours["tables"][0]["rows"]), D("1102.50"))
        pays = self.report("sales-payments")
        methods = {r["method"]: D(r["amount"]) for r in pays["tables"][0]["rows"]}
        self.assertEqual(methods, {"Cash": D("367.50"), "Card": D("735.00")})
        staff = self.report("sales-staff")
        self.assertEqual(D(staff["tables"][1]["rows"][0]["total"]), D("1102.50"))

    def test_food_cost_and_books(self):
        usage = self.report("inventory-usage")
        self.assertEqual(D(self.figure(usage, "Ingredients used in sales")), D("462.00"))
        self.assertEqual(self.figure(usage, "Food cost"), 44.0)
        value = self.report("inventory-value")
        self.assertEqual(D(self.figure(value, "Stock value")), D("5700.00") - D("462.00"))
        pl = self.report("profit-loss", user=self.accountant)
        self.assertEqual(D(self.figure(pl, "Sales")), D("1050.00"))
        self.assertEqual(D(self.figure(pl, "Gross profit")), D("588.00"))
        exp = self.report("expenses", user=self.accountant)
        self.assertEqual(D(self.figure(exp, "Total expenses")), D("462.00"))  # cost of food so far

    def test_dashboard(self):
        d = self.ok(self.api("get", "/reports/dashboard/?branch=all"))
        self.assertEqual(d["today"]["orders"], 2)
        self.assertEqual(D(str(d["today"]["net"])), D("1102.50"))
        self.assertEqual(d["top_items"][0]["qty"], 3)
        self.assertEqual(len(d["hourly"]["series"]), 2)
        self.assertEqual(len(d["trend"]["labels"]), 14)
        self.assertEqual([b["branch"] for b in d["branches"]], ["Main Branch", "Uptown"])


class AccessAndExportTests(ReportsBase):
    def test_roles_branches_and_plan(self):
        self.assertEqual(self.api("get", "/reports/sales-summary/", user=self.cashier).status_code, 403)
        listed = {x["key"] for x in self.ok(self.api("get", "/reports/", user=self.manager))["reports"]}
        self.assertIn("sales-items", listed)
        self.assertNotIn("branches", listed)
        self.report("branches", user=self.manager, code=403)
        # the manager always gets their own branch, whatever they ask for
        rep = self.report("sales-summary", user=self.manager, branch=self.branch2.id)
        self.assertEqual((rep["branch"], self.figure(rep, "Orders")), (self.branch.id, 2))
        rep = self.report("sales-summary", branch=self.branch2.id)
        self.assertEqual(self.figure(rep, "Orders"), 0)
        hr = User(username="hr1", role="hr", restaurant=self.restaurant, branch=None)
        hr.set_password("x-Pass-12345")
        hr.save()
        self.report("attendance", user=hr)
        self.report("sales-summary", user=hr, code=403)
        # a plan without reports: no reports, the dashboard still works
        sub = self.restaurant.subscription
        sub.plan = self.starter
        sub.save()
        owner = User.objects.get(pk=self.owner.pk)
        self.assertEqual(self.api("get", "/reports/sales-summary/", user=owner).status_code, 403)
        self.ok(self.api("get", "/reports/dashboard/", user=owner))

    def test_bad_input(self):
        self.assertEqual(self.api("get", "/reports/nope/").status_code, 404)
        self.assertEqual(self.api("get", "/reports/sales-summary/?from=2026-02-01&to=2026-01-01").status_code, 400)
        self.assertEqual(self.api("get", "/reports/sales-summary/?from=2024-01-01&to=2026-01-01").status_code, 400)
        self.assertEqual(self.api("get", "/reports/attendance/?month=13-2026").status_code, 400)

    def test_excel_file(self):
        resp = self.api("get", f"/reports/sales-items/?from={self.day}&to={self.day}&export=xlsx")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("spreadsheetml", resp["Content-Type"])
        z = zipfile.ZipFile(io.BytesIO(resp.content))
        for name in z.namelist():
            minidom.parseString(z.read(name))   # every part is valid XML
        book = z.read("xl/workbook.xml").decode()
        for sheet in ("Summary", "Items", "Categories"):
            self.assertIn(f'name="{sheet}"', book)
        items = z.read("xl/worksheets/sheet2.xml").decode()
        self.assertIn("Burger (Single)", items)
        self.assertIn("<v>1050.00</v>", items)


class ScheduleTests(ReportsBase):
    def test_schedule_send_now_and_due_once(self):
        bad = self.api("post", "/reports/schedules/", {"name": "x", "reports": ["nope"], "recipients": "a@b.co"})
        self.assertEqual(bad.status_code, 400)
        bad = self.api("post", "/reports/schedules/", {"name": "x", "reports": ["sales-summary"], "recipients": "not-mail"})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.api("post", "/reports/schedules/", {"name": "x", "reports": ["sales-summary"],
                                                                  "recipients": "a@b.co"}, user=self.manager).status_code, 403)
        s = self.ok(self.api("post", "/reports/schedules/", {
            "name": "Daily sales", "reports": ["sales-summary", "sales-items"], "frequency": "daily", "hour": 7,
            "recipients": "owner@example.com, chef@example.com"}), 201)
        self.assertEqual(s["recipients"], "owner@example.com\nchef@example.com")
        self.ok(self.api("post", f"/reports/schedules/{s['id']}/send-now/"))
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["owner@example.com", "chef@example.com"])
        self.assertEqual(len(msg.attachments), 2)
        self.assertIn("Sales summary", msg.alternatives[0][0])
        # due at 07:00 local, once per period
        sched = ReportSchedule.objects.get(pk=s["id"])
        from apps.hrm.services import tz_of

        tz = tz_of(self.restaurant)
        tomorrow = self.day + datetime.timedelta(days=1)
        early = datetime.datetime.combine(tomorrow, datetime.time(6, 30), tzinfo=tz)
        late = datetime.datetime.combine(tomorrow, datetime.time(7, 5), tzinfo=tz)
        self.assertEqual(emails.run_due(early), 0)
        self.assertEqual(emails.run_due(late), 1)
        self.assertEqual(emails.run_due(late + datetime.timedelta(hours=1)), 0)
        sched.refresh_from_db()
        self.assertEqual(sched.last_period_end, self.day)
        self.assertEqual(len(mail.outbox), 2)
        body = mail.outbox[1].alternatives[0][0]
        self.assertIn("1,102.50", body)   # yesterday (= the day of the sales) in the email

    def test_periods(self):
        s = ReportSchedule(frequency="weekly")
        wed = datetime.date(2026, 12, 23)
        self.assertEqual(s.period(wed), (datetime.date(2026, 12, 14), datetime.date(2026, 12, 20)))
        s.frequency = "monthly"
        self.assertEqual(s.period(datetime.date(2026, 3, 1)), (datetime.date(2026, 2, 1), datetime.date(2026, 2, 28)))


class MoreReportsTests(ReportsBase):
    """Purchases, bills, VAT, dues, wastage, the reports menu, and every report opening."""

    def test_purchase_reports(self):
        sup = self.supplier()
        grn = self.ok(self.api("post", "/goods-receipts/", {"supplier": sup["id"], "lines": [
            {"item": self.cheese.id, "quantity": "2", "unit": self.u["kg"].id, "unit_price": "900"}]},
            user=self.store, branch=self.branch), 201)
        self.ok(self.api("post", "/purchase-returns/", {"goods_receipt": grn["id"], "reason": "Mouldy", "lines": [
            {"item": self.cheese.id, "quantity": "500", "unit": self.u["g"].id, "unit_price": "0.9"}]}, user=self.store), 201)
        self.ok(self.api("post", "/supplier-payments/", {"supplier": sup["id"], "amount": "1000", "method": "bank",
                                                         "paid_on": str(self.day)}, user=self.manager), 201)
        s = self.report("purchase-summary")
        self.assertEqual([D(self.figure(s, k)) for k in ("Goods received", "Returned", "Net purchases", "Paid to suppliers")],
                         [D("1800.00"), D("450.00"), D("1350.00"), D("1000.00")])
        row = self.report("purchase-suppliers")["tables"][0]["rows"][0]
        self.assertEqual((row["supplier"], D(row["net"]), D(row["balance"])), ("Fresh Foods", D("1350.00"), D("350.00")))
        item = self.report("purchase-items")["tables"][0]["rows"][0]
        self.assertEqual((item["item"], D(item["qty"]), D(item["value"]), D(item["avg"])), ("Cheddar", D("1500"), D("1350.00"), D("0.9")))
        self.assertEqual(self.report("purchase-returns")["summary"][2]["value"], 25.0)
        dues = self.report("supplier-dues", user=self.accountant)
        self.assertEqual(D(self.figure(dues, "Owed to suppliers")), D("350.00"))
        self.assertEqual(D(dues["tables"][0]["rows"][0]["0–30 days"]), D("350.00"))
        self.report("supplier-dues", user=self.manager, code=403)

    def test_bills_tax_types_credit_wastage(self):
        bills = self.report("sales-bills")
        self.assertEqual(len(bills["tables"][0]["rows"]), 2)
        self.assertEqual(D(bills["tables"][0]["totals"]["total"]), D("1102.50"))
        tax = self.report("sales-tax", user=self.accountant)
        self.assertEqual(D(self.figure(tax, "VAT collected")), D("52.50"))
        types = self.report("sales-types")
        self.assertEqual(sum(D(r["net"]) for r in types["tables"][0]["rows"]), D("1102.50"))
        self.assertEqual(D(self.figure(self.report("sales-credit"), "Owed by customers")), D("0.00"))
        self.ok(self.api("post", "/inventory/adjust/", {"item": self.cheese.id, "type": "wastage", "quantity": "100",
                                                        "reason": "Spoiled"}, user=self.store), 201)
        w = self.report("inventory-wastage")
        self.assertEqual(D(self.figure(w, "Wastage")), D("120.00"))
        self.assertEqual(w["tables"][0]["rows"][0]["item"], "Cheddar")

    def test_menu_list_and_every_report_opens(self):
        me = self.ok(self.api("get", "/auth/me/"))
        keys = [x["key"] for x in me["reports"]]
        self.assertIn("purchase-suppliers", keys)
        self.assertTrue(all(x["label"] and x["group"] for x in me["reports"]))
        mgr = {x["key"] for x in self.ok(self.api("get", "/auth/me/", user=self.manager))["reports"]}
        self.assertNotIn("supplier-dues", mgr)
        self.assertEqual(self.ok(self.api("get", "/auth/me/", user=self.cashier))["reports"], [])
        for key in keys:
            with self.subTest(key=key):
                rep = self.report(key)
                self.assertTrue(rep["summary"])
                resp = self.api("get", f"/reports/{key}/?from={self.day}&to={self.day}&export=xlsx")
                self.assertEqual(resp.status_code, 200)
                zipfile.ZipFile(io.BytesIO(resp.content)).testzip()


class ChartDataTests(ReportsBase):
    def test_every_chart_has_a_value_per_label(self):
        for key in [x["key"] for x in self.ok(self.api("get", "/auth/me/"))["reports"]]:
            for c in self.report(key, **{"from": self.day - datetime.timedelta(days=6)})["charts"]:
                for s in c["series"]:
                    with self.subTest(report=key, chart=c["title"]):
                        self.assertEqual(len(s["values"]), len(c["labels"]))


class LanguageTests(ReportsBase):
    """Bangla / English: the person's choice, the shared dictionary, Excel and email in Bangla."""

    def test_dictionary_is_consistent(self):
        import json
        import re

        from .i18n import DICT_DIR

        data = json.loads((DICT_DIR / "bn.json").read_text(encoding="utf-8"))
        self.assertGreater(len(data["texts"]), 1500)
        for en, bn in data["patterns"].items():
            with self.subTest(pattern=en):
                self.assertEqual(sorted(re.findall(r"\{\d\}", en)), sorted(re.findall(r"\{\d\}", bn)))
        for en, bn in list(data["texts"].items()) + list(data["patterns"].items()):
            with self.subTest(text=en):
                self.assertFalse(re.search("[\u09e6-\u09ef]", bn), "use Latin digits")
                self.assertTrue(bn.strip())

    def test_translator_rules(self):
        from .i18n import translator

        tr = translator("bn")
        self.assertEqual(tr("Sales summary"), "বিক্রয়ের সারসংক্ষেপ")
        self.assertEqual(tr("  Sales summary "), "  বিক্রয়ের সারসংক্ষেপ ")          # spaces kept
        self.assertEqual(tr("Sales summary:"), "বিক্রয়ের সারসংক্ষেপ:")               # trailing mark
        self.assertEqual(tr("{0}% vs previous period".replace("{0}", "+5.0")), "আগের সময়ের তুলনায় +5.0%")
        self.assertEqual(tr("01 Dec 2026 – 21 Dec 2026"), "01 ডিসে 2026 – 21 ডিসে 2026")
        self.assertEqual(tr("Rent, Utilities (electricity, gas, water)"), "ভাড়া, ইউটিলিটি (বিদ্যুৎ, গ্যাস, পানি)")
        self.assertEqual(tr("Lemon Soda · Rent"), "Lemon Soda · ভাড়া")              # names stay as typed
        self.assertEqual(tr("1,234.50"), "1,234.50")
        self.assertEqual(translator("en")("Sales summary"), "Sales summary")

    def test_language_saved_on_the_profile(self):
        me = self.ok(self.api("get", "/auth/me/"))
        self.assertEqual(me["language"], "en")
        self.assertEqual(self.ok(self.api("patch", "/auth/me/", {"language": "bn"}))["language"], "bn")
        self.assertEqual(self.ok(self.api("get", "/auth/me/"))["language"], "bn")
        self.assertEqual(self.api("patch", "/auth/me/", {"language": "fr"}).status_code, 400)

    def test_excel_follows_the_language(self):
        def strings(lang):
            res = self.api("get", "/reports/sales-summary/", {"export": "xlsx", "lang": lang})
            self.assertEqual(res.status_code, 200)
            z = zipfile.ZipFile(io.BytesIO(res.content))
            return z.read("xl/workbook.xml").decode() + z.read("xl/sharedStrings.xml").decode() \
                if "xl/sharedStrings.xml" in z.namelist() else "".join(
                    z.read(n).decode() for n in z.namelist() if n.endswith(".xml"))

        self.assertIn("Sales summary", strings("en"))
        bn = strings("bn")
        self.assertIn("বিক্রয়ের সারসংক্ষেপ", bn)
        self.assertIn("সারসংক্ষেপ", bn)               # the Summary sheet
        # without ?lang the person's own language is used
        self.owner.language = "bn"
        self.owner.save(update_fields=["language"])
        res = self.api("get", "/reports/sales-summary/", {"export": "xlsx"})
        z = zipfile.ZipFile(io.BytesIO(res.content))
        self.assertIn("বিক্রয়ের সারসংক্ষেপ", "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xml")))
        # the screen data itself stays English (the browser translates it)
        self.assertEqual(self.report("sales-summary")["title"], "Sales summary")

    def test_bangla_email(self):
        s = self.ok(self.api("post", "/reports/schedules/", {
            "name": "Daily sales", "reports": ["sales-summary"], "recipients": "owner@example.com", "language": "bn"}), 201)
        self.assertEqual(s["language"], "bn")
        self.ok(self.api("post", f"/reports/schedules/{s['id']}/send-now/"))
        html = mail.outbox[-1].alternatives[0][0]
        self.assertIn("বিক্রয়ের সারসংক্ষেপ", html)
        self.assertIn("নিট বিক্রয়", html)
