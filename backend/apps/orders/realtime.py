"""Push live events to the kitchen display, POS and waiter apps of a branch.

Clients connect to ``ws://<host>/ws/branch/<branch_id>/?token=<JWT access token>`` and
receive ``{"event": "kot.created" | "kot.updated" | "order.updated" | ..., "data": {...}}``.
"""
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction


def group_name(branch_id):
    return f"branch_{branch_id}"


def broadcast(branch_id, event, data):
    """Send after the current transaction commits (so clients never see rolled-back data)."""
    layer = get_channel_layer()
    if layer is None:
        return

    def _send():
        async_to_sync(layer.group_send)(group_name(branch_id), {"type": "branch.event", "event": event, "data": data})

    transaction.on_commit(_send)
