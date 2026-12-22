"""Demo data for trying the web app locally.

    python manage.py seed_demo            # creates it once; safe to run again
    python manage.py seed_demo --password "Something-1"

Accounts made (all share one password, default below):
    root          platform admin (Root)
    demo_owner    owner of "Demo Kitchen" (Pro plan)
    demo_manager  branch manager, Main Branch
    demo_cashier  cashier, Main Branch   (POS PIN 1111)
    demo_waiter   waiter, Main Branch    (POS PIN 2222)
    demo_chef     chef, Main Branch      (POS PIN 3333)
    demo_store    storekeeper, Main Branch
    demo_accounts accountant (whole restaurant)
    demo_hr       HR officer (whole restaurant)

Also stock items, recipes for the menu, two suppliers, a received purchase order, the
chart of accounts with the owner's capital and a few expenses (one waiting for approval), and
HR: employee profiles for the staff, shifts, two months of attendance, leave, an advance and
last month's payroll (approved and paid).
CRM: loyalty settings and tiers, customers with real POS orders (points earned and used, a coupon),
coupons and happy-hour offers, ratings, a sent campaign and table bookings.
Running it again on an older demo adds whatever inventory / accounts / HR / CRM data is missing.

For local development only: never run it against a real database.
"""
import datetime
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from rest_framework.test import APIClient

from apps.subscriptions.models import Plan
from apps.tenants.models import Restaurant
from apps.users.models import User

DEFAULT_PASSWORD = "Demo-pass-123"
RESTAURANT = "Demo Kitchen"

MENU = {
    "Starters": [
        {"name": "Chicken Soup", "price": "180", "code": "ST1"},
        {"name": "Spring Rolls", "price": "150", "code": "ST2"},
        {"name": "Garlic Bread", "price": "120", "code": "ST3"},
    ],
    "Mains": [
        {"name": "Beef Burger", "price": "350", "code": "MN1", "groups": ["Extras"], "station": "grill",
         "variants": [("Single", "350"), ("Double", "480"), ("Triple", "590")]},
        {"name": "Margherita Pizza", "price": "450", "code": "MN2",
         "variants": [("Small", "450"), ("Medium", "600"), ("Large", "750"), ("Family", "950")]},
        {"name": "Chicken Biryani", "price": "320", "code": "MN3", "groups": ["Spice level"], "variants": [("Half", "200"), ("Full", "320")]},
        {"name": "Grilled Fish", "price": "520", "code": "MN4", "station": "grill"},
    ],
    "Drinks": [
        {"name": "Lemon Soda", "price": "90", "code": "DR1", "station": "bar"},
        {"name": "Cold Coffee", "price": "160", "code": "DR2", "station": "bar", "variants": [("Regular", "160"), ("Large", "210")]},
        {"name": "Mineral Water", "price": "40", "code": "DR3", "station": "bar", "tax_rate": "0",
         "variants": [("500 ml", "40"), ("1 litre", "70")]},
    ],
    "Desserts": [
        {"name": "Chocolate Brownie", "price": "190", "code": "DS1"},
        {"name": "Ice Cream", "price": "140", "code": "DS2", "variants": [("1 scoop", "140"), ("2 scoops", "240"), ("3 scoops", "330")]},
    ],
}
GROUPS = {
    "Extras": {"min_select": 0, "max_select": 3, "modifiers": [("Extra cheese", "40"), ("Bacon", "60"), ("Fried egg", "30")]},
    "Spice level": {"min_select": 1, "max_select": 1, "modifiers": [("Mild", "0"), ("Medium", "0"), ("Hot", "0")]},
}
STAFF = [("demo_manager", "manager", None), ("demo_cashier", "cashier", "1111"),
         ("demo_waiter", "waiter", "2222"), ("demo_chef", "chef", "3333"), ("demo_store", "storekeeper", None),
         ("demo_rider", "rider", None)]

# name, category, stock unit, purchase unit, reorder level, price per purchase unit, expiry?
STOCK = [
    ("Burger bun", "Bakery", "pcs", "dozen", "24", "240", False),
    ("Beef mince", "Meat", "g", "kg", "3000", "850", True),
    ("Chicken", "Meat", "g", "kg", "4000", "320", True),
    ("Fish fillet", "Meat", "g", "kg", "2000", "900", True),
    ("Cheddar cheese", "Dairy", "g", "kg", "1000", "1200", True),
    ("Mozzarella", "Dairy", "g", "kg", "1500", "1100", True),
    ("Milk", "Dairy", "ml", "l", "3000", "95", True),
    ("Pizza dough", "Bakery", "g", "kg", "2000", "120", False),
    ("Tomato sauce", "Pantry", "g", "kg", "1000", "260", False),
    ("Basmati rice", "Pantry", "g", "kg", "5000", "160", False),
    ("Lemon", "Produce", "pcs", "pcs", "30", "6", False),
    ("Coffee beans", "Pantry", "g", "kg", "500", "1600", False),
    ("Bacon", "Meat", "g", "kg", "800", "1400", True),
    ("Egg", "Dairy", "pcs", "dozen", "24", "150", False),
]
# menu item -> [(stock item, quantity, unit, variant)]
RECIPES = {
    "Beef Burger": [("Burger bun", "1", "pcs", None), ("Beef mince", "150", "g", None), ("Cheddar cheese", "20", "g", None)],
    "Margherita Pizza": [("Pizza dough", "250", "g", "Small"), ("Mozzarella", "120", "g", "Small"), ("Tomato sauce", "60", "g", "Small"),
                         ("Pizza dough", "350", "g", "Medium"), ("Mozzarella", "170", "g", "Medium"), ("Tomato sauce", "80", "g", "Medium"),
                         ("Pizza dough", "450", "g", "Large"), ("Mozzarella", "220", "g", "Large"), ("Tomato sauce", "100", "g", "Large"),
                         ("Pizza dough", "600", "g", "Family"), ("Mozzarella", "300", "g", "Family"), ("Tomato sauce", "140", "g", "Family")],
    "Chicken Biryani": [("Basmati rice", "180", "g", None), ("Chicken", "200", "g", None)],
    "Grilled Fish": [("Fish fillet", "250", "g", None), ("Lemon", "1", "pcs", None)],
    "Lemon Soda": [("Lemon", "1", "pcs", None)],
    "Cold Coffee": [("Coffee beans", "18", "g", None), ("Milk", "200", "ml", "Regular"), ("Milk", "300", "ml", "Large")],
}
# menu category -> default ingredients (stock item, suggested quantity or None, unit)
CATEGORY_DEFAULTS = {
    "Starters": [("Chicken", None, "g"), ("Egg", "1", "pcs"), ("Tomato sauce", "20", "g")],
    "Mains": [("Burger bun", "1", "pcs"), ("Beef mince", "150", "g"), ("Chicken", "200", "g"), ("Basmati rice", "180", "g"),
              ("Cheddar cheese", "20", "g"), ("Fish fillet", None, "g"), ("Lemon", "1", "pcs")],
    "Drinks": [("Lemon", "1", "pcs"), ("Milk", None, "ml"), ("Coffee beans", "18", "g")],
    "Desserts": [("Milk", None, "ml"), ("Egg", "1", "pcs")],
}
ADDON_RECIPES = {"Extra cheese": [("Cheddar cheese", "20", "g")], "Bacon": [("Bacon", "40", "g")], "Fried egg": [("Egg", "1", "pcs")]}
# item -> quantity received, in the purchase unit
FIRST_DELIVERY = {"Burger bun": "6", "Beef mince": "8", "Chicken": "10", "Fish fillet": "4", "Cheddar cheese": "3",
                  "Mozzarella": "4", "Milk": "10", "Pizza dough": "6", "Tomato sauce": "3", "Basmati rice": "15",
                  "Lemon": "60", "Coffee beans": "1", "Bacon": "1", "Egg": "4"}


