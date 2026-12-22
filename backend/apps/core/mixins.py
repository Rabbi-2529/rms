from rest_framework.exceptions import ValidationError

from .permissions import TenantAccess


class TenantScopedMixin:
    """Limit a ViewSet's queryset to the user's restaurant, and to their branch
    when the user is tied to one branch (manager, cashier, waiter, ...).

    Set ``branch_field = None`` on models without a branch, or to the lookup
    that points at the branch (``"branch"``, ``"id"`` for the Branch model itself).
    """

    permission_classes = [TenantAccess]
    restaurant_field = "restaurant"
    branch_field = "branch"

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        qs = qs.filter(**{self.restaurant_field: user.restaurant_id})
        if user.branch_id and self.branch_field:
            qs = qs.filter(**{self.branch_field: user.branch_id})
        return qs


def get_active_branch(request):
    """Branch the request works on.

    Branch-level staff always work on their own branch. Restaurant-level users
    (owner, accountant, HR) choose one with the ``X-Branch-ID`` header.
    Returns ``None`` when no branch is chosen. Used by later modules (POS, stock...).
    """
    user = request.user
    if user.branch_id:
        return user.branch
    branch_id = request.headers.get("X-Branch-ID")
    if not branch_id:
        return None
    from apps.tenants.models import Branch

    try:
        return Branch.objects.get(pk=int(branch_id), restaurant_id=user.restaurant_id, is_active=True)
    except (Branch.DoesNotExist, ValueError):
        raise ValidationError({"X-Branch-ID": "Unknown or inactive branch."})


class BranchScopedMixin(TenantScopedMixin):
    """Like TenantScopedMixin, and restaurant-level users (owner) can narrow
    the list to one branch with the ``X-Branch-ID`` header."""

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if not user.branch_id and self.branch_field:
            branch = get_active_branch(self.request)
            if branch is not None:
                qs = qs.filter(**{self.branch_field: branch.pk})
        return qs

    def require_branch(self):
        branch = get_active_branch(self.request)
        if branch is None:
            raise ValidationError({"X-Branch-ID": "Choose a branch: send the X-Branch-ID header."})
        return branch


def report_branch(request):
    """Branch a report is for. Branch staff: their branch. Others: ``?branch=<id>`` or the
    ``X-Branch-ID`` header; ``?branch=all`` (or nothing) = the whole restaurant."""
    user = request.user
    if user.branch_id:
        return user.branch
    value = request.query_params.get("branch")
    if value == "all":
        return None
    if value:
        from apps.tenants.models import Branch

        try:
            return Branch.objects.get(pk=int(value), restaurant_id=user.restaurant_id)
        except (Branch.DoesNotExist, ValueError):
            raise ValidationError({"branch": "Unknown branch."})
    return get_active_branch(request)


def filter_branch(request, qs, field="branch"):
    """List filter for restaurant-level users: ``?branch=all`` (default when sent), ``hq`` (head office,
    no branch) or a branch id; without the parameter the ``X-Branch-ID`` header applies.
    Branch staff always see only their branch (TenantScopedMixin)."""
    if request.user.branch_id:
        return qs
    if request.query_params.get("branch") == "hq":
        return qs.filter(**{f"{field}__isnull": True})
    branch = report_branch(request)
    return qs.filter(**{field: branch}) if branch is not None else qs
