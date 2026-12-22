"""Checks for uploaded files: an allowed extension AND content that matches it.

The file name alone is easy to fake (a script renamed to .pdf), so the first bytes are read
too. Files are stored, not run, but this keeps HTML/SVG/scripts out of /media/, where a
browser could open them on the site's own address.
"""
from rest_framework import serializers

# extension -> accepted first bytes
SIGNATURES = {
    "pdf": (b"%PDF-",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "webp": (b"RIFF",),           # + "WEBP" at byte 8, checked below
    "docx": (b"PK\x03\x04",),
    "xlsx": (b"PK\x03\x04",),
    "doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    "xls": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
}
IMAGE_TYPES = ("jpg", "jpeg", "png", "webp")
RECEIPT_TYPES = IMAGE_TYPES + ("pdf",)
DOCUMENT_TYPES = RECEIPT_TYPES + ("doc", "docx", "xls", "xlsx")


def check_upload(f, allowed, max_mb=5, message=None):
    """Return the file if its extension is allowed and its first bytes match; else a 400."""
    if f is None:
        return f
    nice = ", ".join(sorted({a.upper() for a in allowed}))
    msg = message or f"Upload a {nice} file of at most {max_mb} MB."
    ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
    if ext not in allowed or f.size > max_mb * 1024 * 1024:
        raise serializers.ValidationError(msg)
    pos = f.tell() if hasattr(f, "tell") else 0
    f.seek(0)
    head = f.read(16)
    f.seek(pos)
    good = any(head.startswith(sig) for sig in SIGNATURES[ext])
    if ext == "webp":
        good = good and head[8:12] == b"WEBP"
    if not good:
        raise serializers.ValidationError(f"The file does not look like a real {ext.upper()} file.")
    return f
