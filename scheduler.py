"""Single-process scan loop with bounded exponential backoff."""
from __future__ import annotations

import logging
import signal
import time
from datetime import datetime, timezone

import config
from classifier import classify_offer
from database import Database
from discord_notify import send_empty_scan, send_offer
from steam import SteamClient, money

log = logging.getLogger("nightwatch.scheduler")
STOP = False


def _stop(_signum, _frame):
    global STOP
    STOP = True


def scan_once(db: Database, steam: SteamClient, dry_run: bool = False) -> tuple[int, int]:
    listings = steam.discover()
    log.info("Found %d candidates with a 100%% discount", len(listings))
    eligible = 0
    sent = 0
    verification_failures = 0
    for i, listing in enumerate(listings[:config.APPDETAILS_LIMIT]):
        appid = listing["appid"]
        try:
            details = steam.details(appid)
        except Exception as exc:
            log.warning("App %s detail lookup failed: %s", appid, exc)
            verification_failures += 1
            continue
        if not details:
            verification_failures += 1
            continue
        if details.get("type") != "game" or (details.get("release_date") or {}).get("coming_soon"):
            log.info("Skipping non-game or unreleased app %s", appid)
            continue
        classification = classify_offer(listing, details)
        overview = details.get("price_overview") or {}
        initial = overview.get("initial")
        final = overview.get("final")
        expiry = listing.get("discount_expiration")
        offer = {"appid": appid, "title": details.get("name") or listing.get("name") or f"App {appid}",
                 "original_price": initial, "current_price": final,
                 "discount_percent": overview.get("discount_percent", listing.get("discount_percent", 100)),
                 "classification": classification, "expires_at": expiry,
                 "store_url": details.get("steam_appid") and f"https://store.steampowered.com/app/{appid}/" or listing["store_url"],
                 "image": details.get("header_image"), "detected_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        offer_id, new = db.record(offer)
        if classification != "FREE_TO_KEEP":
            log.info("Classified %s (%s) as %s; no notification", offer["title"], appid, classification)
        elif new:
            eligible += 1
            log.info("New free-to-keep offer: %s (%s), original %s", offer["title"], appid, money(initial))
            if not dry_run:
                try:
                    send_offer(offer)
                    db.mark_notified(offer_id)
                    sent += 1
                    log.info("Discord notification delivered for %s", appid)
                except Exception as exc:
                    log.error("Discord delivery failed for %s: %s", appid, exc)
        time.sleep(config.APPDETAILS_DELAY)
    if eligible == 0 and not dry_run and config.NOTIFY_EMPTY_SCANS and verification_failures == 0:
        try:
            send_empty_scan(len(listings), datetime.now(timezone.utc).isoformat(timespec="seconds"))
            sent += 1
            log.info("Discord no-offer heartbeat delivered")
        except Exception as exc:
            log.error("Discord heartbeat failed: %s", exc)
    log.info("Scan complete: %d qualifying new offers, %d notifications sent", eligible, sent)
    return eligible, sent


def run(db: Database, steam: SteamClient) -> None:
    global STOP
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    delay = config.POLL_INTERVAL
    while not STOP:
        started = time.monotonic()
        try:
            scan_once(db, steam)
            delay = config.POLL_INTERVAL
        except Exception as exc:
            delay = min(max(config.POLL_INTERVAL, delay * 2), 21600)
            log.exception("Scan failed (%s); retrying in %s seconds", type(exc).__name__, delay)
        log.info("Next scan in %s seconds", delay)
        until = time.monotonic() + max(1, delay - (time.monotonic() - started))
        while not STOP and time.monotonic() < until:
            time.sleep(min(1, until - time.monotonic()))
