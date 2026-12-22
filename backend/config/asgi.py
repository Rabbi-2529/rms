"""
ASGI entry point: HTTP (Django) + WebSocket (live kitchen display / POS events).

Run with `python manage.py runserver` (daphne) or `daphne config.asgi:application`.
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402

from apps.orders.routing import JwtQueryAuthMiddleware, websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": AllowedHostsOriginValidator(JwtQueryAuthMiddleware(URLRouter(websocket_urlpatterns))),
})
