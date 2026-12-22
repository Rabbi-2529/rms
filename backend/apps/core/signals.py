"""Signals other modules listen to.

``document_done`` is sent when a business document is final (goods received, goods returned,
supplier paid, shift closed...). Accounts posts its journal entry from it.
"""
from django.dispatch import Signal

document_done = Signal()  # kwargs: kind (str), instance
