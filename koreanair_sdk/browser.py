"""Browser bridge over CDP.

Launches (or attaches to) a Chrome instance with remote debugging enabled
and exposes the bits the HTTP client needs:

- live cookies and ``sessionStorage``
- the rotating Akamai sensor URL fragment used by the BMP script
- page navigation (``goto``, ``reload``) so reauth flows can retrigger the sensor

Akamai BMP rotates the URL prefix used by its sensor scripts on every page
load. We extract it heuristically from the served HTML; on rotation the
client must re-call :meth:`BrowserBridge.wait_for_sensor` to let the next
sensor POST go out.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import socket
import subprocess
import time
from collections import Counter
from pathlib import Path

from playwright.async_api import (
    Browser, BrowserContext, Page, Playwright, Request, async_playwright,
)


log = logging.getLogger(__name__)


ORIGIN = "https://www.koreanair.com"
DEFAULT_LANDING = "/booking/select-flight/departure"
DEFAULT_CDP_PORT = 9222

# First-segment names that belong to KE itself, not Akamai's rotating prefix.
_KE_KNOWN_FIRST_SEGMENTS = frozenset({
    "header", "shell", "content", "assets", "api", "_next", "favicon.ico",
    "akam-sw.js", "_sec",
})

# Last-resort fallback when extraction fails (matches a captured HAR).
_FALLBACK_SENSOR_FRAGMENT = "/Ns2IrVQax/"

_SRC_HREF_RE = re.compile(r'(?:src|href)="(/[A-Za-z0-9_\-./?=&]+)"', re.IGNORECASE)


# ──────────────────────────────────────────────────────────────────────
#   Chrome process management
# ──────────────────────────────────────────────────────────────────────


_CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
)


def find_chrome_executable() -> str:
    """Locate Google Chrome on the host. Raises if not found."""
    for c in _CHROME_CANDIDATES:
        if Path(c).exists():
            return c

    raise RuntimeError("Chrome not found. Install Chrome or pass chrome_path=")


def default_user_data_dir() -> Path:
    """Location of the SDK's dedicated Chrome profile."""
    return Path(os.environ["LOCALAPPDATA"]) / "koreanair_sdk" / "chrome-profile"


def is_cdp_port_open(port: int, host: str = "127.0.0.1") -> bool:
    """Return True if a CDP listener is reachable on ``host:port``."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        try:
            s.connect((host, port))
            return True
        except OSError:
            return False


def launch_chrome(
    *,
    port: int = DEFAULT_CDP_PORT,
    user_data_dir: Path | None = None,
    landing_url: str = ORIGIN,
    chrome_path: str | None = None,
) -> subprocess.Popen:
    """Spawn Chrome with ``--remote-debugging-port`` and a dedicated user profile."""
    if user_data_dir is None:
        user_data_dir = default_user_data_dir()
    user_data_dir.mkdir(parents=True, exist_ok=True)

    exe = chrome_path or find_chrome_executable()
    args = [
        exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=PrivacySandboxSettings4",
        landing_url,
    ]

    log.info("launching Chrome (cdp_port=%d, profile=%s)", port, user_data_dir)
    return subprocess.Popen(args, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)


def wait_for_cdp(port: int, *, timeout_s: float = 30.0, interval_s: float = 0.3) -> None:
    """Block until a CDP listener accepts connections on ``port``."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if is_cdp_port_open(port):
            return
        time.sleep(interval_s)

    raise TimeoutError(f"Chrome CDP port {port} did not open within {timeout_s}s")


# ──────────────────────────────────────────────────────────────────────
#   Akamai sensor extraction
# ──────────────────────────────────────────────────────────────────────


def extract_sensor_fragment(html: str, *, fallback: str = _FALLBACK_SENSOR_FRAGMENT) -> str:
    """Heuristically pick the Akamai sensor URL prefix from page HTML.

    Akamai BMP injects 3-5 ``<script>`` / ``<link>`` tags whose paths share a
    randomly-named first segment (e.g. ``/Ns2IrVQax/...``) and have NO file
    extension on any segment (real assets like ``/wwwupload/foo.jpg`` do).
    """
    counts: Counter[str] = Counter()

    for m in _SRC_HREF_RE.finditer(html):
        path = m.group(1).split("?", 1)[0].split("#", 1)[0]
        if not path.startswith("/"):
            continue

        segments = [s for s in path.split("/") if s]
        if len(segments) < 4 or any("." in s for s in segments):
            continue

        first = segments[0]
        if first in _KE_KNOWN_FIRST_SEGMENTS:
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,}", first):
            continue

        counts[first] += 1

    if counts:
        first, n = counts.most_common(1)[0]
        if n >= 2:
            return f"/{first}/"

    log.debug("could not extract Akamai sensor fragment, using fallback: %s", fallback)
    return fallback


# ──────────────────────────────────────────────────────────────────────
#   Browser bridge
# ──────────────────────────────────────────────────────────────────────


