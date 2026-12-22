"""Branch-aware menu lookups used by the POS and by order pricing."""
from .models import BranchMenuItem


def branch_overrides(branch, items=None):
    qs = BranchMenuItem.objects.filter(branch=branch)
    if items is not None:
        qs = qs.filter(item__in=items)
    return {o.item_id: o for o in qs}


def item_price(item, branch, overrides=None):
    override = (overrides if overrides is not None else branch_overrides(branch, [item])).get(item.id)
    if override and override.price is not None:
        return override.price
    return item.price


def item_available(item, branch, overrides=None):
    if not item.is_active or not item.category.is_active:
        return False
    override = (overrides if overrides is not None else branch_overrides(branch, [item])).get(item.id)
    return override.is_available if override else True


def branch_menu(branch, build_url=None, only_available=False):
    """Categories -> items with the branch price, availability, variants and modifiers
    (the POS, the waiter app and the guests' QR menu all use this)."""
    from .models import MenuItem

    items = list(
        MenuItem.objects.filter(restaurant_id=branch.restaurant_id, is_active=True, category__is_active=True)
        .select_related("category")
        .prefetch_related("variants", "modifier_groups__modifiers")
    )
    overrides = branch_overrides(branch, items)
    categories = {}
    for item in items:
        available = item_available(item, branch, overrides)
        if only_available and not available:
            continue
        cat = categories.setdefault(item.category_id, {
            "id": item.category_id, "name": item.category.name,
            "sort_order": item.category.sort_order, "items": [],
        })
        image = item.image.url if item.image else None
        cat["items"].append({
            "id": item.id,
            "name": item.name,
            "code": item.code,
            "description": item.description,
            "price": str(item_price(item, branch, overrides)),
            "available": available,
            "kitchen_station": item.kitchen_station,
            "tags": item.tags or [],
            "image": build_url(image) if image and build_url else image,
            "variants": [{"id": v.id, "name": v.name, "price": str(v.price)}
                         for v in item.variants.all() if v.is_active],
            "modifier_groups": [
                {"id": g.id, "name": g.name, "min_select": g.min_select, "max_select": g.max_select,
                 "modifiers": [{"id": m.id, "name": m.name, "price": str(m.price)}
                               for m in g.modifiers.all() if m.is_active]}
                for g in item.modifier_groups.all() if g.is_active
            ],
        })
    return sorted(categories.values(), key=lambda c: (c["sort_order"], c["name"]))
