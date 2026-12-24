from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from routing.domain.geometry import METERS_PER_MILE
from routing.services.errors import WeatherRateLimitError, WeatherServiceError
from routing.services.routing_api import RawRouteOption, RoutingResult, fetch_route_options
from routing.services.weather_api import (
    CellForecast,
    _parse_cell_payload,
    assert_open_meteo_units,
    lookup_weather_at_eta,
)


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    cache.clear()


def _make_open_meteo_item(
    start_dt: datetime,
    hours: int = 72,
    wind: float = 12.0,
    gusts: float = 18.0,
    rain: float = 0.0,
    showers: float = 0.0,
    snow: float = 0.0,
    units_override: dict[str, str] | None = None,
) -> dict[str, Any]:
    base = start_dt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    times = [(base + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours)]
    units = {
        "wind_speed_10m": "mp/h",
        "wind_gusts_10m": "mp/h",
        "rain": "inch",
        "showers": "inch",
        "snowfall": "inch",
        "temperature_2m": "°F",
        "weather_code": "wmo code",
    }
    if units_override:
        units.update(units_override)
    return {
        "latitude": 40.0,
        "longitude": -90.0,
        "hourly_units": units,
        "hourly": {
            "time": times,
            "wind_speed_10m": [wind] * hours,
            "wind_gusts_10m": [gusts] * hours,
            "rain": [rain] * hours,
            "showers": [showers] * hours,
            "snowfall": [snow] * hours,
            "temperature_2m": [34.0] * hours,
            "weather_code": [3] * hours,
        },
    }


def test_open_meteo_units_asserted_and_snow_not_divided_by_2_54() -> None:
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    item = _make_open_meteo_item(now, hours=10, snow=2.535)
    fc = _parse_cell_payload(item, 40.0, -90.0)
    obs = lookup_weather_at_eta(fc, now + timedelta(hours=1))
    # Severe snow (2.535 in/hr) stays exact — NOT divided by 2.54
    assert obs.snow_in_hr == pytest.approx(2.535, rel=1e-3)

    bad_item = _make_open_meteo_item(now, hours=10, units_override={"snowfall": "cm"})
    with pytest.raises(WeatherServiceError, match="Unexpected Open-Meteo unit"):
        assert_open_meteo_units(bad_item)


def test_variable_specific_hour_alignment_and_rain_plus_showers() -> None:
    base = datetime(2026, 12, 24, 14, 0, tzinfo=timezone.utc)
    item = _make_open_meteo_item(base, hours=4)
    # 14:00 -> wind 20, rain 0.0, showers 0.0
    # 15:00 -> wind 40, rain 0.20, showers 0.15 (preceding hour 14:00-15:00 total = 0.35 in/hr)
    item["hourly"]["wind_speed_10m"] = [20.0, 40.0, 40.0, 40.0]
    item["hourly"]["rain"] = [0.0, 0.20, 0.0, 0.0]
    item["hourly"]["showers"] = [0.0, 0.15, 0.0, 0.0]
    fc = _parse_cell_payload(item, 40.0, -90.0)

    # At 14:20 (1/3 of the way from 14:00 to 15:00):
    # - wind interpolates to 20 + (40 - 20)/3 = 26.67 mph
    # - rain + showers uses ceiling hour 15:00 -> 0.20 + 0.15 = 0.35 in/hr
    obs = lookup_weather_at_eta(fc, base + timedelta(minutes=20))
    assert obs.wind_mph == pytest.approx(26.67, abs=0.02)
    assert obs.rain_in_hr == pytest.approx(0.35, abs=1e-4)


def test_missing_null_weather_raises_never_defaults_to_low() -> None:
    base = datetime(2026, 12, 24, 14, 0, tzinfo=timezone.utc)
    item = _make_open_meteo_item(base, hours=4)
    item["hourly"]["wind_speed_10m"][1] = None
    fc = _parse_cell_payload(item, 40.0, -90.0)

    with pytest.raises(WeatherServiceError, match="Missing weather forecast value"):
        lookup_weather_at_eta(fc, base + timedelta(hours=1))


