from django.db import transaction
from django.db.models import ProtectedError
from rest_framework.exceptions import ValidationError


class ProtectedDestroyMixin:
    """Turn "this row is still used" database errors into a clear 400."""

    protected_message = "This record is in use. Deactivate it instead of deleting."

    def perform_destroy(self, instance):
        try:
            with transaction.atomic():  # also rolls back the audit row
                super().perform_destroy(instance)
        except ProtectedError:
            raise ValidationError(self.protected_message)
