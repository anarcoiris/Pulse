"""
mouser_fetcher.py
=================
Mouser Search API v1 provider (sanctioned, key-based). Live price breaks, stock, lead time.

API key: env ``MOUSER_API_KEY`` or repo-root ``.env``. Without a key the provider is inert
(returns no results) so offline/test runs never fabricate data.

Limits (Mouser): ~30 requests/min, ~1000/day -> a process-wide throttle is applied.
Currency/language follow the Mouser account locale (e.g. EUR + Spanish for ES accounts);
``currency`` is carried on every result and ``unit_price_usd`` is only set for USD.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.logger import logger
from core.providers.base_provider import BaseComponentProvider, ProviderComponentResult
from core.providers.secrets import get_secret

_BASE = "https://api.mouser.com/api/v1/search"
_MIN_INTERVAL_S = 2.1          # keeps us under 30 req/min
_lock = threading.Lock()
_last_call = [0.0]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _looks_like_mpn(q: str) -> bool:
    """Single token with digits (e.g. 'CL21A106KOQNNNE', 'AMS1117-3.3'), not prose like 'R 10k'."""
    q = q.strip()
    return bool(q) and " " not in q and any(ch.isdigit() for ch in q) and len(q) >= 4


class MouserProviderFetcher(BaseComponentProvider):
    """Live lookups against the Mouser Search API."""

    def __init__(self, api_key: Optional[str] = None, timeout: float = 15.0):
        self._key = api_key or get_secret("MOUSER_API_KEY")
        self.timeout = timeout

    @property
    def provider_name(self) -> str:
        return "mouser"

    @property
    def enabled(self) -> bool:
        return bool(self._key)

    # ── public API ───────────────────────────────────────────────
    def search(self, query: str, limit: int = 10) -> List[ProviderComponentResult]:
        if not self.enabled or not query.strip():
            return []
        q = query.strip()
        if _looks_like_mpn(q):
            # Exact first, then "begins with" — and only accept MPN-consistent hits
            for opt in ("Exact", "BeginsWith"):
                parts = self._search_partnumber(q, opt)
                hits = [p for p in parts if self._mpn_matches(q, p)
                        and (p.get("MouserPartNumber") or "").upper() not in ("", "N/A")]
                if hits:
                    parsed = [r for r in (self._parse(p) for p in hits) if r]
                    parsed.sort(key=lambda r: (r.in_stock, r.unit_price is not None), reverse=True)
                    return parsed[:limit]
            return []
        parts = self._search_keyword(q, limit)
        out = [r for r in (self._parse(p) for p in parts[:limit]) if r]
        for r in out:
            r.extra_meta["match"] = "keyword"   # weak match: needs human/MPN confirmation
        return out

    def get_by_part_number(self, part_number: str) -> Optional[ProviderComponentResult]:
        res = self.search(part_number, limit=1)
        return res[0] if res else None

    # ── HTTP ─────────────────────────────────────────────────────
    def _post(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        with _lock:
            wait = _MIN_INTERVAL_S - (time.time() - _last_call[0])
            if wait > 0:
                time.sleep(wait)
            _last_call[0] = time.time()
        req = urllib.request.Request(
            f"{_BASE}/{path}?apiKey={self._key}",
            data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            logger.warning("mouser_fetcher", f"HTTP {e.code} on {path}")
            return {}
        except Exception as e:  # network/offline
            logger.warning("mouser_fetcher", f"Request failed on {path}: {type(e).__name__}")
            return {}
        errs = data.get("Errors") or []
        if errs:
            logger.warning("mouser_fetcher", f"API errors: {[x.get('Message') for x in errs]}")
        return data

    def _search_partnumber(self, mpn: str, option: str = "Exact") -> List[Dict[str, Any]]:
        data = self._post("partnumber", {"SearchByPartRequest": {
            "mouserPartNumber": mpn, "partSearchOptions": option}})
        return ((data.get("SearchResults") or {}).get("Parts")) or []

    def _search_keyword(self, keyword: str, limit: int) -> List[Dict[str, Any]]:
        data = self._post("keyword", {"SearchByKeywordRequest": {
            "keyword": keyword, "records": max(1, min(limit, 50)), "startingRecord": 0,
            "searchOptions": "", "searchWithYourSignUpLanguage": ""}})
        return ((data.get("SearchResults") or {}).get("Parts")) or []

    # ── parsing ──────────────────────────────────────────────────
    @staticmethod
    def _mpn_matches(query: str, part: Dict[str, Any]) -> bool:
        q = _norm(query)
        return any(_norm(part.get(k, "")).startswith(q) or q.startswith(_norm(part.get(k, "")) or "\0")
                   for k in ("ManufacturerPartNumber", "MouserPartNumber"))

    @staticmethod
    def _int(v: Any) -> Optional[int]:
        m = re.search(r"\d+", str(v or "").replace(".", "").replace(",", ""))
        return int(m.group()) if m else None

    def _parse(self, p: Dict[str, Any]) -> Optional[ProviderComponentResult]:
        try:
            tiers = [{"qty": int(b.get("Quantity") or 1), "price": float(b.get("RawPrice") or 0.0)}
                     for b in (p.get("PriceBreaks") or []) if b.get("RawPrice") is not None]
            currency = next((b.get("Currency") for b in (p.get("PriceBreaks") or []) if b.get("Currency")), "USD")
            stock = self._int(p.get("AvailabilityInStock")) or 0
            pkg_qty = next((a.get("AttributeValue") for a in (p.get("ProductAttributes") or [])
                            if "paquete" in str(a.get("AttributeName", "")).lower()
                            or "package" in str(a.get("AttributeName", "")).lower()), None)
            return ProviderComponentResult(
                provider="mouser",
                part_number=p.get("MouserPartNumber") or "",
                mpn=p.get("ManufacturerPartNumber") or "",
                manufacturer=p.get("Manufacturer") or "",
                description=p.get("Description") or "",
                package="",                      # not exposed by Mouser search API
                mounting_type="",
                stock_count=stock,
                price_tiers=tiers,
                library_type="distributor",
                datasheet_url=p.get("DataSheetUrl") or "",
                unit_price=tiers[0]["price"] if tiers else None,
                currency=currency,
                data_source="live",
                fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                lead_time_days=self._int(p.get("LeadTime")),
                extra_meta={
                    "product_url": p.get("ProductDetailUrl") or "",
                    "category": p.get("Category") or "",
                    "rohs": p.get("ROHSStatus") or "",
                    "lifecycle": p.get("LifecycleStatus"),
                    "min_qty": self._int(p.get("Min")),
                    "mult": self._int(p.get("Mult")),
                    "on_order": p.get("AvailabilityOnOrder") or [],
                    "factory_stock": self._int(p.get("FactoryStock")),
                    "standard_pack_qty": self._int(pkg_qty),
                    "suggested_replacement": p.get("SuggestedReplacement") or "",
                },
            )
        except Exception as err:
            logger.warning("mouser_fetcher", f"Error parsing Mouser item: {err}")
            return None
