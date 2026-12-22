"""Panel API: the owner writes the website; Root turns it on, keeps the theme library, sets each look and domain."""
from django.utils import timezone
from django.utils.text import slugify
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import RetrieveUpdateAPIView
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import AuditMixin
from apps.core.mixins import TenantScopedMixin
from apps.core.permissions import IsRoot, TenantAccess
from apps.core.uploads import IMAGE_TYPES, check_upload
from apps.menu.models import MenuItem
from apps.users.roles import Role

from .hosts import base_domain
from .models import (HOME_SECTIONS, SITE_TEXT_FIELDS, ContactMessage, Website, WebsiteImage, WebsitePage, WebsitePost,
                     WebsiteSlide, WebsiteTeamMember, WebsiteTheme, normalise_domain)

OWNER = {Role.OWNER}
IMAGE_FIELDS = ("logo", "hero_image", "about_image")
VIDEO_FIELD = "hero_video"
VIDEO_MB = 15


def check_video(f):
    """MP4 or WebM, at most 15 MB, and the file really is one (first bytes)."""
    ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
    msg = f"Upload an MP4 or WebM video of at most {VIDEO_MB} MB."
    if ext not in ("mp4", "webm") or f.size > VIDEO_MB * 1024 * 1024:
        raise ValidationError({"image": msg})
    f.seek(0)
    head = f.read(12)
    f.seek(0)
    if not ((ext == "mp4" and head[4:8] == b"ftyp") or (ext == "webm" and head.startswith(b"\x1aE\xdf\xa3"))):
        raise ValidationError({"image": msg})
    return f


def clean_i18n(value, limits):
    """{field: text} in the website's other language; only known fields, plain strings, within each field's length."""
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise serializers.ValidationError("Send the other language's words as {field: text}.")
    out = {}
    for key, text in value.items():
        if key not in limits:
            raise serializers.ValidationError(f"Unknown field: {key}.")
        if text in (None, ""):
            continue
        if not isinstance(text, str):
            raise serializers.ValidationError(f"{key}: write text.")
        text = text.strip()
        if limits[key] and len(text) > limits[key]:
            raise serializers.ValidationError(f"{key}: at most {limits[key]} letters.")
        if text:
            out[key] = text
    return out


def field_limits(model, fields):
    return {f: model._meta.get_field(f).max_length or 0 for f in fields}


def site_urls(request, website):
    """Addresses where the website can be seen."""
    slug = website.restaurant.slug
    scheme = "https" if request.is_secure() else "http"
    port = request.get_port()
    port = "" if port in ("80", "443") else f":{port}"
    out = {"preview": request.build_absolute_uri(f"/site/{slug}/?preview={website.preview_token}"),
           "path": request.build_absolute_uri(f"/site/{slug}/")}
    if base_domain():
        out["free"] = f"{scheme}://{slug}.{base_domain()}{port}/"
    if website.domain and website.domain_status == Website.DomainStatus.ACTIVE:
        out["domain"] = f"https://{website.domain}/"
    return out


def check_image(f):
    check_upload(f, IMAGE_TYPES, max_mb=3, message="Upload a JPG, PNG or WebP picture of at most 3 MB.")
    return f


class ThemeSerializer(serializers.ModelSerializer):
    in_use = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = WebsiteTheme
        fields = ["id", "name", "description", "layout", "font", "primary", "accent", "background", "surface", "text",
                  "radius", "is_active", "is_default", "sort_order", "in_use"]

    def validate_radius(self, value):
        if value > 28:
            raise serializers.ValidationError("At most 28.")
        return value


class DomainMixin:
    def validate_domain(self, value):
        value = normalise_domain(value) or None
        if value:
            from .models import DOMAIN_RE

            if not DOMAIN_RE.match(value):
                raise serializers.ValidationError("Write a domain like www.myrestaurant.com.")
            base = base_domain()
            if base and (value == base or value.endswith("." + base)):
                raise serializers.ValidationError("Addresses under the platform's own domain are given for free.")
            if Website.objects.filter(domain=value).exclude(pk=getattr(self.instance, "pk", None)).exists():
                raise serializers.ValidationError("Another restaurant uses this domain.")
        return value


