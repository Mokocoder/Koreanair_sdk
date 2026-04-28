"""Low-level HTTP client.

Wraps a curl_cffi session impersonating Chrome. Before every request
the client pulls fresh cookies, ksessionId, and User-Agent from a
:class:`BrowserBridge` so the API sees a request indistinguishable from
the real browser. On 401/403/419/429 it triggers a page reload — which
rotates the Akamai _abck cookie and ksessionId — and retries.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

from curl_cffi import requests as cc

from .browser import ORIGIN, BrowserBridge


log = logging.getLogger(__name__)


DEFAULT_IMPERSONATE = "chrome131"

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36"
)

DEFAULT_REFERER = "/booking/select-flight/departure"

_UA_CHROME_MAJOR_RE = re.compile(r"Chrome/(\d+)")

_RECOVERABLE_STATUS = frozenset({401, 403, 419, 429})


# ──────────────────────────────────────────────────────────────────────
#   Errors
# ──────────────────────────────────────────────────────────────────────


class KEHttpError(RuntimeError):
    """Raised when KE returns a non-recoverable HTTP status (>= 400)."""

    def __init__(self, method: str, path: str, status: int, body: str):
        super().__init__(f"{method} {path} -> {status}: {body[:300]}")

        self.method = method
        self.path = path
        self.status = status
        self.body = body


# ──────────────────────────────────────────────────────────────────────
#   Client
# ──────────────────────────────────────────────────────────────────────


class KEClient:
    """Async HTTP client that mirrors a live Chrome session."""

    def __init__(
        self,
        bridge: BrowserBridge,
        *,
        impersonate: str = DEFAULT_IMPERSONATE,
        user_agent: str | None = None,
        max_recovery_attempts: int = 2,
    ):
        self.bridge = bridge
        self.session = cc.Session(impersonate=impersonate)
        self.max_recovery_attempts = max_recovery_attempts

        # Lazily resolved on first use.
        self.user_agent: str | None = user_agent

        # Cached to avoid a CDP eval per call. Cleared on _recover()
        self._ksessionid_cache: str | None = None

    async def call(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: dict[str, Any] | None = None,
        referer: str = DEFAULT_REFERER,
        extra_headers: dict[str, str] | None = None,
        recover_on_failure: bool = True,
    ) -> Any:
        """Make an HTTP call, recovering from auth/bot-defense failures."""
        for attempt in range(self.max_recovery_attempts + 1):

            # Build request with fresh browser state.
            cookies = await self._sync_cookies()
            kwargs = await self._build_request(
                cookies=cookies,
                referer=referer,
                json_body=json_body,
                params=params,
                extra_headers=extra_headers,
            )

            # Send.
            log.debug("%s %s (attempt %d/%d)", method, path, attempt + 1, self.max_recovery_attempts + 1)
            try:
                resp = self.session.request(method, ORIGIN + path, **kwargs)
            except Exception:
                if not recover_on_failure or attempt == self.max_recovery_attempts:
                    raise
                log.warning("%s %s raised; recovering and retrying", method, path)
                await self._recover()
                continue

            # Recoverable status: refresh browser session and retry.
            if (
                resp.status_code in _RECOVERABLE_STATUS
                and recover_on_failure
                and attempt < self.max_recovery_attempts
            ):
                log.warning("%s %s -> %d (recoverable); refreshing browser session and retrying", method, path, resp.status_code)
                await self._recover()
                continue

            # Terminal error.
            if resp.status_code >= 400:
                raise KEHttpError(method, path, resp.status_code, resp.text or "")

            return _decode(resp)

        raise RuntimeError("call() exhausted recovery attempts without raising")


    # ──────────────────────────────────────────────────────────────────
    #   Request assembly
    # ──────────────────────────────────────────────────────────────────

    async def _build_request(
        self,
        *,
        cookies: dict[str, str],
        referer: str,
        json_body: Any,
        params: dict[str, Any] | None,
        extra_headers: dict[str, str] | None,
    ) -> dict[str, Any]:
        headers = self._headers(
            ksessionid=await self._resolve_ksessionid(cookies),
            user_agent=await self._resolve_user_agent(),
            referer=referer,
            json_body=json_body is not None,
            extra=extra_headers,
        )

        kwargs: dict[str, Any] = {"headers": headers}
        if params is not None:
            kwargs["params"] = params
        if json_body is not None:
            kwargs["data"] = json.dumps(json_body, ensure_ascii=False).encode("utf-8")

        return kwargs

    def _headers(
        self,
        *,
        ksessionid: str,
        user_agent: str,
        referer: str,
        json_body: bool,
        extra: dict[str, str] | None = None,
    ) -> dict[str, str]:
        m = _UA_CHROME_MAJOR_RE.search(user_agent)
        major = m.group(1) if m else "147"

        h: dict[str, str] = {
            "accept": "application/json",
            "accept-language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7,zh-CN;q=0.6,zh;q=0.5",
            "channel": "pc",
            "ksessionid": ksessionid,
            "origin": ORIGIN,
            "referer": ORIGIN + referer,
            "priority": "u=1, i",

            "sec-ch-ua": _sec_ch_ua_for_chrome(major),
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",

            "timestamp": str(int(time.time() * 1000)),
            "user-agent": user_agent,
        }

        if json_body:
            h["content-type"] = "application/json"
        if extra:
            h.update(extra)

        return h


    # ──────────────────────────────────────────────────────────────────
    #   Browser-state sync
    # ──────────────────────────────────────────────────────────────────

    async def _sync_cookies(self) -> dict[str, str]:
        cookies = await self.bridge.cookies_dict()

        self.session.cookies.clear()
        for name, value in cookies.items():
            try:
                self.session.cookies.set(name, value, domain=".koreanair.com")
            except Exception:
                self.session.cookies.set(name, value)

        return cookies

    async def _resolve_ksessionid(self, cookies: dict[str, str]) -> str:
        # ksessionid lives in sessionStorage (key "ksessionId"), NOT cookies.
        if self._ksessionid_cache is None:
            self._ksessionid_cache = (
                await self.bridge.session_storage_get("ksessionId")
                or cookies.get("ksessionid", "")
            )
        return self._ksessionid_cache

    async def _resolve_user_agent(self) -> str:
        if self.user_agent:
            return self.user_agent

        ua = await self.bridge.user_agent(default=DEFAULT_USER_AGENT) or DEFAULT_USER_AGENT
        self.user_agent = ua

        log.info("synced user-agent from browser: %s", ua)
        return ua


    # ──────────────────────────────────────────────────────────────────
    #   Recovery
    # ──────────────────────────────────────────────────────────────────

    async def _recover(self) -> None:
        # Reload may rotate ksessionid; force re-read on next call.
        self._ksessionid_cache = None

        try:
            await self.bridge.reload()
            await self.bridge.wait_for_sensor(count=1, timeout_ms=5000)
            await asyncio.sleep(0.5)
        except Exception:
            log.exception("browser recovery failed")


# ──────────────────────────────────────────────────────────────────────
#   Module-level helpers
# ──────────────────────────────────────────────────────────────────────


def _sec_ch_ua_for_chrome(major: str) -> str:
    return (
        f'"Not_A Brand";v="99", "Chromium";v="{major}", '
        f'"Google Chrome";v="{major}"'
    )


def _decode(resp: Any) -> Any:
    if not resp.text:
        return None
    if "application/json" in resp.headers.get("content-type", ""):
        return resp.json()
    return resp.text
