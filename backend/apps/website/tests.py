"""Restaurant websites: owner settings, themes, domains, public pages, forms."""
import io
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image

from apps.crm.models import Reservation
from apps.orders.tests import OmsTestCase
from apps.store.models import OnlineStore
from apps.tenants.models import Restaurant

from .hosts import AllowedHosts, forget_domains
from .models import ContactMessage, Website, WebsitePage, WebsitePost, WebsiteSlide, WebsiteTheme

HOSTS = override_settings(ALLOWED_HOSTS=AllowedHosts(["testserver"]), WEBSITE_BASE_DOMAIN="rms.test")


def png(name="p.png"):
    buf = io.BytesIO()
    Image.new("RGB", (8, 6), "orange").save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


@HOSTS
class WebsiteTests(OmsTestCase):
    def setUp(self):
        super().setUp()
        forget_domains()
        self.spice = WebsiteTheme.objects.get(name="Spice")
        self.royal = WebsiteTheme.objects.get(name="Royal")
        self.turn_on(self.restaurant)

    def turn_on(self, restaurant, on=True):
        """Root gives the restaurant its website (no plan includes it)."""
        self.auth(self.root)
        mods = ["website"] if on else []
        r = self.client.post(f"/api/root/restaurants/{restaurant.pk if hasattr(restaurant, 'pk') else restaurant}/modules/",
                             {"extra_modules": mods}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.logout()
        return r.data

    def root_site(self, restaurant=None):
        self.auth(self.root)
        rid = (restaurant or self.restaurant).pk
        return next(w for w in self.client.get("/api/root/websites/").data["results"] if w["restaurant"] == rid)

    def page(self, path, host="testserver", **kw):
        self.logout()
        return self.client.get(path, HTTP_HOST=host, **kw)

    # ------------------------------------------------------------- owner --
    def test_owner_builds_the_site_and_publishes_it(self):
        self.auth(self.owner)
        site = self.client.get("/api/website/").data
        self.assertFalse(site["is_published"])
        self.assertEqual(site["theme"], self.spice.id)              # the default theme
        self.assertEqual(site["hero_title"], "Bistro")
        self.assertIn("/site/bistro/?preview=", site["urls"]["preview"])
        self.assertEqual(site["urls"]["free"], "http://bistro.rms.test/")

        r = self.client.patch("/api/website/", {"theme": self.royal.id, "primary_color": "#123456", "domain": "x.example.com",
                                                 "hero_text": "Since 1990", "about_text": "Hello <script>x</script>",
                                                 "featured_items": [self.burger.id], "language": "bn"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["theme"], self.spice.id)           # the look and the domain are Root's: ignored here
        self.assertEqual((r.data["primary_color"], r.data["domain"]), ("", None))
        self.assertEqual(self.client.patch("/api/website/", {"map_url": "https://evil.example/x"}, format="json").status_code, 400)

        # Root sets the look
        w = self.root_site()
        r = self.client.patch(f"/api/root/websites/{w['id']}/", {"theme": self.royal.id, "primary_color": "#123456"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["look"]["layout"], r.data["look"]["primary"]), ("elegant", "#123456"))
        self.assertEqual(self.client.patch(f"/api/root/websites/{w['id']}/", {"primary_color": "red"}, format="json").status_code, 400)
        self.auth(self.owner)

        # pictures
        r = self.client.post("/api/website/picture/", {"field": "hero_image", "image": png()}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("/media/website/hero_image", r.data["hero_image"])
        fake = SimpleUploadedFile("x.png", b"<html>", content_type="image/png")
        self.assertEqual(self.client.post("/api/website/picture/", {"field": "logo", "image": fake}, format="multipart").status_code, 400)
        self.assertEqual(self.client.post("/api/website/picture/", {"field": "password", "image": png()}, format="multipart").status_code, 400)
        self.assertIsNone(self.client.delete("/api/website/picture/?field=hero_image").data["hero_image"])

        # not published: visitors see "coming soon"; the preview link shows the site
        body = self.page("/site/bistro/").content.decode()
        self.assertIn("শীঘ্রই আসছে", body)                         # Bangla words: "Coming soon"
        token = Website.objects.get(restaurant=self.restaurant).preview_token
        body = self.page(f"/site/bistro/?preview={token}").content.decode()
        self.assertIn("Since 1990", body)
        self.assertIn("noindex", body)
        self.auth(self.owner)
        self.client.patch("/api/website/", {"is_published": True}, format="json")
        body = self.page("/site/bistro/").content.decode()
        self.assertIn("--primary:#123456", body)
        self.assertIn("layout-elegant", body)
        self.assertNotIn("noindex", body)
        self.assertIn("Burger", body)                              # a favourite dish
        about = self.page("/site/bistro/about/").content.decode()
        self.assertIn("Hello &lt;script&gt;x&lt;/script&gt;", about)  # the owner's text is escaped
        self.assertNotIn("<script>x", about)

    def test_root_turns_the_website_on(self):
        self.auth(self.manager)
        self.assertEqual(self.client.get("/api/website/").status_code, 403)
        rid, owner = self.create_restaurant("Small Cafe", plan=self.enterprise)  # no plan has the website
        self.auth(owner)
        self.assertNotIn("website", self.client.get("/api/auth/me/").data["modules"])
        self.assertEqual(self.client.get("/api/website/").status_code, 403)
        self.assertEqual(self.page("/site/small-cafe/").status_code, 404)

        self.auth(owner)  # the owner cannot give it to themselves
        self.assertEqual(self.client.post(f"/api/root/restaurants/{rid}/modules/", {"extra_modules": ["website"]},
                                          format="json").status_code, 403)
        data = self.turn_on(rid)
        owner.refresh_from_db()
        self.assertEqual(data["extra_modules"], ["website"])
        self.assertIn("website", data["modules"])
        self.assertTrue(Website.objects.filter(restaurant_id=rid).exists())  # ready for Root's theme and domain
        self.auth(owner)
        self.assertIn("website", self.client.get("/api/auth/me/").data["modules"])
        self.assertEqual(self.client.patch("/api/website/", {"is_published": True}, format="json").status_code, 200)
        self.assertEqual(self.page("/site/small-cafe/").status_code, 200)

        self.turn_on(rid, on=False)  # switched off again: the site and the panel close
        self.assertEqual(self.page("/site/small-cafe/").status_code, 404)
        owner.refresh_from_db()
        self.auth(owner)
        self.assertEqual(self.client.get("/api/website/").status_code, 403)
        self.auth(self.root)
        self.assertEqual(self.client.post(f"/api/root/restaurants/{rid}/modules/", {"extra_modules": ["nope"]},
                                          format="json").status_code, 400)

    def test_switched_off_theme(self):
        w = self.root_site()
        self.royal.is_active = False
        self.royal.save()
        self.assertEqual(self.client.patch(f"/api/root/websites/{w['id']}/", {"theme": self.royal.id}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(f"/api/root/websites/{w['id']}/", {"theme": self.spice.id, "font": "serif"},
                                           format="json").status_code, 200)

    # ----------------------------------------------------------- domains --
    def test_addresses_and_own_domain(self):
        site = Website.for_restaurant(self.restaurant)
        site.is_published = True
        site.save()
        self.assertEqual(self.page("/", host="bistro.rms.test").status_code, 200)
        self.assertIn("Bistro", self.page("/menu/", host="bistro.rms.test").content.decode())
        self.assertEqual(self.page("/", host="nobody.rms.test").status_code, 200)   # unknown slug = the main app
        self.assertEqual(self.page("/", host="evil.example").status_code, 400)

        # Root types the domain; it waits until it is connected
        w = self.root_site()
        url = f"/api/root/websites/{w['id']}/"
        r = self.client.patch(url, {"domain": "HTTPS://WWW.Bistro-Food.com/menu"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["domain"], r.data["domain_status"]), ("www.bistro-food.com", "pending"))
        self.assertEqual(self.client.patch(url, {"domain": "shop.rms.test"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"domain": "not a domain"}, format="json").status_code, 400)
        self.assertEqual(self.page("/", host="www.bistro-food.com").status_code, 400)  # not connected yet

        # another restaurant cannot get it
        rid, owner2 = self.create_restaurant("Other", plan=self.pro)
        self.turn_on(rid)
        other = self.root_site(Restaurant.objects.get(pk=rid))
        self.assertEqual(self.client.patch(f"/api/root/websites/{other['id']}/", {"domain": "www.bistro-food.com"},
                                           format="json").status_code, 400)

        # Root connects it
        self.auth(self.root)
        rows = self.client.get("/api/root/websites/?domain_status=pending").data["results"]
        self.assertEqual([w["domain"] for w in rows], ["www.bistro-food.com"])
        self.assertEqual(self.client.patch(f"/api/root/websites/{rows[0]['id']}/", {"domain_status": "active"}, format="json").status_code, 200)
        r = self.page("/about/", host="www.bistro-food.com")
        self.assertEqual(r.status_code, 200)
        self.assertIn('href="/menu/"', r.content.decode())        # links stay on the own domain
        self.assertEqual(self.page("/app/", host="www.bistro-food.com").status_code, 404)  # the staff app is not there
        self.assertEqual(self.page("/api/public/store/bistro/", host="www.bistro-food.com").status_code, 200)  # ordering is

        self.auth(self.owner)
        self.assertEqual(self.client.get("/api/website/").data["urls"]["domain"], "https://www.bistro-food.com/")

        # a new domain needs connecting again; an empty one clears it
        self.auth(self.root)
        self.assertEqual(self.client.patch(url, {"domain": "bistro.example.org"}, format="json").data["domain_status"], "pending")
        self.assertEqual(self.page("/", host="www.bistro-food.com").status_code, 400)
        self.auth(self.root)
        self.assertEqual(self.client.patch(url, {"domain": None}, format="json").data["domain_status"], "none")

    # ------------------------------------------------------------- pages --
    def test_pages_gallery_and_order_button(self):
        site = Website.for_restaurant(self.restaurant)
        site.is_published = True
        site.save()
        self.auth(self.owner)
        p = self.client.post("/api/website/pages/", {"title": "Catering & Events", "body": "## Weddings\n\nWe cook.\n- 50 guests\n- 500 guests"}, format="json").data
        self.assertEqual(p["slug"], "catering-events")
        self.assertEqual(self.client.post("/api/website/pages/", {"title": "Menu"}, format="json").data["slug"], "menu-page")
        self.assertEqual(self.client.post("/api/website/pages/", {"title": "x", "slug": "catering-events"}, format="json").status_code, 400)
        r = self.client.post("/api/website/gallery/", {"image": png(), "caption": "Our room"}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)

        home = self.page("/site/bistro/").content.decode()
        self.assertIn("/site/bistro/p/catering-events/", home)     # in the top menu
        self.assertIn("/site/bistro/gallery/", home)
        self.assertNotIn("/site/bistro/order/", home)              # the order site is off
        self.assertEqual(self.page("/site/bistro/order/").status_code, 404)
        body = self.page("/site/bistro/p/catering-events/").content.decode()
        self.assertIn("<h2>Weddings</h2>", body)
        self.assertIn("<li>500 guests</li>", body)
        self.assertIn("Our room", self.page("/site/bistro/gallery/").content.decode())
        OnlineStore.for_restaurant(self.restaurant)
        OnlineStore.objects.filter(restaurant=self.restaurant).update(is_enabled=True)
        home = self.page("/site/bistro/").content.decode()
        self.assertIn('href="/site/bistro/order/"', home)          # guests order on the website itself
        self.assertNotIn("/r/bistro/", home)
        order = self.page("/site/bistro/order/").content.decode()
        self.assertIn('data-slug="bistro" data-base="/site/bistro/order/"', order)
        self.assertIn("web/js/shop.js", order)
        self.assertIn('class="w-nav"', order)                      # inside the website's own pages
        self.assertIn('data-ref="AB12"', self.page("/site/bistro/order/AB12/").content.decode())
        self.assertEqual(self.page("/site/bistro/p/nothing/").status_code, 404)

        # other restaurants cannot see or change these
        rid, owner2 = self.create_restaurant("Other", plan=self.pro)
        self.turn_on(rid)
        self.auth(owner2)
        self.assertEqual(self.client.get("/api/website/pages/").data["count"], 0)
        self.assertEqual(self.client.delete(f"/api/website/pages/{p['id']}/").status_code, 404)

    # ------------------------------------------------------------- forms --
    def test_contact_form(self):
        site = Website.for_restaurant(self.restaurant)
        site.is_published = True
        site.save()
        self.logout()
        r = self.client.post("/site/bistro/contact/", {"name": "", "message": "x"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ContactMessage.objects.count(), 0)
        r = self.client.post("/site/bistro/contact/", {"name": "Rina", "phone": "01711000000", "message": "Do you cater?"})
        self.assertEqual(r.status_code, 302)
        self.client.post("/site/bistro/contact/", {"name": "Bot", "phone": "1", "message": "spam", "website": "x"})  # robot
        self.assertEqual(list(ContactMessage.objects.values_list("name", flat=True)), ["Rina"])
        for _ in range(6):
            self.client.post("/site/bistro/contact/", {"name": "Many", "phone": "01711000000", "message": "again"})
        self.assertEqual(ContactMessage.objects.filter(name="Many").count(), 4)   # 5 an hour from one address

        self.auth(self.owner)
        msgs = self.client.get("/api/website/messages/?is_read=false").data
        self.assertEqual(msgs["count"], 5)
        mid = msgs["results"][-1]["id"]
        self.assertTrue(self.client.patch(f"/api/website/messages/{mid}/", {"is_read": True, "message": "changed"}, format="json").data["is_read"])
        self.assertEqual(ContactMessage.objects.get(pk=mid).message, "Do you cater?")  # read-only

    def test_booking(self):
        site = Website.for_restaurant(self.restaurant)
        site.is_published = True
        site.save()
        when = (timezone.now() + timedelta(days=2)).astimezone()
        self.logout()
        bad = self.client.post("/site/bistro/book/", {"name": "Rina", "phone": "01711000000", "date": "2001-01-01", "time": "19:00", "people": "4"})
        self.assertEqual(bad.status_code, 200)
        r = self.client.post("/site/bistro/book/", {"name": "Rina", "phone": "01711000000", "date": when.date().isoformat(),
                                                    "time": "19:30", "people": "4", "branch": str(self.branch2.id), "notes": "Window"})
        self.assertEqual(r.status_code, 302)
        res = Reservation.objects.get()
        self.assertEqual((res.party_size, res.branch_id, res.notes), (4, self.branch2.id, "Website: Window"))
        site.bookings = False
        site.save()
        self.assertEqual(self.client.get("/site/bistro/book/").status_code, 404)

    # -------------------------------------------------------------- root --
    def test_root_themes(self):
        self.auth(self.owner)
        self.assertEqual(self.client.get("/api/root/website-themes/").status_code, 403)
        self.assertEqual(self.client.get("/api/root/websites/").status_code, 403)
        self.auth(self.root)
        self.assertEqual(self.client.get("/api/root/website-themes/").data["count"], 10)
        r = self.client.post("/api/root/website-themes/", {"name": "Mint", "layout": "minimal", "primary": "#10b981",
                                                          "is_default": True}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(WebsiteTheme.default().name, "Mint")
        self.assertEqual(WebsiteTheme.objects.filter(is_default=True).count(), 1)
        self.assertEqual(self.client.post("/api/root/website-themes/", {"name": "Bad", "radius": 99}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(f"/api/root/website-themes/{self.spice.id}/").status_code, 403)  # in use
        self.assertEqual(self.client.delete(f"/api/root/website-themes/{r.data['id']}/").status_code, 204)
        site = self.client.get("/api/root/websites/").data["results"][0]
        r = self.client.patch(f"/api/root/websites/{site['id']}/", {"theme": self.royal.id}, format="json")
        self.assertEqual((r.data["theme_name"], r.data["website_on"]), ("Royal", True))

    def test_robots_and_sitemap(self):
        site = Website.for_restaurant(self.restaurant)
        self.assertIn("Disallow: /", self.page("/robots.txt", host="bistro.rms.test").content.decode())
        self.assertEqual(self.page("/sitemap.xml", host="bistro.rms.test").status_code, 404)
        site.is_published = True
        site.save()
        WebsitePage.objects.create(restaurant=self.restaurant, title="Jobs", slug="jobs")
        xml = self.page("/sitemap.xml", host="bistro.rms.test").content.decode()
        self.assertIn("http://bistro.rms.test/p/jobs/", xml)

    # ------------------------------------------------------------- WB3 / WB4 --
    def publish(self, **fields):
        site = Website.for_restaurant(self.restaurant)
        site.is_published = True
        for k, v in fields.items():
            setattr(site, k, v)
        site.save()
        return site

    def test_home_sections_slides_and_team(self):
        self.auth(self.owner)
        r = self.client.patch("/api/website/", {"sections": [{"key": "nope"}]}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.patch("/api/website/", {"founded_year": 1500}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.patch("/api/website/", {"founded_year": 2015, "about_text": "Since 2015.",
                                                "sections": [{"key": "about", "on": True}, {"key": "hero", "on": True},
                                                             {"key": "numbers", "on": False}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        keys = [x["key"] for x in r.data["home_sections"]]
        self.assertEqual(keys[0], "about")                                 # the owner's order
        self.assertLess(keys.index("about"), keys.index("hero"))
        self.assertEqual(keys[keys.index("hero") + 1], "offers")           # unsaved ones beside their neighbour
        self.assertEqual(len(keys), 13)                                    # then every other section
        self.assertFalse(next(x for x in r.data["home_sections"] if x["key"] == "numbers")["on"])
        self.assertFalse(next(x for x in r.data["home_sections"] if x["key"] == "team")["on"])  # off until asked for

        self.assertEqual(self.client.post("/api/website/slides/", {"title": "No picture"}, format="multipart").status_code, 400)
        for n in range(8):
            r = self.client.post("/api/website/slides/", {"image": png(), "title": f"Slide {n}", "sort_order": n}, format="multipart")
            self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.client.post("/api/website/slides/", {"image": png()}, format="multipart").status_code, 400)
        first = WebsiteSlide.objects.filter(restaurant=self.restaurant).order_by("sort_order").first()
        self.assertEqual(self.client.delete(f"/api/website/slides/{first.id}/photo/").status_code, 400)
        m = self.client.post("/api/website/team/", {"name": "Rahim", "role": "Head chef"}, format="json").data
        r = self.client.post(f"/api/website/team/{m['id']}/photo/", {"image": png()}, format="multipart")
        self.assertTrue(r.data["photo"])

        self.publish()
        home = self.page("/", host="bistro.rms.test").content.decode()
        self.assertLess(home.index("Since 2015."), home.index("data-hero-slider"))  # sections in the owner's order
        self.assertEqual(home.count('class="w-hero-slide'), 8)
        self.assertIn("Slide 1", home)
        self.assertNotIn("years serving you", home)                       # numbers switched off
        self.assertNotIn("Rahim", home)                                   # team is off by default
        self.assertIn("Rahim", self.page("/about/", host="bistro.rms.test").content.decode())
        self.auth(self.owner)
        r = self.client.patch("/api/website/", {"sections": [{"key": "team", "on": True}, {"key": "numbers", "on": True}]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        home = self.page("/", host="bistro.rms.test").content.decode()
        self.assertIn("Rahim", home)
        self.assertIn("years serving you", home)

        # another restaurant cannot see or touch them
        rid, owner2 = self.create_restaurant("Other", plan=self.pro)
        self.turn_on(rid)
        self.auth(owner2)
        self.assertEqual(self.client.get("/api/website/slides/").data["count"], 0)
        self.assertEqual(self.client.delete(f"/api/website/team/{m['id']}/").status_code, 404)

    def test_hero_video_upload(self):
        self.auth(self.owner)
        fake = SimpleUploadedFile("v.mp4", b"not a video at all", content_type="video/mp4")
        self.assertEqual(self.client.post("/api/website/picture/", {"field": "hero_video", "image": fake}, format="multipart").status_code, 400)
        mp4 = SimpleUploadedFile("v.mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64, content_type="video/mp4")
        r = self.client.post("/api/website/picture/", {"field": "hero_video", "image": mp4}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["hero_video"].endswith(".mp4"))
        self.publish()
        self.assertIn("<video autoplay muted loop playsinline", self.page("/", host="bistro.rms.test").content.decode())
        self.auth(self.owner)
        self.assertIsNone(self.client.delete("/api/website/picture/?field=hero_video").data["hero_video"])

    def test_news_and_events(self):
        self.publish()
        self.assertEqual(self.page("/news/", host="bistro.rms.test").status_code, 404)  # nothing posted yet
        self.auth(self.owner)
        r = self.client.post("/api/website/posts/", {"kind": "event", "title": "Live music"}, format="json")
        self.assertEqual(r.status_code, 400)                                           # an event needs a start
        start = timezone.now() + timedelta(days=2)
        ev = self.client.post("/api/website/posts/", {"kind": "event", "title": "Live music", "place": "Roof",
                                                      "starts_at": start.isoformat()}, format="json").data
        self.assertEqual(ev["slug"], "live-music")
        news = self.client.post("/api/website/posts/", {"title": "Live music", "body": "## New\n\nHello"}, format="json").data
        self.assertEqual(news["slug"], "live-music-2")                                 # unique address
        self.assertEqual(news["published_on"], str(timezone.localdate()))
        hidden = self.client.post("/api/website/posts/", {"title": "Secret", "is_published": False}, format="json").data
        self.assertEqual(self.client.post("/api/website/posts/", {"title": "x", "slug": "secret"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/website/posts/", {"title": "x", "i18n": {"price": "1"}}, format="json").status_code, 400)

        page = self.page("/news/", host="bistro.rms.test").content.decode()
        self.assertIn("/news/live-music/", page)
        self.assertIn("/news/live-music-2/", page)
        self.assertNotIn("Secret", page)
        self.assertEqual(self.page(f"/news/{hidden['slug']}/", host="bistro.rms.test").status_code, 404)
        post = self.page("/news/live-music/", host="bistro.rms.test").content.decode()
        self.assertIn('"@type": "Event"', post)
        self.assertIn("Roof", post)
        self.assertIn('og:type" content="article"', post)
        self.assertIn("<h2>New</h2>", self.page("/news/live-music-2/", host="bistro.rms.test").content.decode())
        home = self.page("/", host="bistro.rms.test").content.decode()
        self.assertIn("/news/live-music/", home)
        self.assertIn("/news/", self.page("/menu/", host="bistro.rms.test").content.decode())  # in the top menu
        self.assertIn("http://bistro.rms.test/news/live-music/", self.page("/sitemap.xml", host="bistro.rms.test").content.decode())
        # a past event leaves the home page
        WebsitePost.objects.filter(pk=ev["id"]).update(starts_at=timezone.now() - timedelta(days=3))
        self.assertNotIn("/news/live-music/", self.page("/", host="bistro.rms.test").content.decode())

    def test_two_languages(self):
        self.publish(hero_title="Fresh food", language="en")
        self.auth(self.owner)
        r = self.client.patch("/api/website/", {"bilingual": True, "i18n": {"hero_title": "তাজা খাবার", "seo_title": ""}}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["i18n"], {"hero_title": "তাজা খাবার"})                  # empty words are dropped
        self.assertEqual(self.client.patch("/api/website/", {"i18n": {"phone": "1"}}, format="json").status_code, 400)
        self.assertEqual(self.client.patch("/api/website/", {"i18n": {"hero_title": "x" * 200}}, format="json").status_code, 400)
        WebsitePage.objects.create(restaurant=self.restaurant, title="Jobs", slug="jobs", i18n={"title": "চাকরি"})

        en = self.page("/", host="bistro.rms.test").content.decode()
        self.assertIn('<html lang="en"', en)
        self.assertIn("Fresh food", en)
        self.assertIn('href="?lang=bn"', en)
        self.assertIn('hreflang="bn"', en)
        bn = self.page("/?lang=bn", host="bistro.rms.test")
        self.assertIn('<html lang="bn"', bn.content.decode())
        self.assertIn("তাজা খাবার", bn.content.decode())
        self.assertIn("মেনু", bn.content.decode())                                       # the website's own words too
        self.assertEqual(bn.cookies["wlang"].value, "bn")
        self.assertIn("চাকরি", self.client.get("/p/jobs/", HTTP_HOST="bistro.rms.test").content.decode())  # remembered
        self.assertIn("Fresh food", self.client.get("/?lang=en", HTTP_HOST="bistro.rms.test").content.decode())
        # one language only: ?lang is ignored
        Website.objects.filter(restaurant=self.restaurant).update(bilingual=False)
        self.client.cookies.clear()
        one = self.page("/?lang=bn", host="bistro.rms.test").content.decode()
        self.assertIn('<html lang="en"', one)
        self.assertNotIn("?lang=bn", one)

    def test_sms_signup_adds_a_customer(self):
        from apps.crm.models import Customer

        self.publish()
        url = "/signup/"
        r = self.page(url, host="bistro.rms.test")
        self.assertEqual(r.status_code, 405)
        self.logout()
        r = self.client.post(url, {"phone": "01711-000111", "name": "Rina", "next": "/news/"}, HTTP_HOST="bistro.rms.test")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], "/news/?signup=ok#signup")
        c = Customer.objects.get(restaurant=self.restaurant)
        self.assertTrue(c.marketing_opt_in)
        self.assertEqual(c.name, "Rina")
        r = self.client.post(url, {"phone": "abc", "next": "https://evil.example/"}, HTTP_HOST="bistro.rms.test")
        self.assertEqual(r["Location"], "/?signup=bad#signup")                          # no jumping to other sites
        r = self.client.post(url, {"phone": "01711000222", "website": "spam"}, HTTP_HOST="bistro.rms.test")
        self.assertEqual(Customer.objects.filter(restaurant=self.restaurant).count(), 1)  # the bot trap
        self.assertIn("You are on the list", self.page("/?signup=ok", host="bistro.rms.test").content.decode())
        Website.objects.filter(restaurant=self.restaurant).update(signup=False)
        self.assertEqual(self.client.post(url, {"phone": "01711000333"}, HTTP_HOST="bistro.rms.test").status_code, 404)
        self.assertNotIn('id="signup"', self.page("/", host="bistro.rms.test").content.decode())

    def test_analytics_only_on_the_published_site(self):
        self.auth(self.owner)
        self.assertEqual(self.client.patch("/api/website/", {"ga_id": "UA-1"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch("/api/website/", {"pixel_id": "abc"}, format="json").status_code, 400)
        r = self.client.patch("/api/website/", {"ga_id": "g-abc123", "pixel_id": "123456789012345"}, format="json")
        self.assertEqual(r.data["ga_id"], "G-ABC123")
        preview = self.client.get("/api/website/").data["urls"]["preview"]
        page = self.page(preview.split("testserver", 1)[-1] if "://" in preview else preview).content.decode()
        self.assertNotIn("googletagmanager", page)                                     # the owner's preview is not counted
        self.publish()
        page = self.page("/", host="bistro.rms.test").content.decode()
        self.assertIn("googletagmanager.com/gtag/js?id=G-ABC123", page)
        self.assertIn('fbq("init","123456789012345")', page)

    def test_menu_schema_reviews_status_and_webp(self):
        import shutil
        import tempfile

        from apps.crm.models import Feedback

        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        with self.settings(MEDIA_ROOT=media):
            self.publish()
            self.auth(self.owner)
            self.client.post("/api/website/picture/", {"field": "hero_image", "image": png("big.png")}, format="multipart")
            menu = self.page("/menu/", host="bistro.rms.test").content.decode()
            self.assertIn('"@type": "Menu"', menu)
            self.assertIn('"name": "Burger"', menu)
            self.assertIn("data-menu-search", menu)
            home = self.page("/", host="bistro.rms.test").content.decode()
            self.assertIn(".webp", home)                                              # pictures served as WebP
            self.assertIn('fetchpriority="high"', home)                               # the first picture is not lazy
            self.assertIn('property="og:image"', home)
            self.assertIn("w-open", home)                                             # open / closed badge
            import os
            self.assertTrue(any(f.endswith(".webp") for _, _, fs in os.walk(media) for f in fs))

            # reviews: only real, submitted ratings
            self.assertNotIn("What our guests say", home)
            from apps.orders.models import Order

            for n, (stars, words) in enumerate([(5, "Lovely biryani"), (4, ""), (2, "Slow")]):
                order = Order.objects.get(pk=self.new_order(customer_name=f"Guest{n} Khan")["id"])
                Feedback.objects.create(restaurant=self.restaurant, branch=self.branch, order=order, rating=stars,
                                        comment=words, submitted_at=timezone.now())
            Feedback.objects.create(restaurant=self.restaurant, branch=self.branch, order=Order.objects.get(pk=self.new_order()["id"]))
            home = self.page("/", host="bistro.rms.test").content.decode()
            self.assertIn("What our guests say", home)
            self.assertIn("Lovely biryani", home)
            self.assertIn("Guest0 ·", home)                                           # first name only
            self.assertNotIn("Khan", home)
            self.assertNotIn("Slow", home)
            self.assertIn("<b>3.7</b>", home)


    # ------------------------------------------------------------------ WB5 --
    def test_guest_account_sign_in_orders_reorder_coupons_and_rating(self):
        import re

        from apps.crm.models import Coupon, Customer, Feedback
        from apps.orders.models import Order

        self.publish()
        OnlineStore.for_restaurant(self.restaurant)
        OnlineStore.objects.filter(restaurant=self.restaurant).update(is_enabled=True)
        host = "bistro.rms.test"
        # no SMS account and not developing: no sign-in at all
        self.assertEqual(self.page("/account/", host=host).status_code, 404)
        self.assertNotIn("/account/", self.page("/", host=host).content.decode())

        from django.test import Client

        g = Client(HTTP_HOST=host)          # the guest's browser (the API client's logout would clear its cookies)
        with self.settings(DEBUG=True):
            r = g.get("/")
            self.assertIn('href="/account/"', r.content.decode())
            r = g.post("/account/", {"action": "send", "phone": "12"})
            self.assertIn("Type a mobile number", r.content.decode())
            r = g.post("/account/", {"action": "send", "phone": "01711-000999"})
            code = re.search(r"your code is <b>(\d{6})</b>", r.content.decode()).group(1)
            wrong = "000000" if code != "000000" else "111111"
            r = g.post("/account/", {"action": "verify", "phone": "01711000999", "code": wrong})
            self.assertIn("not right", r.content.decode())
            r = g.post("/account/", {"action": "verify", "phone": "01711000999", "code": code})
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.cookies["wguest"]["httponly"])
            guest = Customer.objects.get(restaurant=self.restaurant, phone="01711000999")
            # the code works once
            r = Client(HTTP_HOST=host).post("/account/", {"action": "verify", "phone": "01711000999", "code": code})
            self.assertNotIn("wguest", r.cookies)

            # an order of theirs, another guest's order and coupons
            mine = self.new_order()
            Order.objects.filter(pk=mine["id"]).update(customer=guest, status=Order.Status.COMPLETED)
            stranger = Customer.objects.create(restaurant=self.restaurant, phone="01811000111")
            theirs = self.new_order()
            Order.objects.filter(pk=theirs["id"]).update(customer=stranger, status=Order.Status.COMPLETED)
            Coupon.objects.create(restaurant=self.restaurant, code="VIP10", name="For you", value=10, customer=guest)
            Coupon.objects.create(restaurant=self.restaurant, code="NOTYOURS", name="Other", value=10, customer=stranger)
            page = g.get("/account/").content.decode()
            self.assertIn(f"#{mine['number']}", page)
            self.assertNotIn(f"?reorder={theirs['id']}", page)
            self.assertIn(f"/order/?reorder={mine['id']}", page)
            self.assertIn("VIP10", page)
            self.assertNotIn("NOTYOURS", page)
            self.assertIn("Rate this order", page)
            order_page = g.get(f"/order/?reorder={mine['id']}").content.decode()
            self.assertIn(f"&quot;item&quot;: {self.burger.id}", order_page)       # the same dishes go back in the basket
            self.assertIn("01711000999", order_page)                                 # their details are filled in
            self.assertNotIn("data-reorder", g.get(f"/order/?reorder={theirs['id']}").content.decode())

            # rate once
            g.post("/account/", {"action": "rate", "order": mine["id"], "rating": 5, "comment": "Lovely"})
            g.post("/account/", {"action": "rate", "order": theirs["id"], "rating": 1, "comment": "x"})
            f = Feedback.objects.get(order_id=mine["id"])
            self.assertEqual((f.rating, f.comment, f.customer_id), (5, "Lovely", guest.id))
            self.assertFalse(Feedback.objects.filter(order_id=theirs["id"], submitted_at__isnull=False).exists())
            r = g.post("/account/", {"action": "rate", "order": mine["id"], "rating": 1})
            self.assertEqual(Feedback.objects.get(order_id=mine["id"]).rating, 5)
            self.assertIn("Lovely", g.get("/").content.decode())   # shown on the website

            # the owner can take a rating off the website
            self.auth(self.owner)
            self.assertEqual(self.client.patch(f"/api/crm/feedback/{f.id}/", {"on_website": False}, format="json").status_code, 200)
            self.assertEqual(self.client.patch(f"/api/crm/feedback/{f.id}/", {"rating": 1}, format="json").data["rating"], 5)
            self.assertNotIn("Lovely", g.get("/").content.decode())

            # details and sign out
            g.post("/account/", {"action": "profile", "name": "Rina Akter", "address": "Road 5"})
            guest.refresh_from_db()
            self.assertEqual((guest.name, guest.address, guest.marketing_opt_in), ("Rina Akter", "Road 5", False))
            self.assertIn("Rina", g.get("/menu/").content.decode())
            r = g.post("/account/", {"action": "logout"})
            self.assertEqual(r.cookies["wguest"].value, "")
            self.assertIn("Send me a code", g.get("/account/").content.decode())

            # only a few codes per number
            for _ in range(4):
                r = g.post("/account/", {"action": "send", "phone": "01911000555"})
            self.assertIn("Too many codes", r.content.decode())
