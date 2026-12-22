"""Smaller WebP copies of website pictures, so pages stay fast on mobile data.

A copy is made the first time a size is asked for and kept under MEDIA_ROOT/thumbs/<width>/; it is made again
when the original changes. If anything goes wrong the original picture is used, so a page never breaks."""
import logging
import os
import threading
from urllib.parse import unquote

from django.conf import settings

log = logging.getLogger(__name__)
WIDTHS = (400, 800, 1200, 1600)


def _source_path(src):
    """MEDIA path of an ImageFieldFile or of a /media/... URL; None for anything else."""
    if not src:
        return None, None
    name = getattr(src, "name", None)
    if name:
        return name, os.path.join(settings.MEDIA_ROOT, name)
    url = str(src)
    media = settings.MEDIA_URL if settings.MEDIA_URL.startswith("/") else "/" + settings.MEDIA_URL
    if "://" in url:  # an absolute URL of our own media
        url = "/" + url.split("://", 1)[1].split("/", 1)[-1]
    if not url.startswith(media):
        return None, None
    name = unquote(url[len(media):])
    if ".." in name.split("/"):
        return None, None
    return name, os.path.join(settings.MEDIA_ROOT, name)


def original_url(src):
    if not src:
        return ""
    return src.url if hasattr(src, "url") else str(src)


def thumb_url(src, width):
    """URL of a WebP copy at most `width` pixels wide (never wider than the original)."""
    name, path = _source_path(src)
    if not name or not path or not os.path.isfile(path):
        return original_url(src)
    out_name = f"thumbs/{width}/{os.path.splitext(name)[0]}.webp"
    out_path = os.path.join(settings.MEDIA_ROOT, out_name)
    try:
        if not os.path.isfile(out_path) or os.path.getmtime(out_path) < os.path.getmtime(path):
            from PIL import Image, ImageOps

            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                if im.width > width:
                    im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGBA" if "transparency" in im.info or im.mode in ("LA", "P") else "RGB")
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                tmp = f"{out_path}.{os.getpid()}-{threading.get_ident()}.tmp"  # two requests may make the same copy at once
                im.save(tmp, "WEBP", quality=80, method=4)
                try:
                    os.replace(tmp, out_path)
                except OSError:
                    os.remove(tmp)
                    if not os.path.isfile(out_path):  # the other request's copy is there; otherwise give up
                        raise
    except Exception:  # noqa: BLE001 - a broken picture must not break the page
        log.warning("Could not make a WebP copy of %s", name, exc_info=True)
        return original_url(src)
    return settings.MEDIA_URL + out_name


def srcset(src, widths=WIDTHS):
    return ", ".join(f"{thumb_url(src, w)} {w}w" for w in widths)