class WebsiteSerializer(serializers.ModelSerializer):
    """The owner's part: words, pictures, contact details, language and publishing. The look and the domain are Root's."""

    theme_name = serializers.CharField(source="theme.name", read_only=True, default="")
    urls = serializers.SerializerMethodField()
    look = serializers.SerializerMethodField()
    featured_items = serializers.PrimaryKeyRelatedField(many=True, queryset=MenuItem.objects.none(), required=False)
    home_sections = serializers.SerializerMethodField()
    sms_ready = serializers.SerializerMethodField()

    def get_sms_ready(self, obj) -> bool:
        from .account import sms_ready

        return sms_ready(obj.restaurant)

    class Meta:
        model = Website
        fields = ["is_published", "language", "theme", "theme_name", "primary_color", "accent_color", "font",
                  "domain", "domain_status", "domain_note", "logo", "hero_image", "hero_video", "hero_title", "hero_text",
                  "announcement", "featured_items", "show_prices", "about_title", "about_text", "about_image",
                  "phone", "email", "address", "map_url", "facebook", "instagram", "youtube", "tiktok", "whatsapp",
                  "contact_form", "bookings", "footer_text", "seo_title", "seo_description", "urls", "look",
                  "sections", "home_sections", "founded_year", "floating_buttons", "bilingual", "i18n", "ga_id",
                  "pixel_id", "signup", "accounts", "sms_ready"]
        read_only_fields = ["theme", "primary_color", "accent_color", "font", "domain", "domain_status", "domain_note",
                            "logo", "hero_image", "about_image", "hero_video"]

    def get_home_sections(self, obj) -> list:
        return obj.home_sections()

    def validate_sections(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("Send the sections as a list.")
        out, seen = [], set()
        for s in value:
            key = s.get("key") if isinstance(s, dict) else None
            if key not in HOME_SECTIONS:
                raise serializers.ValidationError(f"Unknown section: {key}.")
            if key in seen:
                continue
            seen.add(key)
            out.append({"key": key, "on": bool(s.get("on", True))})
        return out

    def validate_i18n(self, value):
        return clean_i18n(value, field_limits(Website, SITE_TEXT_FIELDS))

    def validate_founded_year(self, value):
        if value is not None and not 1800 <= value <= timezone.now().year:
            raise serializers.ValidationError(f"Write a year between 1800 and {timezone.now().year}.")
        return value

    def to_internal_value(self, data):
        if isinstance(data.get("ga_id"), str):  # "g-abc123" is fine too
            data = {**data, "ga_id": data["ga_id"].strip().upper()}
        return super().to_internal_value(data)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request and getattr(request.user, "restaurant_id", None):
            self.fields["featured_items"].child_relation.queryset = MenuItem.objects.filter(
                restaurant_id=request.user.restaurant_id)

    def get_urls(self, obj) -> dict:
        return site_urls(self.context["request"], obj)

    def get_look(self, obj) -> dict:
        return obj.look()

    def validate_map_url(self, value):
        if value and not value.startswith(("https://www.google.com/maps/embed", "https://maps.google.com/maps")):
            raise serializers.ValidationError("Use the Google Maps embed link (it starts with https://www.google.com/maps/embed).")
        return value

    def validate_whatsapp(self, value):
        if value and not 8 <= len("".join(c for c in value if c.isdigit())) <= 15:
            raise serializers.ValidationError("Write the number with the country code, e.g. 8801700000000.")
        return value


class WebsiteView(RetrieveUpdateAPIView):
    """The restaurant's website: design, words, contact details, domain (owner)."""

    serializer_class = WebsiteSerializer
    permission_classes = [TenantAccess]
    required_module = "website"
    default_roles = OWNER
    http_method_names = ["get", "patch"]

    def get_object(self):
        return Website.for_restaurant(self.request.user.restaurant)


class WebsiteImageInput(serializers.Serializer):
    field = serializers.ChoiceField(choices=IMAGE_FIELDS + (VIDEO_FIELD,))
    image = serializers.FileField(required=False)


class WebsitePictureView(APIView):
    """POST field=logo|hero_image|about_image|hero_video + image (the file); DELETE ?field=... removes it."""

    permission_classes = [TenantAccess]
    required_module = "website"
    default_roles = OWNER
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(request={"multipart/form-data": WebsiteImageInput}, responses=WebsiteSerializer)
    def post(self, request):
        data = WebsiteImageInput(data=request.data)
        data.is_valid(raise_exception=True)
        f = data.validated_data.get("image")
        field = data.validated_data["field"]
        if f is None:
            raise ValidationError({"image": "Choose a video." if field == VIDEO_FIELD else "Choose a picture."})
        if field == VIDEO_FIELD:
            check_video(f)
        else:
            try:
                check_image(f)
            except serializers.ValidationError as e:
                raise ValidationError({"image": e.detail}) from e
            from PIL import Image

            try:
                Image.open(f).verify()
            except Exception as e:  # noqa: BLE001
                raise ValidationError({"image": "This picture could not be read."}) from e
            f.seek(0)
        site = Website.for_restaurant(request.user.restaurant)
        getattr(site, field).delete(save=False)
        getattr(site, field).save(f"{field}{f.name[f.name.rfind('.'):].lower()}", f, save=True)
        return Response(WebsiteSerializer(site, context={"request": request}).data)

    @extend_schema(responses=WebsiteSerializer)
    def delete(self, request):
        field = request.query_params.get("field")
        if field not in IMAGE_FIELDS + (VIDEO_FIELD,):
            raise ValidationError({"field": f"One of: {', '.join(IMAGE_FIELDS + (VIDEO_FIELD,))}."})
        site = Website.for_restaurant(request.user.restaurant)
        getattr(site, field).delete(save=True)
        return Response(WebsiteSerializer(site, context={"request": request}).data)


class WebsitePageSerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)

    class Meta:
        model = WebsitePage
        fields = ["id", "title", "slug", "body", "image", "in_menu", "is_published", "sort_order", "i18n"]
        read_only_fields = ["image"]

    def validate_i18n(self, value):
        return clean_i18n(value, field_limits(WebsitePage, ["title", "body"]))

    def validate(self, attrs):
        title = attrs.get("title", getattr(self.instance, "title", ""))
        slug = slugify(attrs.get("slug") or "") or slugify(title)[:70] or "page"
        if slug in {"menu", "about", "gallery", "contact", "book", "site", "r", "api", "news", "offers", "order", "signup"}:
            slug += "-page"
        rid = self.context["request"].user.restaurant_id
        qs = WebsitePage.objects.filter(restaurant_id=rid, slug=slug)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"slug": "Another page has this address."})
        attrs["slug"] = slug
        return attrs


