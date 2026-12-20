from rest_framework import viewsets
from rest_framework.permissions import SAFE_METHODS

from apps.shared.permissions import (
    CustomerSupportReadOnlyPermission,
    DashboardPermission,
)
from apps.stations.api.v1.serializers import ListServiceSerializer
from apps.stations.filters import ServiceFilter
from apps.stations.models.service_models import Service
from apps.users.models import User


class ServiceViewSet(viewsets.ModelViewSet):
    queryset = Service.objects.order_by("-id")
    serializer_class = ListServiceSerializer
    filterset_class = ServiceFilter

    def get_permissions(self):
        permissions = super().get_permissions()
        # The catalogue is shared by every station: only the platform edits it.
        if self.request.method not in SAFE_METHODS:
            permissions.append(DashboardPermission())
        return [*permissions, CustomerSupportReadOnlyPermission()]

    def get_queryset(self):
        if self.request.user.role == User.UserRoles.StationOwner:
            return self.queryset.exclude(
                station_branch_services__station_branch__station_id=self.request.station_id
            )
        if self.request.user.role == User.UserRoles.StationBranchManager:
            return self.queryset.exclude(
                station_branch_services__station_branch__managers__user=self.request.user
            )
        return self.queryset.distinct()