class Command(BaseCommand):
    help = "Create demo accounts, a restaurant, menu and tables for local testing."

    def add_arguments(self, parser):
        parser.add_argument("--password", default=DEFAULT_PASSWORD)

    def handle(self, *args, password, **opts):
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs with DEBUG on.")
        # demo mode keeps visitors from changing the demo accounts' sign-in; this command sets them up
        from django.test.utils import override_settings

        with override_settings(DEMO_LOGIN=False):
            self._seed(password)

    def _seed(self, password):
        call_command("seed_plans", verbosity=0)

        root = User.objects.filter(username="root").first()
        if root is None:
            root = User.objects.create_superuser("root", "root@example.com", password)
            self.stdout.write("Root user created: root")

        existing = Restaurant.objects.filter(name=RESTAURANT).first()
        if existing:
            self._top_up(existing, password)
            self._demo_emails()
            self.stdout.write(self.style.WARNING(f'"{RESTAURANT}" already exists; nothing else to do.'))
            return

        client = APIClient(SERVER_NAME="localhost")

        def call(method, path, data=None, expect=(200, 201, 204), headers=None):
            resp = getattr(client, method)("/api" + path, data, format="json", headers=headers or {})
            if resp.status_code not in expect:
                raise CommandError(f"{method.upper()} {path} failed ({resp.status_code}): {getattr(resp, 'data', resp.content[:300])}")
            return resp.data

        client.force_authenticate(root)
        plan = Plan.objects.get(code="pro")
        restaurant = call("post", "/root/restaurants/", {
            "name": RESTAURANT, "plan": plan.id, "currency": "BDT", "phone": "01700000000",
            "address": "House 1, Road 1, Dhaka",
            "owner": {"username": "demo_owner", "password": password, "first_name": "Demo", "last_name": "Owner"},
        })
        owner = User.objects.get(username="demo_owner")
        client.force_authenticate(owner)
        branch = Restaurant.objects.get(pk=restaurant["id"]).branches.get(is_main=True)
        h = {"X-Branch-ID": str(branch.id)}

        call("patch", "/restaurant/", {"timezone": "Asia/Dhaka"})
        call("patch", "/pos-settings/", {"default_tax_rate": "5", "service_charge_rate": "10", "allow_credit_sales": True,
                                         "receipt_footer": "Thank you! Come again."})
        for username, role, pin in STAFF:
            user = call("post", "/users/", {"username": username, "password": password, "role": role,
                                            "branch": branch.id, "first_name": username.split("_")[1].title()})
            if pin:
                call("post", f"/users/{user['id']}/set-pin/", {"pin": pin})

        group_ids = {}
        for name, g in GROUPS.items():
            data = call("post", "/menu/modifier-groups/", {
                "name": name, "min_select": g["min_select"], "max_select": g["max_select"],
                "modifiers": [{"name": m, "price": p, "sort_order": i} for i, (m, p) in enumerate(g["modifiers"])],
            })
            group_ids[name] = data["id"]
        for order, (cat_name, items) in enumerate(MENU.items()):
            cat = call("post", "/menu/categories/", {"name": cat_name, "sort_order": order})
            for i, it in enumerate(items):
                call("post", "/menu/items/", {
                    "category": cat["id"], "name": it["name"], "price": it["price"], "code": it["code"],
                    "kitchen_station": it.get("station", "kitchen"), "sort_order": i,
                    **({"tax_rate": it["tax_rate"]} if "tax_rate" in it else {}),
                    "modifier_groups": [group_ids[g] for g in it.get("groups", [])],
                    "variants": [{"name": n, "price": p, "sort_order": j} for j, (n, p) in enumerate(it.get("variants", []))],
                })

        self._menu_extras(Restaurant.objects.get(pk=restaurant["id"]))
        self._website(Restaurant.objects.get(pk=restaurant["id"]))
        self._offers(Restaurant.objects.get(pk=restaurant["id"]))
        self._website_extras(Restaurant.objects.get(pk=restaurant["id"]))

        inside = call("post", "/floor-areas/", {"name": "Inside", "sort_order": 0}, headers=h)
        terrace = call("post", "/floor-areas/", {"name": "Terrace", "sort_order": 1}, headers=h)
        for n in range(1, 9):
            call("post", "/tables/", {"name": f"T{n}", "capacity": 4 if n <= 6 else 2, "sort_order": n,
                                      "area": inside["id"] if n <= 6 else terrace["id"]}, headers=h)

        self._inventory(call, branch, h)
        self._accounts(call, branch, password)
        self._hrm(call, branch, password)
        self._crm(call, branch)
        self._reports(call)
        self._demo_emails()
        self.stdout.write(self.style.SUCCESS(
            f'Demo ready: "{RESTAURANT}" with {sum(len(v) for v in MENU.values())} items and 8 tables. '
            "Accounts and password are listed at the top of apps/web/management/commands/seed_demo.py."))

    def _menu_extras(self, restaurant):
        """Demo pictures (demo_photos/<code>.jpg) and the sizes listed in MENU, for items that lack them."""
        from pathlib import Path

        from django.core.files import File

        from apps.menu.models import ItemVariant, MenuItem

        folder = Path(__file__).with_name("demo_photos")
        added_photos = added_sizes = 0
        for it in (x for items in MENU.values() for x in items):
            item = MenuItem.objects.filter(restaurant=restaurant, code=it["code"]).first()
            if item is None:
                continue
            photo = folder / f"{it['code']}.jpg"
            if not item.image and photo.exists():
                with photo.open("rb") as f:
                    item.image.save(f"{it['code'].lower()}.jpg", File(f), save=True)
                added_photos += 1
            have = {v.name for v in item.variants.all()}
            for n, (name, price) in enumerate(it.get("variants", [])):
                if name in have:
                    item.variants.filter(name=name).update(sort_order=n)
                else:
                    ItemVariant.objects.create(item=item, name=name, price=price, sort_order=n)
                    added_sizes += 1
        return added_photos, added_sizes

    def _website(self, restaurant):
        """A published demo website with texts, pictures and a gallery (only once)."""
        from pathlib import Path

        from django.core.files import File

        from apps.menu.models import MenuItem
        from apps.website.models import Website, WebsiteImage, WebsitePage

        if Website.objects.filter(restaurant=restaurant).exists():
            return False
        if not restaurant.has_module("website"):  # Root turns the website on; the demo gets it from the start
            restaurant.extra_modules = sorted({*(restaurant.extra_modules or []), "website"})
            restaurant.save(update_fields=["extra_modules", "updated_at"])
        folder = Path(__file__).with_name("demo_photos")
        site = Website.for_restaurant(restaurant)
        site.is_published = True
        site.hero_title = "Fresh food, made with love"
        site.hero_text = "Biryani, pizza and burgers from our open kitchen in Dhaka. Eat in, pick up or get it delivered."
        site.announcement = "Free dessert with every family pizza this week"
        site.about_title = "Our story"
        site.about_text = ("Demo Kitchen started in 2015 as a small family kitchen with six tables.\n\n"
                           "Today we cook the same recipes for the whole neighbourhood: slow-cooked biryani, "
                           "stone-baked pizza and juicy burgers, made fresh every day.\n\n"
                           "## What we promise\n- Fresh ingredients bought every morning\n- Halal meat\n- A clean, open kitchen")
        site.phone = site.phone or "01700000000"
        site.address = site.address or "House 1, Road 1, Dhaka"
        site.facebook = "https://facebook.com/"
        site.footer_text = "Fresh food, cooked with love since 2015."
        site.seo_title = "Demo Kitchen | Biryani, pizza and burgers in Dhaka"
        site.seo_description = "Order biryani, pizza and burgers online or book a table at Demo Kitchen, Dhaka."
        for field, name in (("hero_image", "hero.jpg"), ("about_image", "about.jpg")):
            if (folder / name).exists():
                with (folder / name).open("rb") as f:
                    getattr(site, field).save(name, File(f), save=False)
        site.save()
        site.featured_items.set(MenuItem.objects.filter(restaurant=restaurant, code__in=["MN1", "MN2", "MN3", "MN4", "DR2", "DS2"]))
        for n, (code, caption) in enumerate([("MN3", "Our famous biryani"), ("MN2", "Stone-baked pizza"), ("ST2", "Spring rolls"),
                                             ("DS2", "Ice cream sundae"), ("MN4", "Grilled fish"), ("DR1", "Lemon soda")]):
            if (folder / f"{code}.jpg").exists():
                with (folder / f"{code}.jpg").open("rb") as f:
                    img = WebsiteImage(restaurant=restaurant, caption=caption, sort_order=n)
                    img.image.save(f"{code.lower()}.jpg", File(f), save=True)
        WebsitePage.objects.create(restaurant=restaurant, title="Catering", slug="catering", body=(
            "We cook for weddings, office lunches and family events.\n\n"
            "## Packages\n- Office lunch: from 20 people\n- Wedding and events: up to 500 guests\n\n"
            "Call us to plan your menu."))
        return True

    def _website_extras(self, restaurant):
        """WB3 / WB4: slider photos, the team, a news post and an event, Bangla words (only once)."""
        from pathlib import Path

        from django.core.files import File
        from django.utils import timezone

        from apps.website.models import Website, WebsitePost, WebsiteSlide, WebsiteTeamMember

        site = Website.objects.filter(restaurant=restaurant).first()
        if site is None or WebsitePost.objects.filter(restaurant=restaurant).exists():
            return False
        folder = Path(__file__).with_name("demo_photos")
        for n, (name, title, text) in enumerate([
            ("hero.jpg", "", ""),
            ("MN3.jpg", "Slow-cooked kacchi biryani", "Every Friday and Saturday, while it lasts."),
            ("MN2.jpg", "Stone-baked pizza", "Buy a family pizza and get a dessert free this week."),
        ]):
            if (folder / name).exists():
                with (folder / name).open("rb") as f:
                    slide = WebsiteSlide(restaurant=restaurant, title=title, text=text, sort_order=n,
                                         i18n={"title": "ধীরে রান্না কাচ্চি বিরিয়ানি"} if name == "MN3.jpg" else {})
                    slide.image.save(f"slide-{n}.jpg", File(f), save=True)
        for n, (name, role, bio) in enumerate([("Rahim Uddin", "Head chef", "Twenty years of biryani and grills."),
                                               ("Nadia Akter", "Pastry chef", "Makes every dessert by hand."),
                                               ("Karim Hasan", "Manager", "Here to make your visit a happy one.")]):
            WebsiteTeamMember.objects.create(restaurant=restaurant, name=name, role=role, bio=bio, sort_order=n,
                                             i18n={"role": {"Head chef": "প্রধান শেফ", "Pastry chef": "পেস্ট্রি শেফ", "Manager": "ম্যানেজার"}[role]})
        now = timezone.now()
        friday = (now + timezone.timedelta(days=(4 - now.weekday()) % 7 or 7)).replace(hour=14, minute=0, second=0, microsecond=0)
        WebsitePost.objects.create(restaurant=restaurant, kind="event", title="Live music night", slug="live-music-night",
                                   summary="Acoustic songs on the terrace with our grill menu.", place="Terrace",
                                   body="Join us for a relaxed evening of live acoustic music.\n\nBook a table early: the terrace fills up fast.",
                                   starts_at=friday, ends_at=friday + timezone.timedelta(hours=3),
                                   published_on=timezone.localdate(), i18n={"title": "লাইভ মিউজিক নাইট"})
        WebsitePost.objects.create(restaurant=restaurant, kind="news", title="Our new summer menu", slug="new-summer-menu",
                                   summary="Cold drinks, light salads and a mango dessert are here.",
                                   body="Summer is here and so is our new menu.\n\n## New dishes\n- Mango sundae\n- Lemon mint cooler\n- Grilled chicken salad",
                                   published_on=timezone.localdate(), i18n={"title": "আমাদের নতুন গ্রীষ্মের মেনু"})
        site.founded_year = site.founded_year or 2015
        site.bilingual = True
        site.i18n = {"hero_title": "ভালোবাসায় তৈরি তাজা খাবার", "announcement": "এই সপ্তাহে প্রতিটি ফ্যামিলি পিজ্জার সাথে ডেজার্ট ফ্রি",
                     "about_title": "আমাদের গল্প", "footer_text": "ভালোবাসায় রান্না করা তাজা খাবার।", **(site.i18n or {})}
        site.save(update_fields=["founded_year", "bilingual", "i18n", "updated_at"])
        return True

    # ------------------------------------------------------------ inventory --
    def _offers(self, restaurant):
        """A few running offers (WB1 / WB2): buy 1 get 1, a combo, happy-hour drinks and free delivery."""
        from apps.menu.models import MenuCategory, MenuItem
        from apps.offers.models import Offer

        if Offer.objects.filter(restaurant=restaurant).exists():
            return False
        item = lambda name: MenuItem.objects.filter(restaurant=restaurant, name=name).first()  # noqa: E731
        soup, rolls, rice, lemon = item("Chicken Soup"), item("Spring Rolls"), item("Chicken Rice Bowl"), item("Lemon Soda")
        drinks = MenuCategory.objects.filter(restaurant=restaurant, name="Drinks").first()
        made = 0
        if rolls:
            Offer.objects.create(restaurant=restaurant, name="Spring Roll Party", badge="Buy 1 Get 1", kind="buy_get",
                                 buy_items=[rolls.id], featured=True, sort_order=0,
                                 description="Order any spring rolls and get the second plate free.")
            made += 1
        if rice and lemon and soup:
            Offer.objects.create(restaurant=restaurant, name="Lunch Combo", badge="Combo", kind="combo", sort_order=1,
                                 combo_items=[{"item": rice.id, "qty": 1}, {"item": soup.id, "qty": 1}, {"item": lemon.id, "qty": 1}],
                                 combo_price=Decimal("450"), description="Rice bowl, a soup and a lemon soda for one price.")
            made += 1
        if drinks:
            Offer.objects.create(restaurant=restaurant, name="Happy Hour Drinks", badge="Happy hour", kind="item",
                                 buy_categories=[drinks.id], discount_type="percent", value=Decimal("20"), sort_order=2,
                                 start_time=datetime.time(15, 0), end_time=datetime.time(18, 0),
                                 description="20% off every drink in the afternoon.")
            made += 1
        Offer.objects.create(restaurant=restaurant, name="Free Delivery", badge="Free delivery", kind="bill",
                             free_delivery=True, min_order=Decimal("800"), channels=["web"], sort_order=3,
                             description="Free delivery on online orders from 800.")
        return made + 1

    def _demo_emails(self):
        """Emails for the accounts shown on the website, so a visitor can sign in with the email."""
        from apps.users.demo import DEMO_USERNAMES, demo_email

        for user in User.objects.filter(username__in=DEMO_USERNAMES, email=""):
            user.email = demo_email(user.username)
            user.save(update_fields=["email"])

    def _top_up(self, restaurant, password):
        """Add the storekeeper and inventory data to a demo made before Phase 3."""
        from apps.inventory.models import StockItem

        owner = restaurant.owner
        branch = restaurant.branches.get(is_main=True)
        client = APIClient(SERVER_NAME="localhost")
        client.force_authenticate(owner)

        def call(method, path, data=None, expect=(200, 201, 204), headers=None):
            resp = getattr(client, method)("/api" + path, data, format="json", headers=headers or {})
            if resp.status_code not in expect:
                raise CommandError(f"{method.upper()} {path} failed ({resp.status_code}): {getattr(resp, 'data', resp.content[:300])}")
            return resp.data

        if self._website(restaurant):
            self.stdout.write(self.style.SUCCESS("Demo website made: /site/" + restaurant.slug + "/"))
        if self._offers(restaurant):
            self.stdout.write(self.style.SUCCESS("Demo offers added: buy 1 get 1, a combo, happy hour and free delivery."))
        if self._website_extras(restaurant):
            self.stdout.write(self.style.SUCCESS("Demo website: slider, team, news and an event added; English and Bangla."))
        photos, sizes = self._menu_extras(restaurant)
        if photos or sizes:
            self.stdout.write(self.style.SUCCESS(f"Menu: {photos} demo picture(s) and {sizes} size(s) added."))
        if not User.objects.filter(username="demo_store").exists():
            call("post", "/users/", {"username": "demo_store", "password": password, "role": "storekeeper",
                                     "branch": branch.id, "first_name": "Store"})
            self.stdout.write("Added demo_store (storekeeper).")
        from apps.inventory.models import CategoryIngredient

        if StockItem.objects.filter(restaurant=restaurant).exists() and \
                not CategoryIngredient.objects.filter(restaurant=restaurant).exists():
            self._category_defaults(call, restaurant.id)
            self.stdout.write(self.style.SUCCESS("Default ingredients per menu category added."))
        if not StockItem.objects.filter(restaurant=restaurant).exists():
            with transaction.atomic():
                self._inventory(call, branch, {"X-Branch-ID": str(branch.id)})
            self.stdout.write(self.style.SUCCESS("Inventory demo data added."))
        if not User.objects.filter(username="demo_accounts").exists():
            with transaction.atomic():
                self._accounts(call, branch, password)
            self.stdout.write(self.style.SUCCESS("Accounts demo data added (demo_accounts, capital, expenses)."))
        if not User.objects.filter(username="demo_hr").exists():
            with transaction.atomic():
                self._hrm(call, branch, password)
            self.stdout.write(self.style.SUCCESS("HR demo data added (demo_hr, employees, attendance, payroll)."))
        from apps.crm.models import Customer

        if restaurant.has_module("crm") and not Customer.objects.filter(restaurant=restaurant).exists():
            with transaction.atomic():
                self._crm(call, branch)
            self.stdout.write(self.style.SUCCESS("CRM demo data added (customers, points, coupons, ratings, bookings)."))
        from apps.reports.models import ReportSchedule

        if restaurant.has_module("reports") and not ReportSchedule.objects.filter(restaurant=restaurant).exists():
            self._reports(call)
            self.stdout.write(self.style.SUCCESS("Report email schedules added (daily sales, monthly P&L)."))

    # ------------------------------------------------------------ reports --
    def _reports(self, call):
        """Two report emails. In development they print to the server console (EMAIL_BACKEND)."""
        call("post", "/reports/schedules/", {
            "name": "Daily sales", "frequency": "daily", "hour": 8, "recipients": "owner@example.com",
            "reports": ["sales-summary", "sales-items", "sales-payments"]})
        call("post", "/reports/schedules/", {
            "name": "Monthly P&L", "frequency": "monthly", "day_of_month": 1, "hour": 9,
            "recipients": "owner@example.com\naccounts@example.com",
            "reports": ["profit-loss", "expenses", "inventory-usage", "payroll"]})

    # ------------------------------------------------------------ CRM --
    def _crm(self, call, branch):
        """Customers who bought at the POS (points earned, then used), coupons, offers, ratings, bookings."""
        import datetime
        import random

        from apps.crm.models import Feedback
        from apps.hrm.services import local_now
        from apps.menu.models import MenuItem
        from apps.tables.models import Table

        rnd = random.Random(6)
        restaurant = branch.restaurant
        now = local_now(restaurant)
        today = now.date()
        call("patch", "/crm/settings/", {"birthday_offer": True, "feedback_enabled": True, "spend_per_point": "100",
                                         "point_value": "1", "min_redeem_points": 20, "max_redeem_percent": 50})
        for name, spend, mult, color in [("Silver", "0", "1", "#94a3b8"), ("Gold", "3000", "1.25", "#f59e0b"),
                                         ("Platinum", "8000", "1.5", "#6366f1")]:
            call("post", "/crm/tiers/", {"name": name, "min_spend": spend, "earn_multiplier": mult, "color": color})
        people = [("Ayesha Siddika", "01711223344", (3, 14)), ("Tanvir Ahmed", "01811223345", (today.month, min(today.day + 3, 28))),
                  ("Nusrat Jahan", "01911223346", (7, 2)), ("Rafiq Islam", "01611223347", None),
                  ("Sadia Akter", "01511223348", (today.month, 5)), ("Imran Hossain", "01711223349", (11, 30)),
                  ("Farhana Rahman", "01811223350", None), ("Mahmud Hasan", "01911223351", (1, 19)),
                  ("Shirin Sultana", "01711223352", (9, 9)), ("Kabir Chowdhury", "01811223353", None),
                  ("Lamia Haque", "01611223354", (5, 23)), ("Arif Khan", "01711223355", None)]
        customers = []
        for i, (name, phone, bday) in enumerate(people):
            customers.append(call("post", "/crm/customers/", {
                "name": name, "phone": phone, "email": f"{name.split()[0].lower()}@example.com" if i % 3 == 0 else "",
                "birthday": f"199{i % 10}-{bday[0]:02d}-{bday[1]:02d}" if bday else None,
                "notes": {0: "Allergic to peanuts", 3: "Likes the window table", 6: "Vegetarian"}.get(i, ""),
                "marketing_opt_in": i != 9}))
        call("post", f"/crm/customers/{customers[0]['id']}/adjust-points/", {"points": 50, "note": "Welcome bonus"})
        until = today + datetime.timedelta(days=60)
        welcome = call("post", "/crm/coupons/", {"code": "WELCOME10", "name": "10% off your first visit", "discount_type": "percent",
                                                 "value": "10", "max_discount": "300", "max_uses_per_customer": 1})
        flat = call("post", "/crm/coupons/", {"code": "FLAT150", "name": "150 off bills over 1,500", "discount_type": "flat",
                                       "value": "150", "min_order": "1500", "ends_on": str(until), "max_uses": 200})
        call("post", "/crm/coupons/", {"code": "", "name": "Happy hour 20% (3–6 pm)", "discount_type": "percent", "value": "20",
                                       "max_discount": "400", "start_time": "15:00", "end_time": "18:00"})
        call("post", "/crm/coupons/", {"code": "", "name": "Weekend family deal", "discount_type": "flat", "value": "250",
                                       "min_order": "2500", "weekdays": [4, 5]})

        # Real sales at the POS by the cashier: points are earned, later used; the shift is closed after.
        cashier = User.objects.get(username="demo_cashier")
        cc = APIClient(SERVER_NAME="localhost")
        cc.force_authenticate(cashier)

        def pos(method, path, data=None):
            resp = getattr(cc, method)("/api" + path, data, format="json")
            if resp.status_code >= 400:
                raise CommandError(f"{method.upper()} {path} failed ({resp.status_code}): {resp.data}")
            return resp.data

        current = pos("get", "/shifts/current/")["shift"]
        shift_id = current["id"] if current else pos("post", "/shifts/open/", {"opening_cash": "2000"})["id"]
        items = list(MenuItem.objects.filter(restaurant=restaurant, is_active=True, variants__isnull=True)
                     .exclude(modifier_groups__min_select__gt=0).distinct())
        visits = [0, 0, 0, 1, 1, 1, 2, 2, 3, 4, 4, 5, 6, 6, 7, 8, 9, 10, 0, 1]
        for n, ci in enumerate(visits):
            c = customers[ci]
            lines = [{"menu_item": it.id, "quantity": rnd.randint(1, 3)} for it in rnd.sample(items, rnd.randint(2, 4))]
            order = pos("post", "/orders/", {"order_type": "takeaway", "items": lines})
            order = pos("post", f"/orders/{order['id']}/customer/", {"phone": c["phone"], "name": c["name"]})
            first = order["customer_info"]["visits"] == 0
            if first and n % 2 == 0:
                order = pos("post", f"/orders/{order['id']}/coupon/", {"code": welcome["code"]})
            elif not first:
                offers = pos("get", f"/orders/{order['id']}/offers/")
                if offers["max_points"] >= 20 and n % 3 != 1:
                    order = pos("post", f"/orders/{order['id']}/redeem/", {"points": offers["max_points"]})
            order = pos("post", f"/orders/{order['id']}/pay/", {"method": "cash" if n % 3 else "card", "amount": order["due_amount"]})
        report = pos("get", "/shifts/current/")["report"]
        if not current:
            pos("post", f"/shifts/{shift_id}/close/", {"closing_cash": report["cash"]["expected"], "notes": "Demo sales"})

        # Ratings from the receipt links (as the guests)
        guest = APIClient(SERVER_NAME="localhost")
        comments = ["Loved the burger, quick service!", "Food was great, a bit noisy.", "", "Fries were cold.",
                    "Best biryani in town.", "Friendly staff.", ""]
        for i, fb in enumerate(Feedback.objects.filter(restaurant=restaurant, submitted_at__isnull=True)[:14]):
            if i % 4 == 3:
                continue
            rating = [5, 4, 5, 2, 5, 4, 3][i % 7]
            guest.post(f"/api/public/feedback/{fb.token}/", {"rating": rating, "food_rating": max(rating - (i % 2), 1),
                                                             "service_rating": rating, "comment": comments[i % 7]}, format="json")

        # A campaign already sent, one ready to go
        camp = call("post", "/crm/campaigns/", {"name": "Winter menu launch", "channel": "sms", "audience": "all",
                                                "message": "Hi {name}! Our winter menu is here at {restaurant}. Show code {code} for 150 off.",
                                                "coupon": flat["id"]})
        call("post", f"/crm/campaigns/{camp['id']}/send/", {})
        call("post", "/crm/campaigns/", {"name": "Birthday month treat", "channel": "sms", "audience": "birthday_month",
                                         "message": "Happy birthday month, {name}! Enjoy dessert on us at {restaurant}."})

        # Table bookings today and tomorrow
        tables = list(Table.objects.filter(branch=branch, is_active=True).order_by("sort_order"))
        h = {"X-Branch-ID": str(branch.id)}
        tz = now.tzinfo
        slots = [(0, 20, 0, customers[2], 4, tables[0]), (0, 21, 0, customers[5], 2, tables[6]),
                 (1, 13, 30, customers[0], 3, tables[1]), (1, 20, 30, None, 6, tables[2])]
        for days, hh, mm, c, size, table in slots:
            at = datetime.datetime.combine(today + datetime.timedelta(days=days), datetime.time(hh, mm), tzinfo=tz)
            if at < now:
                at += datetime.timedelta(days=1)
            call("post", "/crm/reservations/", {
                "name": c["name"] if c else "Office team", "phone": c["phone"] if c else "01799887766",
                "party_size": size, "starts_at": at.isoformat(), "table": table.id,
                "notes": "Birthday cake at 9" if size == 2 else ""}, headers=h)

    # ------------------------------------------------------------ HRM --
    def _hrm(self, call, branch, password):
        """HR officer, employee profiles for the demo staff, shifts, attendance since last month,
        leave, a salary advance, and last month's payroll approved and paid."""
        import datetime
        import random

        from apps.accounts.models import Account
        from apps.hrm import services as hr
        from apps.hrm.models import Employee

        rid = branch.restaurant_id
        call("post", "/users/", {"username": "demo_hr", "password": password, "role": "hr", "first_name": "Hasina",
                                 "last_name": "HR"})
        dept = {n: call("post", "/hrm/departments/", {"name": n})["id"] for n in ("Kitchen", "Service", "Office")}
        desig = {n: call("post", "/hrm/designations/", {"name": n})["id"] for n in
                 ("Branch manager", "Head chef", "Kitchen helper", "Waiter", "Cashier", "Storekeeper", "Accountant",
                  "HR officer", "Cleaner")}
        shift = {}
        for name, start, end, color in (("Morning", "08:00", "16:00", "#0ea5e9"), ("Evening", "15:00", "23:00", "#8b5cf6"),
                                        ("Office", "10:00", "18:00", "#10b981")):
            shift[name] = call("post", "/hrm/shifts/", {"name": name, "start_time": start, "end_time": end,
                                                        "break_minutes": 60, "grace_minutes": 10, "color": color})["id"]
        leave = {}
        for name, days, paid in (("Annual", "14", True), ("Sick", "10", True), ("Casual", "10", True), ("Unpaid", "0", False)):
            leave[name] = call("post", "/hrm/leave-types/", {"name": name, "days_per_year": days, "is_paid": paid})["id"]
        today = timezone.localdate()
        for month, d, name in ((3, 26, "Independence Day"), (12, 16, "Victory Day")):
            call("post", "/hrm/holidays/", {"date": str(datetime.date(today.year, month, d)), "name": name})
        call("get", "/hrm/check-points/")
        call("put", "/hrm/check-points/", {"branch": branch.id, "latitude": "23.780800", "longitude": "90.407600",
                                           "radius_m": 150})

        last_start = (today.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)
        joined = str((last_start - datetime.timedelta(days=95)).replace(day=1))
        users = {u.username: u.id for u in User.objects.filter(restaurant_id=rid)}
        people = [  # username, first, last, dept, designation, shift, branch?, basic, allowances, pay method
            ("demo_manager", "Rafiq", "Islam", "Service", "Branch manager", "Morning", True, 45000, 9000, "bank"),
            ("demo_chef", "Kamal", "Hossain", "Kitchen", "Head chef", "Morning", True, 38000, 7000, "bank"),
            ("demo_cashier", "Nusrat", "Jahan", "Service", "Cashier", "Evening", True, 22000, 4000, "mobile"),
            ("demo_waiter", "Sumon", "Ahmed", "Service", "Waiter", "Evening", True, 16000, 3000, "cash"),
            ("demo_store", "Jamal", "Uddin", "Kitchen", "Storekeeper", "Morning", True, 20000, 3500, "cash"),
            (None, "Rina", "Begum", "Kitchen", "Kitchen helper", "Morning", True, 12000, 2000, "cash"),
            (None, "Babul", "Mia", "Service", "Cleaner", "Evening", True, 10000, 1500, "cash"),
            ("demo_accounts", "Farhana", "Akter", "Office", "Accountant", "Office", False, 40000, 8000, "bank"),
            ("demo_hr", "Hasina", "Rahman", "Office", "HR officer", "Office", False, 35000, 7000, "bank"),
        ]
        emps = []
        for i, (uname, first, last, dp, dg, sh, at_branch, basic, allow, pay) in enumerate(people):
            e = call("post", "/hrm/employees/", {
                "first_name": first, "last_name": last, "phone": f"0171100{i:04d}", "department": dept[dp],
                "designation": desig[dg], "default_shift": shift[sh], "weekly_off": 4 if at_branch else 5,
                "branch": branch.id if at_branch else None, "joining_date": joined, "user": users.get(uname),
                "device_id": str(101 + i), "pay_method": pay,
                **({"bank_name": "Dutch-Bangla Bank", "bank_account_number": f"110-{2001 + i}"} if pay == "bank" else {})})
            comps = [{"kind": "allowance", "name": "House rent", "amount": str(allow - 1000)},
                     {"kind": "allowance", "name": "Food", "amount": "1000"}]
            if basic >= 30000:
                comps.append({"kind": "deduction", "name": "Income tax", "amount": str(basic // 50)})
            call("post", "/payroll/salaries/", {"employee": e["id"], "basic": str(basic), "components": comps})
            emps.append(Employee.objects.get(pk=e["id"]))

        # attendance from the start of last month to yesterday: mostly on time, some late, a few absences
        rnd = random.Random(7)
        hr_user = User.objects.get(username="demo_hr")
        tz = hr.tz_of(branch.restaurant)
        sched = hr.Schedules(emps, last_start, today)
        d = last_start
        while d < today:
            for e in emps:
                plan = sched.day(e, d)
                if plan["kind"] != "work" or not plan["shift"] or rnd.random() < 0.03:
                    continue
                s = plan["shift"]
                start = datetime.datetime.combine(d, s.start_time, tzinfo=tz)
                late = rnd.choice([0] * 8 + [15, 25, 40])
                cin = start + datetime.timedelta(minutes=late - rnd.randint(0, 9))
                cout = start + datetime.timedelta(hours=8, minutes=rnd.choice([0, 0, 5, 10, 60, 90]))
                hr.save_manual(e, d, cin, cout, "", hr_user)
            d += datetime.timedelta(days=1)

        def as_user(username):
            c = APIClient(SERVER_NAME="localhost")
            c.force_authenticate(User.objects.get(username=username))
            return c

        sick = call("post", "/hrm/leave/", {"employee": emps[3].id, "leave_type": leave["Sick"],
                                            "start_date": str(last_start + datetime.timedelta(days=9)),
                                            "end_date": str(last_start + datetime.timedelta(days=10)), "reason": "Fever"})
        call("post", f"/hrm/leave/{sick['id']}/approve/", {"note": "Get well soon"})
        nxt = today + datetime.timedelta(days=7)
        as_user("demo_waiter").post("/api/hrm/me/leave/", {"leave_type": leave["Casual"], "start_date": str(nxt),
                                                          "end_date": str(nxt), "reason": "Family event"}, format="json")
        cash = Account.objects.get(restaurant_id=rid, system_key="cash").id
        bank = Account.objects.get(restaurant_id=rid, system_key="bank").id
        call("post", "/payroll/loans/", {"employee": emps[1].id, "kind": "advance", "amount": "6000", "installment": "2000",
                                         "given_on": str(last_start + datetime.timedelta(days=4)), "paid_from": cash,
                                         "reason": "Medical"})
        run = call("post", "/payroll/runs/", {"year": last_start.year, "month": last_start.month})
        call("post", f"/payroll/runs/{run['id']}/approve/")
        call("post", f"/payroll/runs/{run['id']}/pay/", {"account": bank, "paid_on": str(today.replace(day=1))})

    # ------------------------------------------------------------ accounts --
    def _accounts(self, call, branch, password):
        """Accountant, the books caught up with everything so far, capital and a few expenses."""
        from apps.accounts.models import Account

        call("post", "/users/", {"username": "demo_accounts", "password": password, "role": "accountant",
                                 "first_name": "Accounts"})
        call("post", "/accounts/sync/")
        acc = {a.system_key: a.id for a in Account.objects.filter(restaurant_id=branch.restaurant_id,
                                                                   system_key__isnull=False)}
        today = timezone.localdate()
        month_start = str(today.replace(day=1))
        call("patch", f"/accounts/chart/{acc['bank']}/", {"name": "Dutch-Bangla Bank", "bank_name": "Dutch-Bangla Bank",
                                                          "bank_account_number": "123-110-4455"})
        call("post", "/accounts/entries/", {"date": month_start, "voucher_type": "receipt", "memo": "Owner's capital",
                                            "reference": "Deposit slip 001", "lines": [
                                                {"account": acc["bank"], "debit": "500000"},
                                                {"account": acc["capital"], "credit": "500000"}]})
        call("post", "/accounts/entries/", {"date": month_start, "voucher_type": "contra", "memo": "Petty cash float",
                                            "branch": branch.id, "lines": [
                                                {"account": acc["petty_cash"], "debit": "10000"},
                                                {"account": acc["bank"], "credit": "10000"}]})
        utilities = Account.objects.get(restaurant_id=branch.restaurant_id, code="6100").id
        call("post", "/expenses/", {"date": month_start, "branch": branch.id, "account": acc["rent"], "amount": "60000",
                                    "description": "Shop rent, this month", "payee": "Landlord",
                                    "payment_account": acc["bank"], "approve_now": True})
        call("post", "/expenses/", {"date": str(today), "branch": branch.id, "account": utilities, "amount": "8200",
                                    "vat_amount": "410", "description": "Electricity bill", "payee": "DESCO",
                                    "on_credit": True, "approve_now": True})
        manager = User.objects.get(username="demo_manager")
        mclient = APIClient(SERVER_NAME="localhost")
        mclient.force_authenticate(manager)
        resp = mclient.post("/api/expenses/", {"date": str(today), "account": utilities, "amount": "650",
                                               "description": "Gas cylinder refill", "payee": "Local shop",
                                               "payment_account": acc["petty_cash"]}, format="json")
        if resp.status_code != 201:
            raise CommandError(f"Manager expense failed: {resp.data}")

    def _inventory(self, call, branch, h):
        from apps.inventory.models import Unit
        from apps.menu.models import MenuItem, Modifier

        rid = branch.restaurant_id
        units = {u.symbol: u.id for u in Unit.objects.filter(restaurant=None)}
        items = {}
        for name, cat, unit, buy, reorder, _price, expiry in STOCK:
            items[name] = call("post", "/inventory/items/", {
                "name": name, "category": cat, "unit": units[unit], "purchase_unit": units[buy],
                "reorder_level": reorder, "track_expiry": expiry})
        for menu_name, lines in RECIPES.items():
            mi = MenuItem.objects.get(restaurant_id=rid, name=menu_name)
            variants = {v.name: v.id for v in mi.variants.all()}
            call("post", "/inventory/recipes/set/", {"menu_item": mi.id, "lines": [
                {"stock_item": items[s]["id"], "quantity": q, "unit": units[u], "variant": variants[v] if v else None}
                for s, q, u, v in lines]})
        for mod_name, lines in ADDON_RECIPES.items():
            mod = Modifier.objects.get(group__restaurant_id=rid, name=mod_name)
            call("post", "/inventory/recipes/set/", {"modifier": mod.id, "lines": [
                {"stock_item": items[s]["id"], "quantity": q, "unit": units[u]} for s, q, u in lines]})

        self._category_defaults(call, rid)

        fresh = call("post", "/suppliers/", {"name": "Fresh Farm Supplies", "contact_person": "Karim", "phone": "01711111111"})
        call("post", "/suppliers/", {"name": "City Bakery Wholesale", "contact_person": "Rina", "phone": "01722222222",
                                     "opening_balance": "1500"})
        expiry = str(timezone.localdate() + timedelta(days=10))
        price = {name: p for name, _c, _u, _b, _r, p, _e in STOCK}
        buy_unit = {name: b for name, _c, _u, b, _r, _p, _e in STOCK}
        po = call("post", "/purchase-orders/", {"supplier": fresh["id"], "note": "Opening stock", "lines": [
            {"item": items[n]["id"], "quantity": q, "unit": units[buy_unit[n]], "unit_price": price[n]}
            for n, q in FIRST_DELIVERY.items()]}, headers=h)
        call("post", f"/purchase-orders/{po['id']}/approve/", headers=h)
        tracked = {n for n, *_rest, e in STOCK if e}
        call("post", f"/purchase-orders/{po['id']}/receive/", {"supplier_invoice": "FF-1001", "lines": [
            {"line": line["id"], "quantity": line["quantity"],
             **({"expiry_date": expiry} if line["item_name"] in tracked else {})} for line in po["lines"]]}, headers=h)
        call("post", "/supplier-payments/", {"supplier": fresh["id"], "amount": "20000", "method": "bank",
                                             "paid_on": str(timezone.localdate()), "reference": "Advance"}, headers=h)
        # one item low so the alert shows
        call("post", "/inventory/adjust/", {"item": items["Lemon"]["id"], "type": "wastage", "quantity": "40",
                                            "reason": "Dried out"}, headers=h)

    def _category_defaults(self, call, rid):
        from apps.inventory.models import StockItem, Unit
        from apps.menu.models import MenuCategory

        units = {u.symbol: u.id for u in Unit.objects.filter(restaurant=None)}
        items = dict(StockItem.objects.filter(restaurant_id=rid).values_list("name", "id"))
        for cat_name, lines in CATEGORY_DEFAULTS.items():
            cat = MenuCategory.objects.filter(restaurant_id=rid, name=cat_name).first()
            if cat is None:
                continue
            call("post", "/inventory/category-ingredients/set/", {"category": cat.id, "lines": [
                {"stock_item": items[n], "quantity": q, "unit": units[u]} for n, q, u in lines if n in items]})
