from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Sequence

from routing.domain.types import SampledPoint

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344


def haversine_miles(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two WGS84 points in statute miles."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def bearing_degrees(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Initial forward azimuth from point 1 to point 2 in degrees [0, 360)."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_lam = math.radians(lng2 - lng1)
    y = math.sin(d_lam) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lam)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _angular_diff_deg(a: float, b: float) -> float:
    diff = abs(a - b) % 360.0
    return 360.0 - diff if diff > 180.0 else diff


def offset_point(lat: float, lng: float, bearing_deg: float, distance_miles: float) -> tuple[float, float]:
    """Move a point along an initial bearing by distance_miles on a sphere."""
    ang = distance_miles / EARTH_RADIUS_MILES
    brg = math.radians(bearing_deg)
    phi1 = math.radians(lat)
    lam1 = math.radians(lng)

    sin_phi2 = math.sin(phi1) * math.cos(ang) + math.cos(phi1) * math.sin(ang) * math.cos(brg)
    phi2 = math.asin(max(-1.0, min(1.0, sin_phi2)))
    y = math.sin(brg) * math.sin(ang) * math.cos(phi1)
    x = math.cos(ang) - math.sin(phi1) * math.sin(phi2)
    lam2 = lam1 + math.atan2(y, x)
    lng2 = ((math.degrees(lam2) + 540.0) % 360.0) - 180.0
    return math.degrees(phi2), lng2


def sample_route_checkpoints(
    coords_lng_lat: Sequence[tuple[float, float]],
    edge_distances_m: Sequence[float] | None,
    edge_durations_s: Sequence[float] | None,
    total_duration_s: float,
    departure_utc: datetime,
    interval_miles: int,
) -> list[SampledPoint]:
    """Sample route checkpoints at mile 0, every interval_miles, and final mile.

    Edge durations from OSRM annotations exclude turn penalties, so they are scaled
    proportionally to match total_duration_s. Segment weights use Voronoi half-distances
    so sum(segment_miles) == total_miles exactly.
    """
    if len(coords_lng_lat) < 2:
        raise ValueError("Route geometry must contain at least 2 coordinates")
    if interval_miles not in (10, 25, 50):
        raise ValueError(f"Unsupported sampling interval: {interval_miles}")

    num_edges = len(coords_lng_lat) - 1

    # Compute per-edge miles
    if edge_distances_m is not None and len(edge_distances_m) == num_edges:
        edge_miles = [max(0.0, float(d) / METERS_PER_MILE) for d in edge_distances_m]
    else:
        edge_miles = [
            haversine_miles(
                coords_lng_lat[i][1],
                coords_lng_lat[i][0],
                coords_lng_lat[i + 1][1],
                coords_lng_lat[i + 1][0],
            )
            for i in range(num_edges)
        ]

    total_miles = sum(edge_miles)
    if total_miles <= 0.0:
        raise ValueError("Route has zero distance")

    # Compute per-edge durations scaled to total_duration_s
    if edge_durations_s is not None and len(edge_durations_s) == num_edges:
        raw_durs = [max(0.0, float(t)) for t in edge_durations_s]
        raw_sum = sum(raw_durs)
        if raw_sum > 0.0 and total_duration_s > 0.0:
            scale = total_duration_s / raw_sum
            edge_durs = [t * scale for t in raw_durs]
        else:
            edge_durs = [(m / total_miles) * total_duration_s for m in edge_miles]
    else:
        edge_durs = [(m / total_miles) * total_duration_s for m in edge_miles]

    # Build target mile markers (avoid duplicate final checkpoint within 0.5 mi)
    targets: list[float] = [0.0]
    m = float(interval_miles)
    while m < total_miles - 0.5:
        targets.append(m)
        m += float(interval_miles)
    targets.append(total_miles)

    # Walk edges once (O(N + K)) to interpolate lat, lng, elapsed_seconds at each target mile
    raw_samples: list[tuple[float, float, float, float]] = []  # (mile, lat, lng, elapsed_s)
    cum_miles = 0.0
    cum_secs = 0.0
    edge_idx = 0

    for target_mile in targets:
        if target_mile <= 0.0:
            raw_samples.append((0.0, coords_lng_lat[0][1], coords_lng_lat[0][0], 0.0))
            continue
        if target_mile >= total_miles:
            raw_samples.append(
                (total_miles, coords_lng_lat[-1][1], coords_lng_lat[-1][0], float(total_duration_s))
            )
            continue

        while edge_idx < num_edges - 1 and cum_miles + edge_miles[edge_idx] < target_mile:
            cum_miles += edge_miles[edge_idx]
            cum_secs += edge_durs[edge_idx]
            edge_idx += 1

        seg_m = edge_miles[edge_idx]
        frac = (target_mile - cum_miles) / seg_m if seg_m > 0.0 else 0.0
        frac = max(0.0, min(1.0, frac))

        lng1, lat1 = coords_lng_lat[edge_idx]
        lng2, lat2 = coords_lng_lat[edge_idx + 1]
        lat = lat1 + (lat2 - lat1) * frac
        lng = lng1 + (lng2 - lng1) * frac
        elapsed = cum_secs + edge_durs[edge_idx] * frac
        raw_samples.append((target_mile, lat, lng, elapsed))

    # Compute Voronoi half-distance segment bounds so sum(segment_miles) == total_miles
    points: list[SampledPoint] = []
    n = len(raw_samples)
    for i, (mile_marker, lat, lng, elapsed) in enumerate(raw_samples):
        seg_start = 0.0 if i == 0 else (raw_samples[i - 1][0] + mile_marker) / 2.0
        seg_end = total_miles if i == n - 1 else (mile_marker + raw_samples[i + 1][0]) / 2.0
        points.append(
            SampledPoint(
                index=i,
                mile_marker=round(mile_marker, 2),
                segment_miles=seg_end - seg_start,
                segment_start_mile=round(seg_start, 2),
                segment_end_mile=round(seg_end, 2),
                lat=round(lat, 6),
                lng=round(lng, 6),
                elapsed_seconds=round(elapsed, 1),
                eta_utc=departure_utc + timedelta(seconds=elapsed),
            )
        )
    return points


