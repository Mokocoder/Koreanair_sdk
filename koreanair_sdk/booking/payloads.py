"""Pure builders for booking-flow request bodies.

Each builder takes typed domain models / primitives and returns a dict
suitable for JSON encoding. Encoding must use ``ensure_ascii=False`` so
Korean characters in passenger names are preserved.
"""
from __future__ import annotations

from typing import Iterable

from ..models import Contact, GiftCardPayment, Traveler
from .models import BookingRequest


# KE payment-flow constants
_PAYMENT_MODE_RP = "RP"     # Reservation/Payment


# ──────────────────────────────────────────────────────────────────────
#   Search / Cart / Order
# ──────────────────────────────────────────────────────────────────────


def search_air_bounds(req: BookingRequest, *, is_return_leg: bool = False) -> dict:
    if is_return_leg:
        leg_origin, leg_dest, leg_date = req.destination, req.origin, req.return_date
    else:
        leg_origin, leg_dest, leg_date = req.origin, req.destination, req.departure_date

    return {
        "currencyCode": req.payment.currency,
        "itineraries": [{
            "departureDateTime": f"{leg_date}T00:00:00.000",
            "destinationLocationCode": leg_dest,
            "originLocationCode": leg_origin,
            "commercialFareFamilies": list(req.fare_families),
            "isRequestedBound": True,
        }],
        "travelers": [{"passengerTypeCode": t.passenger_type} for t in req.travelers],
        "searchPreferences": {"showSoldOut": True},
    }


def create_cart(air_bound_ids: Iterable[str]) -> dict:
    return {"airBoundIds": list(air_bound_ids)}


def patch_cart(travelers: list[Traveler], contacts: list[Contact]) -> dict:
    body: dict = {
        "travelers": [_traveler_payload(t) for t in travelers],
        "contacts": [_contact_payload(c) for c in contacts],
    }

    ffp = [_ffp_payload(t) for t in travelers if t.frequent_flyer is not None]
    if ffp:
        body["frequentFlyerCards"] = ffp

    return body


def create_order(travelers: list[Traveler]) -> dict:
    return {
        "travelerAdditionInfoList": [
            {
                "dateOfBirth": t.date_of_birth,
                "nationality": t.nationality,
                "travelerId": t.traveler_id,
            }
            for t in travelers
        ]
    }


# ──────────────────────────────────────────────────────────────────────
#   Payment / Issue
# ──────────────────────────────────────────────────────────────────────


def duplicate_payment_log_open() -> dict:
    return {
        "step": "STEP-0",
        "paymentTypeCode": "",
        "freeText": "Show duplicate payment popup.",
        "amount": "",
    }


def payment_complete_log() -> dict:
    return {
        "step": "STEP-4",
        "paymentTypeCode": "",
        "freeText": "Payment Complete",
        "amount": "0",
    }


def issue_ticket_giftcard(req: BookingRequest, order_id: str, p: GiftCardPayment) -> dict:
    return {
        "travelerKalBizInfoList": [],
        "paymentVo": {
            "authentication": {},
            "award": False,

            "currency": p.currency,
            "domestic": req.domestic,
            "iataNumber": req.iata_number,
            "mode": _PAYMENT_MODE_RP,
            "officeId": req.office_id,

            "paymentTypeCode": p.payment_type_code,
            "paymentType1A": p.payment_type_1a,
            "reservationRecLoc": order_id,

            "amount": "0",
            "installments": "0",

            "giftCardRequestVo": {
                "paymentTypeCode": p.payment_type_code,
                "amount": str(p.amount),
                "currency": p.currency,

                "cashReceiptType": p.cash_receipt_type,
                "cashReceiptCode": p.cash_receipt_code,
                "cashReceiptNumber": p.cash_receipt_number,
            },
        },
        "totalApprovalAmount": "0",
    }


# ──────────────────────────────────────────────────────────────────────
#   Internal sub-payload builders
# ──────────────────────────────────────────────────────────────────────


def _traveler_payload(t: Traveler) -> dict:
    return {
        "id": t.traveler_id,
        "passengerTypeCode": t.passenger_type,
        "gender": t.gender,
        "names": [{
            "firstName": t.first_name,
            "lastName": t.last_name,
            "nameType": t.name_type,
            "title": t.title,
        }],
    }


def _ffp_payload(t: Traveler) -> dict:
    assert t.frequent_flyer is not None
    return {
        "companyCode": t.frequent_flyer.company_code,
        "cardNumber": t.frequent_flyer.card_number,
        "travelerId": t.traveler_id,
    }


def _contact_payload(c: Contact) -> dict:
    if c.contact_type == "Phone":
        return {
            "category": "personal",
            "contactType": "Phone",
            "deviceType": "mobile",
            "purpose": c.purpose,

            "countryPhoneExtension": c.country_phone_extension,
            "number": c.value,
            "countryCode": "",
            "cityCode": c.city_code,
        }

    if c.contact_type == "Email":
        return {
            "category": "personal",
            "contactType": "Email",
            "address": c.value,
            "purpose": c.purpose,
            "lang": c.lang,
        }

    raise ValueError(f"Unknown contact_type: {c.contact_type!r}")
