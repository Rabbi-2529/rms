from decimal import Decimal

from apps.core.testing import PASSWORD, RMSTestCase
from apps.menu.models import BranchMenuItem, ItemVariant, MenuCategory, MenuItem, Modifier, ModifierGroup
from apps.orders.models import Kot, Order, PosSettings
from apps.tables.models import Table
from apps.tenants.models import Branch, Restaurant
from apps.users.models import User


class OmsTestCase(RMSTestCase):
    plan_code = "pro"

    def setUp(self):
        super().setUp()
        plan = {"pro": self.pro, "enterprise": self.enterprise, "starter": self.starter}[self.plan_code]
        self.rid, self.owner = self.create_restaurant("Bistro", plan=plan)
        self.restaurant = Restaurant.objects.get(pk=self.rid)
        self.branch = Branch.objects.get(restaurant=self.restaurant, is_main=True)
        self.branch2 = Branch.objects.create(restaurant=self.restaurant, name="Second", code="B2")

        self.manager = self.make_user("mgr", "manager")
        self.cashier = self.make_user("cash", "cashier")
        self.waiter = self.make_user("wait", "waiter")
        self.chef = self.make_user("chef", "chef")
        self.cashier2 = self.make_user("cash2", "cashier", branch=self.branch2)

        PosSettings.objects.update_or_create(restaurant=self.restaurant, defaults={
            "default_tax_rate": Decimal("5"), "service_charge_rate": Decimal("10"),
            "cashier_max_discount_percent": Decimal("10"),
        })
        cat = MenuCategory.objects.create(restaurant=self.restaurant, name="Mains")
        drinks = MenuCategory.objects.create(restaurant=self.restaurant, name="Drinks")
        self.extras = ModifierGroup.objects.create(restaurant=self.restaurant, name="Extras", max_select=2)
        self.cheese = Modifier.objects.create(group=self.extras, name="Cheese", price=Decimal("30"))
        self.bacon = Modifier.objects.create(group=self.extras, name="Bacon", price=Decimal("50"))
        self.burger = MenuItem.objects.create(restaurant=self.restaurant, category=cat, name="Burger",
                                              price=Decimal("200"))
        self.burger.modifier_groups.add(self.extras)
        self.pizza = MenuItem.objects.create(restaurant=self.restaurant, category=cat, name="Pizza",
                                             price=Decimal("300"))
        self.pizza_large = ItemVariant.objects.create(item=self.pizza, name="Large", price=Decimal("450"))
        ItemVariant.objects.create(item=self.pizza, name="Regular", price=Decimal("300"))
        self.cola = MenuItem.objects.create(restaurant=self.restaurant, category=drinks, name="Cola",
                                            price=Decimal("50"), tax_rate=Decimal("15"), kitchen_station="bar")
        self.t1 = Table.objects.create(restaurant=self.restaurant, branch=self.branch, name="T1")
        self.t2 = Table.objects.create(restaurant=self.restaurant, branch=self.branch, name="T2")

    def make_user(self, username, role, branch=None):
        user = User(username=username, role=role, restaurant=self.restaurant, branch=branch or self.branch)
        user.set_password(PASSWORD)
        user.save()
        return user

    def new_order(self, user=None, items=None, **extra):
        self.auth(user or self.waiter)
        payload = {"order_type": "dine_in", "table": self.t1.id, "items": items if items is not None else [
            {"menu_item": self.burger.id, "quantity": 2, "modifiers": [self.cheese.id]},
            {"menu_item": self.cola.id},
        ], **extra}
        resp = self.client.post("/api/orders/", payload, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        return resp.data

    def open_shift(self, user, cash="1000"):
        self.auth(user)
        resp = self.client.post("/api/shifts/open/", {"opening_cash": cash}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        return resp.data


class PricingTests(OmsTestCase):
    def test_totals_with_modifiers_discount_service_charge_and_item_tax(self):
        order = self.new_order()
        self.assertEqual(order["subtotal"], "510.00")  # 2 x (200 + 30) + 50
        self.auth(self.manager)
        resp = self.client.post(f"/api/orders/{order['id']}/discount/",
                                {"discount_type": "percent", "value": "10", "reason": "Regular"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        d = resp.data
        self.assertEqual(d["discount_amount"], "51.00")
        self.assertEqual(d["tax_amount"], "27.45")        # 460*.9*5% + 50*.9*15%
        self.assertEqual(d["service_charge_amount"], "45.90")  # 10% of 459
        self.assertEqual(d["total"], "532.35")

    def test_takeaway_has_no_service_charge(self):
        order = self.new_order(order_type="takeaway", table=None)
        self.assertEqual(order["service_charge_amount"], "0.00")
        self.assertIsNone(order["table"])

    def test_offline_app_order_sent_twice_is_made_once(self):
        first = self.new_order(order_type="takeaway", table=None, client_ref="pos-1a2b3c4d")
        self.auth(self.waiter)
        again = self.client.post("/api/orders/", {"order_type": "takeaway", "client_ref": "pos-1a2b3c4d",
                                                  "items": [{"menu_item": self.cola.id}]}, format="json")
        self.assertEqual(again.status_code, 200, again.data)
        self.assertEqual(again.data["id"], first["id"])
        self.assertEqual(len(again.data["items"]), 2)                 # the first copy, not the second
        other = self.new_order(order_type="takeaway", table=None, client_ref="pos-9z8y7x6w")
        self.assertNotEqual(other["id"], first["id"])
        bad = self.client.post("/api/orders/", {"order_type": "takeaway", "client_ref": "x"}, format="json")
        self.assertEqual(bad.status_code, 400)

    def test_cashier_discount_limit(self):
        order = self.new_order()
        self.auth(self.cashier)
        url = f"/api/orders/{order['id']}/discount/"
        self.assertEqual(self.client.post(url, {"discount_type": "percent", "value": "15"}, format="json")
                         .status_code, 403)
        self.assertEqual(self.client.post(url, {"discount_type": "flat", "value": "50"}, format="json")
                         .status_code, 200)
        self.auth(self.waiter)  # waiters cannot discount at all
        self.assertEqual(self.client.post(url, {"discount_type": "flat", "value": "5"}, format="json")
                         .status_code, 403)

    def test_variant_required_and_modifier_rules(self):
        self.auth(self.waiter)
        base = {"order_type": "takeaway"}
        resp = self.client.post("/api/orders/", {**base, "items": [{"menu_item": self.pizza.id}]}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/orders/", {**base, "items": [
            {"menu_item": self.pizza.id, "variant": self.pizza_large.id}]}, format="json")
        self.assertEqual(resp.data["total"], "472.50")  # 450 + 5% VAT
        third = Modifier.objects.create(group=self.extras, name="Egg", price=Decimal("20"))
        resp = self.client.post("/api/orders/", {**base, "items": [
            {"menu_item": self.burger.id, "modifiers": [self.cheese.id, self.bacon.id, third.id]}]}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/orders/", {**base, "items": [
            {"menu_item": self.cola.id, "modifiers": [self.cheese.id]}]}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_branch_price_and_availability(self):
        BranchMenuItem.objects.create(branch=self.branch, item=self.cola, price=Decimal("60"))
        order = self.new_order(order_type="takeaway", table=None, items=[{"menu_item": self.cola.id}])
        self.assertEqual(order["subtotal"], "60.00")
        BranchMenuItem.objects.filter(item=self.cola).update(is_available=False)
        self.auth(self.waiter)
        resp = self.client.post("/api/orders/", {"order_type": "takeaway", "items": [{"menu_item": self.cola.id}]},
                                format="json")
        self.assertEqual(resp.status_code, 400)

    def test_daily_order_numbers(self):
        a = self.new_order()
        b = self.new_order()
        self.assertEqual((a["number"], b["number"]), ("0001", "0002"))

    def test_dine_in_needs_table_and_delivery_needs_address(self):
        self.auth(self.waiter)
        self.assertEqual(self.client.post("/api/orders/", {"order_type": "dine_in"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/orders/", {"order_type": "delivery", "customer_phone": "1"},
                                          format="json").status_code, 400)


class KitchenTests(OmsTestCase):
    def test_send_kot_groups_by_station_and_status_flow(self):
        order = self.new_order()
        self.auth(self.waiter)
        resp = self.client.post(f"/api/orders/{order['id']}/send-kot/")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(sorted(k["station"] for k in resp.data), ["bar", "kitchen"])
        kitchen = next(k for k in resp.data if k["station"] == "kitchen")
        self.assertEqual(self.client.post(f"/api/orders/{order['id']}/send-kot/").status_code, 400)  # nothing new

        url = f"/api/kots/{kitchen['id']}/status/"
        self.assertEqual(self.client.post(url, {"status": "preparing"}).status_code, 403)  # waiter
        self.auth(self.chef)
        self.assertEqual(self.client.get("/api/kots/?status__in=new,preparing").data["count"], 2)
        self.assertEqual(self.client.post(url, {"status": "preparing"}).status_code, 200)
        self.assertEqual(self.client.post(url, {"status": "ready"}).status_code, 200)
        self.assertEqual(self.client.post(url, {"status": "preparing"}).status_code, 400)  # no going back
        self.auth(self.waiter)
        resp = self.client.post(url, {"status": "served"})
        self.assertEqual(resp.data["status"], "served")
        self.assertTrue(all(i["status"] == "served" for i in resp.data["items"]))

    def test_kot_print_text_and_reprint(self):
        order = self.new_order()
        self.auth(self.waiter)
        kot_id = self.client.post(f"/api/orders/{order['id']}/send-kot/").data[0]["id"]
        first = self.client.post(f"/api/kots/{kot_id}/print/").data["text"]
        self.assertIn("Table T1", first)
        self.assertNotIn("REPRINT", first)
        self.assertIn("REPRINT #1", self.client.get(f"/api/kots/{kot_id}/print/").data["text"])

    def test_create_with_send_to_kitchen(self):
        order = self.new_order(send_to_kitchen=True)
        self.assertEqual(len(order["kots"]), 2)

    def test_edit_before_kitchen_void_after(self):
        order = self.new_order()
        burger_line = next(i for i in order["items"] if i["name"] == "Burger")
        self.auth(self.waiter)
        url = f"/api/orders/{order['id']}/items/{burger_line['id']}/"
        resp = self.client.patch(url, {"quantity": 1}, format="json")
        self.assertEqual(resp.data["subtotal"], "280.00")
        self.client.post(f"/api/orders/{order['id']}/send-kot/")
        self.assertEqual(self.client.patch(url, {"quantity": 3}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 403)  # waiter cannot void
        self.auth(self.manager)
        self.assertEqual(self.client.delete(url, {}, format="json").status_code, 400)  # reason needed
        resp = self.client.delete(url, {"reason": "Customer changed mind"}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["subtotal"], "50.00")
        kitchen = Kot.objects.get(order_id=order["id"], station="kitchen")
        self.assertEqual(kitchen.status, Kot.Status.CANCELLED)


class PaymentAndShiftTests(OmsTestCase):
    def test_split_payment_cash_change_completes_order_and_shift_report(self):
        order = self.new_order()  # 510 + VAT (460*5% + 50*15% = 30.50) + 10% service 51 = 591.50
        self.assertEqual(order["total"], "591.50")
        self.assertEqual(Table.objects.get(pk=self.t1.id).status, "occupied")

        self.auth(self.cashier)
        pay = f"/api/orders/{order['id']}/pay/"
        resp = self.client.post(pay, {"method": "card", "amount": "200", "reference": "SLIP1"}, format="json")
        self.assertEqual(resp.status_code, 400)  # no open shift
        self.open_shift(self.cashier, "1000")
        resp = self.client.post(pay, {"method": "card", "amount": "200", "reference": "SLIP1"}, format="json")
        self.assertEqual(resp.data["payment_status"], "partial")
        self.assertEqual(self.client.post(pay, {"method": "card", "amount": "999"}, format="json").status_code, 400)
        resp = self.client.post(pay, {"method": "cash", "tendered": "500"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["status"], "completed")
        self.assertEqual(resp.data["payments"][1]["amount"], "391.50")
        self.assertEqual(resp.data["payments"][1]["change_amount"], "108.50")
        self.assertEqual(len(resp.data["kots"]), 2)  # unsent items went to the kitchen on payment
        self.assertEqual(Table.objects.get(pk=self.t1.id).status, "free")

        receipt = self.client.get(f"/api/orders/{order['id']}/receipt/").data["text"]
        self.assertIn("2 x Burger", receipt)
        self.assertIn("591.50", receipt)
        self.assertIn("Change", receipt)

        current = self.client.get("/api/shifts/current/").data
        self.assertEqual(current["report"]["payments"], {"card": "200.00", "cash": "391.50"})
        self.assertEqual(current["report"]["cash"]["expected"], "1391.50")
        shift_id = current["shift"]["id"]
        self.client.post(f"/api/shifts/{shift_id}/cash-movement/", {"type": "out", "amount": "100",
                                                                    "reason": "Bought ice"}, format="json")
        resp = self.client.post(f"/api/shifts/{shift_id}/close/", {"closing_cash": "1290"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["expected_cash"], "1291.50")
        self.assertEqual(resp.data["cash_difference"], "-1.50")
        self.assertEqual(resp.data["report"]["orders_completed"], 1)
        self.assertEqual(self.client.post(pay, {"method": "cash", "amount": "1"}, format="json").status_code, 400)

    def test_one_open_shift_and_waiter_cannot_take_payment(self):
        self.open_shift(self.cashier)
        self.assertEqual(self.client.post("/api/shifts/open/", {"opening_cash": "0"}, format="json").status_code,
                         400)
        order = self.new_order()
        self.auth(self.waiter)
        self.assertEqual(self.client.post(f"/api/orders/{order['id']}/pay/", {"method": "cash", "amount": "10"},
                                          format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/shifts/open/", {"opening_cash": "0"}, format="json").status_code,
                         403)

    def test_credit_sale(self):
        order = self.new_order(customer_name="Rahim", customer_phone="0123")
        self.open_shift(self.cashier)
        url = f"/api/orders/{order['id']}/complete/"
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 400)  # still due
        self.assertEqual(self.client.post(url, {"credit": True}, format="json").status_code, 400)  # setting off
        PosSettings.objects.filter(restaurant=self.restaurant).update(allow_credit_sales=True)
        resp = self.client.post(url, {"credit": True}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual((resp.data["status"], resp.data["payment_status"]), ("completed", "unpaid"))
        report = self.client.get("/api/shifts/current/").data["report"]
        self.assertEqual(report["credit_sales_due"], "591.50")

    def test_full_discount_order_can_be_completed(self):
        order = self.new_order()
        self.auth(self.manager)
        self.client.post(f"/api/orders/{order['id']}/discount/", {"discount_type": "percent", "value": "100"},
                         format="json")
        self.open_shift(self.manager)
        resp = self.client.post(f"/api/orders/{order['id']}/complete/", {}, format="json")
        self.assertEqual(resp.data["status"], "completed")


class TableOperationsTests(OmsTestCase):
    def test_cancel_rules(self):
        unsent = self.new_order()
        resp = self.client.post(f"/api/orders/{unsent['id']}/cancel/", {"reason": "Left"}, format="json")
        self.assertEqual(resp.data["status"], "cancelled")
        self.assertEqual(Table.objects.get(pk=self.t1.id).status, "free")

        sent = self.new_order(send_to_kitchen=True)
        url = f"/api/orders/{sent['id']}/cancel/"
        self.assertEqual(self.client.post(url, {"reason": "x"}, format="json").status_code, 403)
        self.auth(self.manager)
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 400)
        resp = self.client.post(url, {"reason": "Kitchen closed"}, format="json")
        self.assertEqual(resp.data["status"], "cancelled")
        self.assertTrue(all(k["status"] == "cancelled" for k in resp.data["kots"]))

    def test_transfer_table(self):
        order = self.new_order()
        resp = self.client.post(f"/api/orders/{order['id']}/transfer/", {"table": self.t2.id}, format="json")
        self.assertEqual(resp.data["table"], self.t2.id)
        self.assertEqual(Table.objects.get(pk=self.t1.id).status, "free")
        self.assertEqual(Table.objects.get(pk=self.t2.id).status, "occupied")

    def test_merge_orders(self):
        a = self.new_order()
        b = self.new_order(table=self.t2.id, items=[{"menu_item": self.cola.id, "quantity": 2}], send_to_kitchen=True)
        resp = self.client.post(f"/api/orders/{a['id']}/merge/", {"orders": [b["id"]]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["subtotal"], "610.00")
        self.assertEqual(len(resp.data["kots"]), 1)
        self.assertEqual(Order.objects.get(pk=b["id"]).status, "cancelled")
        self.assertEqual(Table.objects.get(pk=self.t2.id).status, "free")

    def test_split_order(self):
        order = self.new_order()
        burger = next(i for i in order["items"] if i["name"] == "Burger")
        resp = self.client.post(f"/api/orders/{order['id']}/split/",
                                {"items": [{"item": burger["id"], "quantity": 1}]}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["subtotal"], "230.00")
        self.assertEqual(resp.data["table"], self.t1.id)
        original = self.client.get(f"/api/orders/{order['id']}/").data
        self.assertEqual(original["subtotal"], "280.00")
        cola = next(i for i in order["items"] if i["name"] == "Cola")
        resp = self.client.post(f"/api/orders/{order['id']}/split/",
                                {"items": [{"item": burger["id"], "quantity": 1}, {"item": cola["id"], "quantity": 1}]},
                                format="json")
        self.assertEqual(resp.status_code, 400)  # would empty the original

    def test_table_floor_plan_shows_open_orders(self):
        self.new_order()
        self.auth(self.cashier)
        tables = {t["name"]: t for t in self.client.get("/api/tables/").data["results"]}
        self.assertEqual(tables["T1"]["status"], "occupied")
        self.assertEqual(len(tables["T1"]["open_orders"]), 1)


class AccessTests(OmsTestCase):
    def test_branch_isolation_and_owner_branch_header(self):
        order = self.new_order()
        self.auth(self.cashier2)
        self.assertEqual(self.client.get(f"/api/orders/{order['id']}/").status_code, 404)
        self.assertEqual(self.client.get("/api/orders/").data["count"], 0)
        self.auth(self.owner)
        self.assertEqual(self.client.get("/api/orders/").data["count"], 1)
        self.assertEqual(self.client.get("/api/orders/", HTTP_X_BRANCH_ID=str(self.branch2.id)).data["count"], 0)
        resp = self.client.post("/api/orders/", {"order_type": "takeaway",
                                                 "items": [{"menu_item": self.cola.id}]}, format="json")
        self.assertEqual(resp.status_code, 400)  # owner must choose a branch
        resp = self.client.post("/api/orders/", {"order_type": "takeaway", "items": [{"menu_item": self.cola.id}]},
                                format="json", HTTP_X_BRANCH_ID=str(self.branch2.id))
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["branch"], self.branch2.id)

    def test_table_of_other_branch_rejected(self):
        other = Table.objects.create(restaurant=self.restaurant, branch=self.branch2, name="X1")
        self.auth(self.waiter)
        resp = self.client.post("/api/orders/", {"order_type": "dine_in", "table": other.id,
                                                 "items": [{"menu_item": self.cola.id}]}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_menu_permissions(self):
        self.auth(self.manager)
        payload = {"category": self.burger.category_id, "name": "Fries", "price": "80"}
        self.assertEqual(self.client.post("/api/menu/items/", payload, format="json").status_code, 403)
        resp = self.client.post(f"/api/menu/items/{self.cola.id}/branch-setting/", {"is_available": False},
                                format="json")
        self.assertEqual(resp.status_code, 200)
        pos_menu = self.client.get("/api/menu/pos/").data
        cola = [i for c in pos_menu["categories"] for i in c["items"] if i["name"] == "Cola"][0]
        self.assertFalse(cola["available"])

        self.auth(self.owner)
        resp = self.client.post("/api/menu/items/", {**payload, "variants": [{"name": "Big", "price": "120"}]},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.new_order(items=[{"menu_item": self.burger.id}])
        self.auth(self.owner)
        self.assertEqual(self.client.delete(f"/api/menu/items/{self.burger.id}/").status_code, 400)  # in use

    def test_chef_cannot_take_orders_and_pos_settings_owner_only(self):
        self.auth(self.chef)
        self.assertEqual(self.client.get("/api/orders/").status_code, 403)
        self.assertEqual(self.client.get("/api/kots/").status_code, 200)
        self.assertEqual(self.client.patch("/api/pos-settings/", {"service_charge_rate": "5"}, format="json")
                         .status_code, 403)
        self.auth(self.owner)
        resp = self.client.patch("/api/pos-settings/", {"service_charge_rate": "5"}, format="json")
        self.assertEqual(resp.data["service_charge_rate"], "5.00")

    def test_api_keys_need_api_module(self):
        self.auth(self.owner)
        resp = self.client.post("/api/integration-keys/", {"name": "Web"}, format="json",
                                HTTP_X_BRANCH_ID=str(self.branch.id))
        self.assertEqual(resp.status_code, 403)  # Pro plan has no "api"


class IntegrationTests(OmsTestCase):
    plan_code = "enterprise"

    def test_online_order_flow(self):
        self.auth(self.owner)
        resp = self.client.post("/api/integration-keys/", {"name": "Website"}, format="json",
                                HTTP_X_BRANCH_ID=str(self.branch.id))
        self.assertEqual(resp.status_code, 201, resp.data)
        key = resp.data["key"]
        self.logout()

        self.assertEqual(self.client.get("/api/integrations/menu/", HTTP_X_API_KEY="bad").status_code, 401)
        menu = self.client.get("/api/integrations/menu/", HTTP_X_API_KEY=key).data
        self.assertIn("Burger", [i["name"] for i in menu["items"]])

        payload = {"external_ref": "WEB-1", "customer_name": "Karim", "customer_phone": "0199",
                   "delivery_address": "Road 1", "paid_online": True, "payment_reference": "PAY-1",
                   "items": [{"menu_item": self.burger.id, "modifiers": [self.bacon.id]}]}
        resp = self.client.post("/api/integrations/orders/", payload, format="json", HTTP_X_API_KEY=key)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["status"], "completed")
        self.assertEqual(len(resp.data["kitchen"]), 1)
        self.assertEqual(self.client.post("/api/integrations/orders/", payload, format="json",
                                          HTTP_X_API_KEY=key).status_code, 400)  # duplicate
        status = self.client.get("/api/integrations/orders/WEB-1/", HTTP_X_API_KEY=key).data
        self.assertEqual(status["payment_status"], "paid")

        order = Order.objects.get(external_ref="WEB-1")
        self.assertEqual((order.source, order.order_type, order.branch_id), ("online", "delivery", self.branch.id))
        self.assertEqual(order.service_charge_amount, Decimal("0.00"))

        self.auth(self.owner)
        key_id = self.client.get("/api/integration-keys/").data["results"][0]["id"]
        self.client.post(f"/api/integration-keys/{key_id}/deactivate/")
        self.logout()
        self.assertEqual(self.client.get("/api/integrations/menu/", HTTP_X_API_KEY=key).status_code, 401)
