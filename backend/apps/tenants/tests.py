from datetime import timedelta

from django.utils import timezone

from apps.core.testing import PASSWORD, RMSTestCase
from apps.subscriptions.models import Subscription
from apps.tenants.models import Branch, Restaurant
from apps.users.models import User
from apps.users.roles import Role


class RootCreatesRestaurantTests(RMSTestCase):
    def test_root_creates_restaurant_owner_main_branch_and_subscription(self):
        rid, owner = self.create_restaurant("Cafe One", plan=self.basic)
        restaurant = Restaurant.objects.get(pk=rid)
        self.assertEqual(restaurant.owner, owner)
        self.assertEqual(owner.role, Role.OWNER)
        self.assertEqual(owner.restaurant, restaurant)
        self.assertEqual(restaurant.branches.get().code, "MAIN")
        self.assertEqual(restaurant.subscription.plan, self.basic)
        self.assertEqual(restaurant.subscription.status, Subscription.Status.ACTIVE)
        self.assertEqual(restaurant.invoices.count(), 1)

    def test_trial_start_has_no_invoice(self):
        rid, _ = self.create_restaurant("Trial Cafe", plan=self.basic, start_trial=True)
        restaurant = Restaurant.objects.get(pk=rid)
        self.assertEqual(restaurant.subscription.status, Subscription.Status.TRIAL)
        self.assertEqual(restaurant.invoices.count(), 0)

    def test_non_root_cannot_use_root_api(self):
        _, owner = self.create_restaurant()
        self.auth(owner)
        self.assertEqual(self.client.get("/api/root/restaurants/").status_code, 403)
        self.assertEqual(self.client.get("/api/root/stats/").status_code, 403)

    def test_root_cannot_use_tenant_api(self):
        self.auth(self.root)
        self.assertEqual(self.client.get("/api/branches/").status_code, 403)


class BranchLimitTests(RMSTestCase):
    def test_starter_plan_cannot_create_second_branch(self):
        _, owner = self.create_restaurant(plan=self.starter)
        self.auth(owner)
        resp = self.client.post("/api/branches/", {"name": "Second"}, format="json")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.data["code"], "branch_limit_reached")
        self.assertEqual(resp.data["limit"], 1)

    def test_basic_plan_allows_three_branches(self):
        _, owner = self.create_restaurant(plan=self.basic)
        self.auth(owner)
        for name in ("Second", "Third"):
            self.assertEqual(self.client.post("/api/branches/", {"name": name}, format="json").status_code, 201)
        resp = self.client.post("/api/branches/", {"name": "Fourth"}, format="json")
        self.assertEqual(resp.status_code, 403)
        usage = self.client.get("/api/restaurant/").data["usage"]["branches"]
        self.assertEqual(usage, {"used": 3, "limit": 3, "can_add": False})

    def test_enterprise_is_unlimited(self):
        _, owner = self.create_restaurant(plan=self.enterprise)
        self.auth(owner)
        for i in range(5):
            self.assertEqual(self.client.post("/api/branches/", {"name": f"B{i}"}, format="json").status_code, 201)
        self.assertIsNone(self.client.get("/api/restaurant/").data["usage"]["branches"]["limit"])

    def test_root_extra_branch_limit_allows_more(self):
        rid, owner = self.create_restaurant(plan=self.starter)
        self.auth(self.root)
        resp = self.client.post(f"/api/root/restaurants/{rid}/branch-access/", {"extra_branch_limit": 1},
                                format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["usage"]["branches"]["limit"], 2)
        self.auth(owner)
        self.assertEqual(self.client.post("/api/branches/", {"name": "Second"}, format="json").status_code, 201)
        self.assertEqual(self.client.post("/api/branches/", {"name": "Third"}, format="json").status_code, 403)

    def test_root_can_switch_off_branch_creation(self):
        rid, owner = self.create_restaurant(plan=self.pro)
        self.auth(self.root)
        self.client.post(f"/api/root/restaurants/{rid}/branch-access/", {"can_create_branch": False}, format="json")
        self.auth(owner)
        resp = self.client.post("/api/branches/", {"name": "Second"}, format="json")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.data["code"], "branch_creation_disabled")

    def test_deactivated_branch_frees_slot_and_reactivation_is_checked(self):
        _, owner = self.create_restaurant(plan=self.basic)
        self.auth(owner)
        b2 = self.client.post("/api/branches/", {"name": "B2"}, format="json").data["id"]
        self.client.post("/api/branches/", {"name": "B3"}, format="json")
        self.assertEqual(self.client.post(f"/api/branches/{b2}/deactivate/").status_code, 200)
        self.assertEqual(self.client.post("/api/branches/", {"name": "B4"}, format="json").status_code, 201)
        resp = self.client.post(f"/api/branches/{b2}/activate/")
        self.assertEqual(resp.status_code, 403)

    def test_main_branch_cannot_be_deactivated_and_branches_cannot_be_deleted(self):
        rid, owner = self.create_restaurant(plan=self.basic)
        main = Branch.objects.get(restaurant_id=rid, is_main=True)
        self.auth(owner)
        self.assertEqual(self.client.post(f"/api/branches/{main.id}/deactivate/").status_code, 400)
        self.assertEqual(self.client.delete(f"/api/branches/{main.id}/").status_code, 405)

    def test_duplicate_branch_code_rejected(self):
        _, owner = self.create_restaurant(plan=self.basic)
        self.auth(owner)
        resp = self.client.post("/api/branches/", {"name": "X", "code": "main"}, format="json")
        self.assertEqual(resp.status_code, 400)