class WebsitePageViewSet(TenantScopedMixin, AuditMixin, viewsets.ModelViewSet):
    serializer_class = WebsitePageSerializer
    queryset = WebsitePage.objects.all()
    branch_field = None
    required_module = "website"
    default_roles = OWNER

    def perform_create(self, serializer):
        serializer.save(restaurant=self.request.user.restaurant)

    @extend_schema(request={"multipart/form-data": {"type": "object", "properties": {"image": {"type": "string", "format": "binary"}}}},
                   responses=WebsitePageSerializer)
    @action(detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser])
    def photo(self, request, pk=None):
        page = self.get_object()
        page.image.delete(save=request.method == "DELETE")
        if request.method == "POST":
            f = request.FILES.get("image")
            if f is None:
                raise ValidationError({"image": "Choose a picture."})
            check_image(f)
            page.image.save(f"{page.slug}{f.name[f.name.rfind('.'):].lower()}", f, save=True)
        return Response(self.get_serializer(page).data)


class WebsiteImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebsiteImage
        fields = ["id", "image", "caption", "sort_order"]

    def validate_image(self, f):
        return check_image(f)

    def validate(self, attrs):
        if not self.instance and "image" not in attrs:
            raise serializers.ValidationError({"image": "Choose a picture."})
        if self.instance:
            attrs.pop("image", None)  # a photo is replaced by adding a new one
        return attrs


class WebsiteGalleryViewSet(TenantScopedMixin, AuditMixin, viewsets.ModelViewSet):
    serializer_class = WebsiteImageSerializer
    queryset = WebsiteImage.objects.all()
    branch_field = None
    required_module = "website"
    default_roles = OWNER
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def perform_create(self, serializer):
        rid = self.request.user.restaurant_id
        if WebsiteImage.objects.filter(restaurant_id=rid).count() >= 60:
            raise ValidationError("At most 60 gallery photos.")
        serializer.save(restaurant=self.request.user.restaurant)

    def perform_destroy(self, instance):
        instance.image.delete(save=False)
        instance.delete()


class ContactMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContactMessage
        fields = ["id", "name", "phone", "email", "message", "is_read", "created_at"]
        read_only_fields = ["name", "phone", "email", "message", "created_at"]


