from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

import httpx
from django.core.cache import cache

from routing.services.errors import ServiceError

PHOTON_URL = "https://photon.komoot.io/api/"
USER_AGENT = "SpotterWeatherRouting/1.0 (FullStackAssessment)"
GEOCODE_CACHE_TTL_SECONDS = 86_400

US_STATE_ABBR: dict[str, str] = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR",
    "California": "CA", "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE",
    "District of Columbia": "DC", "Florida": "FL", "Georgia": "GA", "Hawaii": "HI",
    "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS",
    "Kentucky": "KY", "Louisiana": "LA", "Maine": "ME", "Maryland": "MD",
    "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS",
    "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY",
    "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK",
    "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC",
    "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX", "Utah": "UT",
    "Vermont": "VT", "Virginia": "VA", "Washington": "WA", "West Virginia": "WV",
    "Wisconsin": "WI", "Wyoming": "WY",
}


@dataclass(frozen=True)
class PlaceSuggestion:
    label: str
    lat: float
    lng: float
    subtitle: str


def _format_photon_feature(feature: dict[str, Any]) -> PlaceSuggestion | None:
    coords = feature.get("geometry", {}).get("coordinates")
    if not coords or len(coords) < 2:
        return None
    lng, lat = float(coords[0]), float(coords[1])
    props = feature.get("properties", {})

    name = (props.get("name") or "").strip()
    city = (props.get("city") or props.get("town") or props.get("village") or "").strip()
    state = (props.get("state") or "").strip()
    country = (props.get("country") or "").strip()
    countrycode = (props.get("countrycode") or "").upper()

    state_display = US_STATE_ABBR.get(state, state) if countrycode == "US" else state

    parts: list[str] = []
    primary = name or city
    if primary:
        parts.append(primary)
    if city and city.lower() != primary.lower():
        parts.append(city)
    if state_display and state_display.lower() != primary.lower():
        parts.append(state_display)
    if country and countrycode != "US":
        parts.append(country)

    if not parts:
        return None

    label = ", ".join(parts)
    subtitle_parts = [p for p in [props.get("county"), state, country] if p and p != primary]
    subtitle = ", ".join(subtitle_parts[:2])
    return PlaceSuggestion(label=label, lat=round(lat, 6), lng=round(lng, 6), subtitle=subtitle)


def geocode_places(query: str, limit: int = 6) -> list[PlaceSuggestion]:
    """Autocomplete places via Photon with US geographic bias and 24h caching."""
    cleaned = query.strip()
    if len(cleaned) < 2:
        return []

    cache_key = "geo:v1:" + hashlib.sha256(f"{cleaned.lower()}:{limit}".encode()).hexdigest()[:24]
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    params = {
        "q": cleaned,
        "limit": max(1, min(limit, 10)),
        "lang": "en",
        # Bias results toward the contiguous US for US truck routing while still returning global matches
        "lat": 39.8283,
        "lon": -98.5795,
    }

    try:
        with httpx.Client(timeout=8.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(PHOTON_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
    except httpx.HTTPError as exc:
        raise ServiceError(f"Geocoding service unavailable: {exc}", status_code=502) from exc

    seen_labels: set[str] = set()
    suggestions: list[PlaceSuggestion] = []
    for feat in payload.get("features", []):
        item = _format_photon_feature(feat)
        if item and item.label.lower() not in seen_labels:
            seen_labels.add(item.label.lower())
            suggestions.append(item)

    cache.set(cache_key, suggestions, timeout=GEOCODE_CACHE_TTL_SECONDS)
    return suggestions
