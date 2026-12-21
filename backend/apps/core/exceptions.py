from rest_framework import status
from rest_framework.exceptions import APIException


class PlanLimitExceeded(APIException):
    """Raised when a plan limit (branches, users) or a Root restriction blocks an action.

    The response body carries a machine-readable ``code`` so apps can show an
    "Upgrade plan" button, e.g.::

        {"detail": "...", "code": "branch_limit_reached", "limit": 1, "used": 1}
    """

    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "Your plan does not allow this action."
    default_code = "plan_limit"

    def __init__(self, detail, code="plan_limit", **extra):
        self.detail = {"detail": detail, "code": code, **extra}
