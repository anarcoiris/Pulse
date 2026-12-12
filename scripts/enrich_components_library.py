"""
scripts/enrich_components_library.py
====================================
Audit-driven repair and enrichment of ``knowledge/data/components.json``:
  1. Fix wrong LCSC IDs, non-existent KiCad 10 symbols/footprints, and add real MPNs.
  2. Import real PCBWay BOM quotation(s) via ``scripts.import_pcbway_quote``.
  3. Verify ``footprint_info`` (pin_count, courtyard_mm, mounting_type) from KiCad .kicad_mod.
  4. Populate ``pins`` from KiCad .kicad_sym + ``knowledge/pinouts_library.json``.
  5. Optionally query Mouser API live (``--mouser``) to populate Mouser SKUs,
     price breaks, stock, lead time, and missing datasheets.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.providers.mouser_fetcher import MouserProviderFetcher
from knowledge.kicad_symbol_parser import KiCadSymbolParser
from scripts.import_pcbway_quote import import_quote_into_db
from scripts.kicad_fp_info import footprint_info

ROOT = Path(__file__).resolve().parents[1]
COMP_FILE = ROOT / "knowledge" / "data" / "components.json"
PINOUTS_FILE = ROOT / "knowledge" / "pinouts_library.json"

# Verified MPNs, variants, LCSC corrections, and valid KiCad 10 symbol/footprint IDs
COMPONENT_FIXES: Dict[str, Dict[str, Any]] = {
    "ESP32-S3-WROOM-1": {
        "mpn": "ESP32-S3-WROOM-1-N8R8",
        "manufacturer_pn_variants": ["ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1-N8", "ESP32-S3-WROOM-1-N16R8"],
        "alternatives": [
            {"id": "ESP32-S3-WROOM-1U-N8R8", "reason": "IPEX/U.FL external-antenna variant (smaller courtyard, no antenna keepout)"},
            {"id": "ESP32-WROOM-32", "reason": "Drop-in alternative if USB OTG hardware native features are not required"},
            {"id": "RP2040", "reason": "Dual-core ARM alternative for non-wireless applications"},
        ],
    },
    "ESP32-WROOM-32": {
        "mpn": "ESP32-WROOM-32E-N4",
        "manufacturer_pn_variants": ["ESP32-WROOM-32", "ESP32-WROOM-32E", "ESP32-WROOM-32-N4"],
    },
    "ESP8266-ESP-12F": {"mpn": "ESP-12F", "kicad_footprint": "RF_Module:ESP-12E"},
    "STM32F103C8T6": {"mpn": "STM32F103C8T6"},
    "STM32F411CEU6": {
        "mpn": "STM32F411CEU6",
        "kicad_footprint": "Package_DFN_QFN:QFN-48-1EP_7x7mm_P0.5mm_EP5.6x5.6mm",
    },
    "RP2040": {"mpn": "SC0914(7)", "manufacturer_pn_variants": ["RP2040", "SC0914(13)"]},
    "ATmega328P": {"mpn": "ATMEGA328P-AU", "kicad_symbol": "MCU_Microchip_ATmega:ATmega328P-A"},
    "ATTiny85": {"mpn": "ATTINY85-20SU", "kicad_symbol": "MCU_Microchip_ATtiny:ATtiny85-20S"},
    "CC1101_MODULE": {
        "mpn": "CC1101",
        "jlcpcb_part": "",
        "kicad_symbol": "Connector_Generic:Conn_02x04_Odd_Even",
        "kicad_footprint": "Connector_PinSocket_2.54mm:PinSocket_2x04_P2.54mm_Vertical",
        "notes": "Sub-1GHz 8-pin module carrier (2x4 2.54mm socket, e.g. Wurth 61300821121 / C2897384); placeholder C99000 removed.",
    },
    "NRF24L01_MODULE": {
        "mpn": "NRF24L01+",
        "jlcpcb_part": "",
        "kicad_symbol": "RF:NRF24L01_Breakout",
        "kicad_footprint": "RF_Module:nRF24L01_Breakout",
        "notes": "2.4GHz 8-pin transceiver breakout (2x4 2.54mm socket); placeholder C99001 removed.",
    },
    "AMS1117-3.3": {"mpn": "AMS1117-3.3"},
    "AMS1117-5.0": {"mpn": "AMS1117-5.0"},
    "AP2112K-3.3": {"mpn": "AP2112K-3.3TRG1", "manufacturer_pn_variants": ["AP2112K-3.3"]},
    "ME6211C33M5G": {"mpn": "ME6211C33M5G-N", "kicad_symbol": "Regulator_Linear:ME6211C33M5"},
    "LM2596S-5.0": {"mpn": "LM2596S-5.0/NOPB", "kicad_symbol": "Regulator_Switching:LM2596S-5"},
    "MP2307DN": {"mpn": "MP2307DN-LF-Z"},
    "MT3608": {"mpn": "MT3608"},
    "TP4056": {
        "mpn": "TP4056",
        "kicad_symbol": "Battery_Management:TP4056-42-ESOP8",
        "kicad_footprint": "Package_SO:HSOP-8-1EP_3.9x4.9mm_P1.27mm_EP2.41x3.1mm",
    },
    "DW01A": {"mpn": "DW01A"},
    "FS8205A": {"mpn": "FS8205A"},
    "CH340G": {"mpn": "CH340G"},
    "CH340C": {"mpn": "CH340C", "kicad_footprint": "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm"},
    "CP2102N": {"mpn": "CP2102N-A02-GQFN28", "kicad_symbol": "Interface_USB:CP2102N-Axx-xQFN28"},
    "FT232RL": {"mpn": "FT232RL-REEL", "manufacturer_pn_variants": ["FT232RL"]},
    "USBLC6-2SC6": {"mpn": "USBLC6-2SC6"},
    "USB_C_TYPE-C-31-M-12": {
        "mpn": "TYPE-C-31-M-12",
        "kicad_symbol": "Connector:USB_C_Receptacle_USB2.0_16P",
    },
    "DM3AT-SF-PEJM5": {
        "mpn": "DM3AT-SF-PEJM5",
        "kicad_symbol": "Connector:Micro_SD_Card_Det_Hirose_DM3AT",
        "kicad_footprint": "Connector_Card:microSD_HC_Hirose_DM3AT-SF-PEJM5",
    },
    "OLED_0.96_I2C": {
        "mpn": "SSD1306-0.96-I2C-4P",
        "jlcpcb_part": "",
        "notes": "4-pin 2.54mm I2C OLED display header (SSD1306). Cleared erroneous C2897384 (2x4 Wurth socket).",
    },
    "ILI9341_TFT_SPI": {
        "mpn": "ILI9341-TFT-14P",
        "jlcpcb_part": "",
        "kicad_symbol": "Connector_Generic:Conn_01x14",
        "notes": "14-pin 2.54mm SPI TFT module header (ILI9341). Cleared unverified C2897385.",
    },
    "Conn_02x09_Flipper": {
        "mpn": "61301811121",
        "manufacturer": "Wurth Elektronik",
        "jlcpcb_part": "C2897383",
        "kicad_footprint": "Custom:Flipper_Zero_GPIO",
        "notes": "Flipper Zero GPIO 18-pin 2.54mm header (quote T-2Y11W644080A uses 61301811121 / C2897383).",
    },
    "SW_SPST_EVQPE1": {
        "mpn": "EVQ-PE105K",
        "manufacturer_pn_variants": ["EVQ-P1D05M", "EVQ-PE1"],
        "notes": "Panasonic EVQ-PE1 series 6x6mm SMD tactile switch (LCSC C318884 is generic 4-pin; quote T-2Y11W644080A uses EVQ-P1D05M / C139797).",
    },
    "LED_0603_BLUE": {"mpn": "19-217/BHC-ZL1M2RY/3T"},
    "R_0402_5.1K": {"mpn": "0402WGF5101TCE", "manufacturer": "UNI-ROYAL", "manufacturer_pn_variants": ["RC0402FR-075K1L"]},
    "C_0603_100NF": {"mpn": "CL10B104KB8NNNC"},
    "C_0805_10UF": {"mpn": "CL21A106KOQNNNE"},
    "NE555P": {"mpn": "NE555P", "kicad_symbol": "Timer:NE555P"},
    "LM358": {"mpn": "LM358DR", "manufacturer_pn_variants": ["LM358", "LM358P"]},
    "2N7002": {"mpn": "2N7002", "manufacturer_pn_variants": ["2N7002,215", "2N7002LT1G"]},
    "AO3401A": {"mpn": "AO3401A"},
}

# Pinouts for ICs without a built-in KiCad 10 symbol
VERIFIED_EXTRA_PINS: Dict[str, Dict[str, Dict[str, str]]] = {
    "MP2307DN": {
        "1": {"name": "BS", "role": "passive"},
        "2": {"name": "IN", "role": "power_in"},
        "3": {"name": "SW", "role": "power_out"},
        "4": {"name": "GND", "role": "power_in"},
        "5": {"name": "FB", "role": "input"},
        "6": {"name": "COMP", "role": "passive"},
        "7": {"name": "EN", "role": "input"},
        "8": {"name": "SS", "role": "passive"},
        "9": {"name": "EP_GND", "role": "power_in"},
    },
    "FS8205A": {
        "1": {"name": "D1", "role": "passive"},
        "2": {"name": "S1", "role": "passive"},
        "3": {"name": "S1", "role": "passive"},
        "4": {"name": "G1", "role": "input"},
        "5": {"name": "G2", "role": "input"},
        "6": {"name": "S2", "role": "passive"},
        "7": {"name": "S2", "role": "passive"},
        "8": {"name": "D2", "role": "passive"},
    },
}


def _kicad_symbol_root() -> Optional[Path]:
    for pat in (
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\KiCad\*\share\kicad\symbols"),
        r"C:\Program Files\KiCad\*\share\kicad\symbols",
        "/usr/share/kicad/symbols",
    ):
        hits = sorted(glob.glob(pat))
        if hits:
            return Path(hits[-1])
    return None


def _load_symbol_pins(sym_root: Optional[Path], sym_id: str, parser: KiCadSymbolParser, cache: dict) -> Optional[dict]:
    if not sym_root or ":" not in sym_id:
        return None
    lib, name = sym_id.split(":", 1)
    if lib not in cache:
        p = sym_root / f"{lib}.kicad_sym"
        cache[lib] = {s["lib_id"]: s for s in parser.parse_library(str(p))} if p.exists() else {}
    sym = cache[lib].get(name)
    if not sym or not sym.get("pins"):
        return None
    return {
        num: {"name": pname, "role": sym["pin_types"].get(num, "unspecified")}
        for num, pname in sym["pins"].items()
    }


def _pinouts_fallback(comp_id: str, pinouts: dict) -> Optional[dict]:
    key_map = {"ESP32-S3-WROOM-1": "ESP32-S3", "ESP32-S3-WROOM-1U-N8R8": "ESP32-S3",
               "CP2102N": "CP2102", "CC1101_MODULE": "CC1101", "NRF24L01_MODULE": "nRF24",
               "OLED_0.96_I2C": "SSD1306", "Conn_02x09_Flipper": "Flipper_Zero"}
    entry = pinouts.get(comp_id) or pinouts.get(key_map.get(comp_id, ""))
    if not entry or not isinstance(entry.get("pins"), dict):
        return None
    out = {}
    for k, v in entry["pins"].items():
        if isinstance(v, dict):
            out[str(k)] = {"name": v.get("name", ""), "role": v.get("role", "unspecified")}
        else:
            out[str(k)] = {"name": str(v), "role": "unspecified"}
    return out


def enrich(run_mouser: bool = False, quote_paths: Optional[List[Path]] = None,
           only_ids: Optional[List[str]] = None) -> None:
    comps: List[Dict[str, Any]] = json.loads(COMP_FILE.read_text(encoding="utf-8"))

    # 1. Apply verified fixes
    for c in comps:
        patch = COMPONENT_FIXES.get(c["id"])
        if patch:
            c.update(patch)
        src = c.setdefault("sourcing", {})
        if c.get("jlcpcb_part"):
            src["lcsc"] = c["jlcpcb_part"]
        elif "jlcpcb_part" in (patch or {}):
            src["lcsc"] = ""
        src.setdefault("digikey", "")
        src.setdefault("mouser", "")
        src.setdefault("pcbway_quotes", [])

    COMP_FILE.write_text(json.dumps(comps, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 2. Import real PCBWay quote(s)
    for qp in (quote_paths or []):
        if qp.exists():
            stats = import_quote_into_db(qp, COMP_FILE)
            print(f"[quote] {qp.name}: {stats}")

    comps = json.loads(COMP_FILE.read_text(encoding="utf-8"))
    sym_root = _kicad_symbol_root()
    parser = KiCadSymbolParser()
    sym_cache: dict = {}
    pinouts = json.loads(PINOUTS_FILE.read_text(encoding="utf-8")) if PINOUTS_FILE.exists() else {}

    # 3. Verify footprints from .kicad_mod + populate pins from .kicad_sym / pinouts_library
    fp_ok, pins_ok = 0, 0
    for c in comps:
        fi = c.setdefault("footprint_info", {})
        info = footprint_info(c.get("kicad_footprint", ""))
        if info:
            fp_ok += 1
            fi["pin_count"] = info["pin_count"]
            fi["mounting_type"] = info["mounting_type"]
            fi["verified_source"] = info["source"]
            if info.get("courtyard_mm"):
                fi["courtyard_mm"] = info["courtyard_mm"]
                if not fi.get("dimensions_mm"):
                    fi["dimensions_mm"] = info["courtyard_mm"] + [1.0]
        if not c.get("pins"):
            pin_map = _pinouts_fallback(c["id"], pinouts) or VERIFIED_EXTRA_PINS.get(c["id"])
            if not pin_map:
                pin_map = _load_symbol_pins(sym_root, c.get("kicad_symbol", ""), parser, sym_cache)
            if pin_map:
                c["pins"] = pin_map
        if c.get("pins"):
            pins_ok += 1

    print(f"[kicad] footprints verified on disk: {fp_ok}/{len(comps)} | pin maps: {pins_ok}/{len(comps)}")

    # 4. Live Mouser enrichment
    if run_mouser:
        mouser = MouserProviderFetcher()
        if not mouser.enabled:
            print("[mouser] skipped (no MOUSER_API_KEY)")
        else:
            hits = 0
            for c in comps:
                if only_ids and c["id"] not in only_ids:
                    continue
                mpn = c.get("mpn") or ""
                if not mpn or mpn.endswith("-4P") or mpn.endswith("-14P") or mpn in ("CC1101", "NRF24L01+"):
                    continue
                res = mouser.search(mpn, limit=1)
                src = c.setdefault("sourcing", {})
                if res:
                    r = res[0]
                    hits += 1
                    src["mouser"] = r.part_number
                    src["price_tiers"] = r.price_tiers
                    src["unit_price"] = r.unit_price
                    src["currency"] = r.currency
                    src["stock"] = r.stock_count
                    src["lead_time_days"] = r.lead_time_days
                    src["rohs"] = r.extra_meta.get("rohs", "")
                    src["checked_at"] = r.fetched_at
                    if r.datasheet_url and not c.get("datasheet"):
                        c["datasheet"] = r.datasheet_url
                    if r.description and not c.get("description"):
                        c["description"] = r.description
                    print(f"  + {c['id']:24s} -> Mouser {r.part_number:22s} stock={r.stock_count} price={r.unit_price} {r.currency}")
                else:
                    print(f"  - {c['id']:24s} (MPN={mpn}): no exact Mouser match")
            print(f"[mouser] enriched {hits}/{len(comps)} components")

    COMP_FILE.write_text(json.dumps(comps, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mouser", action="store_true", help="Query Mouser Search API for live SKU/price/stock")
    ap.add_argument("--quote", type=Path, action="append", default=[])
    ap.add_argument("--only", nargs="*", default=None, help="Limit Mouser queries to specific component IDs")
    args = ap.parse_args()
    default_q = ROOT / "T-2Y11W644080A-20units-pcbway_bom(2026-08-31).xls"
    quotes = args.quote or ([default_q] if default_q.exists() else [])
    enrich(run_mouser=args.mouser, quote_paths=quotes, only_ids=args.only)
