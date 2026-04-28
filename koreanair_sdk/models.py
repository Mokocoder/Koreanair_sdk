"""Domain models shared across feature modules.

These types model the *passenger* and *payment* sides of any KE workflow
(booking, refund, profile, mileage, ...). Feature-specific request/response
models live alongside their feature module — see e.g. :mod:`koreanair_sdk.booking.models`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


Gender = Literal["male", "female"]
PassengerTypeCode = Literal["ADT", "CHD", "INF", "UNN"]


# ──────────────────────────────────────────────────────────────────────
#   Frequent flyer
# ──────────────────────────────────────────────────────────────────────


@dataclass
class FrequentFlyerCard:
    """Frequent-flyer card to attach for mileage accrual."""

    company_code: str           # Airline code: "KE", "DL", ...
    card_number: str
    traveler_id: str = "SKH-1-EXT"


# ──────────────────────────────────────────────────────────────────────
#   Contact
# ──────────────────────────────────────────────────────────────────────


@dataclass
class Contact:
    """One contact entry. Most flows expect at least one Phone and one Email."""

    contact_type: Literal["Phone", "Email"]
    value: str

    country_phone_extension: str = "82"
    city_code: str = "SEL"
    lang: str = "ko"
    purpose: str = "standard"


# ──────────────────────────────────────────────────────────────────────
#   Traveler
# ──────────────────────────────────────────────────────────────────────


@dataclass
class Traveler:
    """One passenger.

    ``traveler_id`` is an opaque id KE uses to cross-reference the passenger
    across parts of a payload (names, FFP cards, additional info). The default
    works as long as a request carries a single traveler. For multi-pax
    payloads, assign distinct IDs.
    """

    first_name: str
    last_name: str
    gender: Gender
    date_of_birth: str          # YYYYMMDD
    nationality: str            # ISO 3166-1 alpha-3 (e.g. "KOR")

    passenger_type: PassengerTypeCode = "ADT"
    title: str | None = None
    name_type: str = "native"   # "native" for Korean domestic, "default" for romanized
    traveler_id: str = "SKH-1-EXT"
    frequent_flyer: FrequentFlyerCard | None = None

    def __post_init__(self) -> None:
        if self.title is None:
            self.title = "MR" if self.gender == "male" else "MS"


# ──────────────────────────────────────────────────────────────────────
#   Payment
# ──────────────────────────────────────────────────────────────────────


@dataclass
class GiftCardPayment:
    """KE-issued gift card payment.

    ``amount`` is set to the actual fare amount by the booking flow before
    the issue-ticket call. KE rejects mismatched amounts.
    """

    amount: int
    currency: str = "KRW"

    cash_receipt_type: str = ""
    cash_receipt_code: str = ""
    cash_receipt_number: str = ""

    payment_type_code: str = "GIFTCARD"
    payment_type_1a: str = "INV"
