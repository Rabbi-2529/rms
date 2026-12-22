from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.users.roles import OMS_ROLES, Role, role_has_module

from .realtime import group_name


@database_sync_to_async
def _can_watch(user, branch_id):
    if not user or not user.is_authenticated or user.is_root or not user.restaurant_id:
        return False
    restaurant = user.restaurant
    if not restaurant.is_active or not restaurant.has_module("oms") or not role_has_module(user.role, "oms"):
        return False
    if user.role not in OMS_ROLES | {Role.RIDER}:  # riders get the delivery updates
        return False
    if user.branch_id:
        return user.branch_id == branch_id
    return restaurant.branches.filter(pk=branch_id, is_active=True).exists()


class BranchEventsConsumer(AsyncJsonWebsocketConsumer):
    """ws/branch/<branch_id>/?token=<access JWT> -> live KOT / order / table events."""

    async def connect(self):
        self.branch_id = int(self.scope["url_route"]["kwargs"]["branch_id"])
        if not await _can_watch(self.scope.get("user"), self.branch_id):
            await self.close(code=4403)
            return
        self.group = group_name(self.branch_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self.send_json({"event": "connected", "data": {"branch": self.branch_id}})

    async def disconnect(self, code):
        if hasattr(self, "group"):
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":
            await self.send_json({"event": "pong", "data": {}})

    async def branch_event(self, message):
        await self.send_json({"event": message["event"], "data": message["data"]})