def test_via_point_in_lake_rejected_and_two_leg_route_joined() -> None:
    # Build mock OSRM responses:
    # 1. Primary returns only 1 route
    # 2. First via probe snaps 12 miles away (Lake Michigan) -> rejected
    # 3. Second via probe snaps 0.2 mi away with 2 legs -> accepted and legs joined
    primary_coords = [[-87.6, 41.8], [-87.6, 42.3], [-87.9, 43.0]]
    via_good_coords = [[-87.6, 41.8], [-88.1, 42.4], [-87.9, 43.0]]

    def _osrm_payload(coords: list[list[float]], legs: list[dict[str, Any]], snap_m: float = 100.0) -> dict[str, Any]:
        return {
            "code": "Ok",
            "waypoints": [
                {"distance": 50.0, "location": coords[0]},
                {"distance": snap_m, "location": coords[1]},
                {"distance": 50.0, "location": coords[-1]},
            ],
            "routes": [
                {
                    "distance": 100.0 * METERS_PER_MILE,
                    "duration": 6000.0,
                    "geometry": {"type": "LineString", "coordinates": coords},
                    "legs": legs,
                }
            ],
        }

    call_idx = {"n": 0}

    def fake_get(self: Any, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        call_idx["n"] += 1
        req = httpx.Request("GET", url)
        if call_idx["n"] == 1:
            body = _osrm_payload(
                primary_coords,
                [{"summary": "I-94 W", "annotation": {"distance": [50 * METERS_PER_MILE, 50 * METERS_PER_MILE], "duration": [3000, 3000]}}],
            )
            return httpx.Response(200, json=body, request=req)
        if call_idx["n"] == 2:
            # Lake snap: 12 miles away -> must be rejected
            body = _osrm_payload(
                via_good_coords,
                [
                    {"summary": "Lake", "annotation": {"distance": [50 * METERS_PER_MILE], "duration": [3000]}},
                    {"summary": "Lake", "annotation": {"distance": [50 * METERS_PER_MILE], "duration": [3000]}},
                ],
                snap_m=12.0 * METERS_PER_MILE,
            )
            return httpx.Response(200, json=body, request=req)
        # Good 2-leg route: snap cleanly to the requested via coordinate from the URL
        req_coords = url.split("/driving/")[1].split(";")
        via_lng_str, via_lat_str = req_coords[1].split(",")
        good_coords = [[-87.6, 41.8], [float(via_lng_str), float(via_lat_str)], [-87.9, 43.0]]
        body = _osrm_payload(
            good_coords,
            [
                {"summary": "I-90 W", "annotation": {"distance": [52 * METERS_PER_MILE], "duration": [3100]}},
                {"summary": "I-43 N", "annotation": {"distance": [55 * METERS_PER_MILE], "duration": [3200]}},
            ],
            snap_m=160.0,
        )
        return httpx.Response(200, json=body, request=req)

    with (
        patch.object(httpx.Client, "get", fake_get),
        patch("routing.services.routing_api.MIN_REQUEST_SPACING_SECONDS", 0.0),
        patch("routing.services.routing_api.MAX_FALLBACK_PROBES", 2),
    ):
        res = fetch_route_options(41.8, -87.6, 43.0, -87.9, target_count=3)

    # Primary + 1 valid 2-leg via route (lake-snapped candidate rejected)
    assert len(res.routes) == 2
    assert len(res.routes[1].edge_distances_m) == 2  # both legs concatenated
    assert res.routes[1].via_label == "I-90 W / I-43 N"
    assert len(res.warnings) == 1


def test_api_rejects_past_and_day15_late_departures() -> None:
    client = APIClient()
    now = datetime.now(timezone.utc)

    # Past departure (>15 min ago)
    resp_past = client.post(
        "/api/routes/analyze/",
        {
            "origin": {"lat": 39.7392, "lng": -104.9903, "label": "Denver, CO"},
            "destination": {"lat": 41.8781, "lng": -87.6298, "label": "Chicago, IL"},
            "departure_time": (now - timedelta(hours=2)).isoformat(),
            "load_weight_lb": 20000,
            "sample_interval_miles": 25,
        },
        format="json",
    )
    assert resp_past.status_code == 400
    assert "past" in resp_past.json()["error"].lower()

    # Day 15 departure: trip + 48h heatmap extends past Open-Meteo 16-day forecast limit
    resp_late = client.post(
        "/api/routes/analyze/",
        {
            "origin": {"lat": 39.7392, "lng": -104.9903, "label": "Denver, CO"},
            "destination": {"lat": 41.8781, "lng": -87.6298, "label": "Chicago, IL"},
            "departure_time": (now + timedelta(days=15)).isoformat(),
            "load_weight_lb": 20000,
            "sample_interval_miles": 25,
        },
        format="json",
    )
    assert resp_late.status_code == 400
    assert "16-day" in resp_late.json()["error"]


def test_api_analyze_end_to_end_load_escalation_and_over_48h_trip() -> None:
    client = APIClient()
    dep = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)

    # Route 1: windy 40 mph (High at 20k lb, Severe at 45k lb), 52-hour long trip (>48h!)
    # Route 2: calm 15 mph, slightly slower 53-hour trip
    raw_routes = [
        RawRouteOption(
            id="route-1",
            name="Route 1",
            via_label="I-80 E",
            distance_miles=100.0,
            duration_seconds=52 * 3600.0,
            coords_lng_lat=[(-104.99, 39.74), (-96.0, 41.2), (-87.63, 41.88)],
            edge_distances_m=[50.0 * METERS_PER_MILE, 50.0 * METERS_PER_MILE],
            edge_durations_s=[26 * 3600.0, 26 * 3600.0],
        ),
        RawRouteOption(
            id="route-2",
            name="Route 2",
            via_label="I-70 E",
            distance_miles=105.0,
            duration_seconds=53 * 3600.0,
            coords_lng_lat=[(-104.99, 39.74), (-96.0, 39.0), (-87.63, 41.88)],
            edge_distances_m=[52.5 * METERS_PER_MILE, 52.5 * METERS_PER_MILE],
            edge_durations_s=[26.5 * 3600.0, 26.5 * 3600.0],
        ),
    ]

    def fake_fetch_forecasts(
        unique_cells: list[tuple[float, float]],
        departure_utc: datetime,
        horizon_end_utc: datetime,
    ) -> dict[tuple[float, float], CellForecast]:
        # Verify trip > 48h requested forecast beyond 48h!
        assert horizon_end_utc >= departure_utc + timedelta(hours=53)
        out: dict[tuple[float, float], CellForecast] = {}
        for lat, lng in unique_cells:
            wind = 40.0 if lat > 40.2 else 15.0
            item = _make_open_meteo_item(departure_utc - timedelta(hours=1), hours=80, wind=wind)
            out[(lat, lng)] = _parse_cell_payload(item, lat, lng)
        return out

    with (
        patch(
            "routing.services.trip_planner.fetch_route_options",
            return_value=RoutingResult(routes=raw_routes, warnings=[]),
        ),
        patch(
            "routing.services.trip_planner.fetch_cell_forecasts",
            side_effect=fake_fetch_forecasts,
        ),
    ):
        resp = client.post(
            "/api/routes/analyze/",
            {
                "origin": {"lat": 39.74, "lng": -104.99, "label": "Denver, CO"},
                "destination": {"lat": 41.88, "lng": -87.63, "label": "Chicago, IL"},
                "departure_time": dep.isoformat(),
                "load_weight_lb": 45000,
                "sample_interval_miles": 25,
            },
            format="json",
        )

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["routes"]) == 2
    # Route 2 (calm 15 mph) must beat Route 1 (40 mph escalated to Severe by 45k lb load)
    assert body["routes"][0]["id"] == "route-2"
    assert body["routes"][0]["is_recommended"] is True
    assert body["routes"][1]["risk_summary"]["severe_miles"] > 0
    assert body["routes"][1]["risk_summary"]["load_escalated_count"] > 0
    # 0..48h heatmap has 49 frames
    assert len(body["heatmap"]["hours"]) == 49
    assert len(body["heatmap"]["points"]) > 0
    assert len(body["heatmap"]["points"][0]["risk"]) == 49


