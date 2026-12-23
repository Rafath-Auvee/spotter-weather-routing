from __future__ import annotations

import math

from routing.domain.types import CheckpointRisk, RiskLevel, WeatherObservation

GUST_ADVISORY_MPH = 55.0


def _validate_non_negative(value: float, name: str) -> float:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Missing or invalid weather measurement for {name}")
    val = float(value)
    if math.isnan(val) or math.isinf(val):
        raise ValueError(f"Non-finite weather measurement for {name}: {value}")
    if val < 0.0:
        if val > -1e-6:
            return 0.0
        raise ValueError(f"Negative weather measurement for {name}: {value}")
    return val


def classify_base_wind(wind_mph: float) -> RiskLevel:
    """Classify sustained wind speed (mph) before load weight rules."""
    w = _validate_non_negative(wind_mph, "wind_mph")
    if w >= 55.0:
        return RiskLevel.NO_TRAVEL
    if w >= 45.0:
        return RiskLevel.SEVERE
    if w >= 35.0:
        return RiskLevel.HIGH
    if w >= 25.0:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_wind_with_load(wind_mph: float, load_weight_lb: float) -> tuple[RiskLevel, RiskLevel, bool]:
    """Return (final_wind_level, base_wind_level, load_escalated).

    Load rules:
      - >=55 mph -> No Travel for any load
      - 45-54 mph (45 <= w < 55) + >30,000 lb -> No Travel
      - 35-44 mph (35 <= w < 45) + >40,000 lb -> Severe
    """
    w = _validate_non_negative(wind_mph, "wind_mph")
    weight = _validate_non_negative(load_weight_lb, "load_weight_lb")
    base = classify_base_wind(w)

    if base == RiskLevel.NO_TRAVEL:
        return RiskLevel.NO_TRAVEL, base, False

    if base == RiskLevel.SEVERE and weight > 30_000.0:
        return RiskLevel.NO_TRAVEL, base, True

    if base == RiskLevel.HIGH and weight > 40_000.0:
        return RiskLevel.SEVERE, base, True

    return base, base, False


def classify_rain(rain_in_hr: float) -> RiskLevel:
    """Classify rainfall rate (rain + showers, in/hr).

    Thresholds: <0.10 Low, 0.10-0.25 Moderate, >0.25-0.50 High, >0.50-1.00 Severe, >1.00 No Travel.
    """
    r = _validate_non_negative(rain_in_hr, "rain_in_hr")
    if r > 1.00:
        return RiskLevel.NO_TRAVEL
    if r > 0.50:
        return RiskLevel.SEVERE
    if r > 0.25:
        return RiskLevel.HIGH
    if r >= 0.10:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_snow(snow_in_hr: float) -> RiskLevel:
    """Classify snowfall rate (in/hr).

    Thresholds: <0.5 Low, 0.5-1.0 Moderate, >1.0-2.0 High, >2.0-3.0 Severe, >3.0 No Travel.
    """
    s = _validate_non_negative(snow_in_hr, "snow_in_hr")
    if s > 3.0:
        return RiskLevel.NO_TRAVEL
    if s > 2.0:
        return RiskLevel.SEVERE
    if s > 1.0:
        return RiskLevel.HIGH
    if s >= 0.5:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def evaluate_checkpoint_risk(weather: WeatherObservation, load_weight_lb: float) -> CheckpointRisk:
    """Compute composite checkpoint risk from raw weather observation and load weight."""
    wind_level, base_wind_level, load_escalated = classify_wind_with_load(
        weather.wind_mph, load_weight_lb
    )
    rain_level = classify_rain(weather.rain_in_hr)
    snow_level = classify_snow(weather.snow_in_hr)

    level = max(wind_level, rain_level, snow_level)

    gust_advisory = (
        weather.wind_gusts_mph is not None
        and not math.isnan(weather.wind_gusts_mph)
        and weather.wind_gusts_mph >= GUST_ADVISORY_MPH
    )

    if level == RiskLevel.LOW:
        dominant = "clear"
        reason = "Below all risk thresholds"
    else:
        drivers: list[tuple[str, RiskLevel]] = [
            ("wind", wind_level),
            ("snow", snow_level),
            ("rain", rain_level),
        ]
        # Prefer wind if tied (especially when load-escalated), then snow, then rain
        dominant = max(drivers, key=lambda item: (item[1].value, item[0] == "wind" and load_escalated))[0]
        parts: list[str] = []
        if wind_level == level:
            if load_escalated:
                parts.append(
                    f"Wind {weather.wind_mph:.1f} mph + {int(round(load_weight_lb)):,} lb load "
                    f"escalated {base_wind_level.label} to {wind_level.label}"
                )
            else:
                parts.append(f"Wind {weather.wind_mph:.1f} mph ({wind_level.label})")
        if snow_level == level:
            parts.append(f"Snow {weather.snow_in_hr:.2f} in/hr ({snow_level.label})")
        if rain_level == level:
            parts.append(f"Rain {weather.rain_in_hr:.2f} in/hr ({rain_level.label})")
        reason = "; ".join(parts)

    if gust_advisory and weather.wind_gusts_mph is not None:
        reason = f"{reason}; high wind gust advisory ({weather.wind_gusts_mph:.1f} mph)"

    return CheckpointRisk(
        level=level,
        wind_level=wind_level,
        base_wind_level=base_wind_level,
        rain_level=rain_level,
        snow_level=snow_level,
        dominant_hazard=dominant,
        load_escalated=load_escalated,
        gust_advisory=gust_advisory,
        reason=reason,
    )
