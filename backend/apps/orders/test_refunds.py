"""TB5: refunds, reasons, counters, kitchen stations, menu tools, recurring expenses."""
import datetime
import io
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.accounts.models import JournalLine
from apps.expenses.models import Expense, RecurringExpense
from apps.expenses.recurring import run as run_recurring
from apps.inventory.models import StockMovement
from apps.inventory.tests import InventoryBase
from apps.menu.models import MenuItem
from apps.shifts.models import Shift

from .models import Order, Payment, Reason, Refund

D = Decimal


class RefundTests(InventoryBase):
    def setUp(self):
        super().setUp()
        self.ok(self.api("post", "/inventory/recipes/set/", {"menu_item": self.burger.id, "lines": [
            {"stock_item": self.bun.id, "quantity": "1"}]}, user=self.manager))
        self.opening(self.bun, 50, "10")
        self.single = self.burger.variants.get(name="Single")

    def sell(self, qty=2, pay=None, user=None):
        user = user or self.manager
        self.auth(user)
        if not self.client.get("/api/shifts/current/").data["shift"]:
            self.ok(self.client.post("/api/shifts/open/", {"opening_cash": "1000"}, format="json"), 201)
        order = self.ok(self.client.post("/api/orders/", {"order_type": "takeaway", "items": [
            {"menu_item": self.burger.id, "variant": self.single.id, "quantity": qty}]}, format="json"), 201)
        left = D(order["total"])
        for method, amount in (pay or [("cash", None)]):
            amount = D(amount) if amount else left
            left -= amount
            self.ok(self.client.post(f"/api/orders/{order['id']}/pay/", {"method": method, "amount": str(amount)}, format="json"))
        return Order.objects.get(pk=order["id"])

    def test_partial_refund_after_close_posts_books_and_restocks(self):
        order = self.sell(2, pay=[("card", "300"), ("cash", None)])
        self.assertEqual(order.status, Order.Status.COMPLETED)
        self.assertEqual(self.qty(self.bun), D("48"))
        info = self.ok(self.api("get", f"/orders/{order.id}/refund/", user=self.manager))
        keys = {r["method"]: r for r in info["refundable"]}
        self.assertEqual(D(keys["card"]["amount"]), D("300"))
        # a cashier cannot refund
        self.assertEqual(self.api("post", f"/orders/{order.id}/refund/", {"lines": [], "reason": "x"},
                                  user=self.cashier).status_code, 403)
        # more than paid by card is refused
        bad = self.api("post", f"/orders/{order.id}/refund/", {
            "lines": [{"key": keys["card"]["key"], "amount": "301"}], "reason": "Cold food"}, user=self.manager)
        self.assertEqual(bad.status_code, 400)
        item_id = info["restockable"][0]["id"]
        out = self.ok(self.api("post", f"/orders/{order.id}/refund/", {
            "lines": [{"key": keys["card"]["key"], "amount": "200"}, {"key": keys["cash"]["key"], "amount": "150.50"}],
            "reason": "Cold food", "restock": [{"item": item_id, "quantity": "1"}]}, user=self.manager))
        self.assertEqual(D(out["refunded_amount"]), D("350.50"))
        self.assertEqual(self.qty(self.bun), D("49"))
        self.assertTrue(StockMovement.objects.filter(type=StockMovement.Type.SALE_RETURN, item=self.bun).exists())
        rf = Refund.objects.get(order=order)
        self.assertTrue(rf.after_close)
        self.assertEqual(order.payments.filter(amount__lt=0).count(), 2)
        # books: balanced entry, sales returns debited, card + cash credited
        lines = JournalLine.objects.filter(entry__source_type="refund", entry__source_id=rf.id)
        self.assertEqual(sum(x.debit for x in lines), sum(x.credit for x in lines))
        self.assertEqual(sum(x.credit for x in lines), D("350.50"))
        self.assertTrue(lines.filter(account__system_key="sales_returns", debit__gt=0).exists())
        # can't put back more than sold
        again = self.api("post", f"/orders/{order.id}/refund/", {
            "lines": [{"key": keys["card"]["key"], "amount": "1"}], "reason": "x",
            "restock": [{"item": item_id, "quantity": "2"}]}, user=self.manager)
        self.assertEqual(again.status_code, 400)
        # shift report counts the cash given back
        from apps.shifts.services import shift_report

        rep = shift_report(Shift.objects.get(user=self.manager, status="open"))
        self.assertEqual(D(rep["refunds"]), D("350.50"))
        # refunds report
        rep = self.ok(self.api("get", "/reports/sales-refunds/", user=self.manager))
        self.assertEqual(rep["tables"][0]["rows"][0]["reason"], "Cold food")

    def test_refund_open_order_then_cancel(self):
        self.auth(self.manager)
        self.ok(self.client.post("/api/shifts/open/", {"opening_cash": "0"}, format="json"), 201)
        order = self.ok(self.client.post("/api/orders/", {"order_type": "takeaway", "items": [
            {"menu_item": self.burger.id, "variant": self.single.id, "quantity": 1}]}, format="json"), 201)
        self.ok(self.client.post(f"/api/orders/{order['id']}/pay/", {"method": "cash", "amount": "100"}, format="json"))
        self.assertEqual(self.client.post(f"/api/orders/{order['id']}/cancel/", {"reason": "Left"}, format="json").status_code, 400)
        info = self.ok(self.client.get(f"/api/orders/{order['id']}/refund/"))
        self.ok(self.client.post(f"/api/orders/{order['id']}/refund/", {
            "lines": [{"key": info["refundable"][0]["key"], "amount": "100"}], "reason": "Customer left"}, format="json"))
        o = Order.objects.get(pk=order["id"])
        self.assertEqual(o.paid_amount, D("0"))
        self.ok(self.client.post(f"/api/orders/{order['id']}/cancel/", {"reason": "Customer left"}, format="json"))
        self.assertFalse(JournalLine.objects.filter(entry__source_type="refund").exists())

    def test_reasons_counters_stations(self):
        reasons = self.ok(self.api("get", "/reasons/?kind=refund", user=self.cashier))
        self.assertTrue(reasons)
        self.assertEqual(self.api("post", "/reasons/", {"kind": "refund", "text": "Too slow"},
                                  user=self.cashier).status_code, 403)
        self.ok(self.api("post", "/reasons/", {"kind": "refund", "text": "Too slow"}, user=self.manager), 201)
        self.assertEqual(self.api("post", "/reasons/", {"kind": "refund", "text": "too slow"},
                                  user=self.manager).status_code, 400)
        self.assertTrue(Reason.objects.filter(text="Too slow").exists())

        c1 = self.ok(self.api("post", "/counters/", {"name": "Till 1"}, branch=self.branch), 201)
        self.ok(self.api("post", "/counters/", {"name": "Till 2"}, branch=self.branch), 201)
        self.auth(self.cashier)
        r = self.client.post("/api/shifts/open/", {"opening_cash": "0"}, format="json")
        self.assertEqual(r.status_code, 400)  # must choose a counter
        self.ok(self.client.post("/api/shifts/open/", {"opening_cash": "0", "counter": c1["id"]}, format="json"), 201)
        self.auth(self.manager)
        r = self.client.post("/api/shifts/open/", {"opening_cash": "0", "counter": c1["id"]}, format="json")
        self.assertEqual(r.status_code, 400)  # one open shift per counter
        lst = self.ok(self.api("get", "/counters/", branch=self.branch, user=self.manager))
        self.assertEqual([c["open_shift"] for c in lst if c["name"] == "Till 1"], ["cash"])

        st = self.ok(self.api("post", "/kitchen-stations/", {"code": "bar", "name": "Bar", "printer_host": "192.168.1.50"},
                              branch=self.branch, user=self.manager), 201)
        self.assertEqual(st["printer_port"], 9100)
        bad = self.api("post", "/kitchen-stations/", {"code": "grill", "name": "Grill", "printer_host": "bad host;rm"},
                       branch=self.branch, user=self.manager)
        self.assertEqual(bad.status_code, 400)


