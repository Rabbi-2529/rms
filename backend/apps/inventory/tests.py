from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.testing import PASSWORD, RMSTestCase
from apps.menu.models import ItemVariant, MenuCategory, MenuItem, Modifier, ModifierGroup
from apps.tenants.models import Branch, Restaurant
from apps.users.models import User

from .models import BranchStock, StockItem, StockMovement, Unit

D = Decimal


class InventoryBase(RMSTestCase):
    def setUp(self):
        super().setUp()
        self.rid, self.owner = self.create_restaurant("Grill House", plan=self.pro)
        self.restaurant = Restaurant.objects.get(pk=self.rid)
        self.branch = Branch.objects.get(restaurant=self.restaurant, is_main=True)
        self.branch2 = Branch.objects.create(restaurant=self.restaurant, name="Uptown", code="UP")
        self.manager = self.make_user("mgr", "manager")
        self.store = self.make_user("store", "storekeeper")
        self.store2 = self.make_user("store2", "storekeeper", branch=self.branch2)
        self.cashier = self.make_user("cash", "cashier")
        self.u = {u.symbol: u for u in Unit.objects.filter(restaurant=None)}

        self.bun = self.item("Burger bun", "pcs", reorder="10")
        self.patty = self.item("Beef patty", "g")
        self.cheese = self.item("Cheddar", "g")
        self.flour = self.item("Flour", "g", purchase="kg")
        cat = MenuCategory.objects.create(restaurant=self.restaurant, name="Mains")
        extras = ModifierGroup.objects.create(restaurant=self.restaurant, name="Extras")
        self.extra_cheese = Modifier.objects.create(group=extras, name="Extra cheese", price=D("40"))
        self.burger = MenuItem.objects.create(restaurant=self.restaurant, category=cat, name="Burger", price=D("350"))
        self.burger.modifier_groups.add(extras)
        self.double = ItemVariant.objects.create(item=self.burger, name="Double", price=D("500"))
        ItemVariant.objects.create(item=self.burger, name="Single", price=D("350"))

    def make_user(self, username, role, branch=None):
        user = User(username=username, role=role, restaurant=self.restaurant, branch=branch or self.branch)
        user.set_password(PASSWORD)
        user.save()
        return user

    def item(self, name, unit, reorder="0", purchase=None, **kw):
        return StockItem.objects.create(restaurant=self.restaurant, name=name, unit=self.u[unit],
                                        purchase_unit=self.u[purchase] if purchase else None,
                                        reorder_level=D(reorder), **kw)

    def api(self, method, path, data=None, user=None, branch=None):
        self.auth(user or self.owner)
        headers = {"X-Branch-ID": str(branch.id)} if branch else {}
        return getattr(self.client, method)("/api" + path, data, format="json", headers=headers)

    def ok(self, resp, code=200):
        self.assertEqual(resp.status_code, code, getattr(resp, "data", resp))
        return resp.data

    def qty(self, item, branch=None):
        s = BranchStock.objects.filter(item=item, branch=branch or self.branch).first()
        return s.quantity if s else D("0")

    def opening(self, item, quantity, cost, branch=None, user=None):
        return self.ok(self.api("post", "/inventory/adjust/", {
            "item": item.id, "type": "opening", "quantity": str(quantity), "unit_cost": str(cost), "reason": "Opening",
        }, user=user or self.owner, branch=branch or self.branch), 201)

    def supplier(self, name="Fresh Foods"):
        return self.ok(self.api("post", "/suppliers/", {"name": name, "phone": "0170"}, user=self.store), 201)


