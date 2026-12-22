def platform(request):
    """The platform's name (Root's settings) for page titles and the panel header."""
    from .models import PlatformSettings

    from .colors import tint_css

    p = PlatformSettings.get()
    color = p.panel_color or "blue"
    tint = tint_css(p.logo_color) if p.logo_color else ""   # also lets Root preview "Logo colour" before saving
    if color == "logo" and not tint:
        color = "blue"   # no logo (or no colour in it): the default colour
    from django.utils.functional import SimpleLazyObject

    from apps.users import demo

    return {"platform_name": p.name or "RMS", "platform_logo": p.logo.url if p.logo else "",
            "platform_look": f"ui-{p.panel_style or 'classic'} tint-{color}", "platform_tint": tint,
            # the demo accounts' sign-in, worked out only by the pages that show it (main page, login)
            "demo_logins": SimpleLazyObject(demo.logins)}
