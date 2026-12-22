from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.signals import document_done
from apps.inventory.models import ZERO, DocumentCounter, StockMovement
from apps.inventory.services import Q2, stock_in, stock_out, to_stock_quantity

from .models import GoodsReceipt, PurchaseOrder, PurchaseReturn, Supplier, SupplierPayment


def _check_unit(item, unit):
    to_stock_quantity(item, 1, unit)  # raises a clear error when the unit does not fit the item


def supplier_balance(supplier):
    received = GoodsReceipt.objects.filter(supplier=supplier).aggregate(t=Sum("total"))["t"] or ZERO
    returned = PurchaseReturn.objects.filter(supplier=supplier).aggregate(t=Sum("total"))["t"] or ZERO
    paid = SupplierPayment.objects.filter(supplier=supplier).aggregate(t=Sum("amount"))["t"] or ZERO
    return {"opening": supplier.opening_balance, "received": received, "returned": returned, "paid": paid,
            "balance": supplier.opening_balance + received - returned - paid}


def supplier_statement(supplier):
    """All bills, returns and payments, oldest first, with a running balance."""
    rows = [{"date": g.received_on, "type": "grn", "number": g.number, "debit": ZERO, "credit": g.total,
             "note": g.supplier_invoice} for g in supplier.goods_receipts.all()]
    rows += [{"date": r.returned_on, "type": "return", "number": r.number, "debit": r.total, "credit": ZERO,
              "note": r.reason} for r in supplier.returns.all()]
    rows += [{"date": p.paid_on, "type": "payment", "number": p.reference or p.get_method_display(),
              "debit": p.amount, "credit": ZERO, "note": p.note} for p in supplier.payments.all()]
    rows.sort(key=lambda r: (r["date"], {"grn": 0, "return": 1, "payment": 2}[r["type"]]))
    balance = supplier.opening_balance
    for row in rows:
        balance += row["credit"] - row["debit"]
        row["balance"] = balance
    return {"opening_balance": supplier.opening_balance, "rows": rows, "balance": balance}


# --------------------------------------------------------- purchase orders --
def set_po_lines(po, lines):
    po.lines.all().delete()
    total = ZERO
    for line in lines:
        _check_unit(line["item"], line["unit"])
        obj = po.lines.create(item=line["item"], quantity=line["quantity"], unit=line["unit"],
                              unit_price=line.get("unit_price") or ZERO)
        total += obj.line_total
    po.total = total
    po.save(update_fields=["total", "updated_at"])


@transaction.atomic
def approve_po(po, user):
    po = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if po.status != PurchaseOrder.Status.DRAFT:
        raise ValidationError(f"{po.number} is not a draft.")
    if not po.lines.exists():
        raise ValidationError("Add at least one item.")
    po.status = PurchaseOrder.Status.APPROVED
    po.approved_by = user
    po.approved_at = timezone.now()
    po.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    return po


@transaction.atomic
def cancel_po(po):
    po = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
    if po.status not in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.APPROVED):
        raise ValidationError("Only draft or approved orders with nothing received can be cancelled.")
    po.status = PurchaseOrder.Status.CANCELLED
    po.save(update_fields=["status", "updated_at"])
    return po