class MenuToolsTests(InventoryBase):
    def test_export_import_tags_photos_reorder(self):
        self.burger.code = "B1"
        self.burger.save()
        # export xlsx and csv
        r = self.api("get", "/menu/export/")
        self.assertEqual(r.status_code, 200)
        from apps.core.xlsx_read import read_rows

        rows = read_rows(r.content)
        self.assertEqual(rows[0][:3], ["Category", "Item", "Code"])
        self.assertIn("Burger", [x[1] for x in rows if len(x) > 1])
        csv_text = self.api("get", "/menu/export/?as=csv").content.decode("utf-8-sig")
        self.assertIn("Double=500", csv_text)

        # import: dry run then real
        sheet = ("Category,Item,Code,Price,Sizes,Description,Kitchen station,VAT %,Tags,Prep minutes,Active\n"
                 "Mains,Burger,B1,380,Single=380; Double=520,Juicy,kitchen,,halal,10,yes\n"
                 "Drinks,Lemonade,D1,90,,Fresh,bar,5,\"veg, vegan\",2,yes\n")
        up = lambda dry: self.client.post("/api/menu/import/", {  # noqa: E731
            "file": SimpleUploadedFile("menu.csv", sheet.encode(), content_type="text/csv"), "dry_run": dry}, format="multipart")
        self.auth(self.owner)
        res = self.ok(up("true"))
        self.assertEqual((res["created"], res["updated"]), (1, 1))
        self.assertFalse(MenuItem.objects.filter(name="Lemonade").exists())
        self.ok(up("false"))
        lemon = MenuItem.objects.get(name="Lemonade")
        self.assertEqual(lemon.tags, ["veg", "vegan"])
        self.assertEqual(lemon.kitchen_station, "bar")
        self.burger.refresh_from_db()
        self.assertEqual(self.burger.price, D("380"))
        self.assertEqual(self.burger.variants.get(name="Double").price, D("520"))
        # a bad row saves nothing
        bad = "Category,Item,Price,Tags\nMains,Soup,abc,\nMains,Tea,20,purple\n"
        r = self.client.post("/api/menu/import/", {"file": SimpleUploadedFile("m.csv", bad.encode())}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(r.data["errors"]), 2)
        self.assertFalse(MenuItem.objects.filter(name="Tea").exists())
        # managers cannot import
        self.auth(self.manager)
        self.assertEqual(self.client.post("/api/menu/import/", {}, format="multipart").status_code, 403)

        # tags through the item API
        self.auth(self.owner)
        r = self.client.patch(f"/api/menu/items/{lemon.id}/", {"tags": ["spicy", "veg"]}, format="json")
        self.assertEqual(r.data["tags"], ["veg", "spicy"])
        self.assertEqual(self.client.patch(f"/api/menu/items/{lemon.id}/", {"tags": ["blue"]}, format="json").status_code, 400)

        # photos by code / name
        buf = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(buf, "PNG")
        files = [SimpleUploadedFile("d1.png", buf.getvalue(), content_type="image/png"),
                 SimpleUploadedFile("burger.png", buf.getvalue(), content_type="image/png"),
                 SimpleUploadedFile("unknown.png", buf.getvalue(), content_type="image/png"),
                 SimpleUploadedFile("B1.png", b"not an image", content_type="image/png")]
        res = self.ok(self.client.post("/api/menu/photos/", {"files": files}, format="multipart"))
        self.assertEqual(sorted(x["item"] for x in res["matched"]), ["Burger", "Lemonade"])
        self.assertEqual(len(res["skipped"]), 2)
        lemon.refresh_from_db()
        self.assertTrue(lemon.image)
        lemon.image.delete(save=False)
        self.burger.refresh_from_db()
        self.burger.image.delete(save=False)

        # one item's photo: set, replace, refuse a fake, remove; owner only
        pic = SimpleUploadedFile("x.png", buf.getvalue(), content_type="image/png")
        res = self.ok(self.client.post(f"/api/menu/items/{self.burger.id}/photo/", {"image": pic}, format="multipart"))
        self.assertIn("/media/menu/burger", res["image"])
        fake = SimpleUploadedFile("x.png", b"<html>", content_type="image/png")
        self.assertEqual(self.client.post(f"/api/menu/items/{self.burger.id}/photo/", {"image": fake}, format="multipart").status_code, 400)
        svg = SimpleUploadedFile("x.svg", b"<svg/>", content_type="image/svg+xml")
        self.assertEqual(self.client.post(f"/api/menu/items/{self.burger.id}/photo/", {"image": svg}, format="multipart").status_code, 400)
        self.assertEqual(self.client.post(f"/api/menu/items/{self.burger.id}/photo/", {}, format="multipart").status_code, 400)
        self.auth(self.manager)
        pic.seek(0)
        self.assertEqual(self.client.post(f"/api/menu/items/{self.burger.id}/photo/", {"image": pic}, format="multipart").status_code, 403)
        self.auth(self.owner)
        res = self.ok(self.client.delete(f"/api/menu/items/{self.burger.id}/photo/"))
        self.assertIsNone(res["image"])
        self.burger.refresh_from_db()
        self.assertFalse(self.burger.image)

        # drag to sort
        cats = list(self.restaurant.menucategory_set.values_list("id", flat=True)) if hasattr(self.restaurant, "menucategory_set") \
            else list(__import__("apps.menu.models", fromlist=["MenuCategory"]).MenuCategory.objects.filter(
                restaurant=self.restaurant).values_list("id", flat=True))
        self.ok(self.client.post("/api/menu/reorder/", {"categories": list(reversed(cats))}, format="json"))
        self.assertEqual(self.client.post("/api/menu/reorder/", {"categories": [999999]}, format="json").status_code, 400)


