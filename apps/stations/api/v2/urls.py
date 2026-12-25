from django.urls import path

from apps.stations.api.v2.views import (
    StationGasOperationV2APIView,
    StationOtherOperationV2APIView,
)

urlpatterns = [
    path(
        "gas-operations/<int:pk>/",
        StationGasOperationV2APIView.as_view(),
        name="station-gas-operations-v2",
    ),
    path(
        "other-operations/<int:pk>/",
        StationOtherOperationV2APIView.as_view(),
        name="station-other-operations-v2",
    ),
]