class RecipeDeductionTests(InventoryBase):
    """Exit criteria: selling 1 burger reduces bun, patty and cheese correctly."""

    def setUp(self):
        super().setUp()
        self.ok(self.api("post", "/inventory/recipes/set/", {"menu_item": self.burger.id, "lines": [
            {"stock_item": self.bun.id, "quantity": "1"},
            {"stock_item": self.patty.id, "quantity": "0.15", "unit": self.u["kg"].id},  # 150 g
            {"stock_item": self.cheese.id, "quantity": "20"},
            {"stock_item": self.patty.id, "quantity": "150", "variant": self.double.id},  # double = 2nd patty
        ]}, user=self.manager))
        self.ok(self.api("post", "/inventory/recipes/set/", {"modifier": self.extra_cheese.id, "lines": [
            {"stock_item": self.cheese.id, "quantity": "15"}]}, user=self.manager))
        self.opening(self.bun, 50, "10")
        self.opening(self.patty, 5000, "0.8")
        self.opening(self.cheese, 1000, "1.2")

    def sell(self, items):
        self.auth(self.cashier)
        order = self.ok(self.client.post("/api/orders/", {"order_type": "takeaway", "items": items}, format="json"), 201)
        self.ok(self.client.post("/api/shifts/open/", {"opening_cash": "0"}, format="json"), 201) \
            if not self.client.get("/api/shifts/current/").data["shift"] else None
        self.ok(self.client.post(f"/api/orders/{order['id']}/pay/", {"method": "cash", "amount": order["total"]},
                                 format="json"))
        return order

    def test_one_burger_reduces_bun_patty_cheese(self):
        order = self.sell([{"menu_item": self.burger.id, "variant": self.burger.variants.get(name="Single").id}])
        self.assertEqual(self.qty(self.bun), D("49"))
        self.assertEqual(self.qty(self.patty), D("4850"))
        self.assertEqual(self.qty(self.cheese), D("980"))
        moves = StockMovement.objects.filter(order_id=order["id"], type="sale")
        self.assertEqual(moves.count(), 3)
        self.assertEqual(moves.get(item=self.patty).value, D("-120.00"))  # 150 g x 0.80

    def test_size_and_add_on_ingredients_and_quantity(self):
        self.sell([{"menu_item": self.burger.id, "variant": self.double.id, "quantity": 2,
                    "modifiers": [self.extra_cheese.id]}])
        self.assertEqual(self.qty(self.bun), D("48"))
        self.assertEqual(self.qty(self.patty), D("4400"))   # 2 x (150 + 150)
        self.assertEqual(self.qty(self.cheese), D("930"))   # 2 x (20 + 15)

    def test_voided_items_are_not_deducted_and_sale_can_go_negative(self):
        self.auth(self.cashier)
        order = self.ok(self.client.post("/api/orders/", {"order_type": "takeaway", "items": [
            {"menu_item": self.burger.id, "variant": self.double.id},
            {"menu_item": self.burger.id, "variant": self.double.id, "notes": "second"}]}, format="json"), 201)
        self.client.delete(f"/api/orders/{order['id']}/items/{order['items'][1]['id']}/", {}, format="json")
        self.ok(self.client.post("/api/shifts/open/", {"opening_cash": "0"}, format="json"), 201)
        StockItem.objects.filter(pk=self.bun.pk)  # bun has 50
        BranchStock.objects.filter(item=self.bun).update(quantity=0)
        order = self.ok(self.client.get(f"/api/orders/{order['id']}/"))
        self.ok(self.client.post(f"/api/orders/{order['id']}/pay/", {"method": "cash", "amount": order["total"]},
                                 format="json"))
        self.assertEqual(self.qty(self.bun), D("-1"))      # one burger sold, stock went below zero
        self.assertEqual(self.qty(self.patty), D("4700"))
        alerts = self.ok(self.api("get", "/inventory/summary/", branch=self.branch))
        self.assertIn(self.bun.id, [a["item"] for a in alerts["low_stock"]])

    def test_no_deduction_without_inventory_module(self):
        plan = self.restaurant.subscription.plan
        plan.modules = ["oms"]
        plan.save()
        self.sell([{"menu_item": self.burger.id, "variant": self.double.id}])
        self.assertEqual(self.qty(self.bun), D("50"))

    def test_food_cost(self):
        rows = self.ok(self.api("get", "/inventory/food-cost/", branch=self.branch))["items"]
        single = next(r for r in rows if r["variant_name"] == "Single")
        double = next(r for r in rows if r["variant_name"] == "Double")
        self.assertEqual(single["cost"], D("154.00"))   # 10 + 150x0.8 + 20x1.2
        self.assertEqual(double["cost"], D("274.00"))   # + 150 x 0.8
        self.assertEqual(single["food_cost_percent"], D("44.0"))
        self.assertEqual((single["ingredients"], double["ingredients"]), (3, 4))

    def test_recipe_validation(self):
        resp = self.api("post", "/inventory/recipes/set/", {"menu_item": self.burger.id, "lines": [
            {"stock_item": self.bun.id, "quantity": "1", "unit": self.u["kg"].id}]}, user=self.manager)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.api("post", "/inventory/recipes/set/", {"menu_item": self.burger.id, "lines": []},
                                  user=self.store).status_code, 403)


