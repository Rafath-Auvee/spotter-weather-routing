from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from django.core.cache import cache

from routing.domain.types import WeatherObservation
from routing.services.errors import WeatherRateLimitError, WeatherServiceError

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
USER_AGENT = "SpotterWeatherRouting/1.0 (FullStackAssessment)"
WEATHER_CACHE_TTL_SECONDS = 1800  # 30 minutes
MAX_FORECAST_DAYS = 16
BATCH_SIZE = 50
MAX_WORKERS = 4

EXPECTED_HOURLY_UNITS = {
    "wind_speed_10m": "mp/h",
    "rain": "inch",
    "showers": "inch",
    "snowfall": "inch",
}


@dataclass(frozen=True)
class CellForecast:
    lat: float
    lng: float
    # Maps UTC hour epoch (int seconds, divisible by 3600) -> index in arrays
    hour_index: dict[int, int]
    wind_mph: list[float | None]
    wind_gusts_mph: list[float | None]
    rain_in_hr: list[float | None]
    showers_in_hr: list[float | None]
    snow_in_hr: list[float | None]
    temp_f: list[float | None]
    weather_code: list[int | None]


def snap_to_cell(lat: float, lng: float, cell_deg: float) -> tuple[float, float]:
    """Snap a coordinate to the nearest spatial grid cell center."""
    return (
        round(round(lat / cell_deg) * cell_deg, 4),
        round(round(lng / cell_deg) * cell_deg, 4),
    )


def _floor_hour_utc(dt: datetime) -> datetime:
    utc = dt.astimezone(timezone.utc)
    return utc.replace(minute=0, second=0, microsecond=0)


def _ceil_hour_utc(dt: datetime) -> datetime:
    floor = _floor_hour_utc(dt)
    if dt.astimezone(timezone.utc) == floor:
        return floor
    return floor + timedelta(hours=1)


def _parse_iso_hour_epoch(ts_str: str) -> int:
    # Open-Meteo returns "YYYY-MM-DDTHH:MM" when timezone=UTC
    dt = datetime.fromisoformat(ts_str).replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def assert_open_meteo_units(payload_item: dict[str, Any]) -> None:
    """Assert Open-Meteo returned expected mph and inch units (never silently mis-scale)."""
    units = payload_item.get("hourly_units") or {}
    for field, expected in EXPECTED_HOURLY_UNITS.items():
        actual = units.get(field)
        if actual != expected:
            raise WeatherServiceError(
                f"Unexpected Open-Meteo unit for {field}: expected '{expected}', got '{actual}'"
            )


def _parse_cell_payload(item: dict[str, Any], cell_lat: float, cell_lng: float) -> CellForecast:
    assert_open_meteo_units(item)
    hourly = item.get("hourly") or {}
    times = hourly.get("time") or []
    if not times:
        raise WeatherServiceError("Open-Meteo returned empty hourly timeline")

    hour_index = {_parse_iso_hour_epoch(t): i for i, t in enumerate(times)}
    return CellForecast(
        lat=cell_lat,
        lng=cell_lng,
        hour_index=hour_index,
        wind_mph=hourly.get("wind_speed_10m") or [],
        wind_gusts_mph=hourly.get("wind_gusts_10m") or [],
        rain_in_hr=hourly.get("rain") or [],
        showers_in_hr=hourly.get("showers") or [],
        snow_in_hr=hourly.get("snowfall") or [],
        temp_f=hourly.get("temperature_2m") or [],
        weather_code=hourly.get("weather_code") or [],
    )


