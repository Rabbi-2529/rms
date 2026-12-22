"""Signals other modules listen to (inventory deducts recipe stock, later accounts posts sales)."""
from django.dispatch import Signal

# Sent inside the closing transaction when an order becomes completed. kwargs: order, user
order_completed = Signal()
