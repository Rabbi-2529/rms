#!/bin/sh
# Background jobs (the "jobs" service in docker-compose.yml). Each job is safe to run often.
#   every 5 minutes : webhook retries, CRM (reminders, campaigns, birthdays), report e-mails
#   every hour      : subscription states, monthly expenses
#   once a night    : encrypted backup at about 03:00 (when BACKUP_PASSPHRASE is set)
n=0
last_backup=""
while true; do
  python manage.py run_integration_jobs || echo "run_integration_jobs failed"
  python manage.py run_crm_jobs || echo "run_crm_jobs failed"
  python manage.py send_report_emails || echo "send_report_emails failed"
  if [ $((n % 12)) -eq 0 ]; then
    python manage.py check_subscriptions || echo "check_subscriptions failed"
    python manage.py run_recurring_expenses || echo "run_recurring_expenses failed"
  fi
  today=$(date +%F)
  if [ "$(date +%H)" = "03" ] && [ "$last_backup" != "$today" ] && [ -n "${BACKUP_PASSPHRASE:-}" ]; then
    python manage.py backup && last_backup=$today || echo "backup failed"
  fi
  n=$((n + 1))
  sleep 300
done
