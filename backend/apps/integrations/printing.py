"""Print queue: KOTs print on their kitchen station's printer, receipts on the station with code ``receipt``.
The branch's print agent (tools/print_agent.py) picks the jobs up and sends them to the printers."""
import base64
import datetime

from django.db import transaction
from django.utils import timezone

from . import escpos
from .models import PrintJob

RECEIPT_STATION = "receipt"
STALE = datetime.timedelta(minutes=2)  # a job taken by an agent and not reported back goes back in the queue


def _station(branch, code):
    from apps.orders.models import KitchenStation

    return KitchenStation.objects.filter(branch=branch, code=code, is_active=True).first()


def has_printer(st):
    return bool(st and (st.printer_host or st.printer_device))


def queue(branch, kind, text, station=None, title="", copies=None, open_drawer=False):
    if not has_printer(station):
        return None
    return PrintJob.objects.create(
        restaurant_id=branch.restaurant_id, branch=branch, station=station, kind=kind, title=title[:80],
        printer_host=station.printer_host, printer_port=station.printer_port, printer_device=station.printer_device,
        copies=copies or station.print_copies,
        data=base64.b64encode(escpos.encode(text, open_drawer=open_drawer)).decode())


def queue_kot(kot):
    from apps.orders.printing import kot_text

    return queue(kot.order.branch, PrintJob.Kind.KOT, kot_text(kot), _station(kot.order.branch, kot.station),
                 title=f"KOT {kot.number} · order {kot.order.number}")


def queue_receipt(order, feedback_link=None, open_drawer=False):
    from apps.orders.models import PosSettings
    from apps.orders.printing import receipt_text

    st = _station(order.branch, RECEIPT_STATION)
    if not has_printer(st):
        return None
    text = receipt_text(order, PosSettings.for_restaurant(order.restaurant), feedback_link)
    return queue(order.branch, PrintJob.Kind.RECEIPT, text, st, title=f"Receipt {order.number}", open_drawer=open_drawer)


@transaction.atomic
def claim(agent, limit=10):
    """Jobs for the agent's branch: waiting ones, and ones another try never reported back."""
    now = timezone.now()
    PrintJob.objects.filter(branch=agent.branch, status=PrintJob.Status.SENT, claimed_at__lt=now - STALE).update(
        status=PrintJob.Status.QUEUED)
    jobs = list(PrintJob.objects.select_for_update().filter(branch=agent.branch, status=PrintJob.Status.QUEUED)
                .order_by("id")[:limit])
    for j in jobs:
        j.status, j.agent, j.claimed_at, j.attempts = PrintJob.Status.SENT, agent, now, j.attempts + 1
        j.save(update_fields=["status", "agent", "claimed_at", "attempts"])
    return jobs


def report(job, ok, error=""):
    if job.status != PrintJob.Status.SENT:
        return job
    if ok:
        job.status, job.done_at, job.error = PrintJob.Status.DONE, timezone.now(), ""
    else:
        job.error = (error or "Printer did not answer")[:255]
        job.status = PrintJob.Status.FAILED if job.attempts >= 3 else PrintJob.Status.QUEUED
    job.save(update_fields=["status", "done_at", "error"])
    return job
