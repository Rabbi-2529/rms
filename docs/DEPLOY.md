# Deploying RMS

The production stack, in `deploy/`:

```
Internet ──HTTPS──▶ Nginx ──▶ Daphne (Django: web pages, API, WebSockets) ──▶ PostgreSQL
                     │                         │
                     └── /static, /media       └──▶ Redis (live kitchen / POS screens)
jobs service: webhook retries, CRM jobs, report e-mails, subscriptions, monthly expenses, nightly encrypted backup
```

## 1. Server
- Linux with Docker Engine and the Compose plugin. 2 vCPU / 4 GB RAM is enough to start.
- A domain name pointing at the server. Ports 80 and 443 must be open.

## 2. Configure
```sh
git clone <repo> rms && cd rms
cp deploy/.env.production.example deploy/.env
nano deploy/.env        # DJANGO_SECRET_KEY, hosts, POSTGRES_PASSWORD, BACKUP_PASSPHRASE, e-mail...
```
- `DJANGO_SECRET_KEY`: `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`. The app refuses to start in production with a short or default key.
- `BACKUP_PASSPHRASE`: keep a copy somewhere other than the server. Without it, backups cannot be opened.

## 3. HTTPS certificate
Put `fullchain.pem` and `privkey.pem` in `deploy/certs/`. For example, with Let's Encrypt, before the stack is started:
```sh
sudo certbot certonly --standalone -d rms.example.com
sudo cp /etc/letsencrypt/live/rms.example.com/{fullchain,privkey}.pem deploy/certs/
```
Renew every 60–90 days, copy the files again, then run `docker compose -f deploy/docker-compose.yml restart nginx`.

## 4. Start
```sh
docker compose -f deploy/docker-compose.yml up -d --build
docker compose -f deploy/docker-compose.yml exec web python manage.py createsuperuser   # the Root account
```
The web container applies migrations, collects static files and loads the default plans on every start.
Health check: `https://rms.example.com/api/health/` → `{"status": "ok"}`.

Optional extras are build arguments:
```sh
docker compose -f deploy/docker-compose.yml build --build-arg WITH_AI=1 --build-arg WITH_SENTRY=1
```
- **AI helpers:** also set `ANTHROPIC_API_KEY`. They use the Claude model in `AI_MODEL` (default `claude-opus-5-5`). With no key, the buttons stay hidden.
- **Sentry error reports:** also set `SENTRY_DSN`. Personal data (users, IPs, request bodies) is not sent.

## 5. Update
```sh
git pull
docker compose -f deploy/docker-compose.yml up -d --build
```

## 6. Backups
- The jobs service runs `manage.py backup` at about 03:00 every night. Backups are kept in the `backups` volume (the last 14, see `BACKUP_KEEP`).
- Each file holds the database (a `pg_dump`) plus uploaded files, encrypted with `BACKUP_PASSPHRASE` (scrypt + Fernet, i.e. AES with an HMAC check).
- **Copy backups off the server** (another disk, S3, Backblaze…). For example, daily:
  `docker run --rm -v rms_backups:/b -v /mnt/offsite:/o alpine cp -n /b/*.rmsbak /o/`
- **Restore:**
  ```sh
  docker compose -f deploy/docker-compose.yml exec web python manage.py backup --list
  docker compose -f deploy/docker-compose.yml exec web python manage.py backup --decrypt backups/rms-YYYYmmdd-HHMMSS.rmsbak --out /tmp/rms.tar.gz
  # inside the container: tar -xzf /tmp/rms.tar.gz -C /tmp/restore
  # pg_restore --clean --no-owner -h db -U rms -d rms /tmp/restore/db.dump ; copy /tmp/restore/media/* to /app/media/
  ```
  Practise a restore on a test server once a month.
- Owners can also download their own data at any time (Integrations → Data export).

## 7. Security checklist
- [ ] `DJANGO_DEBUG=0`, a long random `DJANGO_SECRET_KEY`, the right `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`.
- [ ] Only HTTPS. HTTP redirects, and cookies are marked secure. HSTS starts at 1 hour (`SECURE_HSTS_SECONDS`); raise it to `31536000` once HTTPS is stable.
- [ ] Rate limits: Nginx limits sign-in and sign-up to 10/min per IP and the API to 20 requests/s. Django also limits login (`AUTH_THROTTLE_RATE`), sign-up, guests, print agents and exports, and every API call per user and per IP (`USER_THROTTLE_RATE`, `ANON_THROTTLE_RATE`).
- [ ] Uploads: HR documents and payment receipts must be a real PDF / image / Office file (the content is checked, not only the name). Nginx serves `/media/` with a sandbox policy, so an uploaded file never runs as a page.
- [ ] Stored SMS / WhatsApp keys are encrypted (`FIELD_ENCRYPTION_KEY`, or the secret key).
- [ ] Webhooks cannot target private or local addresses (`WEBHOOK_ALLOW_PRIVATE` stays off).
- [ ] `python manage.py check --deploy` shows only the HSTS sub-domain / preload notes.
- [ ] Backups run, are copied off the server, and a restore has been tried.

## 8. Load test
On a **test** server, with a user of a test restaurant:
```sh
export RMS_LT_USERNAME=... RMS_LT_PASSWORD=...
python tools/load_test.py --server https://staging.example.com --users 50 --seconds 120 [--write]
```
It prints requests per second and the median / 95% / 99% times per request type. Raise `USER_THROTTLE_RATE` on the test server first, because all virtual users share one account. For reference, the development server (SQLite, one process) handled 5 users at ~20 requests/s with a median of 50–90 ms.

## 9. Print agent (in each branch)
See the user manual, section 9. The agent only needs Python 3 and the token from Integrations → Printers. It connects out to the server, so no port is opened in the restaurant.
