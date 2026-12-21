"""Helpers to write AuditLog rows."""
from django.db import models

from .models import AuditLog

SENSITIVE_KEYS = {"password", "new_password", "old_password", "pos_pin", "pin", "token"}


def jsonable(value):
    """Turn validated serializer data into JSON-safe data, dropping secrets."""
    if isinstance(value, models.Model):
        return value.pk
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items() if k not in SENSITIVE_KEYS}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def get_client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def _restaurant_and_branch(instance):
    from apps.tenants.models import Branch, Restaurant

    if instance is None:
        return None, None
    if isinstance(instance, Restaurant):
        return instance, None
    if isinstance(instance, Branch):
        return instance.restaurant, instance
    restaurant = getattr(instance, "restaurant", None)
    branch = getattr(instance, "branch", None)
    return restaurant, branch


def log_action(action, *, request=None, actor=None, instance=None, restaurant=None, branch=None,
               changes=None, description=""):
    if actor is None and request is not None and getattr(request, "user", None) is not None:
        actor = request.user if request.user.is_authenticated else None
    inst_restaurant, inst_branch = _restaurant_and_branch(instance)
    restaurant = restaurant or inst_restaurant
    if restaurant is None and actor is not None and getattr(actor, "restaurant_id", None):
        restaurant = actor.restaurant
    return AuditLog.objects.create(
        actor=actor,
        restaurant=restaurant,
        branch=branch or inst_branch,
        action=action,
        description=description[:255],
        target_type=instance._meta.label if instance is not None else "",
        target_id=str(instance.pk) if instance is not None and instance.pk is not None else "",
        target_repr=str(instance)[:255] if instance is not None else "",
        changes=jsonable(changes or {}),
        ip_address=get_client_ip(request),
    )


class AuditMixin:
    """ViewSet mixin: logs create / update / delete.

    Override ``get_create_kwargs`` to inject values such as the restaurant.
    """

    def get_create_kwargs(self):
        return {}

    def perform_create(self, serializer):
        instance = serializer.save(**self.get_create_kwargs())
        log_action(AuditLog.Action.CREATE, request=self.request, instance=instance,
                   changes=serializer.validated_data)
        return instance

    def perform_update(self, serializer):
        instance = serializer.save()
        log_action(AuditLog.Action.UPDATE, request=self.request, instance=instance,
                   changes=serializer.validated_data)
        return instance

    def perform_destroy(self, instance):
        log_action(AuditLog.Action.DELETE, request=self.request, instance=instance)
        instance.delete()