class IsolationAndRoleTests(RMSTestCase):
    def setUp(self):
        super().setUp()
        self.rid_a, self.owner_a = self.create_restaurant("Alpha", plan=self.basic)
        self.rid_b, self.owner_b = self.create_restaurant("Beta", plan=self.basic)
        self.main_a = Branch.objects.get(restaurant_id=self.rid_a, is_main=True)
        self.main_b = Branch.objects.get(restaurant_id=self.rid_b, is_main=True)

    def test_owner_cannot_see_other_restaurant_data(self):
        self.auth(self.owner_a)
        ids = [b["id"] for b in self.client.get("/api/branches/").data["results"]]
        self.assertEqual(ids, [self.main_a.id])
        self.assertEqual(self.client.get(f"/api/branches/{self.main_b.id}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/users/{self.owner_b.id}/").status_code, 404)

    def test_manager_sees_only_own_branch_and_cannot_create_branches(self):
        self.auth(self.owner_a)
        b2 = self.client.post("/api/branches/", {"name": "Alpha 2"}, format="json").data["id"]
        resp = self.client.post("/api/users/", {"username": "mgr_a", "password": PASSWORD, "role": "manager",
                                                "branch": self.main_a.id}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        manager = User.objects.get(username="mgr_a")

        self.auth(manager)
        ids = [b["id"] for b in self.client.get("/api/branches/").data["results"]]
        self.assertEqual(ids, [self.main_a.id])
        self.assertEqual(self.client.get(f"/api/branches/{b2}/").status_code, 404)
        self.assertEqual(self.client.post("/api/branches/", {"name": "Nope"}, format="json").status_code, 403)

    def test_manager_creates_staff_only_in_own_branch_and_not_managers(self):
        self.auth(self.owner_a)
        b2 = self.client.post("/api/branches/", {"name": "Alpha 2"}, format="json").data["id"]
        self.client.post("/api/users/", {"username": "mgr_a", "password": PASSWORD, "role": "manager",
                                         "branch": self.main_a.id}, format="json")
        self.auth(User.objects.get(username="mgr_a"))

        resp = self.client.post("/api/users/", {"username": "cash1", "password": PASSWORD, "role": "cashier"},
                                format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["branch"], self.main_a.id)  # defaults to manager's branch

        resp = self.client.post("/api/users/", {"username": "cash2", "password": PASSWORD, "role": "cashier",
                                                "branch": b2}, format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/users/", {"username": "mgr2", "password": PASSWORD, "role": "manager"},
                                format="json")
        self.assertEqual(resp.status_code, 400)

    def test_cashier_cannot_manage_users(self):
        self.auth(self.owner_a)
        self.client.post("/api/users/", {"username": "cash1", "password": PASSWORD, "role": "cashier",
                                         "branch": self.main_a.id}, format="json")
        self.auth(User.objects.get(username="cash1"))
        self.assertEqual(self.client.get("/api/users/").status_code, 403)

    def test_branch_role_requires_branch_and_owner_role_not_assignable(self):
        self.auth(self.owner_a)
        resp = self.client.post("/api/users/", {"username": "w1", "password": PASSWORD, "role": "waiter"},
                                format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/users/", {"username": "o2", "password": PASSWORD, "role": "owner"},
                                format="json")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/users/", {"username": "acc", "password": PASSWORD, "role": "accountant"},
                                format="json")
        self.assertEqual(resp.status_code, 201)

    def test_cannot_assign_branch_of_other_restaurant(self):
        self.auth(self.owner_a)
        resp = self.client.post("/api/users/", {"username": "w1", "password": PASSWORD, "role": "waiter",
                                                "branch": self.main_b.id}, format="json")
        self.assertEqual(resp.status_code, 400)


