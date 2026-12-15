"""Discord incoming-webhook embeds; webhook URLs never enter logs or exceptions."""
from __future__ import annotations

import json
import logging
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

import config
from steam import money

log = logging.getLogger("nightwatch.discord")


def _safe_send(url: str, payload: dict) -> None:
    request = Request(url, data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json", "User-Agent": "NIGHTWATCH/1.0"}, method="POST")
    try:
        with urlopen(request, timeout=config.REQUEST_TIMEOUT) as response:
            if response.status not in (200, 204):
                raise RuntimeError(f"Discord returned HTTP {response.status}")
    except HTTPError as exc:
        raise RuntimeError(f"Discord returned HTTP {exc.code}") from None
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Discord delivery failed: {type(exc).__name__}") from None


def send_offer(offer: dict) -> None:
    if not config.DISCORD_WEBHOOK_URL:
        raise RuntimeError("DISCORD_WEBHOOK_URL is not configured")
    title = offer.get("title") or "Unknown title"
    initial = offer.get("original_price")
    details = [f"Original Price: {money(initial)}", "Current Price: FREE",
               f"Discount: {offer.get('discount_percent', 100)}%",
               "Classification: FREE TO KEEP"]
    if offer.get("expires_at"):
        details.append(f"Offer expires: {offer['expires_at']}")
    details.append(f"Detected: {offer['detected_at']}")
    embed = {"title": "NIGHTWATCH // FREE GAME DETECTED", "description": f"**{title}**\n\n" + "\n".join(details),
             "url": offer["store_url"], "color": 0xD8D8D8,
             "footer": {"text": "NIGHTWATCH AUTOMATED INTELLIGENCE • Steam monitoring system v1.0"}}
    if offer.get("image"):
        embed["image"] = {"url": offer["image"]}
    _safe_send(config.DISCORD_WEBHOOK_URL, {
        "content": "@everyone",
        "embeds": [embed],
        "allowed_mentions": {"parse": ["everyone"]},
    })


def send_empty_scan(candidates_checked: int, detected_at: str) -> None:
    """Send a quiet heartbeat when a successful scan found no new offer."""
    if not config.DISCORD_WEBHOOK_URL:
        raise RuntimeError("DISCORD_WEBHOOK_URL is not configured")
    embed = {
        "title": "NIGHTWATCH // NO NEW FREE GAME",
        "description": ("No new free-to-keep games found in this scan.\n"
                        f"100% discount candidates checked: {candidates_checked}\n"
                        f"Scanned: {detected_at}"),
        "color": 0x8A8A8A,
        "footer": {"text": "NIGHTWATCH AUTOMATED INTELLIGENCE • Steam monitoring system v1.0"},
    }
    _safe_send(config.DISCORD_WEBHOOK_URL, {"embeds": [embed], "allowed_mentions": {"parse": []}})


def send_test() -> None:
    if not config.DISCORD_WEBHOOK_URL:
        raise RuntimeError("DISCORD_WEBHOOK_URL is not configured")
    _safe_send(config.DISCORD_WEBHOOK_URL, {"embeds": [{"title": "NIGHTWATCH // TEST NOTIFICATION",
        "description": "Webhook delivery check. No offer was detected.", "color": 0xD8D8D8,
        "footer": {"text": "NIGHTWATCH AUTOMATED INTELLIGENCE • Steam monitoring system v1.0"}}],
        "allowed_mentions": {"parse": []}})
