"""
scripts/import_pcbway_quote.py
==============================
Parse a PCBWay BOM Quotation (.xls / .xlsx) and merge real quoted prices,
vendor SKUs (LCSC/Digi-Key/Mouser), and new MPNs into ``knowledge/data/components.json``.

Usage:
    python -m scripts.import_pcbway_quote T-2Y11W644080A-20units-pcbway_bom(2026-08-31).xls
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from scripts.kicad_fp_info import footprint_info

ROOT = Path(__file__).resolve().parents[1]
COMP_FILE = ROOT / "knowledge" / "data" / "components.json"

# Canonical templates for common quoted MPNs not yet in components.json
NEW_PART_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "0603WAF1002T5E": {
        "id": "R_0603_10K",
        "category": "Passive",
        "family": "Thick Film Resistor",
        "subcategory": "resistor_0603",
        "kicad_symbol": "Device:R",
        "kicad_footprint": "Resistor_SMD:R_0603_1608Metric",
        "package": "0603 SMD",
        "params": {"resistance_ohm": 10000, "tolerance_pct": 1.0, "power_w": 0.1, "max_voltage_v": 75},
    },
    "0603WAF3300T5E": {
        "id": "R_0603_330R",
        "category": "Passive",
        "family": "Thick Film Resistor",
        "subcategory": "resistor_0603",
        "kicad_symbol": "Device:R",
        "kicad_footprint": "Resistor_SMD:R_0603_1608Metric",
        "package": "0603 SMD",
        "params": {"resistance_ohm": 330, "tolerance_pct": 1.0, "power_w": 0.1, "max_voltage_v": 75},
    },
    "0805W8F1002T5E": {
        "id": "R_0805_10K",
        "category": "Passive",
        "family": "Thick Film Resistor",
        "subcategory": "resistor_0805",
        "kicad_symbol": "Device:R",
        "kicad_footprint": "Resistor_SMD:R_0805_2012Metric",
        "package": "0805 SMD",
        "params": {"resistance_ohm": 10000, "tolerance_pct": 1.0, "power_w": 0.125, "max_voltage_v": 150},
    },
    "BAT54C,215": {
        "id": "BAT54C",
        "category": "Discrete",
        "family": "Schottky Diode",
        "subcategory": "dual_schottky_common_cathode",
        "kicad_symbol": "Diode:BAT54C",
        "kicad_footprint": "Package_TO_SOT_SMD:SOT-23",
        "package": "SOT-23",
        "params": {"vrrm_v": 30, "if_avg_a": 0.2, "vf_v": 0.8},
    },
    "19-217/GHC-YR1S2/3T": {
        "id": "LED_0603_GREEN",
        "category": "Opto",
        "family": "LED",
        "subcategory": "indicator_led_0603",
        "kicad_symbol": "Device:LED",
        "kicad_footprint": "LED_SMD:LED_0603_1608Metric",
        "package": "0603 SMD",
        "params": {"color": "Green", "vf_v": 3.2, "if_ma": 20},
    },
    "EVQ-P1D05M": {
        "id": "EVQ-P1D05M",
        "category": "Switch",
        "family": "Tactile Switch",
        "subcategory": "smd_tact_switch",
        "kicad_symbol": "Switch:SW_Push",
        "kicad_footprint": "Button_Switch_SMD:SW_SPST_EVQPE1",
        "package": "SMD 6x6mm",
        "params": {"contact_rating_ma": 50, "voltage_max_v": 12, "travel_mm": 0.25},
    },
    "61300821121": {
        "id": "WURTH_61300821121",
        "category": "Connector",
        "family": "Pin Header / Socket 2.54mm",
        "subcategory": "header_2x4_254mm",
        "kicad_symbol": "Connector_Generic:Conn_02x04_Odd_Even",
        "kicad_footprint": "Connector_PinSocket_2.54mm:PinSocket_2x04_P2.54mm_Vertical",
        "package": "Header-2x4 2.54mm",
        "params": {"pitch_mm": 2.54, "rows": 2, "cols": 4, "current_rating_a": 3.0},
    },
    "ESP32-S3-WROOM-1U-N8R8": {
        "id": "ESP32-S3-WROOM-1U-N8R8",
        "category": "MCU",
        "family": "ESP32-S3",
        "subcategory": "wifi_bt_mcu",
        "kicad_symbol": "RF_Module:ESP32-S3-WROOM-1U",
        "kicad_footprint": "RF_Module:ESP32-S3-WROOM-1U",
        "package": "SMD-41 (IPEX)",
        "params": {"vcc_min_v": 3.0, "vcc_max_v": 3.6, "typical_vcc_v": 3.3, "flash_kb": 8192,
                   "psram_kb": 8192, "sram_kb": 512, "max_freq_mhz": 240, "wifi": True, "bluetooth": True,
                   "antenna": "IPEX/U.FL"},
    },
}


def _norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _parse_quote_meta(raw: pd.DataFrame, path: Path) -> Dict[str, Any]:
    title = str(raw.iloc[0, 0] or "")
    m_id = re.search(r"Product No\.\s*:?\s*([A-Za-z0-9-]+)", title)
    quote_id = m_id.group(1) if m_id else path.stem.split("-")[0]

    m_date = re.search(r"\((\d{4}-\d{2}-\d{2})\)", path.name)
    quote_date = m_date.group(1) if m_date else datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")

    header_row = [str(x or "") for x in raw.iloc[1].tolist()]
    build_qty = 1
    for h in header_row:
        m_qty = re.search(r"Unit Price\s*\((\d+)\s*units?\)", h, re.I)
        if m_qty:
            build_qty = int(m_qty.group(1))
            break

    lead_time = ""
    for _, row in raw.iterrows():
        cells = [str(x).strip() for x in row.tolist() if pd.notna(x)]
        if len(cells) >= 2 and cells[0].lower() == "lead time":
            lead_time = cells[1]

    return {"quote_id": quote_id, "date": quote_date, "build_qty": build_qty, "lead_time": lead_time}


def parse_pcbway_quote(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    raw = pd.read_excel(path, header=None)
    meta = _parse_quote_meta(raw, path)
    df = pd.read_excel(path, header=1)
    df = df[pd.to_numeric(df["Item #"], errors="coerce").notna()].copy()

    price_col = next((c for c in df.columns if "unit price" in str(c).lower()), None)
    rows: List[Dict[str, Any]] = []
    for _, r in df.iterrows():
        price_val = r.get(price_col) if price_col else None
        unit_price = float(price_val) if pd.notna(price_val) else None
        mpn = str(r.get("*Mfg Part #") or "").strip()
        vendor = str(r.get("Vendor Part #") or "").strip() if pd.notna(r.get("Vendor Part #")) else ""
        rows.append({
            "item_no": int(r["Item #"]),
            "designator": str(r.get("*Designator") or "").strip(),
            "qty": int(r.get("*Qty") or 1),
            "manufacturer": str(r.get("Manufacturer") or "").strip(),
            "mpn": mpn,
            "description": str(r.get("Description / Value") or "").strip(),
            "vendor_part": vendor,
            "package": str(r.get("*Package/Footprint") or "").strip(),
            "mount": str(r.get("Mounting Type") or "").strip(),
            "unit_price": unit_price,
            "currency": "USD",
            "note": str(r.get("*PCBWay Note")).strip() if pd.notna(r.get("*PCBWay Note")) else "",
        })
    return meta, rows


def _find_match(comps: List[Dict[str, Any]], mpn: str, vendor: str) -> Optional[Dict[str, Any]]:
    nm = _norm(mpn)
    for c in comps:
        if _norm(c.get("mpn")) == nm or _norm(c.get("id")) == nm:
            return c
        if any(_norm(v) == nm for v in (c.get("manufacturer_pn_variants") or [])):
            return c
    if vendor:
        for c in comps:
            lcsc = (c.get("sourcing") or {}).get("lcsc") or c.get("jlcpcb_part") or ""
            if lcsc.upper() == vendor.upper():
                return c
    return None


def _build_new_component(row: Dict[str, Any]) -> Dict[str, Any]:
    mpn = row["mpn"]
    tpl = NEW_PART_TEMPLATES.get(mpn, {})
    fp = tpl.get("kicad_footprint", "")
    fp_meta = footprint_info(fp) if fp else None
    pin_count = fp_meta["pin_count"] if fp_meta else None
    dims = (fp_meta["courtyard_mm"] + [1.0]) if (fp_meta and fp_meta.get("courtyard_mm")) else None
    mount = fp_meta["mounting_type"] if fp_meta else ("THT" if "hand" in row["mount"].lower() else "SMD")

    vendor = row["vendor_part"]
    is_lcsc = bool(re.match(r"^C\d+$", vendor, re.I))
    return {
        "id": tpl.get("id") or mpn,
        "mpn": mpn,
        "category": tpl.get("category", "Other"),
        "family": tpl.get("family", ""),
        "subcategory": tpl.get("subcategory", ""),
        "manufacturer": row["manufacturer"].split("/")[0].strip(),
        "description": row["description"],
        "jlcpcb_part": vendor if is_lcsc else "",
        "datasheet": "",
        "kicad_symbol": tpl.get("kicad_symbol", ""),
        "kicad_footprint": fp,
        "footprint_info": {
            "package": tpl.get("package") or row["package"],
            "dimensions_mm": dims or [],
            "pin_count": pin_count,
            "mounting_type": mount,
            "verified_source": fp_meta["source"] if fp_meta else None,
        },
        "sourcing": {
            "lcsc": vendor if is_lcsc else "",
            "digikey": "",
            "mouser": "",
            "pcbway_quotes": [],
        },
        "params": tpl.get("params", {}),
        "notes": f"Imported from PCBWay quote ({row['description']}).",
    }


def import_quote_into_db(quote_path: Path, comp_path: Path = COMP_FILE) -> Dict[str, int]:
    meta, rows = parse_pcbway_quote(quote_path)
    comps: List[Dict[str, Any]] = json.loads(comp_path.read_text(encoding="utf-8"))

    stats = {"lines": len(rows), "matched": 0, "created": 0, "quotes_added": 0}
    for row in rows:
        comp = _find_match(comps, row["mpn"], row["vendor_part"])
        if comp is None:
            comp = _build_new_component(row)
            comps.append(comp)
            stats["created"] += 1
        else:
            stats["matched"] += 1

        src = comp.setdefault("sourcing", {})
        if re.match(r"^C\d+$", row["vendor_part"], re.I) and not src.get("lcsc"):
            src["lcsc"] = row["vendor_part"]
        if not comp.get("jlcpcb_part") and src.get("lcsc"):
            comp["jlcpcb_part"] = src["lcsc"]

        quotes = src.setdefault("pcbway_quotes", [])
        key = (meta["quote_id"], row["item_no"], row["designator"])
        if not any((q.get("quote_id"), q.get("item_no"), q.get("designator")) == key for q in quotes):
            quotes.append({
                "quote_id": meta["quote_id"],
                "date": meta["date"],
                "build_qty": meta["build_qty"],
                "item_no": row["item_no"],
                "designator": row["designator"],
                "line_qty": row["qty"],
                "mpn_quoted": row["mpn"],
                "vendor_part": row["vendor_part"],
                "unit_price": row["unit_price"],
                "currency": row["currency"],
                "mount": row["mount"],
                "lead_time": meta["lead_time"],
                "note": row["note"],
            })
            stats["quotes_added"] += 1

    comp_path.write_text(json.dumps(comps, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description="Import a PCBWay BOM quote .xls(x) into components.json")
    ap.add_argument("quote_file", type=Path)
    args = ap.parse_args()
    stats = import_quote_into_db(args.quote_file)
    print(f"Imported {args.quote_file.name}: {stats}")


if __name__ == "__main__":
    main()
