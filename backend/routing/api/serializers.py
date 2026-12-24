from __future__ import annotations

import math
from datetime import timezone
from rest_framework import serializers


def _validate_finite(value: float) -> float:
    if not math.isfinite(value):
        raise serializers.ValidationError("Must be a finite number.")
    return value


class LocationInputSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-85.0, max_value=85.0, validators=[_validate_finite])
    lng = serializers.FloatField(min_value=-180.0, max_value=180.0, validators=[_validate_finite])
    label = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class AnalyzeTripSerializer(serializers.Serializer):
    origin = LocationInputSerializer()
    destination = LocationInputSerializer()
    departure_time = serializers.DateTimeField(default_timezone=timezone.utc)
    load_weight_lb = serializers.FloatField(
        min_value=0.0, max_value=200_000.0, validators=[_validate_finite]
    )
    sample_interval_miles = serializers.ChoiceField(choices=[10, 25, 50], default=25)
