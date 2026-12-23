from datetime import datetime, timedelta, timezone

from routing.domain.recommendation import rank_routes, summarize_route_risk
from routing.domain.risk import evaluate_checkpoint_risk
from routing.domain.types import (
    EvaluatedCheckpoint,
    EvaluatedRoute,
    RiskLevel,
    SampledPoint,
    WeatherObservation,
)


def _make_route(
    route_id: str,
    name: str,
    segments: list[tuple[float, WeatherObservation]],
    duration_seconds: float,
    load_weight_lb: float = 20_000.0,
) -> EvaluatedRoute:
    dep = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    checkpoints: list[EvaluatedCheckpoint] = []
    mile = 0.0
    for idx, (seg_miles, obs) in enumerate(segments):
        pt = SampledPoint(
            index=idx,
            mile_marker=mile,
            segment_miles=seg_miles,
            segment_start_mile=mile,
            segment_end_mile=mile + seg_miles,
            lat=40.0,
            lng=-90.0,
            elapsed_seconds=idx * 600.0,
            eta_utc=dep + timedelta(seconds=idx * 600.0),
        )
        checkpoints.append(
            EvaluatedCheckpoint(
                point=pt,
                weather=obs,
                risk=evaluate_checkpoint_risk(obs, load_weight_lb),
            )
        )
        mile += seg_miles

    summary = summarize_route_risk(checkpoints)
    return EvaluatedRoute(
        id=route_id,
        name=name,
        via_label="",
        distance_miles=mile,
        duration_seconds=duration_seconds,
        eta_utc=dep + timedelta(seconds=duration_seconds),
        geometry_coords=[(-90.0, 40.0), (-89.0, 40.0)],
        checkpoints=checkpoints,
        risk_summary=summary,
    )


CLEAR = WeatherObservation(wind_mph=10, rain_in_hr=0.0, snow_in_hr=0.0)
MOD = WeatherObservation(wind_mph=28, rain_in_hr=0.0, snow_in_hr=0.0)
HIGH = WeatherObservation(wind_mph=38, rain_in_hr=0.0, snow_in_hr=0.0)
SEVERE = WeatherObservation(wind_mph=48, rain_in_hr=0.0, snow_in_hr=0.0)
NO_TRAVEL = WeatherObservation(wind_mph=58, rain_in_hr=0.0, snow_in_hr=0.0)


def test_no_travel_strictly_outranks_severe() -> None:
    r_notravel = _make_route("a", "Route A", [(10, NO_TRAVEL), (90, CLEAR)], duration_seconds=3600)
    r_severe = _make_route("b", "Route B", [(40, SEVERE), (60, CLEAR)], duration_seconds=5400)

    ranked = rank_routes([r_notravel, r_severe])
    assert ranked[0].id == "b"
    assert ranked[0].is_recommended is True
    assert ranked[1].status_label == "Not Recommended"


def test_all_routes_no_travel_never_marked_recommended() -> None:
    r1 = _make_route("a", "Route A", [(30, NO_TRAVEL), (70, CLEAR)], duration_seconds=3600)
    r2 = _make_route("b", "Route B", [(10, NO_TRAVEL), (90, CLEAR)], duration_seconds=4200)

    ranked = rank_routes([r1, r2])
    assert ranked[0].id == "b"
    assert ranked[0].is_recommended is False
    assert ranked[0].status_label == "Least Risky — Not Recommended"
    assert ranked[1].is_recommended is False


def test_severe_beats_high_beats_avg_risk_beats_travel_time() -> None:
    # 1. Severe miles tie-break
    r_more_severe = _make_route("s2", "More Severe", [(20, SEVERE), (80, CLEAR)], 3000)
    r_less_severe = _make_route("s1", "Less Severe", [(10, SEVERE), (50, HIGH), (40, CLEAR)], 5000)
    assert rank_routes([r_more_severe, r_less_severe])[0].id == "s1"

    # 2. High miles tie-break (same Severe = 0)
    r_more_high = _make_route("h2", "More High", [(25, HIGH), (75, CLEAR)], 3000)
    r_less_high = _make_route("h1", "Less High", [(10, HIGH), (90, MOD)], 5000)
    assert rank_routes([r_more_high, r_less_high])[0].id == "h1"

    # 3. Avg risk tie-break (same Severe = 0, High = 0)
    r_higher_avg = _make_route("m2", "More Mod", [(60, MOD), (40, CLEAR)], 3000)
    r_lower_avg = _make_route("m1", "Less Mod", [(20, MOD), (80, CLEAR)], 5000)
    assert rank_routes([r_higher_avg, r_lower_avg])[0].id == "m1"

    # 4. Travel time tie-break (float noise within 0.01 avg risk rounds equal)
    r_slower = _make_route("t2", "Slower", [(50.0, MOD), (50.0, CLEAR)], 4200)
    r_faster = _make_route("t1", "Faster", [(50.02, MOD), (49.98, CLEAR)], 3600)
    ranked = rank_routes([r_slower, r_faster])
    assert ranked[0].id == "t1"
    assert "faster" in ranked[0].recommendation_reason
