from __future__ import annotations

from datetime import datetime, timezone

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from routing.api.serializers import AnalyzeTripSerializer
from routing.services.errors import ServiceError
from routing.services.geocoding import geocode_places
from routing.services.trip_planner import analyze_trip


@api_view(["GET"])
def health_check(request: Request) -> Response:
    return Response(
        {
            "status": "ok",
            "service": "spotter-weather-routing",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }
    )


@api_view(["GET"])
def geocode_view(request: Request) -> Response:
    query = (request.query_params.get("q") or "").strip()
    if len(query) < 2:
        return Response({"results": []})

    try:
        suggestions = geocode_places(query)
    except ServiceError as exc:
        return Response({"error": str(exc)}, status=exc.status_code)

    return Response(
        {
            "results": [
                {
                    "label": s.label,
                    "lat": s.lat,
                    "lng": s.lng,
                    "subtitle": s.subtitle,
                }
                for s in suggestions
            ]
        }
    )


@api_view(["POST"])
def analyze_routes_view(request: Request) -> Response:
    serializer = AnalyzeTripSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {"error": "Invalid trip parameters.", "details": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )

    data = serializer.validated_data
    origin = data["origin"]
    dest = data["destination"]
    departure_utc = data["departure_time"].astimezone(timezone.utc)

    try:
        result = analyze_trip(
            origin_lat=origin["lat"],
            origin_lng=origin["lng"],
            origin_label=origin.get("label") or f"{origin['lat']:.3f}, {origin['lng']:.3f}",
            dest_lat=dest["lat"],
            dest_lng=dest["lng"],
            dest_label=dest.get("label") or f"{dest['lat']:.3f}, {dest['lng']:.3f}",
            departure_utc=departure_utc,
            load_weight_lb=float(data["load_weight_lb"]),
            sample_interval_miles=int(data["sample_interval_miles"]),
        )
    except ServiceError as exc:
        return Response({"error": str(exc)}, status=exc.status_code)

    return Response(result, status=status.HTTP_200_OK)
