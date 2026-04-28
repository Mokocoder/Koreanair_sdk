"""Booking feature module.

Provides:

- :class:`BookingApi`: thin wrapper around :class:`koreanair_sdk.client.KEClient` for
  the search → cart → order → issue endpoints.
- :class:`BookingRequest`: request inputs.
- :class:`Option` and :func:`iter_options`: parser over the search-air-bounds response.
- :mod:`koreanair_sdk.booking.fares`: ``commercialFareFamilies`` presets.
- :mod:`koreanair_sdk.booking.payloads`: pure request-body builders (exposed for power users).
"""
from __future__ import annotations

from . import fares, payloads
from .api import BookingApi
from .models import BookingRequest, Option, iter_options

__all__ = [
    "BookingApi", "BookingRequest", "Option",
    "iter_options",
    "fares", "payloads",
]
