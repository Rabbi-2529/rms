"""Menu tools (TB5): export / import (Excel or CSV), item photos in bulk, and drag-to-sort order."""
import csv
import io
import re
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.http import HttpResponse
from django.utils.text import slugify
from drf_spectacular.utils import extend_schema
from PIL import Image, UnidentifiedImageError
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import log_action
from apps.core.models import AuditLog
from apps.core.permissions import TenantAccess
from apps.users.roles import Role

from .models import DIETARY_TAGS, ItemVariant, MenuCategory, MenuItem

COLUMNS = ["Category", "Item", "Code", "Price", "Sizes", "Description", "Kitchen station", "VAT %", "Tags",
           "Prep minutes", "Active"]
HELP = ("Sizes: Small=450; Large=750 (leave empty for one price). Tags: " + ", ".join(k for k, _ in DIETARY_TAGS)
        + ". Active: yes / no. Rows match existing items by Code, or else by Category + Item name.")
MAX_PHOTO = 2 * 1024 * 1024


class OwnerView(APIView):
    permission_classes = [TenantAccess]
    required_module = "oms"
    default_roles = {Role.OWNER}


def _rows(restaurant):
    items = MenuItem.objects.filter(restaurant=restaurant).select_related("category").prefetch_related("variants")
    for i in items:
        sizes = "; ".join(f"{v.name}={v.price}" for v in i.variants.all() if v.is_active)
        yield [i.category.name, i.name, i.code, i.price, sizes, i.description, i.kitchen_station,
               "" if i.tax_rate is None else i.tax_rate, ", ".join(i.tags or []), i.preparation_minutes,
               "yes" if i.is_active else "no"]


class MenuExportView(OwnerView):
    """The whole menu as Excel (default) or ``?as=csv``: the same columns the import reads."""

    default_roles = {Role.OWNER, Role.MANAGER}

    @extend_schema(responses={(200, "application/octet-stream"): bytes})
    def get(self, request):
        r = request.user.restaurant
        name = f"menu-{slugify(r.name) or 'restaurant'}"
        if request.query_params.get("as") == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(COLUMNS)
            for row in _rows(r):
                w.writerow(row)
            resp = HttpResponse("\ufeff" + buf.getvalue(), content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = f'attachment; filename="{name}.csv"'
            return resp
        from apps.reports.xlsx import BOLD, MONEY, MUTED, NUMBER, TEXT, Workbook

        wb = Workbook()
        sh = wb.sheet("Menu")
        sh.add([(c, BOLD) for c in COLUMNS])
        for row in _rows(r):
            sh.add([(v, MONEY if i == 3 else NUMBER if i in (7, 9) and v != "" else TEXT) for i, v in enumerate(row)])
        sh.add([])
        sh.add([(HELP, MUTED)])
        resp = HttpResponse(wb.save(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = f'attachment; filename="{name}.xlsx"'
        return resp


def _read(upload):
    data = upload.read()
    if len(data) > 5 * 1024 * 1024:
        raise ValidationError({"file": "Use a file under 5 MB."})
    if upload.name.lower().endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text))]
    from apps.core.xlsx_read import read_rows

    try:
        return read_rows(data)
    except ValueError as e:
        raise ValidationError({"file": str(e)})


def _money(text, row, field, errors, allow_empty=False):
    text = (text or "").replace(",", "").strip()
    if not text and allow_empty:
        return None
    try:
        v = Decimal(text)
        if v < 0:
            raise InvalidOperation
        return v.quantize(Decimal("0.01"))
    except InvalidOperation:
        errors.append({"row": row, "message": f"{field}: '{text}' is not a valid amount."})
        return None


TAG_BY_NAME = {**{k: k for k, _ in DIETARY_TAGS}, **{label.lower(): k for k, label in DIETARY_TAGS}}


