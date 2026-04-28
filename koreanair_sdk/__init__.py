"""koreanair_sdk — Korean Air SDK over a CDP-driven Chrome.

Wraps Korean Air's internal REST API (the same one the public website talks
to). HTTP traffic is impersonated as Chrome via ``curl_cffi``, while cookies,
``ksessionId``, the User-Agent, and the rotating Akamai sensor URL fragment
are kept in sync with a real Chrome instance through Playwright over CDP.

Layout::

    koreanair_sdk
    ├── browser     BrowserBridge — Chrome/CDP attachment
    ├── client      KEClient, KEHttpError — HTTP foundation
    ├── models      Traveler, Contact, FrequentFlyerCard, GiftCardPayment
    └── booking     first feature module (search / cart / order / issue)

New feature modules plug in alongside ``koreanair_sdk.booking`` by reusing
``KEClient`` and the shared models.

Logging
-------
The library uses the standard ``logging`` module. All loggers are children of
``koreanair_sdk`` (e.g. ``koreanair_sdk.client``, ``koreanair_sdk.browser``, ``koreanair_sdk.booking.api``).
A :class:`logging.NullHandler` is attached so the library is silent until the
caller configures handlers. Typical setup::

    import logging
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("koreanair_sdk").setLevel(logging.INFO)
"""
from __future__ import annotations

import logging as _logging

# Core
from .browser import BrowserBridge
from .client import KEClient, KEHttpError
from .models import Contact, FrequentFlyerCard, GiftCardPayment, Traveler

# Feature: booking (re-exported for convenience; full surface lives in `koreanair_sdk.booking`)
from . import booking
from .booking import BookingApi, BookingRequest, Option, iter_options

# Library convention: attach a NullHandler so we don't emit "No handlers found"
# warnings if the consumer hasn't configured logging.
_logging.getLogger(__name__).addHandler(_logging.NullHandler())

__all__ = [
    # Core
    "BrowserBridge", "KEClient", "KEHttpError",
    # Shared models
    "Contact", "FrequentFlyerCard", "GiftCardPayment", "Traveler",
    # Booking feature
    "booking", "BookingApi", "BookingRequest", "Option", "iter_options",
]
