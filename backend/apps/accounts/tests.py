from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.testing import PASSWORD
from apps.inventory.models import BranchStock
from apps.inventory.tests import InventoryBase
from apps.orders.models import Order, PosSettings
from apps.users.models import User

from .chart import ensure_chart
from .models import Account, JournalEntry, JournalLine

D = Decimal


class AccountsBase(InventoryBase):
    def setUp(self):
        super().setUp()
        self.accountant = User(username="acct", role="accountant", restaurant=self.restaurant, branch=None)
        self.accountant.set_password(PASSWORD)
        self.accountant.save()
        PosSettings.objects.update_or_create(restaurant=self.restaurant, defaults={"default_tax_rate": D("5")})
        self.ok(self.api("post", "/inventory/recipes/set/", {"menu_item": self.burger.id, "lines": [
            {"stock_item": self.bun.id, "quantity": "1"},
            {"stock_item": self.patty.id, "quantity": "150"},
            {"stock_item": self.cheese.id, "quantity": "20"},
        ]}))
        self.single = self.burger.variants.get(name="Single")
        self.today = timezone.localdate()

    def acc(self, key):
        ensure_chart(self.restaurant)
        return Account.objects.get(restaurant=self.restaurant, system_key=key)

    def bal(self, key, branch=None):
        """Natural balance of a system account (assets/expenses: debit; others: credit)."""
        acc = self.acc(key)
        lines = JournalLine.objects.filter(account=acc)
        if branch is not None:
            lines = lines.filter(entry__branch=branch)
        dr = sum((l.debit for l in lines), D("0"))
        cr = sum((l.credit for l in lines), D("0"))
        return dr - cr if acc.debit_normal else cr - dr

    def shift(self, user=None, branch=None):
        self.auth(user or self.cashier)
        current = self.client.get("/api/shifts/current/").data["shift"]
        if current:
            return current["id"]
        return self.ok(self.client.post("/api/shifts/open/", {"opening_cash": "0"}, format="json"), 201)["id"]

    def order(self, qty=1, user=None, **extra):
        self.auth(user or self.cashier)
        return self.ok(self.client.post("/api/orders/", {"order_type": "takeaway", **extra, "items": [
            {"menu_item": self.burger.id, "variant": self.single.id, "quantity": qty}]}, format="json"), 201)

    def sell(self, qty=1, method="cash", user=None):
        order = self.order(qty, user=user)
        self.shift(user)
        self.ok(self.client.post(f"/api/orders/{order['id']}/pay/", {"method": method, "amount": order["total"]},
                                 format="json"))
        return order

    def tb(self, user=None, **params):
        query = "&".join(f"{k}={v}" for k, v in params.items())
        return self.ok(self.api("get", f"/accounts/reports/trial-balance/?{query}", user=user or self.accountant))