def _fetch_open_meteo_batch(
    cells: list[tuple[float, float]],
    start_date: str,
    end_date: str,
) -> tuple[list[CellForecast], int | None]:
    """Fetch a batch of up to 50 cells with one retry on transient/429 failures."""
    params = {
        "latitude": ",".join(f"{lat:.4f}" for lat, _ in cells),
        "longitude": ",".join(f"{lng:.4f}" for _, lng in cells),
        "hourly": "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall,temperature_2m,weather_code",
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "temperature_unit": "fahrenheit",
        "timezone": "UTC",
        "start_date": start_date,
        "end_date": end_date,
    }

    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
                resp = client.get(OPEN_METEO_URL, params=params)

            if resp.status_code == 429:
                if attempt == 0:
                    time.sleep(1.5)
                    continue
                raise WeatherRateLimitError(
                    "Weather API rate limit reached (Open-Meteo 600/min cap). Please try again in ~60 seconds."
                )
            resp.raise_for_status()
            data = resp.json()

            remaining_hdr = resp.headers.get("X-RateLimit-Remaining")
            remaining = int(remaining_hdr) if remaining_hdr and remaining_hdr.isdigit() else None

            items = data if isinstance(data, list) else [data]
            if len(items) != len(cells):
                raise WeatherServiceError(
                    f"Open-Meteo batch size mismatch: requested {len(cells)}, got {len(items)}"
                )

            parsed = [
                _parse_cell_payload(item, cell_lat, cell_lng)
                for item, (cell_lat, cell_lng) in zip(items, cells)
            ]
            return parsed, remaining

        except WeatherRateLimitError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(1.0)
                continue
            raise WeatherServiceError(f"Weather forecast fetch failed: {exc}") from exc

    raise WeatherServiceError(f"Weather forecast fetch failed: {last_exc}")


def compute_fixed_cache_window(
    departure_utc: datetime,
    horizon_end_utc: datetime,
) -> tuple[str, str]:
    """Use a fixed date window (>= 3 days) so overlapping trips hit the per-cell cache."""
    # Align start to UTC date of (departure - 1h) so ceiling/floor hours always exist
    start_dt = (departure_utc - timedelta(hours=1)).astimezone(timezone.utc)
    min_end_dt = departure_utc + timedelta(hours=72)
    end_dt = max(min_end_dt, horizon_end_utc + timedelta(hours=1)).astimezone(timezone.utc)

    # Clamp window end to Open-Meteo's 16-day forecast limit (today + 15 days inclusive)
    max_date = (datetime.now(timezone.utc) + timedelta(days=MAX_FORECAST_DAYS - 1)).date()
    end_date = min(end_dt.date(), max_date)
    return start_dt.date().isoformat(), end_date.isoformat()


def fetch_cell_forecasts(
    unique_cells: list[tuple[float, float]],
    departure_utc: datetime,
    horizon_end_utc: datetime,
) -> dict[tuple[float, float], CellForecast]:
    """Fetch hourly forecasts for unique grid cells with per-cell fixed-window caching."""
    start_date, end_date = compute_fixed_cache_window(departure_utc, horizon_end_utc)

    results: dict[tuple[float, float], CellForecast] = {}
    missing: list[tuple[float, float]] = []

    for cell in unique_cells:
        key = f"wx:v1:{cell[0]:.4f}:{cell[1]:.4f}:{start_date}:{end_date}"
        cached = cache.get(key)
        if cached is not None:
            results[cell] = cached
        else:
            missing.append(cell)

    if not missing:
        return results

    batches = [missing[i : i + BATCH_SIZE] for i in range(0, len(missing), BATCH_SIZE)]

    def _run_batch(batch: list[tuple[float, float]]) -> tuple[list[CellForecast], int | None]:
        return _fetch_open_meteo_batch(batch, start_date, end_date)

    # Fetch first batch first to check X-RateLimit-Remaining before fanning out
    first_parsed, remaining = _run_batch(batches[0])
    for fc in first_parsed:
        cell_key = (fc.lat, fc.lng)
        results[cell_key] = fc
        cache.set(
            f"wx:v1:{fc.lat:.4f}:{fc.lng:.4f}:{start_date}:{end_date}",
            fc,
            timeout=WEATHER_CACHE_TTL_SECONDS,
        )

    remaining_batches = batches[1:]
    if remaining_batches:
        remaining_cells = sum(len(b) for b in remaining_batches)
        if remaining is not None and remaining < remaining_cells:
            raise WeatherRateLimitError(
                f"Weather API quota is temporarily low ({remaining} cells remaining vs {remaining_cells} needed). "
                "Please try again in ~60 seconds."
            )

        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(remaining_batches))) as pool:
            for batch_parsed, _ in pool.map(_run_batch, remaining_batches):
                for fc in batch_parsed:
                    cell_key = (fc.lat, fc.lng)
                    results[cell_key] = fc
                    cache.set(
                        f"wx:v1:{fc.lat:.4f}:{fc.lng:.4f}:{start_date}:{end_date}",
                        fc,
                        timeout=WEATHER_CACHE_TTL_SECONDS,
                    )

    return results


