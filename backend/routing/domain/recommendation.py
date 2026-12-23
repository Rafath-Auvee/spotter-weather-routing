from __future__ import annotations

from routing.domain.types import (
    EvaluatedCheckpoint,
    EvaluatedRoute,
    RiskLevel,
    RouteRiskSummary,
)


def summarize_route_risk(checkpoints: list[EvaluatedCheckpoint]) -> RouteRiskSummary:
    """Aggregate checkpoint risk into mileage buckets and distance-weighted average score."""
    if not checkpoints:
        raise ValueError("Cannot summarize risk for a route with zero checkpoints")

    miles_by_level: dict[RiskLevel, float] = {level: 0.0 for level in RiskLevel}
    weighted_score_sum = 0.0
    total_miles = 0.0
    max_level = RiskLevel.LOW
    load_escalated_count = 0
    gust_advisory_count = 0

    for cp in checkpoints:
        seg = cp.point.segment_miles
        lvl = cp.risk.level
        miles_by_level[lvl] += seg
        weighted_score_sum += lvl.value * seg
        total_miles += seg
        if lvl > max_level:
            max_level = lvl
        if cp.risk.load_escalated:
            load_escalated_count += 1
        if cp.risk.gust_advisory:
            gust_advisory_count += 1

    avg_score = (weighted_score_sum / total_miles) if total_miles > 0.0 else 0.0

    return RouteRiskSummary(
        no_travel_miles=round(miles_by_level[RiskLevel.NO_TRAVEL], 2),
        severe_miles=round(miles_by_level[RiskLevel.SEVERE], 2),
        high_miles=round(miles_by_level[RiskLevel.HIGH], 2),
        moderate_miles=round(miles_by_level[RiskLevel.MODERATE], 2),
        low_miles=round(miles_by_level[RiskLevel.LOW], 2),
        avg_risk_score=round(avg_score, 4),
        max_risk_level=max_level,
        load_escalated_count=load_escalated_count,
        gust_advisory_count=gust_advisory_count,
    )


def route_sort_key(route: EvaluatedRoute) -> tuple[float, float, float, float, int]:
    """Lexicographic safety-first ranking key.

    Priority:
      0. Fewest No Travel miles (safety invariant above Severe)
      1. Fewest Severe miles
      2. Fewest High miles
      3. Lowest distance-weighted average risk
      4. Shortest travel time (seconds)

    Miles are rounded to 0.1 mi and average risk to 0.01 so float noise does not
    prevent lower-tier criteria (such as travel time) from breaking ties.
    """
    s = route.risk_summary
    return (
        round(s.no_travel_miles, 1),
        round(s.severe_miles, 1),
        round(s.high_miles, 1),
        round(s.avg_risk_score, 2),
        int(round(route.duration_seconds)),
    )


def _format_minutes(delta_seconds: float) -> str:
    mins = max(1, int(round(abs(delta_seconds) / 60.0)))
    if mins >= 60:
        hrs, rem = divmod(mins, 60)
        return f"{hrs}h {rem}m" if rem else f"{hrs}h"
    return f"{mins} min"


def _describe_advantage(winner: EvaluatedRoute, other: EvaluatedRoute) -> str:
    w_key = route_sort_key(winner)
    o_key = route_sort_key(other)
    if w_key[0] < o_key[0]:
        return f"{w_key[0]:.1f} No Travel mi vs {o_key[0]:.1f} on {other.name}"
    if w_key[1] < o_key[1]:
        return f"{w_key[1]:.1f} Severe mi vs {o_key[1]:.1f} on {other.name}"
    if w_key[2] < o_key[2]:
        return f"{w_key[2]:.1f} High mi vs {o_key[2]:.1f} on {other.name}"
    if w_key[3] < o_key[3]:
        return f"lower average risk ({w_key[3]:.2f} vs {o_key[3]:.2f} on {other.name})"
    if w_key[4] < o_key[4]:
        return f"{_format_minutes(other.duration_seconds - winner.duration_seconds)} faster than {other.name}"
    return f"tied with {other.name} on safety and travel time"


def _describe_deficit(best: EvaluatedRoute, other: EvaluatedRoute) -> str:
    w_key = route_sort_key(best)
    o_key = route_sort_key(other)
    if w_key[0] < o_key[0]:
        return f"{o_key[0]:.1f} No Travel mi vs {w_key[0]:.1f} on {best.name}"
    if w_key[1] < o_key[1]:
        return f"{o_key[1]:.1f} Severe mi vs {w_key[1]:.1f} on {best.name}"
    if w_key[2] < o_key[2]:
        return f"{o_key[2]:.1f} High mi vs {w_key[2]:.1f} on {best.name}"
    if w_key[3] < o_key[3]:
        return f"higher average risk ({o_key[3]:.2f} vs {w_key[3]:.2f})"
    if w_key[4] < o_key[4]:
        return f"{_format_minutes(other.duration_seconds - best.duration_seconds)} slower"
    return "tied on safety and travel time"


def rank_routes(routes: list[EvaluatedRoute]) -> list[EvaluatedRoute]:
    """Sort routes by safety/time priority and annotate rank, status, and rationale."""
    if not routes:
        return []

    ordered = sorted(routes, key=route_sort_key)
    all_no_travel = all(r.risk_summary.no_travel_miles > 0.0 for r in ordered)
    best = ordered[0]

    for idx, route in enumerate(ordered, start=1):
        route.rank = idx
        has_no_travel = route.risk_summary.no_travel_miles > 0.0
        has_severe = route.risk_summary.severe_miles > 0.0

        if idx == 1:
            if all_no_travel:
                route.is_recommended = False
                route.status_label = "Least Risky — Not Recommended"
                route.recommendation_reason = (
                    f"All routes encounter No Travel conditions; delay departure "
                    f"(least exposure: {route.risk_summary.no_travel_miles:.1f} No Travel mi)."
                )
            else:
                route.is_recommended = True
                route.status_label = (
                    "Recommended — Use Caution" if has_severe else "Recommended"
                )
                caution_prefix = (
                    f"Use caution ({route.risk_summary.severe_miles:.1f} Severe mi). "
                    if has_severe
                    else ""
                )
                if len(ordered) > 1:
                    adv = _describe_advantage(best, ordered[1])
                    route.recommendation_reason = f"{caution_prefix}Safest overall: {adv}."
                else:
                    route.recommendation_reason = (
                        f"{caution_prefix}Only viable route available for this corridor."
                    )
        else:
            route.is_recommended = False
            route.status_label = "Not Recommended" if has_no_travel else "Alternative"
            deficit = _describe_deficit(best, route)
            route.recommendation_reason = f"Ranked behind {best.name}: {deficit}."

    return ordered