def test_api_surfaces_open_meteo_429_cleanly() -> None:
    client = APIClient()
    dep = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    raw_routes = [
        RawRouteOption(
            id="route-1",
            name="Route 1",
            via_label="I-80 E",
            distance_miles=50.0,
            duration_seconds=3600.0,
            coords_lng_lat=[(-104.99, 39.74), (-104.0, 39.74)],
            edge_distances_m=[50.0 * METERS_PER_MILE],
            edge_durations_s=[3600.0],
        )
    ]

    with (
        patch(
            "routing.services.trip_planner.fetch_route_options",
            return_value=RoutingResult(routes=raw_routes, warnings=[]),
        ),
        patch(
            "routing.services.trip_planner.fetch_cell_forecasts",
            side_effect=WeatherRateLimitError("Rate limited"),
        ),
    ):
        resp = client.post(
            "/api/routes/analyze/",
            {
                "origin": {"lat": 39.74, "lng": -104.99},
                "destination": {"lat": 39.74, "lng": -104.0},
                "departure_time": dep.isoformat(),
                "load_weight_lb": 20000,
                "sample_interval_miles": 25,
            },
            format="json",
        )
    assert resp.status_code == 429
    assert "rate" in resp.json()["error"].lower()


def test_api_rejects_nan_load_weight_with_400() -> None:
    client = APIClient()
    dep = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    resp = client.post(
        "/api/routes/analyze/",
        {
            "origin": {"lat": 39.74, "lng": -104.99},
            "destination": {"lat": 41.88, "lng": -87.63},
            "departure_time": dep,
            "load_weight_lb": "nan",
            "sample_interval_miles": 25,
        },
        format="json",
    )
    assert resp.status_code == 400