# ----------------------------------------------------------- goods receipt --
@transaction.atomic
def receive_goods(*, branch, supplier, user, lines, purchase_order=None, received_on=None, supplier_invoice="",
                  note=""):
    """Post a GRN. ``lines``: [{item, quantity, unit, unit_price, expiry_date?, po_line?}] (prices per `unit`)."""
    if purchase_order is not None:
        purchase_order = PurchaseOrder.objects.select_for_update().get(pk=purchase_order.pk)
        if purchase_order.status not in (PurchaseOrder.Status.APPROVED, PurchaseOrder.Status.PARTIAL):
            raise ValidationError(f"{purchase_order.number} must be approved before receiving.")
        if purchase_order.branch_id != branch.id:
            raise ValidationError(f"{purchase_order.number} is for {purchase_order.branch.name}.")
        supplier = purchase_order.supplier
    if not supplier.is_active:
        raise ValidationError({"supplier": "This supplier is inactive."})
    if not lines:
        raise ValidationError({"lines": "Add at least one item."})
    grn = GoodsReceipt.objects.create(
        restaurant_id=branch.restaurant_id, branch=branch, supplier=supplier, purchase_order=purchase_order,
        number=DocumentCounter.next(branch.restaurant, "GRN"), received_on=received_on or timezone.localdate(),
        supplier_invoice=supplier_invoice, note=note, created_by=user,
    )
    total = ZERO
    for line in lines:
        item, unit, qty, price = line["item"], line["unit"], Decimal(line["quantity"]), Decimal(line["unit_price"])
        po_line = line.get("po_line")
        if po_line is not None:
            if po_line.purchase_order_id != purchase_order.id:
                raise ValidationError({"lines": "A line belongs to another purchase order."})
            item, unit = po_line.item, po_line.unit  # received in the ordered unit
            po_line.received_quantity += qty
            po_line.save(update_fields=["received_quantity"])
        if item.track_expiry and not line.get("expiry_date"):
            raise ValidationError({"lines": f"{item.name} needs an expiry date."})
        stock_qty = to_stock_quantity(item, qty, unit)
        cost = price * qty / stock_qty  # per stock unit
        line_total = (qty * price).quantize(Q2)
        grn.lines.create(item=item, po_line=po_line, quantity=qty, unit=unit, unit_price=price,
                         expiry_date=line.get("expiry_date"), line_total=line_total)
        stock_in(branch, item, stock_qty, cost, StockMovement.Type.PURCHASE, user, reference=grn.number,
                 note=supplier.name, expiry_date=line.get("expiry_date"))
        item.last_purchase_price = cost.quantize(Decimal("0.0001"))
        item.save(update_fields=["last_purchase_price", "updated_at"])
        total += line_total
    grn.total = total
    grn.save(update_fields=["total", "updated_at"])
    if purchase_order is not None:
        done = all(line.received_quantity >= line.quantity for line in purchase_order.lines.all())
        purchase_order.status = PurchaseOrder.Status.RECEIVED if done else PurchaseOrder.Status.PARTIAL
        purchase_order.save(update_fields=["status", "updated_at"])
    document_done.send(sender=GoodsReceipt, kind="grn", instance=grn)
    return grn


@transaction.atomic
def return_goods(*, branch, supplier, user, lines, reason, goods_receipt=None, returned_on=None):
    if goods_receipt is not None:
        if goods_receipt.branch_id != branch.id:
            raise ValidationError(f"{goods_receipt.number} was received in {goods_receipt.branch.name}.")
        supplier = goods_receipt.supplier
    if not lines:
        raise ValidationError({"lines": "Add at least one item."})
    ret = PurchaseReturn.objects.create(
        restaurant_id=branch.restaurant_id, branch=branch, supplier=supplier, goods_receipt=goods_receipt,
        number=DocumentCounter.next(branch.restaurant, "RET"), returned_on=returned_on or timezone.localdate(),
        reason=reason, created_by=user,
    )
    total = ZERO
    for line in lines:
        item, unit, qty, price = line["item"], line["unit"], Decimal(line["quantity"]), Decimal(line["unit_price"])
        stock_out(branch, item, to_stock_quantity(item, qty, unit), StockMovement.Type.PURCHASE_RETURN, user,
                  reference=ret.number, note=f"{supplier.name}: {reason}")
        line_total = (qty * price).quantize(Q2)
        ret.lines.create(item=item, quantity=qty, unit=unit, unit_price=price, line_total=line_total)
        total += line_total
    ret.total = total
    ret.save(update_fields=["total", "updated_at"])
    document_done.send(sender=PurchaseReturn, kind="purchase_return", instance=ret)
    return ret


def active_suppliers(restaurant_id):
    return Supplier.objects.filter(restaurant_id=restaurant_id, is_active=True)
