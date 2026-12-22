"""Encrypt provider passwords / API keys kept in the database (key made from SECRET_KEY, or FIELD_ENCRYPTION_KEY)."""
import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    raw = os.getenv("FIELD_ENCRYPTION_KEY") or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("rms-fields:" + raw).encode()).digest()))


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode() if text else ""


def decrypt(token):
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return ""