class PurchaseTests(InventoryBase):
    def test_purchase_order_flow_increases_stock(self):
        sup = self.supplier()
        po = self.ok(self.api("post", "/purchase-orders/", {"supplier": sup["id"], "lines": [
            {"item": self.flour.id, "quantity": "10", "unit": self.u["kg"].id, "unit_price": "60"},
            {"item": self.bun.id, "quantity": "100", "unit": self.u["pcs"].id, "unit_price": "8"},
        ]}, user=self.store), 201)
        self.assertEqual(po["status"], "draft")
        self.assertEqual(po["total"], "1400.00")
        self.assertEqual(po["number"], "PO-00001")
        # storekeeper raises it, a manager approves
        self.assertEqual(self.api("post", f"/purchase-orders/{po['id']}/approve/", user=self.store).status_code, 403)
        self.assertEqual(self.api("post", f"/purchase-orders/{po['id']}/receive/", {"lines": []},
                                  user=self.store).status_code, 400)
        self.ok(self.api("post", f"/purchase-orders/{po['id']}/approve/", user=self.manager))
        flour_line, bun_line = po["lines"]
        grn = self.ok(self.api("post", f"/purchase-orders/{po['id']}/receive/", {
            "supplier_invoice": "INV-77",
            "lines": [{"line": flour_line["id"], "quantity": "4"}, {"line": bun_line["id"], "quantity": "100"}],
        }, user=self.store), 201)
        self.assertEqual(grn["total"], "1040.00")
        self.assertEqual(self.qty(self.flour), D("4000"))        # 4 kg in grams
        self.assertEqual(self.qty(self.bun), D("100"))
        self.flour.refresh_from_db()
        self.assertEqual(self.flour.last_purchase_price, D("0.06"))  # 60 / kg = 0.06 / g
        self.assertEqual(self.ok(self.api("get", f"/purchase-orders/{po['id']}/", user=self.store))["status"], "partial")
        self.ok(self.api("post", f"/purchase-orders/{po['id']}/receive/", {
            "lines": [{"line": flour_line["id"], "quantity": "6", "unit_price": "70"}]}, user=self.store), 201)
        self.assertEqual(self.ok(self.api("get", f"/purchase-orders/{po['id']}/", user=self.store))["status"], "received")
        stock = BranchStock.objects.get(item=self.flour, branch=self.branch)
        self.assertEqual(stock.quantity, D("10000"))
        self.assertEqual(stock.avg_cost, D("0.0660"))   # (4000x0.06 + 6000x0.07) / 10000
        # supplier owes: 1040 + 420
        bal = self.ok(self.api("get", f"/suppliers/{sup['id']}/", user=self.store))["balance"]
        self.assertEqual(D(str(bal)), D("1460.00"))

    def test_payment_and_return_lower_the_balance(self):
        sup = self.supplier()
        grn = self.ok(self.api("post", "/goods-receipts/", {"supplier": sup["id"], "lines": [
            {"item": self.cheese.id, "quantity": "2", "unit": self.u["kg"].id, "unit_price": "900"}]},
            user=self.store, branch=self.branch), 201)
        self.assertEqual(self.qty(self.cheese), D("2000"))
        ret = self.ok(self.api("post", "/purchase-returns/", {"goods_receipt": grn["id"], "reason": "Mouldy", "lines": [
            {"item": self.cheese.id, "quantity": "500", "unit": self.u["g"].id, "unit_price": "0.9"}]},
            user=self.store), 201)
        self.assertEqual(ret["total"], "450.00")
        self.assertEqual(self.qty(self.cheese), D("1500"))
        self.assertEqual(self.api("post", "/supplier-payments/", {"supplier": sup["id"], "amount": "1000",
                                  "paid_on": str(timezone.localdate())}, user=self.store).status_code, 403)
        self.ok(self.api("post", "/supplier-payments/", {"supplier": sup["id"], "amount": "1000", "method": "bank",
                         "paid_on": str(timezone.localdate())}, user=self.manager), 201)
        statement = self.ok(self.api("get", f"/suppliers/{sup['id']}/statement/", user=self.manager))
        self.assertEqual(statement["balance"], D("350.00"))     # 1800 - 450 - 1000
        self.assertEqual([r["type"] for r in statement["rows"]], ["grn", "return", "payment"])

    def test_cannot_return_more_than_in_stock(self):
        sup = self.supplier()
        resp = self.api("post", "/purchase-returns/", {"supplier": sup["id"], "reason": "x", "lines": [
            {"item": self.cheese.id, "quantity": "1", "unit": self.u["g"].id, "unit_price": "1"}]}, user=self.store)
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(StockMovement.objects.exists())   # nothing half-saved

    def test_expiry_tracked_items_need_a_date_and_raise_alerts(self):
        milk = self.item("Milk", "ml", track_expiry=True)
        sup = self.supplier()
        line = {"item": milk.id, "quantity": "2", "unit": self.u["l"].id, "unit_price": "100"}
        self.assertEqual(self.api("post", "/goods-receipts/", {"supplier": sup["id"], "lines": [line]},
                                  user=self.store).status_code, 400)
        soon = timezone.localdate() + timedelta(days=3)
        self.ok(self.api("post", "/goods-receipts/", {"supplier": sup["id"], "lines": [{**line, "expiry_date": str(soon)}]},
                         user=self.store), 201)
        later = timezone.localdate() + timedelta(days=60)
        self.ok(self.api("post", "/goods-receipts/", {"supplier": sup["id"], "lines": [{**line, "expiry_date": str(later)}]},
                         user=self.store), 201)
        # using 2.5 l takes the batch that expires first, then half of the later one
        self.ok(self.api("post", "/inventory/adjust/", {"item": milk.id, "type": "wastage", "quantity": "2.5",
                                                        "unit": self.u["l"].id, "reason": "Spilt"}, user=self.store), 201)
        summary = self.ok(self.api("get", "/inventory/summary/?days=90", user=self.store))
        self.assertEqual([(e["quantity"], e["expiry_date"]) for e in summary["expiring"]], [(D("1500"), later)])

    def test_storekeeper_sees_only_own_branch_orders(self):
        sup = self.supplier()
        self.ok(self.api("post", "/purchase-orders/", {"supplier": sup["id"], "lines": [
            {"item": self.bun.id, "quantity": "1", "unit": self.u["pcs"].id}]}, user=self.store), 201)
        self.assertEqual(self.ok(self.api("get", "/purchase-orders/", user=self.store2))["count"], 0)
        self.assertEqual(self.ok(self.api("get", "/purchase-orders/", user=self.owner))["count"], 1)


