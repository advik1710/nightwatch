"""Conservative classification of Steam's zero-price promotional offers."""
from __future__ import annotations

import re
from typing import Any

FREE_WEEKEND_RE = re.compile(r"free\s*week(?:end)?|play\s+for\s+free|trial\s+weekend", re.I)


def classify_offer(listing: dict[str, Any], details: dict[str, Any]) -> str:
    """Return FREE_TO_KEEP only when storefront price evidence supports it."""
    text = " ".join(str(listing.get(k, "")) for k in ("name", "title", "label", "discount_label", "html"))
    if listing.get("is_free_weekend") or details.get("is_free_weekend") or FREE_WEEKEND_RE.search(text):
        return "FREE_WEEKEND"
    if details.get("is_free") is True:
        return "PERMANENTLY_FREE"

    overview = details.get("price_overview")
    if not isinstance(overview, dict):
        return "UNKNOWN"
    try:
        initial = int(overview["initial"])
        final = int(overview["final"])
        discount = int(overview["discount_percent"])
    except (KeyError, TypeError, ValueError):
        return "UNKNOWN"
    if final == 0 and initial > 0 and discount == 100:
        return "FREE_TO_KEEP"
    if details.get("is_free") is True or (initial == 0 and final == 0):
        return "PERMANENTLY_FREE"
    return "UNKNOWN"
