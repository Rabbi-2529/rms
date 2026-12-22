"""Scheduled report emails: a short HTML summary of each report, with the Excel files attached."""
import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone
from django.utils.html import escape

from apps.hrm.services import tz_of

from . import services
from .i18n import translate_report, translator
from .xlsx import report_workbook

log = logging.getLogger(__name__)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def fmt(value, kind, currency=""):
    if value is None or value == "":
        return "—"
    if kind == "money":
        return f"{currency} {float(value):,.2f}".strip()
    if kind == "percent":
        return f"{float(value):.1f}%"
    if kind == "int":
        return f"{int(value):,}"
    if kind == "date":
        import datetime

        d = value if isinstance(value, datetime.date) else datetime.date.fromisoformat(str(value)[:10])
        return f"{d:%d %b %Y}"
    if kind == "number":
        return f"{float(value):,.1f}".rstrip("0").rstrip(".")
    return str(value)


def report_html(rep):
    tr = translator(rep.get("lang", "en"))
    rows = []
    for s in rep["summary"]:
        extra = tr.fmt("{0}% vs previous", f"{s['change']:+.1f}") if s.get("change") is not None else (s.get("hint") or "")
        rows.append(f'<tr><td style="padding:4px 12px 4px 0;color:#475569">{escape(s["label"])}</td>'
                    f'<td style="padding:4px 12px;font-weight:700;text-align:right">{escape(fmt(s["value"], s["kind"], rep["currency"]))}</td>'
                    f'<td style="padding:4px 0;color:#94a3b8;font-size:12px">{escape(extra)}</td></tr>')
    top = ""
    if rep["tables"] and rep["tables"][0]["rows"]:
        t = rep["tables"][0]
        cols = t["columns"][:5]
        head = "".join(f'<th style="text-align:left;padding:4px 8px;border-bottom:1px solid #e2e8f0">{escape(c["label"])}</th>' for c in cols)
        body = "".join("<tr>" + "".join(f'<td style="padding:4px 8px;border-bottom:1px solid #f1f5f9">{escape(fmt(r.get(c["key"]), c["kind"]))}</td>'
                                        for c in cols) + "</tr>" for r in t["rows"][:8])
        top = (f'<p style="margin:14px 0 4px;font-weight:600">{escape(t["title"])}</p>'
               f'<table style="border-collapse:collapse;font-size:13px">{head and "<tr>" + head + "</tr>"}{body}</table>')
    return (f'<h2 style="margin:24px 0 2px;font-size:17px">{escape(rep["title"])}</h2>'
            f'<p style="margin:0 0 8px;color:#64748b;font-size:13px">{escape(rep["branch_name"])} · {escape(rep["period"])}</p>'
            f'<table style="border-collapse:collapse;font-size:14px">{"".join(rows)}</table>{top}')


def send_schedule(schedule, today=None):
    """Build and email every report of the schedule. Returns the period end that was sent."""
    r = schedule.restaurant
    today = today or timezone.localtime(timezone.now(), tz_of(r)).date()
    date_from, date_to = schedule.period(today)
    reports, files = [], []
    for key in schedule.reports:
        if key not in services.REPORTS or not r.has_module(services.REPORTS[key]["module"]):
            continue
        rep = translate_report(services.build(key, r, date_from, date_to, schedule.branch, {}), schedule.language)
        reports.append(rep)
        if schedule.attach_excel:
            files.append((f"{key}-{date_to:%Y-%m-%d}.xlsx", report_workbook(rep), XLSX))
    if not reports:
        raise ValueError("None of the chosen reports is available on this plan.")
    if not schedule.emails:
        raise ValueError("Add at least one email address.")
    tr = translator(schedule.language)
    base = getattr(settings, "PUBLIC_BASE_URL", "")
    period = reports[0]["period"]
    html = (f'<div style="font-family:Segoe UI,Arial,sans-serif;color:#0f172a;max-width:680px">'
            f'<h1 style="font-size:20px;margin:0">{escape(r.name)} · {escape(schedule.name)}</h1>'
            f'<p style="color:#64748b;margin:4px 0 0">{escape(period)}</p>'
            + "".join(report_html(x) for x in reports)
            + (f'<p style="margin-top:24px"><a href="{escape(base)}/app/reports/">{escape(tr("Open the reports"))}</a></p>' if base else "")
            + f'<p style="color:#94a3b8;font-size:12px;margin-top:24px">{escape(tr("Sent by RMS. Change or stop this email under Reports → Email schedules."))}</p></div>')
    text = "\n\n".join(f"{x['title']} ({x['period']})\n" + "\n".join(
        f"  {s['label']}: {fmt(s['value'], s['kind'], r.currency)}" for s in x["summary"]) for x in reports)
    msg = EmailMultiAlternatives(f"{r.name}: {schedule.name} · {period}", text, None, schedule.emails)
    msg.attach_alternative(html, "text/html")
    for name, content, mime in files:
        msg.attach(name, content, mime)
    msg.send(fail_silently=False)
    return date_to


def run_due(now=None):
    """Send every schedule that is due. Errors are kept on the schedule, never stop the others."""
    from .models import ReportSchedule

    sent = 0
    for s in ReportSchedule.objects.filter(is_active=True, restaurant__is_active=True).select_related("restaurant", "branch"):
        local = timezone.localtime(now or timezone.now(), tz_of(s.restaurant))
        if not s.is_due(local):
            continue
        try:
            s.last_period_end = send_schedule(s, local.date())
            s.last_sent_at, s.last_error = timezone.now(), ""
            sent += 1
        except Exception as exc:  # noqa: BLE001
            log.exception("Report email %s failed", s.pk)
            s.last_error = str(exc)[:250]
            s.last_period_end = s.period(local.date())[1]  # try again next period, not every hour
        s.save(update_fields=["last_period_end", "last_sent_at", "last_error", "updated_at"])
    return sent