class ExitCriteriaTests(AccountsBase):
    """Phase 4 exit criteria: one day's sales + purchases produce a correct, balanced trial balance."""

    def test_one_day_of_business(self):
        # Opening stock
        self.opening(self.bun, 50, "10")          # 500
        self.opening(self.patty, 5000, "0.8")     # 4000
        self.opening(self.cheese, 1000, "1.2")    # 1200
        # Purchase on credit, then part payment by bank
        sup = self.supplier()
        grn = self.ok(self.api("post", "/goods-receipts/", {"supplier": sup["id"], "lines": [
            {"item": self.cheese.id, "quantity": "1", "unit": self.u["kg"].id, "unit_price": "1200"}]},
            user=self.store, branch=self.branch), 201)
        self.ok(self.api("post", "/supplier-payments/", {"supplier": sup["id"], "amount": "700", "method": "bank",
                                                         "paid_on": str(self.today)}, user=self.manager), 201)
        # Two sales: 2 burgers cash, 1 burger card. Burger 350 + 5% VAT
        cash_order = self.sell(2)
        card_order = self.sell(1, method="card")
        self.assertEqual((cash_order["total"], card_order["total"]), ("735.00", "367.50"))
        # Close the shift 5 short
        shift_id = self.shift()
        self.ok(self.client.post(f"/api/shifts/{shift_id}/close/", {"closing_cash": "730"}, format="json"))

        tb = self.tb()
        self.assertTrue(tb["balanced"], tb)
        self.assertEqual(tb["total_debit"], tb["total_credit"])
        self.assertEqual(self.bal("sales"), D("1050.00"))
        self.assertEqual(self.bal("vat_output"), D("52.50"))
        self.assertEqual(self.bal("cash"), D("730.00"))
        self.assertEqual(self.bal("card_clearing"), D("367.50"))
        self.assertEqual(self.bal("cash_short_over"), D("5.00"))
        self.assertEqual(self.bal("payable"), D("500.00"))
        self.assertEqual(self.bal("bank"), D("-700.00"))
        # 3 burgers: 3 buns x10 + 450 g beef x0.8 + 60 g cheese at the re-averaged cost (1.2)
        self.assertEqual(self.bal("cogs"), D("30") + D("360") + D("72"))
        # Inventory account = value of the stock on hand
        stock_value = sum((s.quantity * s.avg_cost for s in BranchStock.objects.filter(branch=self.branch)), D("0"))
        self.assertEqual(self.bal("inventory"), stock_value.quantize(D("0.01")))
        self.assertEqual(self.bal("opening_equity"), D("5700.00"))

        pl = self.ok(self.api("get", "/accounts/reports/profit-loss/", user=self.accountant))
        self.assertEqual(pl["sales"], "1050.00")
        self.assertEqual(pl["cost_of_sales"], "462.00")
        self.assertEqual(pl["net_profit"], "583.00")   # 1050 - 462 - 5 short
        self.assertEqual(pl["food_cost_percent"], "44.00")
        bs = self.ok(self.api("get", "/accounts/reports/balance-sheet/", user=self.accountant))
        self.assertTrue(bs["balanced"], bs)
        self.assertEqual(bs["profit_not_closed"], "583.00")
        cf = self.ok(self.api("get", "/accounts/reports/cash-flow/", user=self.accountant))
        self.assertEqual(cf["closing_cash"], str(D("730") + D("367.50") - D("700")))
        vat = self.ok(self.api("get", "/accounts/reports/vat/", user=self.accountant))
        self.assertEqual(vat["net_payable"], "52.50")

    def test_each_document_posts_once(self):
        self.opening(self.bun, 10, "10")
        order = self.sell(1)
        entries = JournalEntry.objects.filter(restaurant=self.restaurant)
        self.assertEqual(entries.filter(source_type="order", source_id=order["id"]).count(), 1)
        self.assertEqual(entries.filter(source_type="order_cogs", source_id=order["id"]).count(), 1)
        count = entries.count()
        created = self.ok(self.api("post", "/accounts/sync/", user=self.accountant))["created"]
        self.assertEqual((created, entries.count()), (0, count))