def _point_to_segment_distance_deg(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    dx = bx - ax
    dy = by - ay
    if dx == 0.0 and dy == 0.0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def douglas_peucker_simplify(
    coords_lng_lat: Sequence[tuple[float, float]],
    tolerance_deg: float = 0.0005,
) -> list[tuple[float, float]]:
    """Iterative Douglas-Peucker polyline simplification (safe for 35k+ vertices)."""
    n = len(coords_lng_lat)
    if n <= 2:
        return list(coords_lng_lat)

    keep = [False] * n
    keep[0] = True
    keep[-1] = True
    stack: list[tuple[int, int]] = [(0, n - 1)]

    while stack:
        start, end = stack.pop()
        ax, ay = coords_lng_lat[start]
        bx, by = coords_lng_lat[end]
        max_dist = -1.0
        max_idx = start

        for i in range(start + 1, end):
            px, py = coords_lng_lat[i]
            d = _point_to_segment_distance_deg(px, py, ax, ay, bx, by)
            if d > max_dist:
                max_dist = d
                max_idx = i

        if max_dist > tolerance_deg and max_idx != start:
            keep[max_idx] = True
            stack.append((start, max_idx))
            stack.append((max_idx, end))

    return [coords_lng_lat[i] for i in range(n) if keep[i]]


def measure_retraced_miles(coords_lng_lat: Sequence[tuple[float, float]]) -> float:
    """Measure distance retraced in opposite direction along previously traversed road cells.

    Detects out-and-back spurs caused by via-points while ignoring minor ramp overlaps.
    """
    if len(coords_lng_lat) < 4:
        return 0.0

    # Grid cell size ~0.004 deg (~0.25 mi)
    cell_deg = 0.004
    visited_bearings: dict[tuple[int, int], list[float]] = {}
    retraced_miles = 0.0

    for i in range(len(coords_lng_lat) - 1):
        lng1, lat1 = coords_lng_lat[i]
        lng2, lat2 = coords_lng_lat[i + 1]
        seg_mi = haversine_miles(lat1, lng1, lat2, lng2)
        if seg_mi < 0.02:
            continue

        brg = bearing_degrees(lat1, lng1, lat2, lng2)
        mid_lat = (lat1 + lat2) / 2.0
        mid_lng = (lng1 + lng2) / 2.0
        cell = (int(math.floor(mid_lat / cell_deg)), int(math.floor(mid_lng / cell_deg)))

        # Check current cell and immediate neighbors for an earlier opposite-direction traversal
        is_retrace = False
        for d_lat in (-1, 0, 1):
            for d_lng in (-1, 0, 1):
                prev_list = visited_bearings.get((cell[0] + d_lat, cell[1] + d_lng))
                if prev_list and any(_angular_diff_deg(brg, prev) >= 150.0 for prev in prev_list):
                    is_retrace = True
                    break
            if is_retrace:
                break

        if is_retrace:
            retraced_miles += seg_mi

        visited_bearings.setdefault(cell, []).append(brg)

    return retraced_miles


def _sample_by_distance(
    coords_lng_lat: Sequence[tuple[float, float]], count: int
) -> list[tuple[float, float]]:
    """Sample `count` points evenly spaced by cumulative geodesic distance along a polyline."""
    n = len(coords_lng_lat)
    if n <= 2 or count <= 2:
        return list(coords_lng_lat)

    cum: list[float] = [0.0]
    for i in range(n - 1):
        d = haversine_miles(
            coords_lng_lat[i][1],
            coords_lng_lat[i][0],
            coords_lng_lat[i + 1][1],
            coords_lng_lat[i + 1][0],
        )
        cum.append(cum[-1] + d)

    total = cum[-1]
    if total <= 0.0:
        return [coords_lng_lat[0], coords_lng_lat[-1]]

    samples: list[tuple[float, float]] = []
    edge = 0
    for k in range(count):
        target = (k / float(count - 1)) * total
        while edge < n - 2 and cum[edge + 1] < target:
            edge += 1
        span = cum[edge + 1] - cum[edge]
        frac = max(0.0, min(1.0, (target - cum[edge]) / span)) if span > 0 else 0.0
        lng = coords_lng_lat[edge][0] + (coords_lng_lat[edge + 1][0] - coords_lng_lat[edge][0]) * frac
        lat = coords_lng_lat[edge][1] + (coords_lng_lat[edge + 1][1] - coords_lng_lat[edge][1]) * frac
        samples.append((lng, lat))
    return samples


def _point_to_segment_miles_sq(
    p_lng: float,
    p_lat: float,
    a_lng: float,
    a_lat: float,
    b_lng: float,
    b_lat: float,
    cos_lat: float,
) -> float:
    scale_x = 69.0 * cos_lat
    scale_y = 69.0
    px, py = p_lng * scale_x, p_lat * scale_y
    ax, ay = a_lng * scale_x, a_lat * scale_y
    bx, by = b_lng * scale_x, b_lat * scale_y
    dx, dy = bx - ax, by - ay
    len_sq = dx * dx + dy * dy
    if len_sq == 0.0:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
    cx, cy = ax + t * dx, ay + t * dy
    return (px - cx) ** 2 + (py - cy) ** 2


def routes_are_duplicates(
    coords_a: Sequence[tuple[float, float]],
    coords_b: Sequence[tuple[float, float]],
    direct_miles: float,
    overlap_threshold: float = 0.85,
) -> bool:
    """Return True if routes overlap significantly using distance-sampled point-to-segment math."""
    tol_mi = min(3.0, max(0.3, 0.05 * direct_miles))
    tol_sq = tol_mi * tol_mi
    pts_a = _sample_by_distance(coords_a, 50)
    simp_b = douglas_peucker_simplify(coords_b, tolerance_deg=0.002)
    if len(pts_a) < 2 or len(simp_b) < 2:
        return False

    # Exclude origin/destination endpoints (first/last 2 samples) which always overlap
    interior_a = pts_a[2:-2] if len(pts_a) > 6 else pts_a
    matched = 0
    for lng_a, lat_a in interior_a:
        cos_lat = max(0.2, math.cos(math.radians(lat_a)))
        for k in range(len(simp_b) - 1):
            d_sq = _point_to_segment_miles_sq(
                lng_a,
                lat_a,
                simp_b[k][0],
                simp_b[k][1],
                simp_b[k + 1][0],
                simp_b[k + 1][1],
                cos_lat,
            )
            if d_sq <= tol_sq:
                matched += 1
                break
    return (matched / len(interior_a)) >= overlap_threshold


def trim_leg_junction_spur(
    coords_lng_lat: Sequence[tuple[float, float]],
    edge_distances_m: Sequence[float],
    edge_durations_s: Sequence[float],
    leg1_edge_count: int,
    total_duration_s: float,
) -> tuple[list[tuple[float, float]], list[float], list[float], float, float]:
    """Trim an out-and-back spur around the junction of a 2-leg via-point route.

    Finds the earliest vertex in leg 1 that reappears in leg 2 (within ~0.0002 deg)
    and removes the loop between them, updating edge annotations and totals cleanly.
    """
    n_coords = len(coords_lng_lat)
    if (
        leg1_edge_count <= 0
        or leg1_edge_count >= n_coords - 1
        or len(edge_distances_m) != n_coords - 1
        or len(edge_durations_s) != n_coords - 1
    ):
        total_mi = sum(edge_distances_m) / METERS_PER_MILE if edge_distances_m else 0.0
        return (
            list(coords_lng_lat),
            list(edge_distances_m),
            list(edge_durations_s),
            total_mi,
            total_duration_s,
        )

    def _key(c: tuple[float, float]) -> tuple[int, int]:
        # ~0.0003 deg (~30 m) quantization matches opposing lanes on divided highways too
        return (int(round(c[0] / 0.0003)), int(round(c[1] / 0.0003)))

    # Map each quantized vertex in leg 2 to its latest occurrence index
    leg2_last: dict[tuple[int, int], int] = {}
    for j in range(leg1_edge_count, n_coords):
        leg2_last[_key(coords_lng_lat[j])] = j

    cut_start: int | None = None
    cut_end: int | None = None
    for i in range(0, leg1_edge_count):
        j = leg2_last.get(_key(coords_lng_lat[i]))
        if j is not None and j > i:
            cut_start = i
            cut_end = j
            break

    if cut_start is None or cut_end is None:
        total_mi = sum(edge_distances_m) / METERS_PER_MILE
        return (
            list(coords_lng_lat),
            list(edge_distances_m),
            list(edge_durations_s),
            total_mi,
            total_duration_s,
        )

    new_coords = list(coords_lng_lat[: cut_start + 1]) + list(coords_lng_lat[cut_end + 1 :])
    new_dists = list(edge_distances_m[:cut_start]) + list(edge_distances_m[cut_end:])
    new_durs = list(edge_durations_s[:cut_start]) + list(edge_durations_s[cut_end:])

    if len(new_coords) < 2 or not new_dists:
        total_mi = sum(edge_distances_m) / METERS_PER_MILE
        return (
            list(coords_lng_lat),
            list(edge_distances_m),
            list(edge_durations_s),
            total_mi,
            total_duration_s,
        )

    raw_dur_before = sum(edge_durations_s)
    raw_dur_after = sum(new_durs)
    if raw_dur_before > 0.0:
        new_total_dur = total_duration_s * (raw_dur_after / raw_dur_before)
    else:
        new_total_dur = total_duration_s
    new_total_mi = sum(new_dists) / METERS_PER_MILE
    return new_coords, new_dists, new_durs, new_total_mi, new_total_dur


def compute_perpendicular_via_candidates(
    origin_lat: float,
    origin_lng: float,
    dest_lat: float,
    dest_lng: float,
) -> list[tuple[float, float]]:
    """Generate ordered candidate (lat, lng) perpendicular via-points for fallback routing.

    Ordered so best candidates (midpoint ±15%, then 1/3 and 2/3 ±15%, then midpoint ±25%)
    are tried first within the 6-probe cap.
    """
    direct = haversine_miles(origin_lat, origin_lng, dest_lat, dest_lng)
    if direct < 15.0:
        return []

    brg = bearing_degrees(origin_lat, origin_lng, dest_lat, dest_lng)
    left_brg = (brg - 90.0) % 360.0
    right_brg = (brg + 90.0) % 360.0

    # Prioritized (along_fraction, offset_fraction, side_bearing)
    specs = [
        (0.50, 0.15, left_brg),
        (0.50, 0.15, right_brg),
        (0.35, 0.15, left_brg),
        (0.65, 0.15, right_brg),
        (0.50, 0.25, left_brg),
        (0.50, 0.25, right_brg),
    ]

    candidates: list[tuple[float, float]] = []
    for along_frac, offset_frac, perp_brg in specs:
        base_lat, base_lng = offset_point(origin_lat, origin_lng, brg, direct * along_frac)
        offset_dist = min(180.0, max(6.0, direct * offset_frac))
        cand_lat, cand_lng = offset_point(base_lat, base_lng, perp_brg, offset_dist)
        candidates.append((round(cand_lat, 5), round(cand_lng, 5)))
    return candidates


def build_corridor_buffer_points(
    route_geometries: Sequence[Sequence[tuple[float, float]]],
    max_points: int = 100,
    corridor_half_width_miles: float = 40.0,
) -> list[tuple[float, float]]:
    """Generate bounded, evenly spaced off-route corridor points for the weather heatmap.

    Spacing scales automatically with total corridor length so point count stays
    below max_points whether the trip is 80 miles or 2,800 miles.
    """
    if not route_geometries or max_points <= 0:
        return []

    # Compute total simplified length across routes
    route_lengths: list[float] = []
    for coords in route_geometries:
        length = 0.0
        for i in range(len(coords) - 1):
            length += haversine_miles(coords[i][1], coords[i][0], coords[i + 1][1], coords[i + 1][0])
        route_lengths.append(length)

    total_length = sum(route_lengths)
    if total_length <= 0.0:
        return []

    # Each cross-section creates 2 off-route points (-width, +width); route cells cover center
    target_sections = max(6, max_points // 2)
    spacing_mi = max(25.0, total_length / float(target_sections))
    min_sep_deg = max(0.15, (spacing_mi * 0.45) / 69.0)

    points: list[tuple[float, float]] = []
    seen_buckets: set[tuple[int, int]] = set()

    for coords in route_geometries:
        if len(coords) < 2:
            continue
        acc = spacing_mi * 0.5  # offset first section slightly from origin
        for i in range(len(coords) - 1):
            lng1, lat1 = coords[i]
            lng2, lat2 = coords[i + 1]
            seg = haversine_miles(lat1, lng1, lat2, lng2)
            if seg <= 0.0:
                continue
            acc += seg
            if acc < spacing_mi:
                continue
            acc = 0.0

            brg = bearing_degrees(lat1, lng1, lat2, lng2)
            mid_lat = (lat1 + lat2) / 2.0
            mid_lng = (lng1 + lng2) / 2.0
            for perp in ((brg - 90.0) % 360.0, (brg + 90.0) % 360.0):
                p_lat, p_lng = offset_point(mid_lat, mid_lng, perp, corridor_half_width_miles)
                bucket = (int(round(p_lat / min_sep_deg)), int(round(p_lng / min_sep_deg)))
                if bucket not in seen_buckets:
                    seen_buckets.add(bucket)
                    points.append((round(p_lat, 4), round(p_lng, 4)))
                    if len(points) >= max_points:
                        return points

    return points
