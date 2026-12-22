from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.core.audit import log_action
from apps.core.mixins import BranchScopedMixin
from apps.core.models import AuditLog
from apps.users.roles import CASH_HANDLERS, SUPERVISORS

from .models import Shift
from .serializers import CashMovementSerializer, CloseShiftSerializer, OpenShiftSerializer, ShiftSerializer
from .services import close_shift, get_open_shift, open_shift, shift_report


class ShiftViewSet(BranchScopedMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Cash register shifts.

    * ``POST /shifts/open/`` start your shift with the opening float
    * ``GET /shifts/current/`` your open shift + live X report
    * ``POST /shifts/{id}/cash-movement/`` cash in / out of the drawer
    * ``POST /shifts/{id}/close/`` count the cash -> Z report
    Cashiers see their own shifts; managers / owner see all shifts of the branch.
    """

    required_module = "oms"
    serializer_class = ShiftSerializer
    queryset = Shift.objects.select_related("user", "branch").prefetch_related("cash_movements")
    default_roles = CASH_HANDLERS
    filterset_fields = ["status", "user", "branch"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.user.role not in SUPERVISORS:
            qs = qs.filter(user=self.request.user)
        return qs

    def _ensure_own_or_supervisor(self, shift):
        if shift.user_id != self.request.user.id and self.request.user.role not in SUPERVISORS:
            raise PermissionDenied("Not your shift.")

    @extend_schema(request=OpenShiftSerializer, responses=ShiftSerializer)
    @action(detail=False, methods=["post"])
    def open(self, request):
        serializer = OpenShiftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        shift = open_shift(request.user, self.require_branch(), **serializer.validated_data)
        log_action(AuditLog.Action.CREATE, request=request, instance=shift, description="Opened shift",
                   changes=serializer.validated_data)
        return Response(ShiftSerializer(shift).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: dict})
    @action(detail=False, methods=["get"])
    def current(self, request):
        shift = get_open_shift(request.user)
        if shift is None:
            return Response({"shift": None, "report": None})
        return Response({"shift": ShiftSerializer(shift).data, "report": shift_report(shift)})

    @extend_schema(responses={200: dict})
    @action(detail=True, methods=["get"])
    def report(self, request, pk=None):
        shift = self.get_object()
        return Response(shift.report if shift.status == Shift.Status.CLOSED else shift_report(shift))

    @extend_schema(request=CashMovementSerializer, responses=CashMovementSerializer)
    @action(detail=True, methods=["post"], url_path="cash-movement")
    def cash_movement(self, request, pk=None):
        shift = self.get_object()
        self._ensure_own_or_supervisor(shift)
        if shift.status != Shift.Status.OPEN:
            raise ValidationError("Shift is closed.")
        serializer = CashMovementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        move = serializer.save(shift=shift, created_by=request.user)
        log_action(AuditLog.Action.CREATE, request=request, instance=shift,
                   description=f"Cash {move.type} {move.amount}: {move.reason}")
        return Response(CashMovementSerializer(move).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=CloseShiftSerializer, responses=ShiftSerializer)
    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        shift = self.get_object()
        self._ensure_own_or_supervisor(shift)
        serializer = CloseShiftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        shift = close_shift(shift, request.user, **serializer.validated_data)
        log_action(AuditLog.Action.ACTION, request=request, instance=shift, description="Closed shift",
                   changes={"closing_cash": shift.closing_cash, "difference": shift.cash_difference})
        return Response(ShiftSerializer(shift).data)