class CreditAndDuesTests(AccountsBase):
    def test_credit_sale_and_collection(self):
        PosSettings.objects.filter(restaurant=self.restaurant).update(allow_credit_sales=True)
        order = self.order(2, customer_name="Rahim", customer_phone="0123")
        self.shift()
        self.ok(self.client.post(f"/api/orders/{order['id']}/pay/", {"method": "cash", "amount": "35"}, format="json"))
        self.ok(self.client.post(f"/api/orders/{order['id']}/complete/", {"credit": True}, format="json"))
        self.assertEqual(self.bal("receivable"), D("700.00"))
        aging = self.ok(self.api("get", "/accounts/reports/receivables/", user=self.accountant))
        self.assertEqual((aging["total"], aging["rows"][0]["name"]), ("700.00", "Rahim"))

        bank = self.acc("bank")
        data = {"order": order["id"], "amount": "800", "account": bank.id, "date": str(self.today)}
        self.assertEqual(self.api("post", "/accounts/due-collections/", data, user=self.accountant).status_code, 400)
        data["amount"] = "500"
        self.assertEqual(self.api("post", "/accounts/due-collections/", data, user=self.cashier).status_code, 403)
        self.ok(self.api("post", "/accounts/due-collections/", data, user=self.manager), 201)
        self.assertEqual(self.bal("receivable"), D("200.00"))
        self.assertEqual(self.bal("bank"), D("500.00"))
        self.assertEqual(Order.objects.get(pk=order["id"]).payment_status, "partial")
        data["amount"] = "200"
        self.ok(self.api("post", "/accounts/due-collections/", data, user=self.accountant), 201)
        self.assertEqual(Order.objects.get(pk=order["id"]).payment_status, "paid")
        self.assertTrue(self.tb()["balanced"])

    def test_supplier_aging_and_pay_from_accounts(self):
        sup = self.supplier()
        self.ok(self.api("patch", f"/suppliers/{sup['id']}/", {"opening_balance": "300"}, user=self.manager))
        self.assertEqual(self.bal("payable"), D("300.00"))
        self.assertEqual(self.bal("opening_equity"), D("-300.00"))   # owed before RMS: lowers equity
        self.ok(self.api("post", "/goods-receipts/", {"supplier": sup["id"], "lines": [
            {"item": self.bun.id, "quantity": "20", "unit": self.u["pcs"].id, "unit_price": "10"}]},
            user=self.store, branch=self.branch), 201)
        aging = self.ok(self.api("get", "/accounts/reports/payables/", user=self.accountant))
        row = aging["rows"][0]
        self.assertEqual((row["0-30"], row["90+"], row["total"]), ("200.00", "300.00", "500.00"))
        petty = self.acc("petty_cash")
        self.ok(self.api("post", "/accounts/pay-supplier/", {"supplier": sup["id"], "amount": "350", "method": "cash",
                         "paid_from": petty.id, "paid_on": str(self.today)}, user=self.accountant), 201)
        self.assertEqual(self.bal("petty_cash"), D("-350.00"))
        self.assertEqual(self.bal("payable"), D("150.00"))
        # The opening balance follows later edits while its period is open
        self.ok(self.api("patch", f"/suppliers/{sup['id']}/", {"opening_balance": "100"}, user=self.manager))
        self.assertEqual(self.bal("payable"), D("-50.00"))
        self.assertTrue(self.tb()["balanced"])


