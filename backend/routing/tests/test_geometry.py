from datetime import datetime, timedelta, timezone

from routing.domain.geometry import (
    METERS_PER_MILE,
    build_corridor_buffer_points,
    douglas_peucker_simplify,
    haversine_miles,
    measure_retraced_miles,
    routes_are_duplicates,
    sample_route_checkpoints,
    trim_leg_junction_spur,
)


def test_checkpoint_sampling_exact_sum_and_eta_scaling() -> None:
    # Straight eastbound polyline ~100 miles long in 10 equal edges of 10 miles
    # At lat=40, 1 deg lng ~= 53.0 miles
    coords = [(-100.0 + i * (10.0 / 53.0), 40.0) for i in range(11)]
    edge_dists_m = [10.0 * METERS_PER_MILE] * 10
    # Raw edge durations sum to 5000s, but total route duration (with turn penalties) is 6000s
    edge_durs_s = [500.0] * 10
    dep = datetime(2026, 12, 24, 14, 0, tzinfo=timezone.utc)

    pts = sample_route_checkpoints(
        coords_lng_lat=coords,
        edge_distances_m=edge_dists_m,
        edge_durations_s=edge_durs_s,
        total_duration_s=6000.0,
        departure_utc=dep,
        interval_miles=25,
    )

    # Exact 100 mi / 25 mi -> mile markers 0, 25, 50, 75, 100 (no duplicate final checkpoint!)
    assert [p.mile_marker for p in pts] == [0.0, 25.0, 50.0, 75.0, 100.0]
    assert abs(sum(p.segment_miles for p in pts) - 100.0) < 1e-6
    assert pts[0].eta_utc == dep
    assert pts[2].eta_utc == dep + timedelta(seconds=3000.0)
    assert pts[-1].eta_utc == dep + timedelta(seconds=6000.0)


def test_checkpoint_sampling_avoids_near_duplicate_destination() -> None:
    coords = [(-100.0, 40.0), (-99.0, 40.0)]
    edge_dists_m = [50.2 * METERS_PER_MILE]
    dep = datetime(2026, 12, 24, 14, 0, tzinfo=timezone.utc)

    pts = sample_route_checkpoints(
        coords_lng_lat=coords,
        edge_distances_m=edge_dists_m,
        edge_durations_s=[3000.0],
        total_duration_s=3000.0,
        departure_utc=dep,
        interval_miles=25,
    )
    # 50.2 is within 0.5 mi of 50.0, so 50.0 is omitted and destination 50.2 is kept once
    assert [p.mile_marker for p in pts] == [0.0, 25.0, 50.2]
    assert abs(sum(p.segment_miles for p in pts) - 50.2) < 1e-6


def test_measure_retraced_miles_catches_out_and_back_spur() -> None:
    # Go north 10 mi, then immediately retrace south 10 mi, then go east 10 mi
    spur_route = [
        (-90.0, 40.0),
        (-90.0, 40.05),
        (-90.0, 40.10),
        (-90.0, 40.15),
        (-90.0, 40.10),
        (-90.0, 40.05),
        (-90.0, 40.0),
        (-89.8, 40.0),
    ]
    assert measure_retraced_miles(spur_route) > 5.0

    # Normal straight route has ~0 retraced miles
    clean_route = [(-90.0 + i * 0.1, 40.0) for i in range(10)]
    assert measure_retraced_miles(clean_route) == 0.0


def test_douglas_peucker_handles_large_polyline_iteratively() -> None:
    # 5,000 collinear points should simplify to 2 points without recursion issues
    coords = [(-100.0 + i * 0.001, 40.0) for i in range(5000)]
    simplified = douglas_peucker_simplify(coords, tolerance_deg=0.0005)
    assert len(simplified) == 2
    assert simplified[0] == coords[0]
    assert simplified[-1] == coords[-1]


def test_short_trip_parallel_highways_not_false_duplicates() -> None:
    # 60-mile trip; parallel corridor 4 miles east should NOT be flagged duplicate
    route_a = [(-87.6, 41.8 + i * 0.05) for i in range(20)]
    route_b = [(-87.52, 41.8 + i * 0.05) for i in range(20)]  # ~4.1 miles east
    direct = haversine_miles(41.8, -87.6, 42.75, -87.6)
    assert routes_are_duplicates(route_a, route_b, direct_miles=direct) is False
    assert routes_are_duplicates(route_a, route_a, direct_miles=direct) is True


def test_corridor_buffer_points_stay_bounded_even_for_cross_country() -> None:
    # 3 cross-country routes ~2800 miles each
    routes = [
        [(-120.0 + i * 0.5, 40.0 + offset) for i in range(90)]
        for offset in (-1.0, 0.0, 1.0)
    ]
    pts = build_corridor_buffer_points(routes, max_points=100)
    assert 20 <= len(pts) <= 100


def test_long_cross_country_route_is_duplicate_of_itself() -> None:
    # 2,800-mile NY -> LA synthetic polyline (~500 vertices)
    ny_la = [(-74.0 - i * (44.2 / 500.0), 40.7 - i * (6.6 / 500.0)) for i in range(501)]
    direct = haversine_miles(40.7, -74.0, 34.1, -118.2)
    assert routes_are_duplicates(ny_la, ny_la, direct_miles=direct) is True


def test_trim_leg_junction_spur_removes_out_and_back_loop() -> None:
    # Leg 1: A -> B -> Spur1 -> ViaPin (3 edges)
    # Leg 2: ViaPin -> Spur1 -> B -> C (3 edges)
    coords = [
        (-120.0, 46.0),  # 0: A
        (-119.0, 46.0),  # 1: B (spur entry)
        (-119.0, 46.3),  # 2: Spur1
        (-119.0, 46.5),  # 3: ViaPin (join_idx=3)
        (-119.0, 46.3),  # 4: Spur1
        (-119.0, 46.0),  # 5: B (spur exit)
        (-118.0, 46.0),  # 6: C
    ]
    edge_dists = [50.0 * METERS_PER_MILE, 20.0 * METERS_PER_MILE, 15.0 * METERS_PER_MILE,
                  15.0 * METERS_PER_MILE, 20.0 * METERS_PER_MILE, 50.0 * METERS_PER_MILE]
    edge_durs = [3000.0, 1200.0, 900.0, 900.0, 1200.0, 3000.0]

    new_c, new_d, new_t, total_mi, total_dur = trim_leg_junction_spur(
        coords, edge_dists, edge_durs, leg1_edge_count=3, total_duration_s=10200.0
    )
    assert new_c == [(-120.0, 46.0), (-119.0, 46.0), (-118.0, 46.0)]
    assert len(new_d) == 2
    assert len(new_t) == 2
    assert abs(total_mi - 100.0) < 1e-6
    assert abs(total_dur - 6000.0) < 1e-6
