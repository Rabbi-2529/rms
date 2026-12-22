"""Phase 9: tenant data isolation and permissions, checked on every API endpoint.

Restaurant A is the full demo (``seed_demo``: every module has data). Restaurant B is a second customer.
For every endpoint on the tenant router the tests check that B's owner (and A's branch staff on another
branch) cannot list, open, change or delete A's records, also not by sending A's branch in ``X-Branch-ID``.
New endpoints are covered automatically when they are added to the router.
"""
import io
import logging

from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.mixins import TenantScopedMixin
from apps.subscriptions.models import Plan
from apps.tenants.models import Branch, Restaurant
from apps.users.models import User
from config.urls import root_router, tenant_router

# shared by design: the plan catalogue and the built-in units are the same for every restaurant
SHARED = {"plans", "inventory/units"}
DENIED = {401, 403, 404, 405}


def _client(user=None, branch=None):
    c = APIClient()
    if user:
        c.force_authenticate(user)
    if branch:
        c.credentials(HTTP_X_BRANCH_ID=str(branch))
    return c


def _ids(resp):
    if resp.status_code != 200:
        return []
    data = resp.data
    rows = data.get("results", data) if isinstance(data, dict) else data
    return [r["id"] for r in rows if isinstance(r, dict) and "id" in r] if isinstance(rows, list) else []


def _owned_by(viewset, pk, restaurant_id):
    """Is object pk of this endpoint a record of the given restaurant?"""
    model = viewset.queryset.model if getattr(viewset, "queryset", None) is not None else None
    if model is None:
        return True
    field = getattr(viewset, "restaurant_field", "restaurant")
    if not any(f.name == field.split("__")[0] for f in model._meta.get_fields()):
        return True
    return model.objects.filter(pk=pk, **{field: restaurant_id}).exists()


@override_settings(DEBUG=True)
class TenantIsolationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", verbosity=0, stdout=io.StringIO())
        cls.a = Restaurant.objects.get(name="Demo Kitchen")
        cls.a_owner = User.objects.get(username="demo_owner")
        cls.a_main = cls.a.branches.get(is_main=True)
        # a second branch in A, with its own manager
        cls.a_second = Branch.objects.create(restaurant=cls.a, name="Second Branch", code="B2")
        cls.a_mgr2 = User.objects.create_user("mgr2", password="x" * 12, role="manager", restaurant=cls.a, branch=cls.a_second)
        # restaurant B
        root = User.objects.get(username="root")
        c = _client(root)
        r = c.post("/api/root/restaurants/", {
            "name": "Other Cafe", "plan": Plan.objects.get(code="pro").id,
            "owner": {"username": "b_owner", "password": "x" * 12}}, format="json")
        assert r.status_code == 201, r.data
        cls.b = Restaurant.objects.get(pk=r.data["id"])
        cls.b_owner = User.objects.get(username="b_owner")
        cls.b_main = cls.b.branches.get(is_main=True)

        # up to 3 records of A per endpoint, seen by A's owner on the main branch
        cls.samples = {}
        a = _client(cls.a_owner, cls.a_main.id)
        for prefix, viewset, basename in tenant_router.registry:
            ids = [pk for pk in _ids(a.get(f"/api/{prefix}/")) if _owned_by(viewset, pk, cls.a.id)]
            cls.samples[prefix] = (viewset, ids[:3])

    def test_the_demo_gives_data_to_check(self):
        with_data = [p for p, (_, ids) in self.samples.items() if ids]
        self.assertGreaterEqual(len(with_data), 35, f"only {len(with_data)} endpoints have demo data: {with_data}")

    def test_other_restaurant_cannot_see_or_touch_records(self):
        # B's owner, also when pretending to work in A's branch
        for branch in (None, self.a_main.id):
            b = _client(self.b_owner, branch)
            for prefix, (viewset, ids) in self.samples.items():
                if prefix in SHARED:
                    continue
                with self.subTest(endpoint=prefix, branch_header=branch):
                    listed = b.get(f"/api/{prefix}/")
                    if branch:   # A's branch is not B's: refused, or ignored
                        self.assertTrue(listed.status_code in DENIED | {400} or not set(_ids(listed)) & set(ids))
                    else:
                        self.assertFalse(set(_ids(listed)) & set(ids), "A's records in B's list")
                    for pk in ids:
                        url = f"/api/{prefix}/{pk}/"
                        self.assertIn(b.get(url).status_code, DENIED | {400}, f"GET {url}")
                        self.assertIn(b.patch(url, {}, format="json").status_code, DENIED | {400}, f"PATCH {url}")
                        self.assertIn(b.delete(url).status_code, DENIED | {400}, f"DELETE {url}")
                        self.assertTrue(_owned_by(viewset, pk, self.a.id), f"{url} was deleted by another restaurant")

    def test_branch_staff_only_see_their_branch(self):
        m = _client(self.a_mgr2)
        checked = 0
        for prefix, (viewset, ids) in self.samples.items():
            # every endpoint that limits branch staff to their branch (TenantScopedMixin with a branch_field)
            if not issubclass(viewset, TenantScopedMixin) or not getattr(viewset, "branch_field", None):
                continue
            model = viewset.queryset.model
            field = viewset.branch_field
            main_ids = [pk for pk in ids if model.objects.filter(pk=pk, **{field: self.a_main.id}).exists()]
            checked += bool(main_ids)
            with self.subTest(endpoint=prefix):
                self.assertFalse(set(_ids(m.get(f"/api/{prefix}/"))) & set(main_ids), "main-branch records listed")
                for pk in main_ids:
                    self.assertIn(m.get(f"/api/{prefix}/{pk}/").status_code, DENIED, f"{prefix}/{pk}")
        self.assertGreaterEqual(checked, 15, "too few branch endpoints had main-branch data")

    def test_sign_in_is_needed_everywhere(self):
        logging.disable(logging.WARNING)            # 40 "Unauthorized" lines
        self.addCleanup(logging.disable, logging.NOTSET)
        anon = _client()
        for prefix, _viewset, _ in tenant_router.registry:
            with self.subTest(endpoint=prefix):
                self.assertEqual(anon.get(f"/api/{prefix}/").status_code, 401)
        for path in ("/api/auth/me/", "/api/restaurant/", "/api/reports/", "/api/reports/dashboard/",
                     "/api/reports/sales-summary/", "/api/menu/pos/", "/api/pos-settings/"):
            with self.subTest(path=path):
                self.assertEqual(anon.get(path).status_code, 401)

    def test_restaurants_cannot_use_root_endpoints(self):
        for user in (self.a_owner, self.b_owner, self.a_mgr2):
            c = _client(user)
            for prefix, _viewset, _ in root_router.registry:
                with self.subTest(user=user.username, endpoint=prefix):
                    self.assertEqual(c.get(f"/api/root/{prefix}/").status_code, 403)

    def test_reports_and_dashboard_stay_in_the_restaurant(self):
        b = _client(self.b_owner)
        rep = b.get("/api/reports/sales-summary/").data
        self.assertEqual(rep["restaurant"], "Other Cafe")
        self.assertEqual(b.get("/api/reports/sales-summary/", {"branch": self.a_main.id}).status_code, 400)
        self.assertEqual(b.get("/api/restaurant/").data["name"], "Other Cafe")
        self.assertIn(b.get("/api/reports/dashboard/", {"branch": self.a_main.id}).status_code, {400, 404})