class StockOperationTests(InventoryBase):
    def test_wastage_and_adjustment(self):
        self.opening(self.cheese, 1000, "1.5")
        resp = self.api("post", "/inventory/adjust/", {"item": self.cheese.id, "type": "wastage", "quantity": "2",
                                                       "unit": self.u["kg"].id, "reason": "Spoiled"}, user=self.store)
        self.assertEqual(resp.status_code, 400)
        move = self.ok(self.api("post", "/inventory/adjust/", {"item": self.cheese.id, "type": "wastage",
                                "quantity": "200", "reason": "Spoiled"}, user=self.store), 201)
        self.assertEqual(move["value"], "-300.00")
        self.ok(self.api("post", "/inventory/adjust/", {"item": self.cheese.id, "type": "adjustment",
                         "quantity": "-50", "reason": "Recount"}, user=self.store), 201)
        self.assertEqual(self.qty(self.cheese), D("750"))
        items = self.ok(self.api("get", "/inventory/items/", user=self.store))["results"]
        cheese = next(i for i in items if i["id"] == self.cheese.id)
        self.assertEqual((cheese["quantity"], cheese["stock_value"]), (D("750"), D("1125.00")))

    def test_transfer_between_branches(self):
        self.opening(self.patty, 3000, "0.9")
        t = self.ok(self.api("post", "/inventory/transfers/", {"to_branch": self.branch2.id, "lines": [
            {"item": self.patty.id, "quantity": "1000"}]}, user=self.store), 201)
        self.assertEqual(t["number"], "TRF-00001")
        self.ok(self.api("post", f"/inventory/transfers/{t['id']}/send/", user=self.store))
        self.assertEqual(self.qty(self.patty), D("2000"))
        self.assertEqual(self.api("post", f"/inventory/transfers/{t['id']}/receive/", user=self.store).status_code, 403)
        done = self.ok(self.api("post", f"/inventory/transfers/{t['id']}/receive/", user=self.store2))
        self.assertEqual(done["status"], "received")
        self.assertEqual(done["total_value"], D("900.00"))
        stock2 = BranchStock.objects.get(item=self.patty, branch=self.branch2)
        self.assertEqual((stock2.quantity, stock2.avg_cost), (D("1000"), D("0.9")))

    def test_cancel_sent_transfer_returns_stock(self):
        self.opening(self.bun, 20, "10")
        t = self.ok(self.api("post", "/inventory/transfers/", {"to_branch": self.branch2.id, "lines": [
            {"item": self.bun.id, "quantity": "5"}]}, user=self.store), 201)
        self.assertEqual(self.api("post", "/inventory/transfers/", {"to_branch": self.branch.id, "lines": [
            {"item": self.bun.id, "quantity": "5"}]}, user=self.store).status_code, 400)
        self.ok(self.api("post", f"/inventory/transfers/{t['id']}/send/", user=self.store))
        self.ok(self.api("post", f"/inventory/transfers/{t['id']}/cancel/", user=self.store))
        self.assertEqual(self.qty(self.bun), D("20"))

    def test_stock_count_posts_variance(self):
        self.opening(self.bun, 40, "10")
        self.opening(self.cheese, 500, "1")
        count = self.ok(self.api("post", "/inventory/counts/", {"items": [self.bun.id, self.cheese.id]},
                                 user=self.store), 201)
        lines = {l["item"]: l["id"] for l in count["lines"]}
        self.ok(self.api("post", f"/inventory/counts/{count['id']}/entries/", {"lines": [
            {"id": lines[self.bun.id], "counted_quantity": "37"}]}, user=self.store))
        self.assertEqual(self.api("post", f"/inventory/counts/{count['id']}/finalize/", user=self.store).status_code, 403)
        done = self.ok(self.api("post", f"/inventory/counts/{count['id']}/finalize/", user=self.manager))
        bun_line = next(l for l in done["lines"] if l["item"] == self.bun.id)
        self.assertEqual((D(bun_line["variance"]), bun_line["variance_value"]), (D("-3"), D("-30.00")))
        self.assertEqual(self.qty(self.bun), D("37"))
        self.assertEqual(self.qty(self.cheese), D("500"))   # not counted = untouched

    def test_permissions_and_units(self):
        self.assertEqual(self.api("get", "/inventory/items/", user=self.cashier).status_code, 403)
        kg = self.u["kg"]
        self.assertEqual(self.api("patch", f"/inventory/units/{kg.id}/", {"factor": "2"}, user=self.manager).status_code, 403)
        sack = self.ok(self.api("post", "/inventory/units/", {"name": "Sack (25 kg)", "symbol": "sack", "kind": "mass",
                                                             "factor": "25000"}, user=self.manager), 201)
        sup = self.supplier()
        self.ok(self.api("post", "/goods-receipts/", {"supplier": sup["id"], "lines": [
            {"item": self.flour.id, "quantity": "2", "unit": sack["id"], "unit_price": "1500"}]}, user=self.store), 201)
        self.assertEqual(self.qty(self.flour), D("50000"))
        resp = self.api("patch", f"/inventory/items/{self.flour.id}/", {"unit": self.u["pcs"].id}, user=self.store)
        self.assertEqual(resp.status_code, 400)


