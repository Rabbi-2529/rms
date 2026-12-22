#!/bin/sh
# Runs before the web server (and before the jobs runner): database tables and static files.
set -e
if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  python manage.py migrate --noinput
  python manage.py collectstatic --noinput >/dev/null
  python manage.py seed_plans >/dev/null 2>&1 || true
fi
exec "$@"
