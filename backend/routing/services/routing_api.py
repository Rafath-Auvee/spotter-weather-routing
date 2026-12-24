from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx
from django.core.cache import cache

from routing.domain.geometry import (
    METERS_PER_MILE,
    compute_perpendicular_via_candidates,
    haversine_miles,
    measure_retraced_miles,
    routes_are_duplicates,
    trim_leg_junction_spur,
)
from routing.services.errors import RoutingServiceError

OSRM_BASE_URL = "https://router.project-osrm.org/route/v1/driving"
USER_AGENT = "SpotterWeatherRouting/1.0 (FullStackAssessment)"
ROUTE_CACHE_TTL_SECONDS = 3600

MAX_ENDPOINT_SNAP_MILES = 10.0
MAX_VIA_SNAP_MILES = 5.0
MAX_RETRACED_MILES = 2.0
MAX_DURATION_RATIO = 1.40
MAX_LONG_DETOUR_RATIO = 1.60
MAX_FALLBACK_PROBES = 6
MAX_FALLBACK_SECONDS = 20.0
MIN_REQUEST_SPACING_SECONDS = 0.65


@dataclass(frozen=True)
class RawRouteOption:
    id: str
    name: str
    via_label: str
    distance_miles: float
    duration_seconds: float
    coords_lng_lat: list[tuple[float, float]]
    edge_distances_m: list[float]
    edge_durations_s: list[float]


@dataclass(frozen=True)
class RoutingResult:
    routes: list[RawRouteOption]
    warnings: list[str]


def _extract_joined_legs(
    osrm_route: dict[str, Any],
) -> tuple[list[float], list[float], str, list[int]]:
    """Concatenate per-edge annotations across all legs (handles 2-leg via routes)."""
    edge_distances: list[float] = []
    edge_durations: list[float] = []
    summaries: list[str] = []
    leg_edge_counts: list[int] = []

    for leg in osrm_route.get("legs", []):
        ann = leg.get("annotation") or {}
        dists = [float(d) for d in ann.get("distance", [])]
        durs = [float(t) for t in ann.get("duration", [])]
        edge_distances.extend(dists)
        edge_durations.extend(durs)
        leg_edge_counts.append(len(dists))
        s = (leg.get("summary") or "").strip()
        if s and s not in summaries:
            summaries.append(s)

    via_label = " / ".join(summaries[:2]) if summaries else ""
    return edge_distances, edge_durations, via_label, leg_edge_counts


