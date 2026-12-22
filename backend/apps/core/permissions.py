from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.users.roles import role_has_module


class IsRoot(BasePermission):
    """Platform super admin only."""

    message = "Only the platform Root admin can do this."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_root)


class TenantAccess(BasePermission):
    """Gate for every restaurant (tenant) endpoint.

    Checks, in order:
      1. user belongs to a restaurant (Root uses /api/root/ instead)
      2. restaurant is not suspended
      3. writes need a usable subscription (expired = read-only), except views marked
         ``allowed_when_expired`` (paying the invoice that renews it)
      4. ``view.required_module`` is in the plan AND allowed for the user's role
      5. ``view.action_roles[action]`` (or ``view.default_roles``) contains the user's role
    """

    message = "You do not have permission to perform this action."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated) or user.is_root or not user.restaurant_id:
            self.message = "This endpoint is for restaurant users."
            return False

        restaurant = user.restaurant
        if not restaurant.is_active:
            self.message = "This restaurant is suspended. Please contact support."
            return False

        if (request.method not in SAFE_METHODS and not restaurant.subscription_is_usable()
                and not getattr(view, "allowed_when_expired", False)):
            self.message = "Your subscription has expired. Renew it to make changes (read-only until then)."
            return False

        module = getattr(view, "required_module", None)
        if module:
            if not restaurant.has_module(module):
                self.message = f"The '{module}' module is not included in your plan. Upgrade to use it."
                return False
            if not role_has_module(user.role, module):
                self.message = f"Your role cannot access the '{module}' module."
                return False

        roles_map = getattr(view, "action_roles", None) or {}
        key = getattr(view, "action", None) or request.method.lower()
        roles = roles_map.get(key, getattr(view, "default_roles", None))
        if roles is not None and user.role not in roles:
            self.message = "Your role is not allowed to do this."
            return False
        return True
