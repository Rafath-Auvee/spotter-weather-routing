from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from routing.domain.geometry import (
    METERS_PER_MILE,
    build_corridor_buffer_points,
    douglas_peucker_simplify,
    haversine_miles,
    sample_route_checkpoints,
)
from routing.domain.recommendation import rank_routes, summarize_route_risk
from routing.domain.risk import evaluate_checkpoint_risk
from routing.domain.types import EvaluatedCheckpoint, EvaluatedRoute
from routing.services.errors import ValidationServiceError
from routing.services.routing_api import RawRouteOption, fetch_route_options
from routing.services.weather_api import (
    MAX_FORECAST_DAYS,
    fetch_cell_forecasts,
    lookup_weather_at_eta,
    snap_to_cell,
)

MAX_UNIQUE_CELL_BUDGET = 400
MAX_ROUTE_CELL_BUDGET = 300
HEATMAP_HOURS = 48  # 0..48 inclusive => 49 frames
CELL_LADDER = (0.1, 0.2, 0.3)


def _validate_departure_and_horizon(
    departure_utc: datetime,
    last_eta_utc: datetime | None = None,
) -> datetime:
    now_utc = datetime.now(timezone.utc)
    if departure_utc < now_utc - timedelta(minutes=15):
        raise ValidationServiceError(
            "Departure time cannot be in the past. Please choose a current or upcoming departure time."
        )

    required_end = departure_utc + timedelta(hours=HEATMAP_HOURS)
    if last_eta_utc is not None:
        required_end = max(required_end, last_eta_utc + timedelta(hours=1))

    # Open-Meteo free forecast spans 16 calendar days from today UTC
    horizon_limit = (now_utc + timedelta(days=MAX_FORECAST_DAYS)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(hours=1)
    if required_end > horizon_limit:
        raise ValidationServiceError(
            "Trip and 48-hour forecast window extend beyond Open-Meteo's 16-day forecast horizon. "
            "Please select an earlier departure date."
        )
    return required_end


def _slice_route_risk_segments(
    full_coords: list[tuple[float, float]],
    edge_distances_m: list[float],
    checkpoints: list[EvaluatedCheckpoint],
) -> list[dict[str, Any]]:
    """Slice route polyline into exact Voronoi risk segments matching route summary miles."""
    num_edges = len(full_coords) - 1
    if edge_distances_m and len(edge_distances_m) == num_edges:
        edge_miles = [max(0.0, d / METERS_PER_MILE) for d in edge_distances_m]
    else:
        edge_miles = [
            haversine_miles(
                full_coords[i][1], full_coords[i][0], full_coords[i + 1][1], full_coords[i + 1][0]
            )
            for i in range(num_edges)
        ]

    # Cumulative mile at each vertex
    cum = [0.0]
    for m in edge_miles:
        cum.append(cum[-1] + m)

    segments: list[dict[str, Any]] = []
    v_idx = 0
    total_verts = len(full_coords)

    for cp in checkpoints:
        s_mile = cp.point.segment_start_mile
        e_mile = cp.point.segment_end_mile
        seg_coords: list[tuple[float, float]] = []

        while v_idx < total_verts - 2 and cum[v_idx + 1] < s_mile:
            v_idx += 1

        # Start interpolated point
        if cum[v_idx + 1] > cum[v_idx]:
            f0 = max(0.0, min(1.0, (s_mile - cum[v_idx]) / (cum[v_idx + 1] - cum[v_idx])))
        else:
            f0 = 0.0
        sx = full_coords[v_idx][0] + (full_coords[v_idx + 1][0] - full_coords[v_idx][0]) * f0
        sy = full_coords[v_idx][1] + (full_coords[v_idx + 1][1] - full_coords[v_idx][1]) * f0
        seg_coords.append((round(sx, 5), round(sy, 5)))

        k = v_idx + 1
        while k < total_verts - 1 and cum[k] < e_mile:
            seg_coords.append((round(full_coords[k][0], 5), round(full_coords[k][1], 5)))
            k += 1

        # End interpolated point
        prev_k = max(0, k - 1)
        if k < total_verts and cum[k] > cum[prev_k]:
            f1 = max(0.0, min(1.0, (e_mile - cum[prev_k]) / (cum[k] - cum[prev_k])))
            ex = full_coords[prev_k][0] + (full_coords[k][0] - full_coords[prev_k][0]) * f1
            ey = full_coords[prev_k][1] + (full_coords[k][1] - full_coords[prev_k][1]) * f1
            seg_coords.append((round(ex, 5), round(ey, 5)))
        else:
            seg_coords.append((round(full_coords[-1][0], 5), round(full_coords[-1][1], 5)))

        simplified = douglas_peucker_simplify(seg_coords, tolerance_deg=0.0006)
        segments.append(
            {
                "checkpoint_index": cp.point.index,
                "risk_level": cp.risk.level.value,
                "risk_label": cp.risk.level.label,
                "coordinates": [[c[0], c[1]] for c in simplified],
            }
        )
        v_idx = max(0, k - 1)

    return segments


def _select_route_cell_resolution(
    all_sampled_points: list[tuple[float, float]],
) -> tuple[float, set[tuple[float, float]]]:
    """Choose finest spatial grid cell keeping route cells within budget."""
    for cell_deg in CELL_LADDER:
        cells = {snap_to_cell(lat, lng, cell_deg) for lat, lng in all_sampled_points}
        if len(cells) <= MAX_ROUTE_CELL_BUDGET:
            return cell_deg, cells
    # Fallback coarsening only for extreme multi-thousand-mile multi-route trips
    cell_deg = 0.4
    cells = {snap_to_cell(lat, lng, cell_deg) for lat, lng in all_sampled_points}
    return cell_deg, cells


def analyze_trip(
    origin_lat: float,
    origin_lng: float,
    origin_label: str,
    dest_lat: float,
    dest_lng: float,
    dest_label: str,
    departure_utc: datetime,
    load_weight_lb: float,
    sample_interval_miles: int,
) -> dict[str, Any]:
    """Orchestrate routing, checkpoint sampling, weather risk, recommendation, and 0-48h heatmap."""
    t0 = time.monotonic()

    # Pre-check departure against 16-day forecast window before calling external APIs
    _validate_departure_and_horizon(departure_utc)

    routing_res = fetch_route_options(
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        dest_lat=dest_lat,
        dest_lng=dest_lng,
        target_count=3,
    )
    raw_routes: list[RawRouteOption] = routing_res.routes
    warnings = list(routing_res.warnings)

    # Sample checkpoints on full geometry for every route
    sampled_by_route = [
        sample_route_checkpoints(
            coords_lng_lat=r.coords_lng_lat,
            edge_distances_m=r.edge_distances_m,
            edge_durations_s=r.edge_durations_s,
            total_duration_s=r.duration_seconds,
            departure_utc=departure_utc,
            interval_miles=sample_interval_miles,
        )
        for r in raw_routes
    ]

    last_eta_utc = max(pts[-1].eta_utc for pts in sampled_by_route)
    horizon_end_utc = _validate_departure_and_horizon(departure_utc, last_eta_utc)

    # Route-first adaptive grid cell selection
    all_cp_lat_lng = [(pt.lat, pt.lng) for pts in sampled_by_route for pt in pts]
    cell_deg, route_cells = _select_route_cell_resolution(all_cp_lat_lng)
    if cell_deg > 0.1:
        warnings.append(
            f"Long corridor weather lookup snapped to ~{round(cell_deg * 69)} mi spatial cells to stay within free API quota."
        )

    # Simplify route polylines for map rendering & corridor buffer generation
    simplified_geoms = [
        douglas_peucker_simplify(r.coords_lng_lat, tolerance_deg=0.0005) for r in raw_routes
    ]

    # Spend remaining cell budget on off-route corridor heatmap points
    buffer_budget = max(20, min(110, MAX_UNIQUE_CELL_BUDGET - len(route_cells)))
    buffer_pts = build_corridor_buffer_points(
        simplified_geoms, max_points=buffer_budget, corridor_half_width_miles=40.0
    )
    buffer_cell_deg = max(cell_deg, 0.2)
    buffer_cells = {snap_to_cell(lat, lng, buffer_cell_deg) for lat, lng in buffer_pts}

    all_unique_cells = sorted(route_cells | buffer_cells)
    if len(all_unique_cells) > MAX_UNIQUE_CELL_BUDGET:
        extra_allowed = max(0, MAX_UNIQUE_CELL_BUDGET - len(route_cells))
        extra_cells = sorted(buffer_cells - route_cells)[:extra_allowed]
        all_unique_cells = sorted(route_cells | set(extra_cells))

    # Fetch hourly weather for all unique cells (cached per cell)
    forecasts = fetch_cell_forecasts(
        unique_cells=all_unique_cells,
        departure_utc=departure_utc,
        horizon_end_utc=horizon_end_utc,
    )

    # Evaluate checkpoints and risk summaries for each route
    evaluated_routes: list[EvaluatedRoute] = []
    segments_by_route_id: dict[str, list[dict[str, Any]]] = {}

    for raw_route, sampled_pts, simp_coords in zip(raw_routes, sampled_by_route, simplified_geoms):
        eval_cps: list[EvaluatedCheckpoint] = []
        for pt in sampled_pts:
            cell = snap_to_cell(pt.lat, pt.lng, cell_deg)
            fc = forecasts[cell]
            obs = lookup_weather_at_eta(fc, pt.eta_utc)
            risk = evaluate_checkpoint_risk(obs, load_weight_lb)
            eval_cps.append(EvaluatedCheckpoint(point=pt, weather=obs, risk=risk))

        summary = summarize_route_risk(eval_cps)
        segments_by_route_id[raw_route.id] = _slice_route_risk_segments(
            raw_route.coords_lng_lat, raw_route.edge_distances_m, eval_cps
        )

        evaluated_routes.append(
            EvaluatedRoute(
                id=raw_route.id,
                name=raw_route.name,
                via_label=raw_route.via_label,
                distance_miles=raw_route.distance_miles,
                duration_seconds=raw_route.duration_seconds,
                eta_utc=departure_utc + timedelta(seconds=raw_route.duration_seconds),
                geometry_coords=simp_coords,
                checkpoints=eval_cps,
                risk_summary=summary,
            )
        )

    ranked_routes = rank_routes(evaluated_routes)
    all_no_travel = all(r.risk_summary.no_travel_miles > 0.0 for r in ranked_routes)

    # Build compact 0..48h corridor heatmap field (server-scored risk 0..4 + raw wind/rain/snow)
    heatmap_points: list[dict[str, Any]] = []
    hour_timestamps = [
        (departure_utc + timedelta(hours=h)).isoformat() for h in range(HEATMAP_HOURS + 1)
    ]

    for cell in all_unique_cells:
        fc = forecasts[cell]
        risk_arr: list[int] = []
        wind_arr: list[float] = []
        rain_arr: list[float] = []
        snow_arr: list[float] = []

        for h in range(HEATMAP_HOURS + 1):
            t_utc = departure_utc + timedelta(hours=h)
            obs = lookup_weather_at_eta(fc, t_utc)
            r_eval = evaluate_checkpoint_risk(obs, load_weight_lb)
            risk_arr.append(r_eval.level.value)
            wind_arr.append(round(obs.wind_mph, 1))
            rain_arr.append(round(obs.rain_in_hr, 3))
            snow_arr.append(round(obs.snow_in_hr, 2))

        heatmap_points.append(
            {
                "lat": cell[0],
                "lng": cell[1],
                "risk": risk_arr,
                "wind": wind_arr,
                "rain": rain_arr,
                "snow": snow_arr,
            }
        )

    # Corridor bounding box padded by ~0.7 deg (~48 mi)
    all_lngs = [c[0] for geom in simplified_geoms for c in geom]
    all_lats = [c[1] for geom in simplified_geoms for c in geom]
    pad_lat = 0.7
    mean_lat = sum(all_lats) / len(all_lats)
    pad_lng = 0.7 / max(0.25, abs(math.cos(math.radians(mean_lat))))
    corridor_bbox = [
        round(min(all_lngs) - pad_lng, 4),
        round(min(all_lats) - pad_lat, 4),
        round(max(all_lngs) + pad_lng, 4),
        round(max(all_lats) + pad_lat, 4),
    ]

    routes_payload = []
    for r in ranked_routes:
        routes_payload.append(
            {
                "id": r.id,
                "name": r.name,
                "via_label": r.via_label,
                "rank": r.rank,
                "is_recommended": r.is_recommended,
                "status_label": r.status_label,
                "recommendation_reason": r.recommendation_reason,
                "distance_miles": r.distance_miles,
                "duration_seconds": r.duration_seconds,
                "eta_utc": r.eta_utc.isoformat(),
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(lng, 5), round(lat, 5)] for lng, lat in r.geometry_coords],
                },
                "risk_segments": segments_by_route_id[r.id],
                "risk_summary": {
                    "no_travel_miles": r.risk_summary.no_travel_miles,
                    "severe_miles": r.risk_summary.severe_miles,
                    "high_miles": r.risk_summary.high_miles,
                    "moderate_miles": r.risk_summary.moderate_miles,
                    "low_miles": r.risk_summary.low_miles,
                    "avg_risk_score": round(r.risk_summary.avg_risk_score, 2),
                    "max_risk_level": r.risk_summary.max_risk_level.value,
                    "max_risk_label": r.risk_summary.max_risk_level.label,
                    "load_escalated_count": r.risk_summary.load_escalated_count,
                    "gust_advisory_count": r.risk_summary.gust_advisory_count,
                },
                "checkpoints": [
                    {
                        "index": cp.point.index,
                        "mile_marker": cp.point.mile_marker,
                        "segment_miles": round(cp.point.segment_miles, 2),
                        "lat": cp.point.lat,
                        "lng": cp.point.lng,
                        "elapsed_seconds": cp.point.elapsed_seconds,
                        "eta_utc": cp.point.eta_utc.isoformat(),
                        "weather": {
                            "wind_mph": round(cp.weather.wind_mph, 2),
                            "wind_gusts_mph": (
                                round(cp.weather.wind_gusts_mph, 2)
                                if cp.weather.wind_gusts_mph is not None
                                else None
                            ),
                            "rain_in_hr": round(cp.weather.rain_in_hr, 4),
                            "snow_in_hr": round(cp.weather.snow_in_hr, 4),
                            "temp_f": (
                                round(cp.weather.temp_f, 1)
                                if cp.weather.temp_f is not None
                                else None
                            ),
                            "weather_code": cp.weather.weather_code,
                        },
                        "risk": {
                            "level": cp.risk.level.value,
                            "label": cp.risk.level.label,
                            "wind_level": cp.risk.wind_level.value,
                            "base_wind_level": cp.risk.base_wind_level.value,
                            "rain_level": cp.risk.rain_level.value,
                            "snow_level": cp.risk.snow_level.value,
                            "dominant_hazard": cp.risk.dominant_hazard,
                            "load_escalated": cp.risk.load_escalated,
                            "gust_advisory": cp.risk.gust_advisory,
                            "reason": cp.risk.reason,
                        },
                    }
                    for cp in r.checkpoints
                ],
            }
        )

    return {
        "trip": {
            "origin": {"lat": origin_lat, "lng": origin_lng, "label": origin_label},
            "destination": {"lat": dest_lat, "lng": dest_lng, "label": dest_label},
            "departure_utc": departure_utc.isoformat(),
            "load_weight_lb": load_weight_lb,
            "sample_interval_miles": sample_interval_miles,
            "all_no_travel": all_no_travel,
        },
        "routes": routes_payload,
        "heatmap": {
            "base_time_utc": departure_utc.isoformat(),
            "hours": list(range(HEATMAP_HOURS + 1)),
            "timestamps_utc": hour_timestamps,
            "bbox": corridor_bbox,
            "points": heatmap_points,
        },
        "meta": {
            "computed_ms": int(round((time.monotonic() - t0) * 1000)),
            "unique_weather_cells": len(all_unique_cells),
            "cell_resolution_deg": cell_deg,
            "warnings": warnings,
            "assumptions": {
                "eta_model": "Nonstop driving ETA (excludes rest, fuel, and HOS breaks).",
                "routing_profile": "Standard road routing via OSRM (not checked for truck height, bridge weight, or road restrictions).",
                "wind_metric": "Sustained 10m wind drives risk and load rules; gusts >= 55 mph are flagged as advisories.",
            },
        },
    }
