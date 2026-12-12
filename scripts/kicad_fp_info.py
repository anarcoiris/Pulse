"""
scripts/kicad_fp_info.py
========================
Read pad count and courtyard size straight from KiCad .kicad_mod footprint files,
so library entries carry physically verified pin counts / sizes.
"""
from __future__ import annotations

import glob
import os
import re
from pathlib import Path
from typing import Optional

from knowledge.kicad_symbol_parser import _extract_blocks


def kicad_footprint_root() -> Optional[Path]:
    env = os.environ.get("KICAD10_FOOTPRINT_DIR") or os.environ.get("KICAD_FOOTPRINT_DIR")
    if env and Path(env).exists():
        return Path(env)
    pats = [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\KiCad\*\share\kicad\footprints"),
        r"C:\Program Files\KiCad\*\share\kicad\footprints",
        "/usr/share/kicad/footprints",
        "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints",
    ]
    for p in pats:
        hits = sorted(glob.glob(p))
        if hits:
            return Path(hits[-1])
    return None


_LOCAL_FP_ROOT = Path(__file__).resolve().parents[1] / "knowledge" / "footprints"


def footprint_path(fp_id: str, root: Optional[Path] = None) -> Optional[Path]:
    if ":" not in fp_id:
        return None
    lib, name = fp_id.split(":", 1)
    local_p = _LOCAL_FP_ROOT / f"{lib}.pretty" / f"{name}.kicad_mod"
    if local_p.exists():
        return local_p
    root = root or kicad_footprint_root()
    if not root:
        return None
    p = root / f"{lib}.pretty" / f"{name}.kicad_mod"
    return p if p.exists() else None


_PAD = re.compile(r'\(pad\s+"([^"]*)"\s+(smd|thru_hole|np_thru_hole|connect)')
_START_END = re.compile(r'\(start\s+([-\d.]+)\s+([-\d.]+)\)\s*\(end\s+([-\d.]+)\s+([-\d.]+)\)')


def footprint_info(fp_id: str, root: Optional[Path] = None) -> Optional[dict]:
    """Return {pin_count, courtyard_mm:[w,h], mounting_type, source} or None if not found."""
    p = footprint_path(fp_id, root)
    if not p:
        return None
    txt = p.read_text(encoding="utf-8", errors="ignore")
    pads = _PAD.findall(txt)
    names = {n for n, kind in pads if n and kind != "np_thru_hole"}
    kinds = {kind for _, kind in pads}

    xs, ys = [], []
    for tag in ("fp_line", "fp_rect"):
        for block in _extract_blocks(txt, tag):
            if '"F.CrtYd"' not in block:
                continue
            m = _START_END.search(block)
            if m:
                x1, y1, x2, y2 = map(float, m.groups())
                xs += [x1, x2]
                ys += [y1, y2]

    court = [round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2)] if xs else None
    if "thru_hole" in kinds and "smd" in kinds:
        mount = "mixed"
    elif "thru_hole" in kinds:
        mount = "THT"
    elif "smd" in kinds:
        mount = "SMD"
    else:
        mount = "unknown"

    return {
        "pin_count": len(names),
        "courtyard_mm": court,
        "mounting_type": mount,
        "source": f"KiCad:{p.parent.name}/{p.name}",
    }


if __name__ == "__main__":
    import sys
    for fp in sys.argv[1:] or ["Package_TO_SOT_SMD:SOT-23", "RF_Module:ESP32-S3-WROOM-1U", "Resistor_SMD:R_0603_1608Metric"]:
        print(fp, footprint_info(fp))
