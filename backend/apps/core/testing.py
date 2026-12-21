"""Shared helpers for RMS tests."""
import io

from django.core.cache import cache
from django.core.management import call_command
from rest_framework.test import APITestCase

from apps.subscriptions.models import Plan
from apps.users.models import User

PASSWORD = "Str0ng-pass-123"


class RMSTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_plans", stdout=io.StringIO())
        cls.starter = Plan.objects.get(code="starter")
        cls.basic = Plan.objects.get(code="basic")
        cls.pro = Plan.objects.get(code="pro")
        cls.enterprise = Plan.objects.get(code="enterprise")
        cls.root = User.objects.create_superuser("root", "root@example.com", PASSWORD)

    def setUp(self):
        cache.clear()  # reset login throttling between tests

    # --- helpers ---
    def auth(self, user):
        self.client.force_authenticate(user)

    def logout(self):
        self.client.force_authenticate(None)

    def create_restaurant(self, name="Cafe One", plan=None, owner_username=None, **extra):
        """Create a restaurant through the Root API and return (restaurant_id, owner)."""
        plan = plan or self.starter
        owner_username = owner_username or name.lower().replace(" ", "_") + "_owner"
        self.auth(self.root)
        resp = self.client.post("/api/root/restaurants/", {
            "name": name,
            "plan": plan.id,
            "owner": {"username": owner_username, "password": PASSWORD, "email": f"{owner_username}@example.com"},
            **extra,
        }, format="json")
        assert resp.status_code == 201, resp.data
        self.logout()
        return resp.data["id"], User.objects.get(username=owner_username)