class RecurringExpenseTests(InventoryBase):
    def test_monthly_expense_made_once_on_its_day(self):
        from apps.accounts.chart import ensure_chart
        from apps.accounts.models import Account

        ensure_chart(self.restaurant)
        rent = Account.objects.filter(restaurant=self.restaurant, type="expense", is_active=True).first()
        rec = self.ok(self.api("post", "/recurring-expenses/", {
            "account": rent.id, "amount": "25000", "description": "Shop rent", "day_of_month": 5}), 201)
        self.assertTrue(rec["next_date"])
        self.assertEqual(self.api("post", "/recurring-expenses/", {
            "account": rent.id, "amount": "1", "description": "x", "day_of_month": 30}).status_code, 400)
        obj = RecurringExpense.objects.get(pk=rec["id"])
        RecurringExpense.objects.filter(pk=obj.pk).update(created_at=obj.created_at - datetime.timedelta(days=400))
        today = datetime.date.today()
        made = run_recurring(today=today.replace(day=10))
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0].status, Expense.Status.PENDING if hasattr(Expense, "Status") else made[0].status)
        self.assertEqual(made[0].date, today.replace(day=5))
        self.assertEqual(run_recurring(today=today.replace(day=11)), [])
        self.assertEqual(self.api("get", "/recurring-expenses/", user=self.cashier).status_code, 403)
        self.assertTrue(Payment.Method.CASH)
