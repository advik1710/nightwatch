"""Low-rate public Steam Store discovery and app detail lookup."""
from __future__ import annotations

import json
import logging
import re
import time
from html.parser import HTMLParser
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import config

log = logging.getLogger("nightwatch.steam")
USER_AGENT = "NIGHTWATCH/1.0 (personal Steam free-offer monitor)"


class SteamError(RuntimeError):
    pass


class _Rows(HTMLParser):
    """Extract cards from Steam's JSON-wrapped search results HTML."""
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict[str, Any]] = []
        self.current: dict[str, Any] | None = None
        self.depth = 0
        self.capture: str | None = None
        self.capture_tag: str | None = None
        self.buf: list[str] = []
        self.void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "a" and "search_result_row" in (a.get("class") or ""):
            appids = (a.get("data-ds-appid") or "").split(",")
            appid = next((x for x in appids if x.isdigit()), "")
            self.current = {"appid": int(appid) if appid else 0, "url": a.get("href", ""), "html": ""}
            self.depth = 1
        elif self.current is not None:
            if tag not in self.void_tags:
                self.depth += 1
            classes = a.get("class") or ""
            if "discount_pct" in classes:
                self.capture = "discount"
                self.capture_tag = tag
                self.buf = []
            elif "discount_original_price" in classes:
                self.capture = "initial"
                self.capture_tag = tag
                self.buf = []
            elif "discount_final_price" in classes:
                self.capture = "final"
                self.capture_tag = tag
                self.buf = []
            elif "title" in classes and tag == "span":
                self.capture = "title"
                self.capture_tag = tag
                self.buf = []

    def handle_data(self, data: str) -> None:
        if self.current is not None:
            self.current["html"] += data + " "
            if self.capture:
                self.buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self.current is None:
            return
        if self.capture and tag == self.capture_tag:
            value = " ".join(self.buf).strip()
            if self.capture == "discount":
                self.current["discount_text"] = value
                m = re.search(r"(\d+)", value)
                if m:
                    self.current["discount_percent"] = int(m.group(1))
            elif self.capture == "title":
                self.current["name"] = value
            else:
                self.current[self.capture + "_text"] = value
            self.capture = None
            self.capture_tag = None
        if tag in self.void_tags:
            return
        self.depth -= 1
        if self.depth <= 0:
            self.rows.append(self.current)
            self.current = None


class SteamClient:
    def __init__(self, region: str = config.STEAM_REGION, currency: str = config.STEAM_CURRENCY):
        self.region = region.lower()
        self.currency = currency

    def _get(self, url: str) -> bytes:
        req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/html;q=0.9"})
        for attempt in range(4):
            try:
                with urlopen(req, timeout=config.REQUEST_TIMEOUT) as response:
                    return response.read()
            except HTTPError as exc:
                if exc.code == 429 or 500 <= exc.code < 600:
                    delay = min(60, 2 ** attempt * 3)
                    log.warning("Steam returned HTTP %s; retrying in %ss", exc.code, delay)
                    time.sleep(delay)
                    continue
                raise SteamError(f"Steam returned HTTP {exc.code}") from None
            except (URLError, TimeoutError, OSError) as exc:
                if attempt == 3:
                    raise SteamError(f"Steam request failed: {type(exc).__name__}") from None
                time.sleep(min(60, 2 ** attempt * 3))
        raise SteamError("Steam request failed after retries")

    def _json(self, url: str) -> Any:
        try:
            return json.loads(self._get(url).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SteamError(f"Steam returned invalid JSON: {type(exc).__name__}") from None

    def discover(self, max_pages: int = 40) -> list[dict[str, Any]]:
        """Scan Steam's paginated specials HTML and keep only 100% discounts."""
        found: dict[int, dict[str, Any]] = {}
        seen_rows = 0
        for page in range(max_pages):
            params = {"start": page * 50, "count": 50, "specials": 1,
                      "category1": 998, "maxprice": "free", "ndl": 1,
                      "cc": self.region, "l": "english"}
            url = config.STEAM_BASE + "/search/?" + urlencode(params)
            try:
                html = self._get(url).decode("utf-8")
            except UnicodeDecodeError:
                raise SteamError("Steam search page was not valid UTF-8") from None
            raw_rows = html.count("search_result_row")
            parser = _Rows()
            parser.feed(html)
            rows = [r for r in parser.rows if r.get("appid")]
            if raw_rows and not rows:
                raise SteamError("Steam search page contained result markers but no parseable cards")
            count_match = re.search(r"([\d,]+)\s+results? match your search", html, re.I)
            if not raw_rows:
                if count_match:
                    total = int(count_match.group(1).replace(",", ""))
                    if total == 0 or page * 50 >= total:
                        break
                raise SteamError("Steam search page had no cards and no valid empty-results count")
            seen_rows += len(rows)
            for row in rows:
                if row.get("discount_percent") == 100:
                    row["store_url"] = row.get("url") or f"{config.STEAM_BASE}/app/{row['appid']}/"
                    found[row["appid"]] = row
            if len(rows) < 50:
                break
            time.sleep(1.0)
        else:
            log.warning("Steam specials scan reached its %d-page cap; results may be incomplete", max_pages)
        log.info("Steam search returned %d cards; %d had a 100%% discount", seen_rows, len(found))
        return list(found.values())

    def details(self, appid: int) -> dict[str, Any] | None:
        params = urlencode({"appids": appid, "cc": self.region, "l": "english"})
        payload = self._json(f"{config.STEAM_BASE}/api/appdetails?{params}")
        item = payload.get(str(appid)) if isinstance(payload, dict) else None
        if not isinstance(item, dict) or not item.get("success") or not isinstance(item.get("data"), dict):
            return None
        return item["data"]


def money(minor: int | None, currency: str = config.STEAM_CURRENCY) -> str:
    if minor is None:
        return "Unknown"
    return f"{currency} {minor / 100:.2f}"
