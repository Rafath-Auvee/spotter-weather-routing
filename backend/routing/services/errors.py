from __future__ import annotations


class ServiceError(Exception):
    """Base error raised by external service integrations with HTTP status mapping."""

    status_code: int = 502

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class ValidationServiceError(ServiceError):
    status_code = 400


class RoutingServiceError(ServiceError):
    status_code = 502


class WeatherServiceError(ServiceError):
    status_code = 502


class WeatherRateLimitError(WeatherServiceError):
    status_code = 429
