"""Each restaurant's own public website (home, menu, about, gallery, contact, booking, extra pages),
shown on its own domain or on <slug>.<WEBSITE_BASE_DOMAIN>. Online orders go to the order site
(apps.store). Root keeps a library of themes; the owner picks one (unless root locked it) and can
change its colours."""
import re
import secrets

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from apps.core.models import TimeStampedModel

COLOR = RegexValidator(r"^#[0-9a-fA-F]{6}$", "Use a colour like #2563eb.")
GA_ID = RegexValidator(r"^G-[A-Z0-9]{4,16}$", "A Google Analytics id looks like G-ABC123XYZ.")
PIXEL_ID = RegexValidator(r"^[0-9]{6,20}$", "A Facebook Pixel id is only digits, e.g. 123456789012345.")

# Home page sections, in their default order. The owner turns them on or off and drags them into order.
HOME_SECTIONS = ["hero", "offers", "popular", "featured", "numbers", "about", "reviews", "events", "team",
                 "gallery", "signup", "cta", "visit"]
HOME_OFF_BY_DEFAULT = {"team"}
# Words the owner writes that can have a second language (Website.i18n holds the other language)
SITE_TEXT_FIELDS = ["hero_title", "hero_text", "announcement", "about_title", "about_text", "footer_text",
                    "seo_title", "seo_description"]
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class WebsiteTheme(TimeStampedModel):
    """A look for restaurant websites, made by root. Owners choose from the active ones."""

    class Layout(models.TextChoices):
        CLASSIC = "classic", "Classic: big photo, centred title"
        MODERN = "modern", "Modern: text beside the photo"
        ELEGANT = "elegant", "Elegant: fine lines, serif letters"
        BOLD = "bold", "Bold: strong colour blocks"
        MINIMAL = "minimal", "Minimal: lots of white space"
        LUXE = "luxe", "Luxe: dark, gold lines, fine dining"
        FRESH = "fresh", "Fresh: soft colours and round shapes, cafés"
        URBAN = "urban", "Urban: loud, tilted blocks, street food"
        FAMILY = "family", "Family: warm and welcoming, home cooking"

    class Font(models.TextChoices):
        SANS = "sans", "Clean (sans-serif)"
        SERIF = "serif", "Classic (serif)"
        ROUNDED = "rounded", "Friendly (rounded)"
        CONDENSED = "condensed", "Tall (condensed)"

    name = models.CharField(max_length=80, unique=True)
    description = models.CharField(max_length=200, blank=True)
    layout = models.CharField(max_length=10, choices=Layout.choices, default=Layout.CLASSIC)
    font = models.CharField(max_length=10, choices=Font.choices, default=Font.SANS)
    primary = models.CharField(max_length=7, default="#c2410c", validators=[COLOR])
    accent = models.CharField(max_length=7, default="#f59e0b", validators=[COLOR])
    background = models.CharField(max_length=7, default="#ffffff", validators=[COLOR])
    surface = models.CharField(max_length=7, default="#fff7ed", validators=[COLOR])
    text = models.CharField(max_length=7, default="#1f2937", validators=[COLOR])
    radius = models.PositiveSmallIntegerField(default=14, help_text="Corner roundness in pixels (0-28)")
    is_active = models.BooleanField(default=True, help_text="Off = owners can no longer choose it")
    is_default = models.BooleanField(default=False, help_text="Used for new websites")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name

    def clean(self):
        if self.radius > 28:
            raise ValidationError({"radius": "At most 28."})

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            WebsiteTheme.objects.exclude(pk=self.pk).filter(is_default=True).update(is_default=False)

    @classmethod
    def default(cls):
        return cls.objects.filter(is_active=True, is_default=True).first() or cls.objects.filter(is_active=True).first()


def preview_token():
    return secrets.token_urlsafe(16)


