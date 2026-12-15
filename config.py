"""Environment-backed configuration for NIGHTWATCH (stdlib only)."""
from __future__ import annotations

import os
from pathlib import Path


def _load_env_file(path: Path) -> None:
    """Load simple KEY=VALUE entries without overriding exported variables."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


ROOT = Path(__file__).resolve().parent
_load_env_file(ROOT / ".env")


def _int_env(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


POLL_INTERVAL = _int_env("POLL_INTERVAL", 900, 60)
STEAM_REGION = os.getenv("STEAM_REGION", "AE").strip().upper() or "AE"
STEAM_CURRENCY = os.getenv("STEAM_CURRENCY", "AED").strip().upper() or "AED"
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").strip().upper()
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "data/nightwatch.db"))
if not DATABASE_PATH.is_absolute():
    DATABASE_PATH = ROOT / DATABASE_PATH
LOG_PATH = Path(os.getenv("LOG_PATH", "logs/nightwatch.log"))
if not LOG_PATH.is_absolute():
    LOG_PATH = ROOT / LOG_PATH
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


NOTIFY_EMPTY_SCANS = _bool_env("NOTIFY_EMPTY_SCANS", True)
REQUEST_TIMEOUT = _int_env("REQUEST_TIMEOUT", 20, 5)
APPDETAILS_LIMIT = _int_env("APPDETAILS_LIMIT", 60, 1)
APPDETAILS_DELAY = max(0.25, float(os.getenv("APPDETAILS_DELAY", "1.5")))
STEAM_BASE = "https://store.steampowered.com"