class VoucherTests(AccountsBase):
    def lines(self, *pairs):
        return [{"account": self.acc(k).id, "debit": str(dr), "credit": str(cr)} for k, dr, cr in pairs]

    def test_manual_vouchers(self):
        url = "/accounts/entries/"
        capital = self.acc("capital")
        resp = self.api("post", url, {"date": str(self.today), "voucher_type": "receipt", "memo": "Owner puts in money",
                                      "lines": [{"account": self.acc("bank").id, "debit": "10000"},
                                                {"account": capital.id, "credit": "10000"}]}, user=self.accountant)
        entry = self.ok(resp, 201)
        self.assertEqual((entry["number"], entry["total"]), ("RV-00001", "10000.00"))
        # Unbalanced, both sides on a line, wrong voucher type rules
        bad = [
            ("journal", self.lines(("rent", 100, 0), ("bank", 0, 90))),
            ("journal", self.lines(("rent", 100, 100), ("bank", 0, 0))),
            ("payment", self.lines(("rent", 100, 0), ("capital", 0, 100))),
            ("contra", self.lines(("rent", 100, 0), ("bank", 0, 100))),
            ("sales", self.lines(("cash", 100, 0), ("sales", 0, 100))),
        ]
        for vt, lines in bad:
            resp = self.api("post", url, {"date": str(self.today), "voucher_type": vt, "lines": lines},
                            user=self.accountant)
            self.assertEqual(resp.status_code, 400, (vt, resp.data))
        contra = self.ok(self.api("post", url, {"date": str(self.today), "voucher_type": "contra", "lines": self.lines(
            ("petty_cash", 500, 0), ("bank", 0, 500))}, user=self.accountant), 201)
        self.assertEqual(self.bal("bank"), D("9500.00"))
        # Managers read but cannot post vouchers
        self.assertEqual(self.api("post", url, {"date": str(self.today), "voucher_type": "journal",
                                                "lines": self.lines(("rent", 1, 0), ("bank", 0, 1))},
                                  user=self.manager).status_code, 403)
        # Edit, reverse, and no edits after reversal
        self.ok(self.api("put", f"{url}{contra['id']}/", {"date": str(self.today), "voucher_type": "contra",
                                                         "lines": self.lines(("petty_cash", 800, 0), ("bank", 0, 800))},
                         user=self.accountant))
        self.assertEqual(self.bal("petty_cash"), D("800.00"))
        rev = self.ok(self.api("post", f"{url}{contra['id']}/reverse/", {}, user=self.accountant), 201)
        self.assertEqual(rev["reverses"], contra["id"])
        self.assertEqual(self.bal("petty_cash"), D("0.00"))
        self.assertEqual(self.api("delete", f"{url}{contra['id']}/", user=self.accountant).status_code, 400)
        self.assertEqual(self.api("post", f"{url}{contra['id']}/reverse/", {}, user=self.accountant).status_code, 400)

    def test_automatic_entries_cannot_be_edited_but_can_be_reversed(self):
        self.opening(self.bun, 10, "10")
        auto = JournalEntry.objects.get(restaurant=self.restaurant, source_type="stock_opening")
        url = f"/accounts/entries/{auto.id}/"
        self.assertEqual(self.api("delete", url, user=self.accountant).status_code, 400)
        self.assertEqual(self.api("put", url, {"date": str(self.today), "voucher_type": "journal", "lines": []},
                                  user=self.accountant).status_code, 400)
        self.ok(self.api("post", url + "reverse/", {}, user=self.accountant), 201)
        self.assertEqual(self.bal("inventory"), D("0.00"))

    def test_chart_of_accounts(self):
        chart = self.ok(self.api("get", "/accounts/chart/", user=self.accountant))
        self.assertIn("1000", [a["code"] for a in chart])
        self.assertEqual(self.api("get", "/accounts/chart/", user=self.store).status_code, 403)
        rent = self.acc("rent")
        self.assertEqual(self.api("delete", f"/accounts/chart/{rent.id}/", user=self.accountant).status_code, 400)
        self.assertEqual(self.api("patch", f"/accounts/chart/{rent.id}/", {"type": "income"},
                                  user=self.accountant).status_code, 400)
        new = self.ok(self.api("post", "/accounts/chart/", {"code": "1120", "name": "City Bank", "type": "asset",
                                                           "kind": "bank", "group": "Cash and bank"},
                               user=self.accountant), 201)
        self.assertEqual(self.api("post", "/accounts/chart/", {"code": "1120", "name": "Dup", "type": "asset"},
                                  user=self.accountant).status_code, 400)
        self.assertEqual(self.api("post", "/accounts/chart/", {"code": "4999", "name": "Bad", "type": "income",
                                                               "kind": "cash"}, user=self.accountant).status_code, 400)
        self.assertEqual(self.api("delete", f"/accounts/chart/{new['id']}/", user=self.accountant).status_code, 204)


class ExpenseTests(AccountsBase):
    def test_approval_flow(self):
        rent, petty = self.acc("rent"), self.acc("petty_cash")
        data = {"date": str(self.today), "account": rent.id, "amount": "20000", "vat_amount": "1000",
                "description": "December rent", "payee": "Landlord", "payment_account": petty.id}
        exp = self.ok(self.api("post", "/expenses/", data, user=self.manager), 201)
        self.assertEqual((exp["status"], exp["branch"], exp["number"]), ("pending", self.branch.id, "EX-00001"))
        self.assertFalse(JournalEntry.objects.filter(source_type="expense").exists())
        self.assertEqual(self.api("post", f"/expenses/{exp['id']}/approve/", user=self.manager).status_code, 403)
        self.ok(self.api("patch", f"/expenses/{exp['id']}/", {"amount": "21000"}, user=self.manager))
        self.ok(self.api("post", f"/expenses/{exp['id']}/approve/", user=self.accountant))
        self.assertEqual(self.bal("rent"), D("21000.00"))
        self.assertEqual(self.bal("vat_input"), D("1000.00"))
        self.assertEqual(self.bal("petty_cash"), D("-22000.00"))
        self.assertEqual(self.api("patch", f"/expenses/{exp['id']}/", {"amount": "1"},
                                  user=self.accountant).status_code, 400)
        # Paid later: owed first, then paid from the bank
        data.update(on_credit=True, payment_account=None, approve_now=True, description="Gas bill", vat_amount="0",
                    amount="3000")
        self.assertEqual(self.api("post", "/expenses/", data, user=self.manager).status_code, 403)
        owed = self.ok(self.api("post", "/expenses/", data, user=self.accountant), 201)
        self.assertEqual(owed["status"], "approved")
        self.assertEqual(self.bal("expenses_payable"), D("3000.00"))
        self.ok(self.api("post", f"/expenses/{owed['id']}/pay/", {"account": self.acc("bank").id,
                                                                  "paid_on": str(self.today)}, user=self.accountant))
        self.assertEqual((self.bal("expenses_payable"), self.bal("bank")), (D("0.00"), D("-3000.00")))
        self.assertEqual(self.api("post", f"/expenses/{owed['id']}/pay/", {"account": self.acc("bank").id,
                                  "paid_on": str(self.today)}, user=self.accountant).status_code, 400)
        # Rejected expenses post nothing
        data.update(on_credit=False, payment_account=petty.id, approve_now=False)
        third = self.ok(self.api("post", "/expenses/", data, user=self.manager), 201)
        self.ok(self.api("post", f"/expenses/{third['id']}/reject/", {"reason": "Duplicate"}, user=self.owner))
        self.assertEqual(JournalEntry.objects.filter(source_type="expense").count(), 2)
        self.assertTrue(self.tb()["balanced"])
        summary = self.ok(self.api("get", "/accounts/reports/summary/", user=self.accountant))
        self.assertEqual(summary["pending_expenses"], 0)


