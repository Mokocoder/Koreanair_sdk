"""Booking-flow endpoints layered on top of :class:`koreanair_sdk.client.KEClient`.

One method per KE endpoint. Each builds a payload via :mod:`koreanair_sdk.booking.payloads`,
issues a :class:`KEClient` call, and follows long-running ``rel="results"``
links to completion.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from urllib.parse import urlparse

from ..client import KEClient
from ..models import Contact, GiftCardPayment, Traveler
from . import payloads
from .models import BookingRequest


log = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
#   API
# ──────────────────────────────────────────────────────────────────────


class BookingApi:
    """Booking, cart, order, and ticket-issue endpoints."""

    BOOKING_REFERER = "/booking/select-flight/departure"
    PAYMENT_REFERER = "/payment/gate/RT/RE"

    def __init__(self, client: KEClient):
        self.client = client


    # ──────────────────────────────────────────────────────────────────
    #   Search / Cart / Order
    # ──────────────────────────────────────────────────────────────────

    async def search_air_bounds(
        self,
        req: BookingRequest,
        *,
        is_return_leg: bool = False,
    ) -> dict:
        return await self.client.call(
            "POST", "/api/rp/dx/search/air-bounds",
            json_body=payloads.search_air_bounds(req, is_return_leg=is_return_leg),
            referer=self.BOOKING_REFERER,
        )

    async def create_cart(self, air_bound_ids: list[str]) -> dict:
        resp = await self.client.call(
            "POST", "/api/rp/dx/long-running/shopping/carts",
            json_body=payloads.create_cart(air_bound_ids),
            referer=self.BOOKING_REFERER,
        )
        return await self._await_long_running(resp, referer=self.BOOKING_REFERER)

    async def patch_cart(
        self,
        cart_id: str,
        travelers: list[Traveler],
        contacts: list[Contact],
    ) -> dict:
        return await self.client.call(
            "PATCH", f"/api/rp/dx/shopping/carts/{cart_id}",
            json_body=payloads.patch_cart(travelers, contacts),
            referer=self.PAYMENT_REFERER,
        )

    async def create_order(self, cart_id: str, travelers: list[Traveler]) -> dict:
        resp = await self.client.call(
            "POST", "/api/rp/dx/long-running/purchase/orders",
            params={"cartId": cart_id},
            json_body=payloads.create_order(travelers),
            referer=self.PAYMENT_REFERER,
        )
        return await self._await_long_running(resp, referer=self.PAYMENT_REFERER)


    # ──────────────────────────────────────────────────────────────────
    #   Auth / Payment / Issue
    # ──────────────────────────────────────────────────────────────────

    async def auth_refresh(self) -> Any:
        return await self.client.call(
            "GET", "/api/li/auth/refresh",
            referer=self.PAYMENT_REFERER,
            extra_headers={"accept": "*/*"},
        )

    async def get_available_payment_types(
        self,
        currency: str = "KRW",
        mode: str = "RP",
    ) -> dict:
        return await self.client.call(
            "POST", "/api/pp/payment/GetAvailablePaymentType",
            json_body={"currency": currency, "mode": mode},
            referer=self.PAYMENT_REFERER,
        )

    async def log_duplicate_payment_popup(self) -> dict:
        return await self.client.call(
            "POST", "/api/pp/payment/duplicatePaymentPopup/PaymentLog",
            json_body=payloads.duplicate_payment_log_open(),
            referer=self.PAYMENT_REFERER,
        )

    async def log_payment_complete(self) -> dict:
        return await self.client.call(
            "POST", "/api/pp/payment/paymentComplete/PaymentLog",
            json_body=payloads.payment_complete_log(),
            referer="/payment/complete",
        )

    async def issue_ticket(
        self,
        req: BookingRequest,
        order_id: str,
        payment: GiftCardPayment,
    ) -> dict:
        resp = await self.client.call(
            "POST", f"/api/rp/dx/long-running/purchase/orders/{order_id}/issueTicketAfterPayment",
            json_body=payloads.issue_ticket_giftcard(req, order_id, payment),
            referer=self.PAYMENT_REFERER,
        )
        return await self._await_long_running(
            resp,
            referer=self.PAYMENT_REFERER,
            max_wait_s=60.0,
            poll_interval_s=0.3,
        )


    # ──────────────────────────────────────────────────────────────────
    #   Long-running poller
    # ──────────────────────────────────────────────────────────────────

    async def _await_long_running(
        self,
        resp: Any,
        *,
        referer: str,
        max_wait_s: float = 30.0,
        poll_interval_s: float = 0.5,
    ) -> Any:
        """Follow ``rel='results'`` links until the response carries no further redirect."""
        if not isinstance(resp, dict):
            return resp

        href = _extract_results_link(resp)
        if href is None:
            return resp

        log.debug("long-running poll start: %s", href)
        deadline = time.monotonic() + max_wait_s
        last: Any = resp

        while time.monotonic() < deadline:
            polled = await self.client.call("GET", href, referer=referer)
            if not isinstance(polled, dict):
                return polled

            last = polled
            next_href = _extract_results_link(polled)
            if next_href is None or next_href == href:
                return polled

            href = next_href
            await asyncio.sleep(poll_interval_s)

        raise RuntimeError(f"long-running poll timed out after {max_wait_s}s; last={last!r}")


# ──────────────────────────────────────────────────────────────────────
#   Module-level helpers
# ──────────────────────────────────────────────────────────────────────


def _extract_results_link(resp: dict) -> str | None:
    """Return the ``rel='results'`` href as a path-relative string, or None."""
    candidates: list[Any] = []

    if isinstance(resp.get("links"), list):
        candidates.extend(resp["links"])

    data = resp.get("data")
    if isinstance(data, dict) and isinstance(data.get("links"), list):
        candidates.extend(data["links"])

    for link in candidates:
        if not isinstance(link, dict):
            continue
        if (link.get("rel") or "").lower() != "results":
            continue

        href = link.get("href")
        if not href:
            continue

        if href.startswith("http"):
            parsed = urlparse(href)
            return parsed.path + (("?" + parsed.query) if parsed.query else "")
        return href

    return None
