from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser
from django.urls import path

from .consumers import BranchEventsConsumer


@database_sync_to_async
def _user_from_token(raw):
    from rest_framework.exceptions import AuthenticationFailed
    from rest_framework_simplejwt.authentication import JWTAuthentication
    from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

    auth = JWTAuthentication()
    try:
        return auth.get_user(auth.get_validated_token(raw))
    except (InvalidToken, TokenError, AuthenticationFailed):
        return AnonymousUser()


class JwtQueryAuthMiddleware(BaseMiddleware):
    """Browsers cannot set headers on websockets, so the JWT comes as ``?token=``."""

    async def __call__(self, scope, receive, send):
        token = parse_qs(scope.get("query_string", b"").decode()).get("token", [None])[0]
        scope["user"] = await _user_from_token(token) if token else AnonymousUser()
        return await super().__call__(scope, receive, send)


websocket_urlpatterns = [
    path("ws/branch/<int:branch_id>/", BranchEventsConsumer.as_asgi()),
]