def parse(rows):
    """Rows of the sheet -> ([clean dict], [errors]). The first row with an 'Item' column is the header."""
    head_at = next((i for i, r in enumerate(rows[:10]) if any(c.strip().lower() == "item" for c in r)), None)
    if head_at is None:
        raise ValidationError({"file": "No header row: the sheet needs the columns " + ", ".join(COLUMNS) + "."})
    head = [c.strip().lower() for c in rows[head_at]]
    col = {name: head.index(name.lower()) if name.lower() in head else None for name in COLUMNS}
    if col["Category"] is None or col["Price"] is None:
        raise ValidationError({"file": "The sheet needs at least the Category, Item and Price columns."})
    out, errors = [], []
    for n, r in enumerate(rows[head_at + 1:], start=head_at + 2):
        get = lambda name: (r[col[name]] if col[name] is not None and col[name] < len(r) else "").strip()  # noqa: E731
        if not get("Item") and not get("Category"):
            continue
        if get("Item").startswith("Sizes:"):
            continue  # the help line of an exported file
        before = len(errors)
        name, cat = get("Item")[:150], get("Category")[:100]
        if not name or not cat:
            errors.append({"row": n, "message": "Category and Item are required."})
            continue
        price = _money(get("Price") or "0", n, "Price", errors)
        sizes = []
        for part in filter(None, (p.strip() for p in re.split(r"[;|\n]", get("Sizes")))):
            if "=" not in part:
                errors.append({"row": n, "message": f"Sizes: write it as Small=450; Large=750 (got '{part}')."})
                continue
            sname, sprice = part.split("=", 1)
            sp = _money(sprice, n, f"Size {sname.strip()}", errors)
            if sname.strip() and sp is not None:
                sizes.append((sname.strip()[:60], sp))
        vat = _money(get("VAT %"), n, "VAT %", errors, allow_empty=True)
        if vat is not None and vat > 100:
            errors.append({"row": n, "message": "VAT % must be between 0 and 100."})
        tags = []
        for t in filter(None, (x.strip().lower() for x in get("Tags").split(","))):
            if t not in TAG_BY_NAME:
                errors.append({"row": n, "message": f"Unknown tag '{t}'. Use: {', '.join(k for k, _ in DIETARY_TAGS)}."})
            else:
                tags.append(TAG_BY_NAME[t])
        prep = get("Prep minutes") or "0"
        if not prep.isdigit():
            errors.append({"row": n, "message": "Prep minutes must be a whole number."})
            prep = "0"
        active = get("Active").lower()
        if active not in ("", "yes", "no", "true", "false", "1", "0", "y", "n"):
            errors.append({"row": n, "message": "Active must be yes or no."})
        if len(errors) == before:
            out.append({"row": n, "category": cat, "name": name, "code": get("Code").upper()[:30], "price": price,
                        "sizes": sizes, "description": get("Description"),
                        "kitchen_station": (get("Kitchen station").lower() or "kitchen")[:30], "tax_rate": vat,
                        "tags": sorted(set(tags)), "preparation_minutes": int(prep),
                        "is_active": active not in ("no", "false", "0", "n")})
    codes = [x["code"] for x in out if x["code"]]
    for c in {c for c in codes if codes.count(c) > 1}:
        errors.append({"row": 0, "message": f"Code {c} is used on more than one row."})
    return out, errors


@transaction.atomic
def apply(restaurant, rows, dry_run):
    created = updated = 0
    cats = {c.name.lower(): c for c in MenuCategory.objects.filter(restaurant=restaurant)}
    items = list(MenuItem.objects.filter(restaurant=restaurant).select_related("category"))
    by_code = {i.code: i for i in items if i.code}
    by_name = {(i.category.name.lower(), i.name.lower()): i for i in items}
    preview = []
    for x in rows:
        item = by_code.get(x["code"]) if x["code"] else None
        item = item or by_name.get((x["category"].lower(), x["name"].lower()))
        action = "update" if item else "create"
        preview.append({"row": x["row"], "action": action, "category": x["category"], "name": x["name"],
                        "price": str(x["price"]), "sizes": len(x["sizes"])})
        if dry_run:
            created += action == "create"
            updated += action == "update"
            continue
        cat = cats.get(x["category"].lower())
        if cat is None:
            cat = cats[x["category"].lower()] = MenuCategory.objects.create(restaurant=restaurant, name=x["category"],
                                                                             sort_order=len(cats) * 10)
        if x["code"] and x["code"] in by_code and by_code[x["code"]] is not item:
            raise ValidationError({"file": f"Row {x['row']}: code {x['code']} belongs to another item."})
        fields = {k: x[k] for k in ("name", "price", "description", "kitchen_station", "tax_rate", "tags",
                                    "preparation_minutes", "is_active")}
        if item is None:
            item = MenuItem.objects.create(restaurant=restaurant, category=cat, code=x["code"], **fields)
            created += 1
        else:
            for k, v in fields.items():
                setattr(item, k, v)
            item.category = cat
            if x["code"]:
                item.code = x["code"]
            item.save()
            updated += 1
        if x["code"]:
            by_code[x["code"]] = item
        if x["sizes"]:
            existing = {v.name.lower(): v for v in item.variants.all()}
            keep = set()
            for i, (sname, sprice) in enumerate(x["sizes"]):
                v = existing.get(sname.lower())
                if v is None:
                    v = ItemVariant.objects.create(item=item, name=sname, price=sprice, sort_order=i)
                else:
                    v.price, v.is_active, v.sort_order = sprice, True, i
                    v.save()
                keep.add(v.pk)
            item.variants.exclude(pk__in=keep).update(is_active=False)
    return {"created": created, "updated": updated, "rows": preview}


