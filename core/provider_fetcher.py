"""
provider_fetcher.py
===================
Unified Provider Fetch Manager for PulseLab Component Supply Chain Integration.

Coordinates JLCPCB (LCSC), PCBWay (quote-backed) and Mouser (live API) with local disk caching.
Cache schema v2: entries written by older versions (which contained fabricated price/stock)
are discarded on load.
"""
import json
import re
import time
from pathlib import Path
from typing import List, Dict, Optional, Any

from core.providers.base_provider import BaseComponentProvider, ProviderComponentResult
from core.providers.jlcpcb_fetcher import JLCPCBProviderFetcher
from core.providers.pcbway_fetcher import PCBWayProviderFetcher
from core.providers.mouser_fetcher import MouserProviderFetcher, _looks_like_mpn
from core.logger import logger

_HERE = Path(__file__).resolve().parent
_CACHE_DIR = _HERE.parent / "knowledge" / "cache"
_CACHE_FILE = _CACHE_DIR / "provider_components_cache.json"
_CACHE_SCHEMA = 2
_LCSC_RE = re.compile(r"^C\d+$", re.I)


class ProviderFetchManager:
    """Gestor unificado de búsqueda de componentes entre proveedores (JLCPCB, PCBWay, Mouser)."""

    def __init__(self, ttl_seconds: int = 86400, enable_mouser: Optional[bool] = None):
        self.ttl = ttl_seconds
        self.providers: Dict[str, BaseComponentProvider] = {
            "jlcpcb": JLCPCBProviderFetcher(),
            "pcbway": PCBWayProviderFetcher(),
        }
        mouser = MouserProviderFetcher()
        if (enable_mouser is None and mouser.enabled) or (enable_mouser and mouser.enabled):
            self.providers["mouser"] = mouser
        self._cache: Dict[str, Any] = {}
        self._load_cache()

    # ── cache ────────────────────────────────────────────────────
    def _load_cache(self) -> None:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        if _CACHE_FILE.exists():
            try:
                with open(_CACHE_FILE, "r", encoding="utf-8") as f:
                    self._cache = json.load(f)
            except Exception as e:
                logger.warning("provider_fetcher", f"Error loading cache: {e}")
                self._cache = {}
        if self._cache.get("_schema") != _CACHE_SCHEMA:
            self._cache = {"_schema": _CACHE_SCHEMA}

    def _save_cache(self) -> None:
        try:
            _CACHE_DIR.mkdir(parents=True, exist_ok=True)
            with open(_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.warning("provider_fetcher", f"Error saving cache: {e}")

    # ── query routing ────────────────────────────────────────────
    @staticmethod
    def _mouser_query(query: str) -> Optional[str]:
        """Mouser is only queried with a real MPN (saves the ~1000/day quota, avoids fuzzy hits)."""
        from core.component_db import ComponentDB
        q = query.strip()
        comp = ComponentDB().get(q)
        if comp and comp._raw.get("mpn"):
            return comp._raw["mpn"]
        if _looks_like_mpn(q) and not _LCSC_RE.match(q):
            return q
        return None

    def search_all_providers(self, query: str, limit: int = 5) -> Dict[str, List[ProviderComponentResult]]:
        """Busca en todos los proveedores registrados. Returns provider_name -> results."""
        cache_key = f"search:{query.lower().strip()}"
        now = time.time()
        entry = self._cache.get(cache_key)
        if entry and now - entry.get("timestamp", 0) < self.ttl:
            return {p: [ProviderComponentResult(**it) for it in items]
                    for p, items in entry.get("data", {}).items()}

        results: Dict[str, List[ProviderComponentResult]] = {}
        for p_name, provider in self.providers.items():
            try:
                if p_name == "mouser":
                    mq = self._mouser_query(query)
                    results[p_name] = provider.search(mq, limit=limit) if mq else []
                else:
                    results[p_name] = provider.search(query, limit=limit)
            except Exception as e:
                logger.warning("provider_fetcher", f"Error querying provider {p_name}: {e}")
                results[p_name] = []

        self._cache[cache_key] = {
            "timestamp": now,
            "data": {p: [it.__dict__ for it in items] for p, items in results.items()},
        }
        self._save_cache()
        return results

    # ── comparison ───────────────────────────────────────────────
    @staticmethod
    def _summary(best: Optional[ProviderComponentResult]) -> Dict[str, Any]:
        if not best:
            return {"part_number": "N/A", "mpn": "N/A", "manufacturer": "N/A", "stock": None,
                    "unit_price_usd": 0.0, "unit_price": None, "currency": "", "price_tiers": [],
                    "library_type": "N/A", "datasheet_url": "N/A", "in_stock": False,
                    "data_source": "unverified", "fetched_at": "", "lead_time_days": None, "meta": {}}
        return {
            "part_number": best.part_number,
            "mpn": best.mpn,
            "manufacturer": best.manufacturer,
            "stock": best.stock_count,
            "unit_price_usd": best.unit_price_usd,
            "unit_price": best.unit_price,
            "currency": best.currency,
            "price_tiers": best.price_tiers,
            "library_type": best.library_type,
            "datasheet_url": best.datasheet_url,
            "in_stock": best.in_stock,
            "data_source": best.data_source,
            "fetched_at": best.fetched_at,
            "lead_time_days": best.lead_time_days,
            "meta": best.extra_meta,
        }

    def get_component_comparison(self, mpn_or_query: str) -> Dict[str, Any]:
        """Comparativa lado a lado entre proveedores para la toma de decisiones humanas."""
        raw = self.search_all_providers(mpn_or_query, limit=5)
        best = {p: (raw.get(p) or [None])[0] for p in ("jlcpcb", "pcbway", "mouser")}
        comparison = {"query": mpn_or_query}
        for p, b in best.items():
            comparison[p] = self._summary(b)
        comparison["recommendation"] = self._recommend_supplier(best["jlcpcb"], best["pcbway"], best["mouser"])
        return comparison

    @staticmethod
    def _recommend_supplier(jlc: Optional[ProviderComponentResult],
                            pcbway: Optional[ProviderComponentResult],
                            mouser: Optional[ProviderComponentResult] = None) -> str:
        if not any((jlc, pcbway, mouser)):
            return "No provider options available."
        notes = []
        if pcbway and pcbway.data_source == "quote":
            notes.append(f"PCBWay quoted {pcbway.part_number} @ ${pcbway.unit_price:.3f} "
                         f"({pcbway.extra_meta.get('quote_id')}, {pcbway.fetched_at})")
        if jlc and jlc.data_source == "live" and jlc.in_stock:
            notes.append(f"JLCPCB {jlc.part_number} {jlc.library_type}, stock {jlc.stock_count}")
        if mouser and mouser.data_source == "live":
            price = f"{mouser.unit_price:.3f} {mouser.currency}" if mouser.unit_price is not None else "n/a"
            notes.append(f"Mouser {mouser.part_number}: stock {mouser.stock_count}, {price} @1")
        if notes:
            return " | ".join(notes)
        ref = (pcbway or jlc or mouser).part_number
        return f"Unverified: {ref} resolved locally; no live price/stock or quote on record."