class ContactMessageViewSet(TenantScopedMixin, mixins.ListModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                            viewsets.GenericViewSet):
    """Messages from the website's contact form. PATCH is_read to mark them."""

    serializer_class = ContactMessageSerializer
    queryset = ContactMessage.objects.all()
    branch_field = None
    required_module = "website"
    default_roles = OWNER
    filterset_fields = ["is_read"]
    search_fields = ["name", "phone", "email", "message"]


# ----------------------------------------------- slides, team, news & events --
class PhotoMixin:
    """POST a picture to <id>/photo/ (field name "image"), DELETE removes it."""

    photo_field = "image"

    @extend_schema(request={"multipart/form-data": {"type": "object", "properties": {"image": {"type": "string", "format": "binary"}}}})
    @action(detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser])
    def photo(self, request, pk=None):
        obj = self.get_object()
        field = getattr(obj, self.photo_field)
        if request.method == "DELETE":
            if self.photo_field == "image" and isinstance(obj, WebsiteSlide):
                raise ValidationError({"image": "A slide needs a picture: delete the slide instead."})
            field.delete(save=True)
            return Response(self.get_serializer(obj).data)
        f = request.FILES.get("image")
        if f is None:
            raise ValidationError({"image": "Choose a picture."})
        check_image(f)
        field.delete(save=False)
        field.save(f"{obj.pk}{f.name[f.name.rfind('.'):].lower()}", f, save=True)
        return Response(self.get_serializer(obj).data)


class OwnedViewSet(TenantScopedMixin, AuditMixin, viewsets.ModelViewSet):
    branch_field = None
    required_module = "website"
    default_roles = OWNER
    limit = 0
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def perform_create(self, serializer):
        model = serializer.Meta.model
        if self.limit and model.objects.filter(restaurant_id=self.request.user.restaurant_id).count() >= self.limit:
            raise ValidationError(f"At most {self.limit}.")
        serializer.save(restaurant=self.request.user.restaurant)

    def perform_destroy(self, instance):
        for f in instance._meta.get_fields():
            if getattr(f, "upload_to", None) is not None and getattr(instance, f.name):
                getattr(instance, f.name).delete(save=False)
        instance.delete()


class SlideSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebsiteSlide
        fields = ["id", "image", "title", "text", "sort_order", "i18n"]

    def validate_image(self, f):
        return check_image(f)

    def validate_i18n(self, value):
        return clean_i18n(value, field_limits(WebsiteSlide, ["title", "text"]))

    def validate(self, attrs):
        if not self.instance and "image" not in attrs:
            raise serializers.ValidationError({"image": "Choose a picture."})
        if self.instance:
            attrs.pop("image", None)  # changed through <id>/photo/
        return attrs


class SlideViewSet(PhotoMixin, OwnedViewSet):
    """Photos of the home page's hero slider (at most 8)."""

    serializer_class = SlideSerializer
    queryset = WebsiteSlide.objects.all()
    limit = 8


class TeamSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebsiteTeamMember
        fields = ["id", "name", "role", "bio", "photo", "sort_order", "i18n"]
        read_only_fields = ["photo"]

    def validate_i18n(self, value):
        return clean_i18n(value, field_limits(WebsiteTeamMember, ["role", "bio"]))


class TeamViewSet(PhotoMixin, OwnedViewSet):
    """Chef and team members on the home and about pages (at most 24)."""

    serializer_class = TeamSerializer
    queryset = WebsiteTeamMember.objects.all()
    photo_field = "photo"
    limit = 24