class CategoryIngredientTests(InventoryBase):
    """Default ingredients per menu category, used to start a new dish's recipe."""

    def test_set_and_list_defaults(self):
        cat = self.burger.category
        data = self.ok(self.api("post", "/inventory/category-ingredients/set/", {"category": cat.id, "lines": [
            {"stock_item": self.bun.id, "quantity": "1"},
            {"stock_item": self.patty.id, "quantity": "0.15", "unit": self.u["kg"].id},
            {"stock_item": self.cheese.id},                      # no suggested quantity
        ]}, user=self.manager))
        self.assertEqual([(d["stock_item_name"], d["unit_symbol"]) for d in data],
                         [("Burger bun", "pcs"), ("Beef patty", "kg"), ("Cheddar", "g")])
        self.assertIsNone(data[2]["quantity"])
        # storekeepers can read them but not change them
        rows = self.ok(self.api("get", f"/inventory/category-ingredients/?category={cat.id}", user=self.store))
        self.assertEqual([r["stock_item"] for r in rows], [self.bun.id, self.patty.id, self.cheese.id])
        self.assertEqual(self.api("post", "/inventory/category-ingredients/set/", {"category": cat.id, "lines": []},
                                  user=self.store).status_code, 403)
        # setting again replaces the list
        self.ok(self.api("post", "/inventory/category-ingredients/set/", {"category": cat.id, "lines": [
            {"stock_item": self.cheese.id, "quantity": "25"}]}, user=self.owner))
        rows = self.ok(self.api("get", f"/inventory/category-ingredients/?category={cat.id}", user=self.owner))
        self.assertEqual([(r["stock_item"], r["quantity"]) for r in rows], [(self.cheese.id, "25.000")])

    def test_validation(self):
        cat = self.burger.category
        url = "/inventory/category-ingredients/set/"
        dup = self.api("post", url, {"category": cat.id, "lines": [{"stock_item": self.bun.id}, {"stock_item": self.bun.id}]},
                       user=self.manager)
        self.assertEqual(dup.status_code, 400)
        wrong_unit = self.api("post", url, {"category": cat.id, "lines": [{"stock_item": self.bun.id, "unit": self.u["kg"].id}]},
                              user=self.manager)
        self.assertEqual(wrong_unit.status_code, 400)
        rid2, _owner2 = self.create_restaurant("Other Place", plan=self.pro)
        other_cat = MenuCategory.objects.create(restaurant_id=rid2, name="Theirs")
        self.assertEqual(self.api("post", url, {"category": other_cat.id, "lines": []}, user=self.manager).status_code, 400)
        self.assertEqual(self.ok(self.api("get", f"/inventory/category-ingredients/?category={cat.id}", user=self.manager)), [])

    def test_food_cost_rows_carry_the_category(self):
        rows = self.ok(self.api("get", "/inventory/food-cost/", branch=self.branch))["items"]
        self.assertEqual({r["category_id"] for r in rows}, {self.burger.category_id})
