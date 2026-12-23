import math
import pytest

from routing.domain.risk import (
    classify_base_wind,
    classify_rain,
    classify_snow,
    classify_wind_with_load,
    evaluate_checkpoint_risk,
)
from routing.domain.types import RiskLevel, WeatherObservation


@pytest.mark.parametrize(
    ("wind", "expected"),
    [
        (0.0, RiskLevel.LOW),
        (24.99, RiskLevel.LOW),
        (25.0, RiskLevel.MODERATE),
        (34.0, RiskLevel.MODERATE),
        (34.99, RiskLevel.MODERATE),  # contiguous float boundary
        (35.0, RiskLevel.HIGH),
        (44.0, RiskLevel.HIGH),
        (44.99, RiskLevel.HIGH),  # contiguous float boundary
        (45.0, RiskLevel.SEVERE),
        (54.0, RiskLevel.SEVERE),
        (54.99, RiskLevel.SEVERE),  # contiguous float boundary
        (55.0, RiskLevel.NO_TRAVEL),
        (72.5, RiskLevel.NO_TRAVEL),
    ],
)
def test_base_wind_boundaries(wind: float, expected: RiskLevel) -> None:
    assert classify_base_wind(wind) == expected


@pytest.mark.parametrize(
    ("wind", "weight", "expected_level", "expected_escalated"),
    [
        # >=55 mph -> No Travel for any load (not load-escalated)
        (55.0, 0.0, RiskLevel.NO_TRAVEL, False),
        (55.0, 45_000.0, RiskLevel.NO_TRAVEL, False),
        # 45-54 mph + >30,000 lb -> No Travel
        (45.0, 30_000.0, RiskLevel.SEVERE, False),
        (45.0, 30_000.1, RiskLevel.NO_TRAVEL, True),
        (54.9, 30_001.0, RiskLevel.NO_TRAVEL, True),
        (54.9, 20_000.0, RiskLevel.SEVERE, False),
        # 35-44 mph + >40,000 lb -> Severe
        (35.0, 40_000.0, RiskLevel.HIGH, False),
        (35.0, 40_000.1, RiskLevel.SEVERE, True),
        (44.9, 45_000.0, RiskLevel.SEVERE, True),
        (44.9, 35_000.0, RiskLevel.HIGH, False),
        # Moderate wind unaffected even by heavy loads
        (34.9, 45_000.0, RiskLevel.MODERATE, False),
    ],
)
def test_wind_load_escalation_boundaries(
    wind: float,
    weight: float,
    expected_level: RiskLevel,
    expected_escalated: bool,
) -> None:
    level, _base, escalated = classify_wind_with_load(wind, weight)
    assert level == expected_level
    assert escalated is expected_escalated


@pytest.mark.parametrize(
    ("rain", "expected"),
    [
        (0.0, RiskLevel.LOW),
        (0.099, RiskLevel.LOW),
        (0.10, RiskLevel.MODERATE),
        (0.25, RiskLevel.MODERATE),
        (0.251, RiskLevel.HIGH),
        (0.50, RiskLevel.HIGH),
        (0.501, RiskLevel.SEVERE),
        (1.00, RiskLevel.SEVERE),
        (1.001, RiskLevel.NO_TRAVEL),
    ],
)
def test_rain_boundaries(rain: float, expected: RiskLevel) -> None:
    assert classify_rain(rain) == expected


@pytest.mark.parametrize(
    ("snow", "expected"),
    [
        (0.0, RiskLevel.LOW),
        (0.499, RiskLevel.LOW),
        (0.50, RiskLevel.MODERATE),
        (1.00, RiskLevel.MODERATE),
        (1.01, RiskLevel.HIGH),
        (2.00, RiskLevel.HIGH),
        (2.01, RiskLevel.SEVERE),
        (3.00, RiskLevel.SEVERE),
        (3.01, RiskLevel.NO_TRAVEL),
    ],
)
def test_snow_boundaries(snow: float, expected: RiskLevel) -> None:
    assert classify_snow(snow) == expected


def test_missing_or_nan_weather_raises_never_defaults_to_low() -> None:
    with pytest.raises(ValueError):
        classify_base_wind(None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        classify_rain(math.nan)
    with pytest.raises(ValueError):
        classify_snow(-0.5)


def test_composite_checkpoint_risk_and_gust_advisory() -> None:
    obs = WeatherObservation(
        wind_mph=38.0,
        wind_gusts_mph=58.0,
        rain_in_hr=0.15,
        snow_in_hr=0.0,
    )
    res = evaluate_checkpoint_risk(obs, load_weight_lb=42_000.0)
    assert res.level == RiskLevel.SEVERE
    assert res.base_wind_level == RiskLevel.HIGH
    assert res.wind_level == RiskLevel.SEVERE
    assert res.load_escalated is True
    assert res.gust_advisory is True
    assert res.dominant_hazard == "wind"
    assert "42,000 lb" in res.reason
    assert "gust advisory (58.0 mph)" in res.reason


def test_low_risk_with_gust_advisory_wording() -> None:
    obs = WeatherObservation(
        wind_mph=18.0,
        wind_gusts_mph=60.0,
        rain_in_hr=0.0,
        snow_in_hr=0.0,
    )
    res = evaluate_checkpoint_risk(obs, load_weight_lb=20_000.0)
    assert res.level == RiskLevel.LOW
    assert res.gust_advisory is True
    assert "Below all risk thresholds" in res.reason
    assert "60.0 mph" in res.reason