class ExpensePaidToTests(AccountsBase):
    def test_paid_to_shop_needs_no_person_and_person_must_be_chosen(self):
        rent, petty = self.acc("rent"), self.acc("petty_cash")
        base = {"date": str(self.today), "account": rent.id, "amount": "500", "description": "Tea",
                "payment_account": petty.id}
        shop = self.ok(self.api("post", "/expenses/", {**base, "paid_to": "shop"}, user=self.accountant), 201)
        self.assertEqual((shop["paid_to"], shop["paid_person"]), ("shop", None))
        # a person must be named, and only one of this restaurant's staff
        resp = self.api("post", "/expenses/", {**base, "paid_to": "person"}, user=self.accountant)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("paid_person", resp.data)
        people = self.ok(self.api("get", "/expenses/people/", user=self.accountant))
        self.assertIn(self.accountant.id, [p["id"] for p in people])
        other_rid, other_owner = self.create_restaurant("Elsewhere", plan=self.pro)
        resp = self.api("post", "/expenses/", {**base, "paid_to": "person", "paid_person": other_owner.id},
                        user=self.accountant)
        self.assertEqual(resp.status_code, 400)
        paid = self.ok(self.api("post", "/expenses/", {**base, "paid_to": "person", "paid_person": self.accountant.id},
                                user=self.accountant), 201)
        self.assertEqual((paid["paid_person"], paid["payee"], paid["paid_person_name"]),
                         (self.accountant.id, "acct", "acct"))
        # back to a shop: the person is dropped
        back = self.ok(self.api("patch", f"/expenses/{paid['id']}/", {"paid_to": "shop"}, user=self.accountant))
        self.assertEqual((back["paid_person"], back["payee"]), (None, ""))