class Website(TimeStampedModel):
    class DomainStatus(models.TextChoices):
        NONE = "none", "No own domain"
        PENDING = "pending", "Waiting for root to connect it"
        ACTIVE = "active", "Connected"
        REJECTED = "rejected", "Not connected"

    restaurant = models.OneToOneField("tenants.Restaurant", on_delete=models.CASCADE, related_name="website")
    is_published = models.BooleanField(default=False, help_text="Off = visitors see 'coming soon'")
    preview_token = models.CharField(max_length=40, default=preview_token, editable=False)
    language = models.CharField(max_length=2, choices=[("en", "English"), ("bn", "বাংলা")], default="en",
                                help_text="Language of the website's own words (menu names, buttons)")

    # look
    theme = models.ForeignKey(WebsiteTheme, null=True, blank=True, on_delete=models.SET_NULL, related_name="websites")
    primary_color = models.CharField(max_length=7, blank=True, validators=[COLOR], help_text="Empty = the theme's colour")
    accent_color = models.CharField(max_length=7, blank=True, validators=[COLOR])
    font = models.CharField(max_length=10, choices=WebsiteTheme.Font.choices, blank=True, help_text="Empty = the theme's")

    # address
    domain = models.CharField(max_length=253, null=True, blank=True, unique=True,
                              help_text="The restaurant's own domain, e.g. www.myrestaurant.com")
    domain_status = models.CharField(max_length=10, choices=DomainStatus.choices, default=DomainStatus.NONE)
    domain_note = models.CharField(max_length=255, blank=True, help_text="Root's note to the owner")

    # home
    logo = models.ImageField(upload_to="website/", blank=True)
    hero_image = models.ImageField(upload_to="website/", blank=True)
    hero_title = models.CharField(max_length=120, blank=True)
    hero_text = models.CharField(max_length=300, blank=True)
    announcement = models.CharField(max_length=200, blank=True, help_text="Strip on top, e.g. '20% off on Fridays'")
    featured_items = models.ManyToManyField("menu.MenuItem", blank=True, related_name="+")
    show_prices = models.BooleanField(default=True)

    # about
    about_title = models.CharField(max_length=120, blank=True)
    about_text = models.TextField(blank=True)
    about_image = models.ImageField(upload_to="website/", blank=True)

    # contact
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    map_url = models.URLField(blank=True, help_text="Google Maps → Share → Embed a map → the link inside src=\"…\"")
    facebook = models.URLField(blank=True)
    instagram = models.URLField(blank=True)
    youtube = models.URLField(blank=True)
    tiktok = models.URLField(blank=True)
    whatsapp = models.CharField(max_length=20, blank=True, help_text="Number with country code, e.g. 8801700000000")
    contact_form = models.BooleanField(default=True)
    bookings = models.BooleanField(default=True, help_text="'Book a table' page (needs the CRM module)")
    footer_text = models.CharField(max_length=200, blank=True)

    # search engines
    seo_title = models.CharField(max_length=70, blank=True)
    seo_description = models.CharField(max_length=160, blank=True)

    # WB3: home page builder, video, numbers, floating buttons
    hero_video = models.FileField(upload_to="website/video/", blank=True,
                                  help_text="Short MP4 / WebM played (muted) behind the home title")
    sections = models.JSONField(default=list, blank=True, help_text='[{"key": "offers", "on": true}, ...] in order')
    founded_year = models.PositiveSmallIntegerField(null=True, blank=True, help_text="For “years serving you”")
    floating_buttons = models.BooleanField(default=True, help_text="WhatsApp and call buttons on every page")

    # WB4: second language, tracking and sign-up
    bilingual = models.BooleanField(default=False, help_text="Visitors can switch between English and Bangla")
    i18n = models.JSONField(default=dict, blank=True, help_text="The owner's words in the other language {field: text}")
    ga_id = models.CharField("Google Analytics id", max_length=20, blank=True, validators=[GA_ID])
    pixel_id = models.CharField("Facebook Pixel id", max_length=20, blank=True, validators=[PIXEL_ID])
    signup = models.BooleanField(default=True, help_text="“Get offers by SMS” sign-up (adds guests to Customers)")
    accounts = models.BooleanField(default=True, help_text="Guests sign in with a code sent by SMS: order history, "
                                                           "reorder, points, their coupons and rating their orders")

    def __str__(self):
        return f"Website of {self.restaurant}"

    @classmethod
    def for_restaurant(cls, restaurant):
        obj = cls.objects.filter(restaurant=restaurant).first()
        if obj is None:
            obj = cls.objects.create(restaurant=restaurant, theme=WebsiteTheme.default(),
                                     hero_title=restaurant.name, phone=restaurant.phone, email=restaurant.email,
                                     address=restaurant.address)
        return obj

    def clean(self):
        if self.domain:
            self.domain = normalise_domain(self.domain)
            if not DOMAIN_RE.match(self.domain):
                raise ValidationError({"domain": "Write a domain like www.myrestaurant.com."})
        if self.map_url and not self.map_url.startswith(("https://www.google.com/maps/embed", "https://maps.google.com/maps")):
            raise ValidationError({"map_url": "Use the Google Maps embed link (it starts with https://www.google.com/maps/embed)."})

    @property
    def other_language(self):
        return "bn" if self.language == "en" else "en"

    def home_sections(self):
        """Every section once, in the owner's order; sections added later join at their default place."""
        saved = [s for s in (self.sections or []) if isinstance(s, dict) and s.get("key") in HOME_SECTIONS]
        seen, out = set(), []
        for s in saved:
            if s["key"] not in seen:
                seen.add(s["key"])
                out.append({"key": s["key"], "on": bool(s.get("on", True))})
        for i, key in enumerate(HOME_SECTIONS):
            if key in seen:
                continue
            # a section not in the saved list goes right after its default neighbour
            before = next((k for k in reversed(HOME_SECTIONS[:i]) if k in seen), None)
            at = next(n for n, s in enumerate(out) if s["key"] == before) + 1 if before else 0
            out.insert(at, {"key": key, "on": key not in HOME_OFF_BY_DEFAULT})
            seen.add(key)
        return out

    def look(self):
        """Colours and layout for the site's CSS."""
        t = self.theme or WebsiteTheme.default()
        base = {"layout": "classic", "font": "sans", "primary": "#c2410c", "accent": "#f59e0b", "background": "#ffffff",
                "surface": "#fff7ed", "text": "#1f2937", "radius": 14}
        if t:
            base.update({k: getattr(t, k) for k in base})
        if self.primary_color:
            base["primary"] = self.primary_color
        if self.accent_color:
            base["accent"] = self.accent_color
        if self.font:
            base["font"] = self.font
        return base


