from apps.stations.api.v1.views.car_operations_views import (
    StationGasOperationAPIView,
    StationOtherOperationAPIView,
)


class StationGasOperationV2APIView(StationGasOperationAPIView):
    """The v1 fuel flow without the limit on the time between start and amount."""

    max_fueling_time = None


class StationOtherOperationV2APIView(StationOtherOperationAPIView):
    """The v1 other-service flow, served under the v2 prefix with the gas flow."""