class ClosingAndBranchTests(AccountsBase):
    def test_lock_date_and_year_close(self):
        last_year_end = self.today.replace(month=1, day=1) - timedelta(days=1)
        old_day = last_year_end - timedelta(days=10)
        url = "/accounts/entries/"
        lines = [{"account": self.acc("rent").id, "debit": "1000"}, {"account": self.acc("bank").id, "credit": "1000"}]
        self.ok(self.api("post", url, {"date": str(old_day), "voucher_type": "payment", "lines": lines},
                         user=self.accountant), 201)
        income = [{"account": self.acc("bank").id, "debit": "5000"}, {"account": self.acc("sales").id, "credit": "5000"}]
        self.ok(self.api("post", url, {"date": str(old_day), "voucher_type": "receipt", "lines": income,
                                       "branch": self.branch.id}, user=self.accountant), 201)
        self.assertEqual(self.api("post", "/accounts/close-year/", {"year_end": str(self.today)},
                                  user=self.accountant).status_code, 400)
        closing = self.ok(self.api("post", "/accounts/close-year/", {"year_end": str(last_year_end)},
                                   user=self.accountant), 201)
        self.assertEqual(len(closing), 2)   # head office (rent) and the main branch (sales)
        self.assertEqual(self.bal("retained_earnings"), D("4000.00"))
        self.assertEqual((self.bal("rent"), self.bal("sales")), (D("0.00"), D("0.00")))
        # Period is locked
        resp = self.api("post", url, {"date": str(old_day), "voucher_type": "payment", "lines": lines},
                        user=self.accountant)
        self.assertEqual(resp.status_code, 400)
        pl = self.ok(self.api("get", f"/accounts/reports/profit-loss/?from={old_day}&to={last_year_end}",
                              user=self.accountant))
        self.assertEqual(pl["net_profit"], "4000.00")   # closing entries are left out of P&L
        bs = self.ok(self.api("get", f"/accounts/reports/balance-sheet/?as_of={self.today}", user=self.accountant))
        self.assertTrue(bs["balanced"])
        self.assertEqual(bs["profit_not_closed"], "0.00")
        # Only the owner re-opens
        self.assertEqual(self.api("patch", "/accounts/books/", {"locked_until": None},
                                  user=self.accountant).status_code, 403)
        self.ok(self.api("patch", "/accounts/books/", {"locked_until": None}, user=self.owner))

    def test_automatic_posting_in_locked_period_moves_to_next_open_day(self):
        self.ok(self.api("patch", "/accounts/books/", {"locked_until": str(self.today)}, user=self.accountant))
        self.opening(self.bun, 10, "10")
        entry = JournalEntry.objects.get(restaurant=self.restaurant, source_type="stock_opening")
        self.assertEqual(entry.date, self.today + timedelta(days=1))

    def test_branch_reports_and_manager_scope(self):
        self.opening(self.bun, 10, "10")
        self.opening(self.patty, 1000, "1")
        self.opening(self.cheese, 1000, "1")
        self.sell(1)
        cashier2 = self.make_user("cash2", "cashier", branch=self.branch2)
        manager2 = self.make_user("mgr2", "manager", branch=self.branch2)
        self.sell(2, user=cashier2)
        all_pl = self.ok(self.api("get", "/accounts/reports/profit-loss/?branch=all&by_branch=1",
                                  user=self.accountant))
        self.assertEqual(all_pl["sales"], "1050.00")
        cols = {c["name"]: c["sales"] for c in all_pl["branches"]}
        self.assertEqual(cols[self.branch2.name], "700.00")
        one = self.ok(self.api("get", f"/accounts/reports/profit-loss/?branch={self.branch.id}", user=self.accountant))
        self.assertEqual(one["sales"], "350.00")
        mine = self.ok(self.api("get", "/accounts/reports/profit-loss/?branch=all", user=manager2))
        self.assertEqual((mine["sales"], mine["branch"]["id"]), ("700.00", self.branch2.id))
        entries = self.ok(self.api("get", "/accounts/entries/", user=manager2))
        self.assertTrue(all(e["branch"] == self.branch2.id for e in entries["results"]))
        self.assertTrue(self.tb(branch=self.branch2.id)["balanced"])


class ModuleTests(AccountsBase):
    def test_nothing_posts_without_the_module_and_sync_catches_up(self):
        plan = self.restaurant.subscription.plan
        plan.modules = ["oms", "inventory"]
        plan.save()
        self.opening(self.bun, 10, "10")
        self.sell(1)
        self.assertFalse(JournalEntry.objects.filter(restaurant=self.restaurant).exists())
        self.owner = User.objects.get(pk=self.owner.pk)   # drop the plan cached on the user object
        self.assertEqual(self.api("get", "/accounts/chart/", user=self.owner).status_code, 403)
        plan.modules = ["oms", "inventory", "accounts"]
        plan.save()
        self.owner = User.objects.get(pk=self.owner.pk)
        created = self.ok(self.api("post", "/accounts/sync/", user=self.owner))["created"]
        self.assertEqual(created, 3)   # opening stock, sale, cost of the sale
        self.assertTrue(self.tb()["balanced"])
        self.assertEqual(self.bal("sales"), D("350.00"))
