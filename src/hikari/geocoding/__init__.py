"""Generalized geocoding capabilities."""

from hikari.geocoding.assessment import LocationAssessment, LocationPrecision, LocationScope, assess_location
from hikari.geocoding.base import GeocodingProvider
from hikari.geocoding.fallback import FallbackGeocodingProvider
from hikari.geocoding.models import GeocodingPolicy

__all__ = [
    "FallbackGeocodingProvider",
    "GeocodingPolicy",
    "GeocodingProvider",
    "LocationAssessment",
    "LocationPrecision",
    "LocationScope",
    "assess_location",
]