def test_osrm_far_endpoint_snap_and_http_400_handled_cleanly() -> None:
    # 1. Far endpoint snap (e.g., London -> New York snapped 3,000 mi away) -> 400
    def fake_far_snap(self: Any, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        req = httpx.Request("GET", url)
        body = {
            "code": "Ok",
            "waypoints": [
                {"distance": 500000.0, "location": [-71.0, 42.0]},
                {"distance": 50.0, "location": [-74.0, 40.7]},
            ],
            "routes": [],
        }
        return httpx.Response(200, json=body, request=req)

    with patch.object(httpx.Client, "get", fake_far_snap):
        with pytest.raises(Exception) as exc_info:
            fetch_route_options(51.5074, -0.1278, 40.7128, -74.0060)
        assert exc_info.value.status_code == 400  # type: ignore[attr-defined]
        assert "no drivable road" in str(exc_info.value).lower()

    # 2. OSRM HTTP 400 NoRoute -> clean message, never leaks router.project-osrm.org URL
    def fake_no_route(self: Any, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        req = httpx.Request("GET", url)
        return httpx.Response(400, json={"code": "NoRoute", "message": "Impossible"}, request=req)

    with patch.object(httpx.Client, "get", fake_no_route):
        with pytest.raises(Exception) as exc_info:
            fetch_route_options(21.3069, -157.8583, 34.0522, -118.2437)
        assert exc_info.value.status_code == 400  # type: ignore[attr-defined]
        assert "project-osrm.org" not in str(exc_info.value)
