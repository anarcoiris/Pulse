"""
pcbway_fetcher.py
=================
PCBWay turnkey-assembly provider for PulseLab.

PCBWay has NO public parts catalogue/API: it quotes per uploaded BOM and buys from
LCSC, Digi-Key, Mouser, Arrow, Farnell... (its Partner API needs separate credentials
and covers PCB/SMT quoting & orders, not part search).

Therefore this provider is backed by *observed* PCBWay BOM quotations stored in
``components.json -> sourcing.pcbway_quotes`` (imported with
``scripts/import_pcbway_quote.py``):

  * part known + has quote  -> data_source="quote", price = latest quoted unit price (USD)
  * part known, no quote    -> data_source="unverified", price/stock None, part_number = vendor
                               part PCBWay would buy (LCSC) or MPN
  * part unknown            -> []
"""
from typing import Any, Dict, List, Optional

from core.providers.base_provider import BaseComponentProvider, ProviderComponentResult


class PCBWayProviderFetcher(BaseComponentProvider):
    """PCBWay provider backed by imported real quotations (no fabricated values)."""

    @property
    def provider_name(self) -> str:
        return "pcbway"

    def search(self, query: str, limit: int = 10) -> List[ProviderComponentResult]:
        from core.component_db import ComponentDB
        db = ComponentDB()
        comps: List[Dict[str, Any]] = []
        exact = db.get(query)
        if exact:
            comps.append(exact.to_dict())
        for m in db.search(query, top_k=limit):
            if not any(c.get("id") == m["component"].get("id") for c in comps):
                comps.append(m["component"])
        return [self._from_component(c) for c in comps[:limit]]

    def get_by_part_number(self, part_number: str) -> Optional[ProviderComponentResult]:
        res = self.search(part_number, limit=1)
        return res[0] if res else None

    @staticmethod
    def latest_quote(component: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        quotes = [q for q in (component.get("sourcing", {}) or {}).get("pcbway_quotes", [])
                  if q.get("unit_price") is not None]
        if not quotes:
            return None
        return sorted(quotes, key=lambda q: (q.get("date", ""), -float(q["unit_price"])))[-1]

    def _from_component(self, c: Dict[str, Any]) -> ProviderComponentResult:
        src = c.get("sourcing", {}) or {}
        fi = c.get("footprint_info", {}) or {}
        mpn = c.get("mpn") or c.get("id", "")
        vendor_pn = src.get("lcsc") or c.get("jlcpcb_part") or mpn
        q = self.latest_quote(c)
        base = dict(
            provider="pcbway",
            mpn=mpn,
            manufacturer=c.get("manufacturer", ""),
            description=c.get("description") or c.get("notes") or c.get("category", ""),
            package=fi.get("package", ""),
            mounting_type=fi.get("mounting_type", "SMD"),
            library_type="standard",
            datasheet_url=c.get("datasheet", ""),
        )
        if q:
            all_q = src.get("pcbway_quotes", [])
            return ProviderComponentResult(
                **base,
                part_number=q.get("vendor_part") or vendor_pn,
                unit_price=float(q["unit_price"]),
                currency=q.get("currency", "USD"),
                price_tiers=[{"qty": q.get("build_qty", 1), "price": float(q["unit_price"])}],
                data_source="quote",
                fetched_at=q.get("date", ""),
                extra_meta={
                    "quote_id": q.get("quote_id"),
                    "build_qty": q.get("build_qty"),
                    "lead_time": q.get("lead_time"),
                    "quoted_prices": sorted({float(x["unit_price"]) for x in all_q if x.get("unit_price") is not None}),
                    "note": "PCBWay quoted price; stock not reported by PCBWay",
                },
            )
        return ProviderComponentResult(
            **base,
            part_number=vendor_pn,
            data_source="unverified",
            extra_meta={"note": "No PCBWay quote on record; price/stock unknown"},
        )