def _infer_corridor_label(
    coords: list[tuple[float, float]],
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    idx: int,
) -> str:
    """Assign a readable directional corridor name when OSRM omits road summaries."""
    mid = coords[len(coords) // 2]
    direct_mid_lat = (origin_lat + dest_lat) / 2.0
    direct_mid_lng = (origin_lng + dest_lng) / 2.0
    d_lat = mid[1] - direct_mid_lat
    d_lng = mid[0] - direct_mid_lng

    if abs(d_lat) < 0.08 and abs(d_lng) < 0.08:
        return "Direct corridor" if idx == 1 else "Central corridor"

    # For predominantly east-west trips, classify north/south; for north-south trips, east/west
    trip_d_lat = abs(dest_lat - origin_lat)
    trip_d_lng = abs(dest_lng - origin_lng)
    if trip_d_lng >= trip_d_lat:
        return "Northern corridor" if d_lat >= 0 else "Southern corridor"
    return "Eastern corridor" if d_lng >= 0 else "Western corridor"


def _parse_osrm_route(
    osrm_route: dict[str, Any], idx: int, trim_spur: bool = False
) -> RawRouteOption:
    geom = osrm_route.get("geometry") or {}
    raw_coords = geom.get("coordinates") or []
    coords = [(float(c[0]), float(c[1])) for c in raw_coords if len(c) >= 2]
    if len(coords) < 2:
        raise RoutingServiceError("Routing provider returned an empty route geometry.")

    edge_distances, edge_durations, via_label, leg_counts = _extract_joined_legs(osrm_route)
    distance_miles = float(osrm_route["distance"]) / METERS_PER_MILE
    duration_seconds = float(osrm_route["duration"])

    if trim_spur and len(leg_counts) == 2:
        coords, edge_distances, edge_durations, distance_miles, duration_seconds = (
            trim_leg_junction_spur(
                coords,
                edge_distances,
                edge_durations,
                leg1_edge_count=leg_counts[0],
                total_duration_s=duration_seconds,
            )
        )

    return RawRouteOption(
        id=f"route-{idx}",
        name=f"Route {idx}",
        via_label=via_label,
        distance_miles=round(distance_miles, 2),
        duration_seconds=round(duration_seconds, 1),
        coords_lng_lat=coords,
        edge_distances_m=edge_distances,
        edge_durations_s=edge_durations,
    )


def _waypoint_snap_miles(
    waypoint: dict[str, Any], req_lat: float, req_lng: float
) -> float:
    snap_mi = float(waypoint.get("distance", 0.0)) / METERS_PER_MILE
    loc = waypoint.get("location")
    if loc and len(loc) >= 2:
        snap_mi = max(snap_mi, haversine_miles(req_lat, req_lng, float(loc[1]), float(loc[0])))
    return snap_mi


def _osrm_request(
    client: httpx.Client,
    coord_pairs_lng_lat: list[tuple[float, float]],
    alternatives: int,
) -> dict[str, Any]:
    coord_str = ";".join(f"{lng:.6f},{lat:.6f}" for lng, lat in coord_pairs_lng_lat)
    url = f"{OSRM_BASE_URL}/{coord_str}"
    params = {
        "alternatives": str(alternatives) if alternatives > 0 else "false",
        "overview": "full",
        "geometries": "geojson",
        "annotations": "distance,duration",
        "steps": "false",
    }
    resp = client.get(url, params=params)
    try:
        data = resp.json()
    except ValueError as exc:
        raise RoutingServiceError("Routing provider returned an invalid response.", status_code=502) from exc

    code = data.get("code")
    if resp.status_code == 400 or code in ("NoRoute", "NoSegment", "InvalidQuery"):
        raise RoutingServiceError(
            "No drivable road route found between origin and destination.", status_code=400
        )
    if resp.status_code >= 400 or code != "Ok":
        raise RoutingServiceError("Routing service is temporarily unavailable.", status_code=502)
    return data


def fetch_route_options(
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
    target_count: int = 3,
) -> RoutingResult:
    """Fetch up to 3 distinct, quality-gated route options via OSRM + via-point fallback."""
    cache_key = (
        f"osrm:v1:{origin_lat:.3f},{origin_lng:.3f}->{dest_lat:.3f},{dest_lng:.3f}:{target_count}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    direct_miles = haversine_miles(origin_lat, origin_lng, dest_lat, dest_lng)
    if direct_miles < 1.0:
        raise RoutingServiceError("Origin and destination are too close to route.", status_code=400)

    accepted: list[RawRouteOption] = []
    warnings: list[str] = []

    try:
        with httpx.Client(timeout=18.0, headers={"User-Agent": USER_AGENT}) as client:
            last_req_ts = time.monotonic()
            primary_data = _osrm_request(
                client,
                [(origin_lng, origin_lat), (dest_lng, dest_lat)],
                alternatives=target_count,
            )

            # Reject endpoints snapped far away (e.g., separated by ocean like London -> New York)
            primary_wps = primary_data.get("waypoints") or []
            if len(primary_wps) >= 2:
                origin_snap = _waypoint_snap_miles(primary_wps[0], origin_lat, origin_lng)
                dest_snap = _waypoint_snap_miles(primary_wps[-1], dest_lat, dest_lng)
                if origin_snap > MAX_ENDPOINT_SNAP_MILES:
                    raise RoutingServiceError(
                        "No drivable road found near the selected origin (endpoint is disconnected from the road network).",
                        status_code=400,
                    )
                if dest_snap > MAX_ENDPOINT_SNAP_MILES:
                    raise RoutingServiceError(
                        "No drivable road found near the selected destination (endpoint is disconnected from the road network).",
                        status_code=400,
                    )

            raw_routes = primary_data.get("routes") or []
            if not raw_routes:
                raise RoutingServiceError("No drivable route found between origin and destination.", status_code=400)

            fastest_duration = min(float(r["duration"]) for r in raw_routes)

            for r in raw_routes:
                cand = _parse_osrm_route(r, len(accepted) + 1)
                if any(
                    routes_are_duplicates(cand.coords_lng_lat, ex.coords_lng_lat, direct_miles)
                    for ex in accepted
                ):
                    continue
                accepted.append(cand)
                if len(accepted) >= target_count:
                    break

            # Quality-gated perpendicular via-point fallback if OSRM returned fewer than target_count
            long_detour_pool: list[RawRouteOption] = []
            if len(accepted) < target_count:
                via_candidates = compute_perpendicular_via_candidates(
                    origin_lat, origin_lng, dest_lat, dest_lng
                )
                fallback_start = time.monotonic()
                probes = 0

                for via_lat, via_lng in via_candidates:
                    if len(accepted) >= target_count:
                        break
                    if probes >= MAX_FALLBACK_PROBES:
                        break
                    if (time.monotonic() - fallback_start) >= MAX_FALLBACK_SECONDS:
                        break

                    # Polite pacing (~1 req/s) without wasting time after slow responses
                    since_last = time.monotonic() - last_req_ts
                    if since_last < MIN_REQUEST_SPACING_SECONDS:
                        time.sleep(MIN_REQUEST_SPACING_SECONDS - since_last)

                    probes += 1
                    last_req_ts = time.monotonic()
                    try:
                        via_data = _osrm_request(
                            client,
                            [
                                (origin_lng, origin_lat),
                                (via_lng, via_lat),
                                (dest_lng, dest_lat),
                            ],
                            alternatives=0,
                        )
                    except (httpx.HTTPError, RoutingServiceError):
                        continue

                    # Gate 1: Reject via-point that snapped > 5 miles away (e.g., water/wilderness)
                    waypoints = via_data.get("waypoints") or []
                    if len(waypoints) >= 2:
                        snap_mi = _waypoint_snap_miles(waypoints[1], via_lat, via_lng)
                        if snap_mi > MAX_VIA_SNAP_MILES:
                            continue

                    via_routes = via_data.get("routes") or []
                    if not via_routes:
                        continue
                    # Trim any out-and-back spur at the leg1/leg2 junction before evaluating gates
                    cand = _parse_osrm_route(via_routes[0], len(accepted) + 1, trim_spur=True)

                    # Gate 2: No remaining out-and-back retraced spurs (> 2 mi)
                    if measure_retraced_miles(cand.coords_lng_lat) > MAX_RETRACED_MILES:
                        continue

                    # Gate 3: Must be distinct from already accepted routes
                    if any(
                        routes_are_duplicates(cand.coords_lng_lat, ex.coords_lng_lat, direct_miles)
                        for ex in accepted
                    ):
                        continue

                    # Gate 4: Reasonable detour duration (<= 1.4x fastest; keep <= 1.6x as backup)
                    if fastest_duration > 0 and cand.duration_seconds > fastest_duration * MAX_DURATION_RATIO:
                        if cand.duration_seconds <= fastest_duration * MAX_LONG_DETOUR_RATIO:
                            long_detour_pool.append(cand)
                        continue

                    accepted.append(cand)

            # If still fewer than target_count, fill from best clean long-detour candidates (<= 1.6x)
            if len(accepted) < target_count and long_detour_pool:
                long_detour_pool.sort(key=lambda r: r.duration_seconds)
                for cand in long_detour_pool:
                    if len(accepted) >= target_count:
                        break
                    if any(
                        routes_are_duplicates(cand.coords_lng_lat, ex.coords_lng_lat, direct_miles)
                        for ex in accepted
                    ):
                        continue
                    accepted.append(
                        RawRouteOption(
                            id=cand.id,
                            name=cand.name,
                            via_label=f"{cand.via_label} (Long detour)" if cand.via_label else "Long detour",
                            distance_miles=cand.distance_miles,
                            duration_seconds=cand.duration_seconds,
                            coords_lng_lat=cand.coords_lng_lat,
                            edge_distances_m=cand.edge_distances_m,
                            edge_durations_s=cand.edge_durations_s,
                        )
                    )

    except RoutingServiceError:
        raise
    except httpx.TimeoutException as exc:
        raise RoutingServiceError("Routing server timed out. Please retry.", status_code=504) from exc
    except httpx.HTTPError as exc:
        raise RoutingServiceError("Routing service is temporarily unavailable.", status_code=502) from exc

    if len(accepted) < target_count:
        warnings.append(
            f"Only {len(accepted)} distinct highway route(s) are available for this corridor."
        )

    # Re-index clean route IDs/names after filtering
    final_routes = [
        RawRouteOption(
            id=f"route-{i}",
            name=f"Route {i}",
            via_label=r.via_label
            or _infer_corridor_label(r.coords_lng_lat, origin_lat, origin_lng, dest_lat, dest_lng, i),
            distance_miles=r.distance_miles,
            duration_seconds=r.duration_seconds,
            coords_lng_lat=r.coords_lng_lat,
            edge_distances_m=r.edge_distances_m,
            edge_durations_s=r.edge_durations_s,
        )
        for i, r in enumerate(accepted, start=1)
    ]

    result = RoutingResult(routes=final_routes, warnings=warnings)
    cache.set(cache_key, result, timeout=ROUTE_CACHE_TTL_SECONDS)
    return result