def normalise_domain(value):
    value = (value or "").strip().lower()
    value = re.sub(r"^https?://", "", value).split("/")[0].split(":")[0]
    return value.rstrip(".")


class WebsitePage(TimeStampedModel):
    """An extra page, e.g. 'Catering', 'Our story', 'Careers'."""
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="website_pages")
    title = models.CharField(max_length=80)
    slug = models.SlugField(max_length=80)
    body = models.TextField(blank=True, help_text="Plain text. An empty line starts a new paragraph; '## ' starts a heading.")
    image = models.ImageField(upload_to="website/", blank=True)
    in_menu = models.BooleanField(default=True, help_text="Show in the website's top menu")
    is_published = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    i18n = models.JSONField(default=dict, blank=True, help_text="{title, body} in the website's other language")

    class Meta:
        ordering = ["sort_order", "title"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "slug"], name="unique_website_page_slug")]

    def __str__(self):
        return self.title


class WebsiteImage(TimeStampedModel):
    """A gallery photo."""
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="website_images")
    image = models.ImageField(upload_to="website/gallery/")
    caption = models.CharField(max_length=120, blank=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]


class ContactMessage(TimeStampedModel):
    """Sent from the website's contact form."""
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="website_messages")
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    message = models.TextField(max_length=2000)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]


class WebsiteSlide(TimeStampedModel):
    """A photo in the home page's hero slider, with its own title and line."""
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="website_slides")
    image = models.ImageField(upload_to="website/slides/")
    title = models.CharField(max_length=120, blank=True, help_text="Empty = the home page's big title")
    text = models.CharField(max_length=300, blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    i18n = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["sort_order", "id"]


class WebsiteTeamMember(TimeStampedModel):
    """Chef or team member shown on the home page."""
    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="website_team")
    name = models.CharField(max_length=80)
    role = models.CharField(max_length=80, blank=True, help_text="e.g. Head chef")
    bio = models.CharField(max_length=300, blank=True)
    photo = models.ImageField(upload_to="website/team/", blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    i18n = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.name


class WebsitePost(TimeStampedModel):
    """News on the website, or an event (live music on Friday, iftar buffet)."""

    class Kind(models.TextChoices):
        NEWS = "news", "News"
        EVENT = "event", "Event"

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="website_posts")
    kind = models.CharField(max_length=5, choices=Kind.choices, default=Kind.NEWS)
    title = models.CharField(max_length=120)
    slug = models.SlugField(max_length=80)
    summary = models.CharField(max_length=300, blank=True, help_text="One or two lines for lists and sharing")
    body = models.TextField(blank=True, help_text="An empty line starts a new paragraph; '## ' a heading; '- ' a list line.")
    image = models.ImageField(upload_to="website/posts/", blank=True)
    starts_at = models.DateTimeField(null=True, blank=True, help_text="Events: when it starts")
    ends_at = models.DateTimeField(null=True, blank=True, help_text="Events: when it ends (optional)")
    place = models.CharField(max_length=120, blank=True, help_text="Events: e.g. Rooftop, Gulshan branch")
    published_on = models.DateField(help_text="News: the date shown")
    is_published = models.BooleanField(default=True)
    i18n = models.JSONField(default=dict, blank=True, help_text="{title, summary, body} in the other language")

    class Meta:
        ordering = ["-published_on", "-id"]
        constraints = [models.UniqueConstraint(fields=["restaurant", "slug"], name="unique_website_post_slug")]

    def __str__(self):
        return self.title


class GuestCode(models.Model):
    """A one-time sign-in code sent by SMS to a guest of the restaurant's website (kept only as a hash)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    phone = models.CharField(max_length=20, db_index=True)
    code_hash = models.CharField(max_length=64)
    tries = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class GuestSession(models.Model):
    """A guest signed in on the website (the cookie holds a random key; only its hash is stored)."""

    restaurant = models.ForeignKey("tenants.Restaurant", on_delete=models.CASCADE, related_name="+")
    customer = models.ForeignKey("crm.Customer", on_delete=models.CASCADE, related_name="+")
    key_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    last_seen = models.DateTimeField(auto_now_add=True)
    created_at = models.DateTimeField(auto_now_add=True)