def _get_required_val(arr: list[float | None], idx: int, name: str) -> float:
    if idx < 0 or idx >= len(arr):
        raise WeatherServiceError(f"Forecast index out of range for {name}")
    val = arr[idx]
    if val is None or (isinstance(val, float) and math.isnan(val)):
        raise WeatherServiceError(f"Missing weather forecast value for {name} (cannot default to Low)")
    return float(val)


def _get_optional_val(arr: list[Any], idx: int) -> Any:
    if idx < 0 or idx >= len(arr):
        return None
    return arr[idx]


def lookup_weather_at_eta(forecast: CellForecast, eta_utc: datetime) -> WeatherObservation:
    """Extract weather at exact ETA using variable-specific time alignment.

    - Wind & temperature (instantaneous): linear interpolation between floor and ceil hour.
    - Rain, showers, snowfall (preceding-hour accumulation in Open-Meteo): ceiling hour.
    - Rain total = rain + showers.
    """
    utc = eta_utc.astimezone(timezone.utc)
    floor_dt = _floor_hour_utc(utc)
    ceil_dt = _ceil_hour_utc(utc)

    floor_epoch = int(floor_dt.timestamp())
    ceil_epoch = int(ceil_dt.timestamp())

    if floor_epoch not in forecast.hour_index or ceil_epoch not in forecast.hour_index:
        raise WeatherServiceError(
            f"Forecast data unavailable for ETA {utc.isoformat()} — outside available forecast window."
        )

    i0 = forecast.hour_index[floor_epoch]
    i1 = forecast.hour_index[ceil_epoch]
    frac = (utc - floor_dt).total_seconds() / 3600.0 if ceil_epoch != floor_epoch else 0.0

    # Instantaneous wind interpolated between floor and ceil hour
    w0 = _get_required_val(forecast.wind_mph, i0, "wind_speed_10m")
    w1 = _get_required_val(forecast.wind_mph, i1, "wind_speed_10m")
    wind_mph = w0 + (w1 - w0) * frac

    g0 = _get_optional_val(forecast.wind_gusts_mph, i0)
    g1 = _get_optional_val(forecast.wind_gusts_mph, i1)
    gusts_mph = (
        float(g0) + (float(g1) - float(g0)) * frac
        if g0 is not None and g1 is not None
        else (float(g1) if g1 is not None else (float(g0) if g0 is not None else None))
    )

    t0 = _get_optional_val(forecast.temp_f, i0)
    t1 = _get_optional_val(forecast.temp_f, i1)
    temp_f = (
        float(t0) + (float(t1) - float(t0)) * frac
        if t0 is not None and t1 is not None
        else (float(t0) if t0 is not None else None)
    )

    # Accumulated hourly rates (preceding hour) -> ceiling hour index i1
    rain_part = _get_required_val(forecast.rain_in_hr, i1, "rain")
    showers_part = _get_required_val(forecast.showers_in_hr, i1, "showers")
    rain_total = rain_part + showers_part
    snow_in_hr = _get_required_val(forecast.snow_in_hr, i1, "snowfall")

    wcode = _get_optional_val(forecast.weather_code, i1)
    weather_code = int(wcode) if wcode is not None else None

    return WeatherObservation(
        wind_mph=wind_mph,
        wind_gusts_mph=gusts_mph,
        rain_in_hr=rain_total,
        snow_in_hr=snow_in_hr,
        temp_f=temp_f,
        weather_code=weather_code,
    )
