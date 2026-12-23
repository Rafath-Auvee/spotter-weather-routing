from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import Optional


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return _RISK_LABELS[self]


_RISK_LABELS: dict[RiskLevel, str] = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}


@dataclass(frozen=True)
class WeatherObservation:
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float
    wind_gusts_mph: Optional[float] = None
    temp_f: Optional[float] = None
    weather_code: Optional[int] = None


@dataclass(frozen=True)
class CheckpointRisk:
    level: RiskLevel
    wind_level: RiskLevel
    base_wind_level: RiskLevel
    rain_level: RiskLevel
    snow_level: RiskLevel
    dominant_hazard: str
    load_escalated: bool
    gust_advisory: bool
    reason: str


@dataclass(frozen=True)
class SampledPoint:
    index: int
    mile_marker: float
    segment_miles: float
    segment_start_mile: float
    segment_end_mile: float
    lat: float
    lng: float
    elapsed_seconds: float
    eta_utc: datetime


@dataclass(frozen=True)
class EvaluatedCheckpoint:
    point: SampledPoint
    weather: WeatherObservation
    risk: CheckpointRisk


@dataclass(frozen=True)
class RouteRiskSummary:
    no_travel_miles: float
    severe_miles: float
    high_miles: float
    moderate_miles: float
    low_miles: float
    avg_risk_score: float
    max_risk_level: RiskLevel
    load_escalated_count: int
    gust_advisory_count: int


@dataclass
class EvaluatedRoute:
    id: str
    name: str
    via_label: str
    distance_miles: float
    duration_seconds: float
    eta_utc: datetime
    geometry_coords: list[tuple[float, float]]  # (lng, lat)
    checkpoints: list[EvaluatedCheckpoint]
    risk_summary: RouteRiskSummary
    rank: int = 0
    is_recommended: bool = False
    status_label: str = ""
    recommendation_reason: str = ""
