import io
from decimal import Decimal

from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.management import call_command
from django.test import TransactionTestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.menu.models import MenuCategory, MenuItem
from apps.orders import services
from apps.orders.routing import JwtQueryAuthMiddleware, websocket_urlpatterns
from apps.subscriptions.models import Plan
from apps.subscriptions.services import start_subscription
from apps.tenants.models import Branch, Restaurant
from apps.users.models import User

ws_app = JwtQueryAuthMiddleware(URLRouter(websocket_urlpatterns))


def _setup():
    call_command("seed_plans", stdout=io.StringIO())
    plan = Plan.objects.get(code="pro")
    users = {}
    for name in ("Alpha", "Beta"):
        r = Restaurant.objects.create(name=name)
        start_subscription(r, plan)
        b = Branch.objects.create(restaurant=r, name="Main", code="MAIN", is_main=True)
        chef = User.objects.create_user(f"chef_{name}", password="x", role="chef", restaurant=r, branch=b)
        users[name] = (r, b, chef)
    r, b, chef = users["Alpha"]
    cat = MenuCategory.objects.create(restaurant=r, name="Mains")
    item = MenuItem.objects.create(restaurant=r, category=cat, name="Soup", price=Decimal("100"))
    order = services.create_order(b, chef, {"order_type": "takeaway", "items": [{"menu_item": item}]})
    return users, order


class KitchenWebsocketTests(TransactionTestCase):
    async def test_kitchen_receives_new_kot_and_other_restaurant_is_refused(self):
        users, order = await sync_to_async(_setup)()
        _, branch, chef = users["Alpha"]
        _, _, other_chef = users["Beta"]

        token = str(AccessToken.for_user(chef))
        comm = WebsocketCommunicator(ws_app, f"/ws/branch/{branch.id}/?token={token}")
        connected, _ = await comm.connect()
        self.assertTrue(connected)
        self.assertEqual((await comm.receive_json_from())["event"], "connected")

        await sync_to_async(services.send_to_kitchen)(order, chef)
        msg = await comm.receive_json_from(timeout=5)
        self.assertEqual(msg["event"], "kot.created")
        self.assertEqual(msg["data"]["items"][0]["name"], "Soup")
        await comm.disconnect()

        for path in (f"/ws/branch/{branch.id}/?token={AccessToken.for_user(other_chef)}",
                     f"/ws/branch/{branch.id}/"):
            comm = WebsocketCommunicator(ws_app, path)
            connected, _ = await comm.connect()
            self.assertFalse(connected)
