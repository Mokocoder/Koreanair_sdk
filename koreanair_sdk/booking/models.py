"""Booking-domain types: request inputs and parsed search-response options."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

from ..models import Contact, GiftCardPayment, Traveler


# ──────────────────────────────────────────────────────────────────────
#   Request
# ──────────────────────────────────────────────────────────────────────


@dataclass
class BookingRequest:
    """Inputs for one end-to-end booking.

    ``iata_number`` and ``office_id`` are auto-resolved during the flow when
    left as None — discovered from the cart-creation response and the
    available-payment-types call respectively.
    """

    origin: str                 # Airport ("GMP", "ICN") or city ("sel", lower-case)
    destination: str
    departure_date: str         # YYYY-MM-DD

    travelers: list[Traveler]
    contacts: list[Contact]
    payment: GiftCardPayment
    fare_families: list[str]    # See :mod:`koreanair_sdk.booking.fares`

    return_date: str | None = None
    domestic: bool = True

    iata_number: str | None = None
    office_id: str | None = None


# ──────────────────────────────────────────────────────────────────────
#   Search-response option
# ──────────────────────────────────────────────────────────────────────


@dataclass
class Option:
    """One bookable choice parsed from the search-air-bounds response."""

    air_bound_id: str
    flight_id: str
    flight_number: str          # "KE1227"

    fare_family_code: str       # "CKRKRF1"  (response code, not search bucket)
    cabin: str                  # "eco" | "business" | "first"
    booking_class: str          # "C" | "Y" | ...

    origin: str
    destination: str
    departure_dt: str           # ISO "2026-05-03T20:30:00+09:00"
    arrival_dt: str
    duration_seconds: int

    quota: int                  # 0 means soldOut even if status absent
    is_sold_out: bool

    total_price: int
    currency: str


def iter_options(search_resp: dict) -> Iterator[Option]:
    """Flatten ``airBoundGroups[*].airBounds[*]`` into :class:`Option` records.

    The response format embeds flights by id in a ``dictionaries.flight`` map,
    while ``airBoundGroups`` references them by ``flightId``. This helper joins
    the two and yields one record per (flight × fare-family) pair.
    """
    flights = search_resp.get("dictionaries", {}).get("flight", {})

    for grp in search_resp.get("data", {}).get("airBoundGroups", []):
        bound = grp["boundDetails"]
        seg = bound["segments"][0]

        flight = flights.get(seg["flightId"], {})
        flight_number = "KE" + str(flight.get("marketingFlightNumber", ""))
        dep_dt = flight.get("departure", {}).get("dateTime", "")
        arr_dt = flight.get("arrival", {}).get("dateTime", "")

        for ab in grp.get("airBounds", []):
            avail = (ab.get("availabilityDetails") or [{}])[0]
            quota = int(avail.get("quota") or 0)
            sold_out = (
                ((ab.get("status") or {}).get("value") == "soldOut")
                or quota == 0
            )
            tp = (ab.get("prices", {}).get("totalPrices") or [{}])[0]

            yield Option(
                air_bound_id=ab["airBoundId"],
                flight_id=seg["flightId"],
                flight_number=flight_number,

                fare_family_code=ab.get("fareFamilyCode", ""),
                cabin=avail.get("cabin", ""),
                booking_class=avail.get("bookingClass", ""),

                origin=bound["originLocationCode"],
                destination=bound["destinationLocationCode"],
                departure_dt=dep_dt,
                arrival_dt=arr_dt,
                duration_seconds=int(bound.get("duration", 0)),

                quota=quota,
                is_sold_out=sold_out,

                total_price=int(tp.get("total") or 0),
                currency=tp.get("currencyCode", "KRW"),
            )