class BrowserBridge:
    """Async handle to a Chrome page driven over CDP via Playwright."""

    def __init__(
        self,
        pw: Playwright,
        browser: Browser,
        ctx: BrowserContext,
        page: Page,
        *,
        sensor_fragment: str = _FALLBACK_SENSOR_FRAGMENT,
    ):
        self._pw = pw
        self.browser = browser
        self.ctx = ctx
        self.page = page
        self.sensor_fragment = sensor_fragment

    @classmethod
    async def launch_and_connect(
        cls,
        *,
        port: int = DEFAULT_CDP_PORT,
        user_data_dir: Path | None = None,
        landing_path: str = DEFAULT_LANDING,
        chrome_path: str | None = None,
        prompt_login: bool = False,
        login_message: str = "Chrome 창에서 로그인을 마치고 Enter 키를 누르세요... ",
        cdp_timeout_s: float = 30.0,
    ) -> "BrowserBridge":
        """Launch Chrome (or reuse an existing one) and attach via CDP."""
        if not is_cdp_port_open(port):
            launch_chrome(
                port=port,
                user_data_dir=user_data_dir,
                landing_url=ORIGIN + landing_path,
                chrome_path=chrome_path,
            )
            await asyncio.to_thread(wait_for_cdp, port, timeout_s=cdp_timeout_s)
        else:
            log.info("reusing existing Chrome on cdp_port=%d", port)

        if prompt_login:
            await asyncio.to_thread(input, login_message)

        return await cls._attach(
            cdp_url=f"http://127.0.0.1:{port}",
            landing_path=landing_path,
        )

    @classmethod
    async def _attach(cls, *, cdp_url: str, landing_path: str) -> "BrowserBridge":
        # Silence DeprecationWarning from playwright's bundled Node runtime.
        os.environ.setdefault("NODE_NO_WARNINGS", "1")

        pw = await async_playwright().start()
        browser = await pw.chromium.connect_over_cdp(cdp_url)
        if not browser.contexts:
            raise RuntimeError("CDP browser has no context")

        ctx = browser.contexts[0]
        page = next((p for p in ctx.pages if "koreanair.com" in p.url), None)
        if page is None:
            page = await ctx.new_page()
            await page.goto(ORIGIN + landing_path, wait_until="domcontentloaded")
        elif "koreanair.com" not in page.url:
            await page.goto(ORIGIN + landing_path, wait_until="domcontentloaded")

        try:
            sensor = extract_sensor_fragment(await page.content())
        except Exception:
            log.exception("sensor fragment extraction failed; using fallback")
            sensor = _FALLBACK_SENSOR_FRAGMENT

        log.info("attached to browser (sensor_fragment=%s)", sensor)
        return cls(pw, browser, ctx, page, sensor_fragment=sensor)

    async def close(self) -> None:
        """Detach from CDP. Does NOT terminate the Chrome process."""
        try:
            await self.browser.close()
        except Exception:
            pass

        try:
            await self._pw.stop()
        except Exception:
            pass


    # ──────────────────────────────────────────────────────────────────
    #   State accessors
    # ──────────────────────────────────────────────────────────────────

    async def cookies_dict(self, url: str = ORIGIN) -> dict[str, str]:
        cookies = await self.ctx.cookies(url)
        return {c["name"]: c["value"] for c in cookies}

    async def session_storage_get(self, key: str, default: str = "") -> str:
        try:
            value = await self.page.evaluate(f"sessionStorage.getItem({key!r})")
        except Exception:
            log.exception("sessionStorage.getItem(%r) failed", key)
            return default

        return value if isinstance(value, str) else default

    async def user_agent(self, default: str = "") -> str:
        try:
            ua = await self.page.evaluate("navigator.userAgent")
        except Exception:
            log.exception("navigator.userAgent read failed")
            return default

        return ua if isinstance(ua, str) else default


    # ──────────────────────────────────────────────────────────────────
    #   Navigation
    # ──────────────────────────────────────────────────────────────────

    async def goto(self, path: str, *, wait_until: str = "domcontentloaded") -> None:
        await self.page.goto(ORIGIN + path, wait_until=wait_until)
        await self._refresh_sensor_fragment()

    async def reload(self, *, wait_until: str = "domcontentloaded") -> None:
        await self.page.reload(wait_until=wait_until)
        await self._refresh_sensor_fragment()

    async def _refresh_sensor_fragment(self) -> None:
        try:
            new = extract_sensor_fragment(
                await self.page.content(),
                fallback=self.sensor_fragment,
            )
        except Exception:
            return

        if new != self.sensor_fragment:
            log.info("sensor fragment rotated: %s -> %s", self.sensor_fragment, new)
            self.sensor_fragment = new

    async def wait_for_sensor(self, *, count: int = 1, timeout_ms: int = 8000) -> int:
        """Wait until ``count`` sensor POSTs go out, or the timeout elapses.

        Returns how many sensor POSTs were observed (may be < ``count`` on timeout).
        """
        seen: list[Request] = []
        loop = asyncio.get_event_loop()
        done = loop.create_future()

        def on_request(req: Request) -> None:
            if self.sensor_fragment in req.url and req.method == "POST":
                seen.append(req)
                if len(seen) >= count and not done.done():
                    done.set_result(None)

        self.page.on("request", on_request)
        try:
            try:
                await asyncio.wait_for(done, timeout=timeout_ms / 1000)
            except asyncio.TimeoutError:
                log.warning("sensor wait timed out after %dms: observed %d/%d (fragment=%s)", timeout_ms, len(seen), count, self.sensor_fragment)
        finally:
            self.page.remove_listener("request", on_request)

        return len(seen)
