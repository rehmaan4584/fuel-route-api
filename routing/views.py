import numpy as np
import requests
from django.conf import settings
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer
from .services import (
    LocationNotFound,
    NoReachableStation,
    add_mile_markers,
    find_stations_near_route,
    geocode_location,
    get_route,
    plan_fuel_stops,
)


class RouteView(APIView):
    """POST /api/route/ -> route map + cheapest fuel stops + total fuel cost."""

    def post(self, request):
        # 1. Validate the input
        serializer = RouteRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        start_name = serializer.validated_data["start"]
        finish_name = serializer.validated_data["finish"]

        try:
            # 2. Place names -> coordinates
            start = geocode_location(start_name)
            finish = geocode_location(finish_name)

            # 3. ONE call to the routing API
            coords, miles = get_route(start, finish)

            # 4. Everything below uses our own database and math (fast)
            lats, lons, cum_miles = add_mile_markers(coords)
            nearby = find_stations_near_route(lats, lons, cum_miles)
            stops, total_cost = plan_fuel_stops(nearby, miles)

        except LocationNotFound as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except NoReachableStation as exc:
            return Response({"error": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except requests.RequestException:
            return Response(
                {"error": "A map/routing service is unavailable, please try again."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # 5. Build the response (route is GeoJSON, so it plots on any map tool)
        return Response(
            {
                "start": {"query": start_name, "lat": start[0], "lon": start[1]},
                "finish": {"query": finish_name, "lat": finish[0], "lon": finish[1]},
                "distance_miles": round(miles, 1),
                "total_gallons": round(miles / settings.VEHICLE_MPG, 1),
                "total_fuel_cost": total_cost,
                "fuel_stops": stops,
                "route": {
                    "type": "LineString",
                    # GeoJSON order is [lon, lat]
                    "coordinates": np.column_stack((lons, lats)).tolist(),
                },
            }
        )