class UserLimitTests(RMSTestCase):
    def test_starter_allows_five_users_including_owner(self):
        rid, owner = self.create_restaurant(plan=self.starter)
        main = Branch.objects.get(restaurant_id=rid)
        self.auth(owner)
        for i in range(4):
            resp = self.client.post("/api/users/", {"username": f"s{i}", "password": PASSWORD, "role": "waiter",
                                                    "branch": main.id}, format="json")
            self.assertEqual(resp.status_code, 201, resp.data)
        resp = self.client.post("/api/users/", {"username": "s5", "password": PASSWORD, "role": "waiter",
                                                "branch": main.id}, format="json")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.data["code"], "user_limit_reached")

        # deactivating one frees a slot
        uid = User.objects.get(username="s0").id
        self.client.post(f"/api/users/{uid}/deactivate/")
        resp = self.client.post("/api/users/", {"username": "s5", "password": PASSWORD, "role": "waiter",
                                                "branch": main.id}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(self.client.post(f"/api/users/{uid}/activate/").status_code, 403)


class SuspensionAndSubscriptionTests(RMSTestCase):
    def test_suspended_restaurant_cannot_log_in_or_use_api(self):
        rid, owner = self.create_restaurant()
        self.auth(owner)
        self.assertEqual(self.client.get("/api/branches/").status_code, 200)

        self.auth(self.root)
        self.client.post(f"/api/root/restaurants/{rid}/suspend/", {"reason": "Unpaid"}, format="json")
        self.logout()
        resp = self.client.post("/api/auth/login/", {"username": owner.username, "password": PASSWORD},
                                format="json")
        self.assertEqual(resp.status_code, 401)
        self.auth(User.objects.get(pk=owner.pk))  # fresh from DB, like a real JWT request
        self.assertEqual(self.client.get("/api/branches/").status_code, 403)

        self.auth(self.root)
        self.client.post(f"/api/root/restaurants/{rid}/activate/")
        self.logout()
        resp = self.client.post("/api/auth/login/", {"username": owner.username, "password": PASSWORD},
                                format="json")
        self.assertEqual(resp.status_code, 200)

    def test_expired_subscription_is_read_only(self):
        rid, owner = self.create_restaurant(plan=self.basic)
        sub = Subscription.objects.get(restaurant_id=rid)
        sub.current_period_end = timezone.now() - timedelta(days=30)
        sub.save()
        sub.refresh_status()
        self.assertEqual(sub.status, Subscription.Status.EXPIRED)

        self.auth(owner)
        self.assertEqual(self.client.get("/api/branches/").status_code, 200)
        resp = self.client.post("/api/branches/", {"name": "B2"}, format="json")
        self.assertEqual(resp.status_code, 403)

    def test_grace_period_still_works(self):
        rid, owner = self.create_restaurant(plan=self.basic)
        sub = Subscription.objects.get(restaurant_id=rid)
        sub.current_period_end = timezone.now() - timedelta(days=1)
        sub.save()
        sub.refresh_status()
        self.assertEqual(sub.status, Subscription.Status.GRACE)
        self.auth(owner)
        self.assertEqual(self.client.post("/api/branches/", {"name": "B2"}, format="json").status_code, 201)

    def test_owner_edits_profile_but_not_limits(self):
        rid, owner = self.create_restaurant()
        self.auth(owner)
        resp = self.client.patch("/api/restaurant/", {"phone": "12345", "extra_branch_limit": 50}, format="json")
        self.assertEqual(resp.status_code, 200)
        restaurant = Restaurant.objects.get(pk=rid)
        self.assertEqual(restaurant.phone, "12345")
        self.assertEqual(restaurant.extra_branch_limit, 0)
