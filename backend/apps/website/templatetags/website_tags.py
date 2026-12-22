from decimal import Decimal, InvalidOperation

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def w(words, key):
    """{{ L|w:"Order online" }}: the website's word in its language."""
    return words[key]


@register.filter
def price(value):
    try:
        v = Decimal(str(value))
    except (InvalidOperation, TypeError):
        return value
    return f"{v:,.2f}".replace(".00", "") if v == v.to_integral() else f"{v:,.2f}"


@register.filter
def simple_text(value):
    """Owner's plain text → HTML: empty line = new paragraph, '## ' = heading, '- ' = list. Everything is escaped."""
    out, bullets = [], []

    def flush():
        if bullets:
            out.append("<ul>" + "".join(f"<li>{b}</li>" for b in bullets) + "</ul>")
            bullets.clear()

    for block in (value or "").replace("\r\n", "\n").split("\n\n"):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        para = []
        for ln in lines:
            if ln.startswith("## "):
                flush()
                if para:
                    out.append("<p>" + "<br>".join(para) + "</p>")
                    para = []
                out.append(f"<h2>{escape(ln[3:])}</h2>")
            elif ln.startswith(("- ", "• ")):
                if para:
                    out.append("<p>" + "<br>".join(para) + "</p>")
                    para = []
                bullets.append(escape(ln[2:]))
            else:
                flush()
                para.append(escape(ln))
        flush()
        if para:
            out.append("<p>" + "<br>".join(para) + "</p>")
    return mark_safe("".join(out))


@register.simple_tag
def img(src, width=800, alt="", cls="", sizes="", eager=False):
    """<img> with a small WebP copy, larger ones in srcset, and lazy loading (eager=True for the first screen)."""
    from django.utils.html import format_html

    from ..images import WIDTHS, srcset, thumb_url

    if not src:
        return ""
    widths = [w for w in WIDTHS if w <= max(width * 2, 400)]
    return format_html('<img src="{}" srcset="{}" sizes="{}" alt="{}"{}{}>', thumb_url(src, width), srcset(src, widths),
                       sizes or f"(max-width: {width}px) 100vw, {width}px", alt,
                       format_html(' class="{}"', cls) if cls else "",
                       mark_safe(' fetchpriority="high" decoding="async"') if eager else mark_safe(' loading="lazy" decoding="async"'))


@register.simple_tag
def thumb(src, width=800):
    from ..images import thumb_url

    return thumb_url(src, width) if src else ""


@register.simple_tag(takes_context=True)
def tr(context, obj, field):
    """The owner's words in the visitor's language: obj.i18n[field] when the visitor reads the other language."""
    site = context.get("site")
    lang = context.get("lang")
    value = obj.get(field, "") if isinstance(obj, dict) else getattr(obj, field, "")
    if site is not None and lang and lang != site.language:
        other = (obj.get("i18n") if isinstance(obj, dict) else getattr(obj, "i18n", None)) or {}
        return other.get(field) or value
    return value


@register.filter
def stars(value):
    """4.6 → ★★★★★ (rounded), for the reviews section."""
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError):
        return ""
    return "★" * n + "☆" * (5 - n)


# Thin line icons (24 × 24, stroke = currentColor) used instead of emoji, so pages look calm and professional.
_ICONS = {
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "pin": '<path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21Z"/><circle cx="12" cy="9.5" r="2.5"/>',
    "phone": '<path d="M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2Z"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "bag": '<path d="M6 8h12l-1 13H7L6 8Z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "tag": '<path d="M3 12V4h8l10 10-8 8L3 12Z"/><circle cx="7.5" cy="8" r="1.5"/>',
    "news": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 8h10M7 12h10M7 16h6"/>',
    "star": '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9L12 3Z"/>',
    "gift": '<rect x="3" y="8" width="18" height="5" rx="1"/><path d="M5 13v8h14v-8M12 8v13M12 8S10.5 3 8 4s0 4 4 4Zm0 0s1.5-5 4-4 0 4-4 4Z"/>',
    "facebook": '<path d="M14 8h3V4h-3a4 4 0 0 0-4 4v3H7v4h3v6h4v-6h3l1-4h-4V8Z"/>',
    "instagram": '<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r=".6"/>',
    "youtube": '<rect x="2.5" y="5.5" width="19" height="13" rx="4"/><path d="m10 9 5 3-5 3V9Z"/>',
    "tiktok": '<path d="M14 3v11.5a3.5 3.5 0 1 1-3.5-3.5M14 3c.5 3 2.5 5 5.5 5"/>',
    "whatsapp": '<path d="M4 20l1.3-4A8.5 8.5 0 1 1 8 19l-4 1Z"/><path d="M9 9.5c0 3 2.5 5.5 5.5 5.5l1.2-1.3-2-1-1 .8a4 4 0 0 1-2.2-2.2l.8-1-1-2L9 9.5Z"/>',
}


@register.simple_tag
def icon(name, size=18):
    body = _ICONS.get(str(name).lower())
    if not body:
        return ""
    return mark_safe(f'<svg class="w-ico" width="{int(size)}" height="{int(size)}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                     f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{body}</svg>')