class PostSerializer(serializers.ModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    published_on = serializers.DateField(required=False)

    class Meta:
        model = WebsitePost
        fields = ["id", "kind", "title", "slug", "summary", "body", "image", "starts_at", "ends_at", "place",
                  "published_on", "is_published", "i18n", "created_at"]
        read_only_fields = ["image", "created_at"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        restaurant = getattr(getattr(request, "user", None), "restaurant", None)
        if restaurant is not None:  # event times are written and shown in the restaurant's own time
            from apps.store.services import restaurant_tz

            for name in ("starts_at", "ends_at"):
                self.fields[name].timezone = restaurant_tz(restaurant)

    def validate_i18n(self, value):
        return clean_i18n(value, field_limits(WebsitePost, ["title", "summary", "body"]))

    def validate(self, attrs):
        get = lambda k: attrs.get(k, getattr(self.instance, k, None))  # noqa: E731
        kind, starts, ends = get("kind") or WebsitePost.Kind.NEWS, get("starts_at"), get("ends_at")
        if kind == WebsitePost.Kind.EVENT and not starts:
            raise serializers.ValidationError({"starts_at": "Choose when the event starts."})
        if starts and ends and ends <= starts:
            raise serializers.ValidationError({"ends_at": "The end must be after the start."})
        if not get("published_on"):
            attrs["published_on"] = timezone.localdate()
        title = get("title") or ""
        slug = slugify(attrs.get("slug") or getattr(self.instance, "slug", "") or "")[:70] or slugify(title)[:70] or "post"
        rid = self.context["request"].user.restaurant_id
        base, n = slug, 2
        qs = WebsitePost.objects.filter(restaurant_id=rid)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if attrs.get("slug") and qs.filter(slug=slug).exists():
            raise serializers.ValidationError({"slug": "Another post has this address."})
        while qs.filter(slug=slug).exists():
            slug, n = f"{base}-{n}", n + 1
        attrs["slug"] = slug
        return attrs


class PostViewSet(PhotoMixin, OwnedViewSet):
    """News and events on the website."""

    serializer_class = PostSerializer
    queryset = WebsitePost.objects.all()
    filterset_fields = ["kind", "is_published"]
    search_fields = ["title", "summary"]


# ---------------------------------------------------------------- root --
class RootThemeViewSet(AuditMixin, viewsets.ModelViewSet):
    """Root: the theme library."""

    permission_classes = [IsRoot]
    serializer_class = ThemeSerializer

    def get_queryset(self):
        from django.db.models import Count

        return WebsiteTheme.objects.annotate(in_use=Count("websites")).order_by("sort_order", "name")

    def perform_destroy(self, instance):
        if instance.websites.exists():
            raise PermissionDenied("Websites use this theme: switch it off instead.")
        instance.delete()


class RootWebsiteSerializer(DomainMixin, serializers.ModelSerializer):
    """Root sets each website's theme, colours, letters and domain."""

    restaurant_name = serializers.CharField(source="restaurant.name", read_only=True)
    restaurant_slug = serializers.CharField(source="restaurant.slug", read_only=True)
    website_on = serializers.SerializerMethodField()
    theme_name = serializers.CharField(source="theme.name", read_only=True, default="")
    urls = serializers.SerializerMethodField()
    look = serializers.SerializerMethodField()

    class Meta:
        model = Website
        fields = ["id", "restaurant", "restaurant_name", "restaurant_slug", "website_on", "is_published", "theme",
                  "theme_name", "primary_color", "accent_color", "font", "domain", "domain_status", "domain_note",
                  "urls", "look", "updated_at"]
        read_only_fields = ["restaurant", "is_published"]

    def get_website_on(self, obj) -> bool:
        return obj.restaurant.has_module("website")

    def get_urls(self, obj) -> dict:
        return site_urls(self.context["request"], obj)

    def get_look(self, obj) -> dict:
        return obj.look()

    def validate_theme(self, theme):
        if theme and not theme.is_active and theme != getattr(self.instance, "theme", None):
            raise serializers.ValidationError("This theme is switched off.")
        return theme

    def validate(self, attrs):
        domain = attrs.get("domain", self.instance.domain)
        status = attrs.get("domain_status")
        if "domain" in attrs and attrs["domain"] != self.instance.domain and status is None:
            status = Website.DomainStatus.PENDING  # a new domain waits until it points here and has https
        if not domain:
            status = Website.DomainStatus.NONE
        elif status == Website.DomainStatus.NONE:
            raise serializers.ValidationError({"domain_status": "Choose whether the domain is connected."})
        if status is not None:
            attrs["domain_status"] = status
        return attrs


class RootWebsiteViewSet(AuditMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                         viewsets.GenericViewSet):
    """Root: every restaurant's website. Set its theme, colours and domain."""

    permission_classes = [IsRoot]
    serializer_class = RootWebsiteSerializer
    queryset = Website.objects.select_related("restaurant__subscription__plan", "theme").order_by("restaurant__name")
    filterset_fields = ["domain_status", "is_published", "theme", "restaurant"]
    search_fields = ["restaurant__name", "domain"]

    def list(self, request, *args, **kwargs):
        from apps.tenants.models import Restaurant

        # a website whose plan includes it, but whose owner has not opened it yet, is listed too
        for r in Restaurant.objects.filter(website__isnull=True).select_related("subscription__plan"):
            if r.has_module("website"):
                Website.for_restaurant(r)
        return super().list(request, *args, **kwargs)
