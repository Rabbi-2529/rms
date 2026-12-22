from django.core import mail

from apps.core.models import AuditLog
from apps.core.testing import PASSWORD, RMSTestCase
from apps.tenants.models import Branch
from apps.users.models import User


class AuthTests(RMSTestCase):
    def setUp(self):
        super().setUp()
        self.rid, self.owner = self.create_restaurant("Gamma", plan=self.starter)
        self.main = Branch.objects.get(restaurant_id=self.rid)

    def login(self, username, password=PASSWORD):
        return self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")

    def test_login_returns_tokens_profile_and_modules(self):
        resp = self.login(self.owner.username)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("access", resp.data)
        self.assertEqual(resp.data["user"]["role"], "owner")
        # Starter plan has oms + inventory only
        self.assertEqual(resp.data["user"]["modules"], ["inventory", "oms"])
        self.assertTrue(AuditLog.objects.filter(actor=self.owner, action="login").exists())

        token = resp.data["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        me = self.client.get("/api/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["restaurant"]["plan"], "Starter")

    def test_modules_are_plan_and_role_intersection(self):
        self.auth(self.owner)
        self.client.post("/api/users/", {"username": "chef1", "password": PASSWORD, "role": "chef",
                                         "branch": self.main.id}, format="json")
        chef = User.objects.get(username="chef1")
        self.assertEqual(chef.allowed_modules(), ["oms"])
        store = User(role="storekeeper", restaurant_id=self.rid, branch=self.main)
        self.assertEqual(store.allowed_modules(), ["inventory"])
        hr = User(role="hr", restaurant_id=self.rid)
        self.assertEqual(hr.allowed_modules(), [])  # HRM not in Starter

    def test_wrong_password(self):
        self.assertEqual(self.login(self.owner.username, "wrong-pass").status_code, 401)

    def test_pin_login(self):
        self.auth(self.owner)
        self.client.post("/api/users/", {"username": "cash1", "password": PASSWORD, "role": "cashier",
                                         "branch": self.main.id}, format="json")
        cashier = User.objects.get(username="cash1")
        self.assertEqual(self.client.post(f"/api/users/{cashier.id}/set-pin/", {"pin": "4321"}).status_code, 204)
        self.logout()

        resp = self.client.post("/api/auth/pin-login/", {"username": "cash1", "pin": "4321"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["user"]["branch"]["id"], self.main.id)
        resp = self.client.post("/api/auth/pin-login/", {"username": "cash1", "pin": "0000"}, format="json")
        self.assertEqual(resp.status_code, 401)

    def test_refresh_and_logout(self):
        tokens = self.login(self.owner.username).data
        resp = self.client.post("/api/auth/refresh/", {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(resp.status_code, 200)
        new_refresh = resp.data["refresh"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        self.assertEqual(self.client.post("/api/auth/logout/", {"refresh": new_refresh}, format="json").status_code,
                         205)
        self.client.credentials()
        resp = self.client.post("/api/auth/refresh/", {"refresh": new_refresh}, format="json")
        self.assertEqual(resp.status_code, 401)

    def test_change_password(self):
        self.auth(self.owner)
        resp = self.client.post("/api/auth/change-password/",
                                {"old_password": PASSWORD, "new_password": "An0ther-pass-456"}, format="json")
        self.assertEqual(resp.status_code, 204)
        self.logout()
        self.assertEqual(self.login(self.owner.username, "An0ther-pass-456").status_code, 200)

    def test_password_reset_flow(self):
        resp = self.client.post("/api/auth/password-reset/", {"email": self.owner.email}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        link = [line for line in mail.outbox[0].body.splitlines() if "uid=" in line][0]
        query = dict(p.split("=", 1) for p in link.split("?", 1)[1].split("&"))
        resp = self.client.post("/api/auth/password-reset/confirm/",
                                {"uid": query["uid"], "token": query["token"], "new_password": "Res3t-pass-789"},
                                format="json")
        self.assertEqual(resp.status_code, 204)
        self.assertEqual(self.login(self.owner.username, "Res3t-pass-789").status_code, 200)

    def test_unknown_email_reset_still_200(self):
        resp = self.client.post("/api/auth/password-reset/", {"email": "nobody@example.com"}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_deactivated_user_cannot_log_in(self):
        self.auth(self.owner)
        self.client.post("/api/users/", {"username": "w1", "password": PASSWORD, "role": "waiter",
                                         "branch": self.main.id}, format="json")
        uid = User.objects.get(username="w1").id
        self.client.post(f"/api/users/{uid}/deactivate/")
        self.logout()
        self.assertEqual(self.login("w1").status_code, 401)

    def test_owner_cannot_deactivate_self(self):
        self.auth(self.owner)
        self.assertEqual(self.client.post(f"/api/users/{self.owner.id}/deactivate/").status_code, 403)

    def test_roles_endpoint(self):
        self.auth(self.owner)
        resp = self.client.get("/api/roles/")
        self.assertEqual(resp.status_code, 200)
        assignable = {r["value"] for r in resp.data["roles"] if r["can_assign"]}
        self.assertNotIn("owner", assignable)
        self.assertIn("manager", assignable)

    def test_createsuperuser_is_root(self):
        self.assertEqual(self.root.role, "root")
        self.assertTrue(self.root.is_root)


class EmailSignInAndDemoTests(RMSTestCase):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.delete("demo_logins")
        self.rid, self.owner = self.create_restaurant("Delta", plan=self.starter)
        self.main = Branch.objects.get(restaurant_id=self.rid)

    def login(self, username, password=PASSWORD):
        return self.client.post("/api/auth/login/", {"username": username, "password": password}, format="json")

    def test_sign_in_with_email_or_username(self):
        self.owner.email = "Boss@Delta.example"
        self.owner.save(update_fields=["email"])
        self.assertEqual(self.login("boss@delta.example").status_code, 200)
        self.assertEqual(self.login(self.owner.username).status_code, 200)
        self.assertEqual(self.login("boss@delta.example", "wrong").status_code, 401)
        # an email two accounts share signs nobody in
        User.objects.create_user("twin", email="boss@delta.example", password=PASSWORD, restaurant_id=self.rid,
                                 role="cashier", branch=self.main)
        self.assertEqual(self.login("boss@delta.example").status_code, 401)

    def make_demo_waiter(self):
        return User.objects.create_user("demo_waiter", email="demo.waiter@example.com", password=PASSWORD,
                                        restaurant_id=self.rid, role="waiter", branch=self.main)

    def test_demo_accounts_keep_their_sign_in_while_demo_mode_is_on(self):
        waiter = self.make_demo_waiter()
        self.auth(self.owner)
        with self.settings(DEMO_LOGIN=True):
            for path, body in [("reset-password", {"password": "An0ther-pass-9"}), ("set-pin", {"pin": "4321"}),
                               ("deactivate", {})]:
                resp = self.client.post(f"/api/users/{waiter.id}/{path}/", body, format="json")
                self.assertEqual(resp.status_code, 403, (path, resp.data))
            resp = self.client.patch(f"/api/users/{waiter.id}/", {"email": "mine@example.org"}, format="json")
            self.assertEqual(resp.status_code, 403)
            # other details can still be edited
            resp = self.client.patch(f"/api/users/{waiter.id}/", {"first_name": "Rafi"}, format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
            self.auth(waiter)
            resp = self.client.post("/api/auth/change-password/", {"old_password": PASSWORD, "new_password": "An0ther-pass-9"},
                                    format="json")
            self.assertEqual(resp.status_code, 403)
        waiter.refresh_from_db()
        self.assertTrue(waiter.check_password(PASSWORD))
        self.assertTrue(waiter.is_active)
        # with demo mode off they are ordinary accounts
        with self.settings(DEMO_LOGIN=False):
            self.auth(self.owner)
            self.assertEqual(self.client.post(f"/api/users/{waiter.id}/set-pin/", {"pin": "4321"}, format="json").status_code, 204)

    def test_login_page_shows_demo_sign_in_only_in_demo_mode_and_when_it_works(self):
        from django.core.cache import cache

        from apps.web.management.commands.seed_demo import DEFAULT_PASSWORD

        waiter = self.make_demo_waiter()
        waiter.set_password(DEFAULT_PASSWORD)
        waiter.save()
        with self.settings(DEMO_LOGIN=True):
            page = self.client.get("/app/login/").content.decode()
            self.assertIn("demo.waiter@example.com", page)
            self.assertIn(DEFAULT_PASSWORD, page)
            self.assertIn("demo.waiter@example.com", self.client.get("/").content.decode())
            # a password that no longer works is not shown
            waiter.set_password("Changed-pass-77")
            waiter.save()
            cache.delete("demo_logins")
            self.assertNotIn("demo.waiter@example.com", self.client.get("/app/login/").content.decode())
        cache.delete("demo_logins")
        waiter.set_password(DEFAULT_PASSWORD)
        waiter.save()
        with self.settings(DEMO_LOGIN=False):
            page = self.client.get("/app/login/").content.decode()
            self.assertNotIn(DEFAULT_PASSWORD, page)
            self.assertNotIn("Try the demo", page)
