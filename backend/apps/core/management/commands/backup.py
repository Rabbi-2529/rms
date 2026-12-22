"""Encrypted backup of the database and uploaded files (Phase 9).

    python manage.py backup                       # make backups/rms-YYYYmmdd-HHMMSS.rmsbak
    python manage.py backup --decrypt FILE --out rms.tar.gz
    python manage.py backup --list

The backup is a .tar.gz holding the database (PostgreSQL: pg_dump custom format; SQLite: a copy)
and the media/ folder, encrypted with a passphrase from BACKUP_PASSPHRASE. Keep the passphrase
somewhere else than the backups: without it a backup cannot be opened.

Format: b"RMSBAK1\\n" + 16-byte salt, then chunks of [4-byte length][Fernet token]; the key is
scrypt(passphrase, salt). Fernet = AES-128-CBC + HMAC-SHA256, so a changed byte is detected.
Run it every night from cron / a scheduled task; copy the files off the server (another disk,
S3 / Backblaze...).
"""
import base64
import io
import os
import shutil
import sqlite3
import struct
import subprocess
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

MAGIC = b"RMSBAK1\n"
CHUNK = 4 * 1024 * 1024


def _key(passphrase, salt):
    raw = Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode())
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt_file(src, dst, passphrase):
    salt = os.urandom(16)
    f = _key(passphrase, salt)
    with open(src, "rb") as i, open(dst, "wb") as o:
        o.write(MAGIC + salt)
        while block := i.read(CHUNK):
            token = f.encrypt(block)
            o.write(struct.pack(">I", len(token)) + token)


def decrypt_file(src, dst, passphrase):
    with open(src, "rb") as i, open(dst, "wb") as o:
        if i.read(len(MAGIC)) != MAGIC:
            raise CommandError("Not an RMS backup file.")
        f = _key(passphrase, i.read(16))
        while head := i.read(4):
            (n,) = struct.unpack(">I", head)
            try:
                o.write(f.decrypt(i.read(n)))
            except InvalidToken:
                raise CommandError("Wrong passphrase, or the file is damaged.") from None


def dump_database(folder):
    db = settings.DATABASES["default"]
    if connection.vendor == "sqlite":
        out = Path(folder) / "db.sqlite3"
        src = sqlite3.connect(str(db["NAME"]))
        dst = sqlite3.connect(str(out))
        with dst:
            src.backup(dst)   # a consistent copy even while the app writes
        src.close()
        dst.close()
        return out
    if connection.vendor == "postgresql":
        out = Path(folder) / "db.dump"
        if not shutil.which("pg_dump"):
            raise CommandError("pg_dump is not installed (apt install postgresql-client).")
        env = {**os.environ, "PGPASSWORD": db.get("PASSWORD") or ""}
        cmd = ["pg_dump", "-Fc", "--no-owner", "-h", db.get("HOST") or "localhost", "-p", str(db.get("PORT") or 5432),
               "-U", db.get("USER") or "postgres", "-f", str(out), db["NAME"]]
        r = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if r.returncode:
            raise CommandError(f"pg_dump failed: {r.stderr.strip()[:500]}")
        return out
    raise CommandError(f"Backups of {connection.vendor} databases are not supported.")


class Command(BaseCommand):
    help = "Make an encrypted backup of the database and uploaded files (or decrypt / list backups)."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=os.getenv("BACKUP_DIR", str(Path(settings.BASE_DIR) / "backups")))
        parser.add_argument("--keep", type=int, default=int(os.getenv("BACKUP_KEEP", "14")),
                            help="How many backups to keep in the folder (older ones are deleted).")
        parser.add_argument("--no-media", action="store_true", help="Leave uploaded files out.")
        parser.add_argument("--decrypt", metavar="FILE", help="Decrypt a backup instead of making one.")
        parser.add_argument("--out", metavar="FILE", help="Where --decrypt writes the .tar.gz.")
        parser.add_argument("--list", action="store_true", help="List the backups in the folder.")

    def handle(self, *args, **o):
        folder = Path(o["dir"])
        if o["list"]:
            for p in sorted(folder.glob("rms-*.rmsbak")):
                self.stdout.write(f"{p.name}  {p.stat().st_size / 1024 / 1024:.1f} MB")
            return
        passphrase = os.getenv("BACKUP_PASSPHRASE", "")
        if len(passphrase) < 12:
            raise CommandError("Set BACKUP_PASSPHRASE (12+ characters) in the environment: backups are always encrypted.")
        if o["decrypt"]:
            out = o["out"] or str(Path(o["decrypt"]).with_suffix(".tar.gz"))
            decrypt_file(o["decrypt"], out, passphrase)
            self.stdout.write(self.style.SUCCESS(f"Decrypted to {out}. Open it with: tar -xzf {out}"))
            return
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = folder / f"rms-{stamp}.rmsbak"
        with tempfile.TemporaryDirectory() as tmp:
            db_file = dump_database(tmp)
            archive = Path(tmp) / "backup.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                tar.add(db_file, arcname=db_file.name)
                info = tarfile.TarInfo("README.txt")
                text = (f"RMS backup {stamp}\nDatabase: {connection.vendor} ({db_file.name})\n"
                        "PostgreSQL: pg_restore --clean --no-owner -d DBNAME db.dump\n"
                        "SQLite: copy db.sqlite3 next to manage.py\nmedia/: copy into MEDIA_ROOT\n").encode()
                info.size = len(text)
                tar.addfile(info, io.BytesIO(text))
                media = Path(settings.MEDIA_ROOT)
                if not o["no_media"] and media.is_dir():
                    tar.add(media, arcname="media")
            encrypt_file(archive, target, passphrase)
        os.chmod(target, 0o600)
        old = sorted(folder.glob("rms-*.rmsbak"))[:-o["keep"]] if o["keep"] > 0 else []
        for p in old:
            p.unlink()
        self.stdout.write(self.style.SUCCESS(
            f"Backup written: {target} ({target.stat().st_size / 1024 / 1024:.1f} MB)"
            + (f"; removed {len(old)} old backup(s)" if old else "")))