class MenuImportView(OwnerView):
    """Upload the menu sheet (Excel .xlsx or .csv, columns as in the export). ``dry_run=true`` only checks and
    shows what would change. Nothing is saved if any row has a mistake."""

    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(request={"multipart/form-data": {"type": "object", "properties": {
        "file": {"type": "string", "format": "binary"}, "dry_run": {"type": "boolean"}}}}, responses={200: dict})
    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "Choose the menu file."})
        rows, errors = parse(_read(upload))
        dry = str(request.data.get("dry_run", "")).lower() in ("1", "true", "yes")
        if errors:
            return Response({"ok": False, "errors": errors[:200], "created": 0, "updated": 0, "rows": []}, status=400 if not dry else 200)
        if not rows:
            raise ValidationError({"file": "No menu rows found."})
        result = apply(request.user.restaurant, rows, dry)
        if not dry:
            log_action(AuditLog.Action.ACTION, request=request, restaurant=request.user.restaurant,
                       description=f"Menu import: {result['created']} new, {result['updated']} updated")
        return Response({"ok": True, "errors": [], "dry_run": dry, **result})


def _image_ok(f):
    if f.size > MAX_PHOTO:
        return "bigger than 2 MB"
    try:
        Image.open(f).verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        return "not a picture"
    finally:
        f.seek(0)
    return ""


class MenuPhotosView(OwnerView):
    """Many item photos at once: each file is matched to an item by its code or name
    (e.g. ``B12.jpg`` or ``chicken-biryani.png``). At most 100 files."""

    parser_classes = [MultiPartParser]

    @extend_schema(request={"multipart/form-data": {"type": "object", "properties": {
        "files": {"type": "array", "items": {"type": "string", "format": "binary"}}}}}, responses={200: dict})
    def post(self, request):
        files = request.FILES.getlist("files")
        if not files:
            raise ValidationError({"files": "Choose the photos."})
        if len(files) > 100:
            raise ValidationError({"files": "At most 100 photos at once."})
        items = list(MenuItem.objects.filter(restaurant=request.user.restaurant))
        by_code = {i.code.lower(): i for i in items if i.code}
        by_slug = {slugify(i.name): i for i in items}
        matched, skipped = [], []
        for f in files:
            stem = re.sub(r"\.[A-Za-z0-9]+$", "", f.name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
            item = by_code.get(stem.lower()) or by_slug.get(slugify(stem))
            problem = "no item with this code or name" if item is None else _image_ok(f)
            if problem:
                skipped.append({"file": f.name, "reason": problem})
                continue
            if item.image:
                item.image.delete(save=False)
            item.image.save(f"{slugify(item.name) or item.pk}{f.name[f.name.rfind('.'):].lower()}", f, save=True)
            matched.append({"file": f.name, "item": item.name})
        log_action(AuditLog.Action.ACTION, request=request, restaurant=request.user.restaurant,
                   description=f"Menu photos: {len(matched)} added")
        return Response({"matched": matched, "skipped": skipped})


class MenuReorderView(OwnerView):
    """Drag-to-sort: ``{"categories": [ids in order]}`` or ``{"category": id, "items": [ids in order]}``."""

    parser_classes = [JSONParser]

    @extend_schema(request={"application/json": {"type": "object"}}, responses={200: dict})
    def post(self, request):
        r = request.user.restaurant
        ids = request.data.get("categories")
        model, qs = MenuCategory, MenuCategory.objects.filter(restaurant=r)
        if ids is None:
            ids = request.data.get("items")
            model, qs = MenuItem, MenuItem.objects.filter(restaurant=r, category_id=request.data.get("category") or 0)
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids) or len(ids) > 1000:
            raise ValidationError("Send the ids in their new order.")
        known = set(qs.filter(pk__in=ids).values_list("pk", flat=True))
        if known != set(ids):
            raise ValidationError("Some ids are unknown.")
        with transaction.atomic():
            for n, pk in enumerate(ids):
                model.objects.filter(pk=pk).update(sort_order=n * 10)
        return Response({"ok": True, "count": len(ids)})
