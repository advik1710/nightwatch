"""NIGHTWATCH command-line entry point."""
from __future__ import annotations

import argparse
import logging
from logging.handlers import RotatingFileHandler
import sys
import os

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows development host
    fcntl = None

import config
from database import Database
from discord_notify import send_test
from scheduler import run, scan_once
from steam import SteamClient


def setup_logging() -> None:
    config.LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, config.LOG_LEVEL, logging.INFO)
    fmt = logging.Formatter("[%(asctime)s] %(levelname)s %(message)s", datefmt="%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(level)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)
    file_handler = RotatingFileHandler(config.LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor Steam zero-price giveaways")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--test", action="store_true", help="Run one scan without sending Discord notifications")
    group.add_argument("--scan-once", action="store_true", help="Run one scan and send qualifying notifications")
    group.add_argument("--test-discord", action="store_true", help="Send a manual Discord test embed")
    group.add_argument("--status", action="store_true", help="Show database status")
    args = parser.parse_args()
    setup_logging()
    logging.info("NIGHTWATCH INITIALIZING")
    db = None
    lock_handle = None
    try:
        if fcntl is not None:
            lock_path = config.ROOT / "data" / "nightwatch.lock"
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            lock_handle = open(lock_path, "w", encoding="ascii")
            try:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                logging.error("Another NIGHTWATCH process is already running")
                return 2
            lock_handle.write(str(os.getpid()))
            lock_handle.flush()
        db = Database(config.DATABASE_PATH)
        logging.info("Database connected")
        if args.status:
            print("\n".join(f"{key}: {value}" for key, value in db.status().items()))
            return 0
        if args.test_discord:
            send_test()
            logging.info("Discord test notification delivered")
            return 0
        if not args.test and not config.DISCORD_WEBHOOK_URL:
            raise RuntimeError("DISCORD_WEBHOOK_URL is required for live monitoring; set it in .env")
        steam = SteamClient()
        if args.test or args.scan_once:
            eligible, sent = scan_once(db, steam, dry_run=args.test)
            if args.test:
                print(f"Dry run complete: {eligible} qualifying new offer(s); {sent} sent.")
            return 0
        logging.info("Polling every %s seconds; Steam region %s", config.POLL_INTERVAL, config.STEAM_REGION)
        run(db, steam)
        return 0
    except KeyboardInterrupt:
        logging.info("Shutdown requested")
        return 0
    except Exception as exc:
        logging.error("Startup or command failed: %s: %s", type(exc).__name__, exc)
        return 1
    finally:
        if db is not None:
            db.close()
        if lock_handle is not None:
            lock_handle.close()


if __name__ == "__main__":
    sys.exit(main())
