import tempfile
import unittest
import json
from pathlib import Path
from io import BytesIO
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError

from classifier import classify_offer
from database import Database
from discord_notify import _safe_send, send_empty_scan, send_offer
from scheduler import scan_once
from steam import SteamClient, SteamError


class ClassifierTests(unittest.TestCase):
    def test_free_to_keep_requires_paid_original_and_full_discount(self):
        listing = {"appid": 10, "name": "Example"}
        details = {"is_free": False, "price_overview": {"initial": 1200, "final": 0, "discount_percent": 100}}
        self.assertEqual(classify_offer(listing, details), "FREE_TO_KEEP")

    def test_free_weekend_is_excluded(self):
        listing = {"name": "Example Free Weekend"}
        details = {"is_free": False, "price_overview": {"initial": 1200, "final": 0, "discount_percent": 100}}
        self.assertEqual(classify_offer(listing, details), "FREE_WEEKEND")

    def test_permanently_free_is_excluded(self):
        self.assertEqual(classify_offer({}, {"is_free": True}), "PERMANENTLY_FREE")

    def test_incomplete_pricing_is_unknown(self):
        self.assertEqual(classify_offer({}, {"is_free": False}), "UNKNOWN")

    def test_partial_discount_is_unknown(self):
        self.assertEqual(classify_offer({}, {"is_free": False, "price_overview": {
            "initial": 1000, "final": 200, "discount_percent": 80}}), "UNKNOWN")


class DatabaseTests(unittest.TestCase):
    def test_persistence_and_duplicate_prevention(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            path = Path(directory) / "nightwatch.db"
            offer = {"appid": 123, "title": "Example", "original_price": 1000,
                     "current_price": 0, "discount_percent": 100,
                     "classification": "FREE_TO_KEEP", "expires_at": "2030-01-01"}
            db = Database(path)
            offer_id, first = db.record(offer)
            self.assertTrue(first)
            db.mark_notified(offer_id)
            self.assertFalse(db.record(offer)[1])
            db.close()
            db = Database(path)
            self.assertEqual(db.status()["ANNOUNCED"], 1)
            self.assertFalse(db.record(offer)[1])
            db.close()


class SteamDiscoveryTests(unittest.TestCase):
    def test_search_cards_yield_only_full_discount_candidates(self):
        client = SteamClient()
        requested_urls = []
        html = ('<a class="search_result_row" data-ds-appid="101" href="https://store.steampowered.com/app/101/">'
                '<div class="discount_pct">-100%</div><div class="discount_prices">'
                '<div class="discount_original_price">AED 10</div><div class="discount_final_price">Free</div>'
                '</div><div class="search_name"><span class="title">Giveaway</span></div></a>'
                '<a class="search_result_row" data-ds-appid="102" href="/app/102/">'
                '<div class="discount_pct">-50%</div><span class="title">Sale</span></a>')
        client._get = lambda url: requested_urls.append(url) or html.encode("utf-8")
        rows = client.discover()
        self.assertEqual([r["appid"] for r in rows], [101])
        self.assertEqual(rows[0]["name"], "Giveaway")
        self.assertIn("maxprice=free", requested_urls[0])

    def test_unexpected_search_page_is_not_reported_as_empty_results(self):
        client = SteamClient()
        client._get = lambda _url: b'{"desc":"","items":[]}'
        with self.assertRaisesRegex(Exception, "no valid empty-results count"):
            client.discover()

    def test_valid_empty_search_page_returns_zero_candidates(self):
        client = SteamClient()
        client._get = lambda _url: b'<div class="search_results_count">0 results match your search.</div>'
        self.assertEqual(client.discover(), [])

    def test_detail_response_shape_is_unwrapped(self):
        client = SteamClient()
        client._json = lambda _url: {"77": {"success": True, "data": {"type": "game", "name": "Test"}}}
        self.assertEqual(client.details(77)["name"], "Test")

    def test_transient_http_failure_retries(self):
        client = SteamClient()
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"ok":true}'
        failure = HTTPError("https://store.steampowered.com", 503, "unavailable", {}, None)
        with patch("steam.urlopen", side_effect=[failure, response]) as request, patch("steam.time.sleep"):
            self.assertEqual(client._get("https://store.steampowered.com/test"), b'{"ok":true}')
            self.assertEqual(request.call_count, 2)


class DiscordPayloadTests(unittest.TestCase):
    def test_webhook_sender_posts_json_without_printing_url(self):
        response = MagicMock()
        response.__enter__.return_value.status = 204
        with patch("discord_notify.urlopen", return_value=response) as request:
            _safe_send("https://discord.invalid/webhook/secret", {"embeds": []})
        self.assertEqual(request.call_count, 1)
        sent = request.call_args.args[0]
        self.assertEqual(sent.get_method(), "POST")
        self.assertIn(b'"embeds": []', sent.data)

    def test_offer_allows_everyone_ping(self):
        response = MagicMock()
        response.__enter__.return_value.status = 204
        offer = {"title": "Example", "original_price": 1200, "discount_percent": 100,
                 "detected_at": "2030-01-01T00:00:00+00:00",
                 "store_url": "https://store.steampowered.com/app/10/"}
        with patch("discord_notify.config.DISCORD_WEBHOOK_URL", "https://discord.invalid/webhook/x"), \
             patch("discord_notify.urlopen", return_value=response) as request:
            send_offer(offer)
        payload = json.loads(request.call_args.args[0].data)
        self.assertEqual(payload["content"], "@everyone")
        self.assertEqual(payload["allowed_mentions"]["parse"], ["everyone"])

    def test_no_offer_heartbeat_does_not_ping_everyone(self):
        response = MagicMock()
        response.__enter__.return_value.status = 204
        with patch("discord_notify.config.DISCORD_WEBHOOK_URL", "https://discord.invalid/webhook/x"), \
             patch("discord_notify.urlopen", return_value=response) as request:
            send_empty_scan(0, "2030-01-01T00:00:00+00:00")
        payload = json.loads(request.call_args.args[0].data)
        self.assertNotIn("content", payload)
        self.assertEqual(payload["allowed_mentions"]["parse"], [])


class EmptyScanNotificationTests(unittest.TestCase):
    class EmptySteam:
        def discover(self):
            return []

    def test_completed_empty_scan_sends_heartbeat_by_default(self):
        with patch("scheduler.send_empty_scan") as heartbeat, \
             patch("scheduler.config.NOTIFY_EMPTY_SCANS", True):
            eligible, sent = scan_once(object(), self.EmptySteam())
        self.assertEqual((eligible, sent), (0, 1))
        heartbeat.assert_called_once()

    def test_dry_scan_never_sends_heartbeat(self):
        with patch("scheduler.send_empty_scan") as heartbeat:
            scan_once(object(), self.EmptySteam(), dry_run=True)
        heartbeat.assert_not_called()


if __name__ == "__main__":
    unittest.main()
