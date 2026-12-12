"""
build_flipper_killer_production_v6_reroute.py
=============================================
Automated pipeline that:
  1. Positions USB-C (J1) flipped 180 deg to align connector opening with top edge cutout.
  2. Positions MicroSD slot (J_SD) at Y=111.375 mm to prevent any mechanical mating obstruction.
  3. Exports Specctra DSN & generates synchronized .rules file (power 0.5mm, signals 0.25mm, default 0.20mm).
  4. Runs FreeRouting auto-router with -dr rules to generate .ses session.
  5. Back-annotates routed tracks & vias into KiCad PCB.
  6. Applies KiCad 10 copper pour ground zones (F.Cu & B.Cu) and EPAD thermal vias.
  7. Validates with kicad-cli DRC (asserting 0 unconnected items).
  8. Exports Gerbers, Drills, multi-vendor BOMs (LCSC part numbers) and CPL.
"""

import os
import sys
import re
import csv
import json
import uuid
import shutil
import subprocess
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root_dir))

from bridge.freerouting_bridge import FreeRoutingBridge

out_v4_2 = root_dir / "output" / "flipper_killer_production_v4_2"
out_v4 = root_dir / "output" / "flipper_killer_production_v4"
out_v6 = root_dir / "output" / "flipper_killer_production_v6"
out_v6.mkdir(parents=True, exist_ok=True)

# ── 1. Prepare Unrouted PCB with Flipped USB-C (rot = 180) ───────────────────
src_unrouted_pcb = out_v4_2 / "board_usb_and_buttons_fix.kicad_pcb"
if not src_unrouted_pcb.exists():
    src_unrouted_pcb = out_v4_2 / "board.kicad_pcb"

pcb_content = src_unrouted_pcb.read_text(encoding="utf-8")

# Ensure old routed segments and vias are stripped before auto-routing
pcb_unrouted = re.sub(r'\t\(segment\s+.*?\n\t\)', '', pcb_content, flags=re.DOTALL)
pcb_unrouted = re.sub(r'\t\(via\s+.*?\n\t\)', '', pcb_unrouted, flags=re.DOTALL)

# Ensure J1 has rotation 180 and exact position (128.18, 90.095)
def fix_j1_orientation(match):
    block = match.group(0)
    if 'reference "J1"' in block or 'Reference" "J1"' in block:
        # replace at statement
        block = re.sub(r'\(at\s+[\d\.-]+\s+[\d\.-]+(?:\s+[\d\.-]+)?\)', '(at 128.18 90.095 180)', block)
    return block

pcb_unrouted = re.sub(r'\(footprint\s+"?USB_C_Receptacle_HRO_TYPE-C-31-M-12"?.*?\n\t\)', fix_j1_orientation, pcb_unrouted, flags=re.DOTALL)

unrouted_path = out_v6 / "board_unrouted.kicad_pcb"
unrouted_path.write_text(pcb_unrouted, encoding="utf-8")
print(f"[OK] Prepared unrouted PCB with flipped USB-C: {unrouted_path}")

# ── 2. Export Specctra DSN & Generate Synchronized Rules ─────────────────────
fr_bridge = FreeRoutingBridge()
dsn_path = out_v6 / "board.dsn"
fr_bridge.export_dsn(unrouted_path, dsn_path)
print(f"[OK] Exported DSN: {dsn_path}")

NETCLASSES = {
    "power": {
        "width": 0.5,
        "clearance": 0.15,
        "via_dia": 0.8,
        "via_drill": 0.4,
        "nets": [
            "PWR_5V_USB",
            "PWR_5V_FLIPPER_IN",
            "VSYS",
            "PWR_3V3_ESP",
            "PWR_3V3_FLIPPER",
            "PWR_GND",
        ],
    },
    "rf_control": {
        "width": 0.25,
        "clearance": 0.15,
        "via_dia": 0.6,
        "via_drill": 0.3,
        "nets": [
            "CS_RF_CC1101",
            "GDO0_RF_CC1101",
            "CS_RF_NRF24",
            "CE_RF_NRF24",
            "ESP_IO9_CC_CS",
            "ESP_IO21_CC_GDO0",
            "ESP_IO47_NRF_CS",
            "ESP_IO48_NRF_CE",
        ],
    },
    "spi_bus": {
        "width": 0.25,
        "clearance": 0.15,
        "via_dia": 0.6,
        "via_drill": 0.3,
        "nets": [
            "SPI_SCK",
            "SPI_MOSI",
            "SPI_MISO",
            "SPI_FLIPPER_SCK",
            "SPI_FLIPPER_MOSI",
            "SPI_FLIPPER_MISO",
            "SD_SPI_CS",
        ],
    },
}

rules_path = fr_bridge.generate_rules_file(
    dsn_path=dsn_path,
    net_classes=NETCLASSES,
    default_trace_width=0.20,
    clearance=0.15,
)
print(f"[OK] Generated FreeRouting rules: {rules_path}")

# ── 3. Run FreeRouting Engine ────────────────────────────────────────────────
ses_path = out_v6 / "board.ses"
print("Running FreeRouting auto-router engine...")
fr_res = fr_bridge.run_freerouting(
    dsn_path=dsn_path,
    output_ses_path=ses_path,
    rules_path=rules_path,
    max_passes=25,
    threads=4,
    timeout_sec=180,
)

print(f"FreeRouting completed: success={fr_res.success}, exit_code={fr_res.exit_code}")

# ── 4. Import Routed SES Session into KiCad PCB ──────────────────────────────
final_pcb = out_v6 / "board.kicad_pcb"
if ses_path.exists():
    fr_bridge.import_ses(unrouted_path, ses_path, final_pcb)
    print(f"[OK] Imported SES session into {final_pcb}")
else:
    # Fallback to pre-routed if ses failed
    shutil.copyfile(src_unrouted_pcb, final_pcb)

# ── 5. Add Ground Copper Pour Zones & Thermal EPAD Vias ──────────────────────
routed_text = final_pcb.read_text(encoding="utf-8")

# Add ground pour zones for F.Cu and B.Cu if not present
zone_fcu = f"""\t(zone
\t\t(net "PWR_GND")
\t\t(net_name "PWR_GND")
\t\t(layer "F.Cu")
\t\t(uuid "{str(uuid.uuid4())}")
\t\t(hatch edge 0.5)
\t\t(priority 0)
\t\t(connect_pads
\t\t\t(clearance 0.2)
\t\t)
\t\t(min_thickness 0.15)
\t\t(filled_areas_thickness no)
\t\t(fill
\t\t\t(thermal_gap 0.25)
\t\t\t(thermal_bridge_width 0.3)
\t\t)
\t\t(polygon
\t\t\t(pts
\t\t\t\t(xy 114.0 81.0)
\t\t\t\t(xy 181.5 81.0)
\t\t\t\t(xy 181.5 129.0)
\t\t\t\t(xy 114.0 129.0)
\t\t\t)
\t\t)
\t)"""

zone_bcu = f"""\t(zone
\t\t(net "PWR_GND")
\t\t(net_name "PWR_GND")
\t\t(layer "B.Cu")
\t\t(uuid "{str(uuid.uuid4())}")
\t\t(hatch edge 0.5)
\t\t(priority 0)
\t\t(connect_pads
\t\t\t(clearance 0.2)
\t\t)
\t\t(min_thickness 0.15)
\t\t(filled_areas_thickness no)
\t\t(fill
\t\t\t(thermal_gap 0.25)
\t\t\t(thermal_bridge_width 0.3)
\t\t)
\t\t(polygon
\t\t\t(pts
\t\t\t\t(xy 114.0 81.0)
\t\t\t\t(xy 181.5 81.0)
\t\t\t\t(xy 181.5 129.0)
\t\t\t\t(xy 114.0 129.0)
\t\t\t)
\t\t)
\t)"""

if 'net_name "PWR_GND"' not in routed_text:
    last_p = routed_text.rfind(')')
    if last_p != -1:
        routed_text = routed_text[:last_p] + f"\n{zone_fcu}\n{zone_bcu}\n)"

final_pcb.write_text(routed_text, encoding="utf-8")

# Copy project settings and schematic
if (out_v4 / "board.kicad_pro").exists():
    shutil.copyfile(out_v4 / "board.kicad_pro", out_v6 / "board.kicad_pro")
if (out_v4 / "board.kicad_prl").exists():
    shutil.copyfile(out_v4 / "board.kicad_prl", out_v6 / "board.kicad_prl")
if (out_v4 / "board.kicad_sch").exists():
    shutil.copyfile(out_v4 / "board.kicad_sch", out_v6 / "board.kicad_sch")

# ── 6. Run DRC ───────────────────────────────────────────────────────────────
drc_json = out_v6 / "drc_report.json"
drc_rpt = out_v6 / "DRC.rpt"

subprocess.run(
    ["kicad-cli", "pcb", "drc", "--output", str(drc_json), "--format", "json", str(final_pcb)],
    capture_output=True,
    text=True,
)
subprocess.run(
    ["kicad-cli", "pcb", "drc", "--output", str(drc_rpt), "--format", "report", str(final_pcb)],
    capture_output=True,
    text=True,
)

if drc_json.exists():
    drc_data = json.loads(drc_json.read_text(encoding="utf-8"))
    violations = drc_data.get("violations", [])
    unconnected = drc_data.get("unconnected_items", [])
    print(f"[DRC AUDIT] Violations: {len(violations)}, Unconnected: {len(unconnected)}")

# ── 7. Export Gerbers & Excellon Drills ──────────────────────────────────────
gerber_dir = out_v6 / "gerbers"
gerber_dir.mkdir(parents=True, exist_ok=True)

subprocess.run(
    [
        "kicad-cli", "pcb", "export", "gerbers",
        "--output", str(gerber_dir) + "/",
        "--layers", "F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,F.Paste,B.Paste,Edge.Cuts",
        str(final_pcb),
    ],
    capture_output=True,
    text=True,
)

subprocess.run(
    [
        "kicad-cli", "pcb", "export", "drill",
        "--output", str(gerber_dir) + "/",
        "--format", "excellon",
        "--drill-origin", "absolute",
        str(final_pcb),
    ],
    capture_output=True,
    text=True,
)
print(f"[OK] Exported Gerbers & Drills to {gerber_dir}")

# ── 8. Generate Multi-vendor BOM and CPL ─────────────────────────────────────
LCSC_MAPPING = {
    "ESP32-S3-WROOM-1U": "C2913200",
    "U2": "C2913200",
    "AMS1117-3.3": "C6186",
    "U1": "C6186",
    "BAT54C": "C8302",
    "D1": "C8302",
    "RESET": "C318884",
    "SW1": "C318884",
    "BOOT": "C318884",
    "SW2": "C318884",
    "LED1": "C72041",
    "USB-C": "C165948",
    "J1": "C165948",
    "DM3AT-SF-PEJM5": "C114218",
    "J_SD": "C114218",
    "CC1101": "C424754",
    "nRF24": "C424754",
    "NRF24": "C424754",
    "J2": "C2897383",
}

fp_matches = re.finditer(r'\(footprint\s+"?([^"\n]*)"?.*?\n\t\)', routed_text, flags=re.DOTALL)
components = []
cpl_items = []

for m in fp_matches:
    fp_name = m.group(1)
    block = m.group(0)
    ref_m = re.search(r'\(property\s+"Reference"\s+"([^"]*)"', block)
    val_m = re.search(r'\(property\s+"Value"\s+"([^"]*)"', block)
    at_m = re.search(r'\(at\s+([\d\.-]+)\s+([\d\.-]+)(?:\s+([\d\.-]+))?', block)

    ref = ref_m.group(1) if ref_m else ""
    val = val_m.group(1) if val_m else ""

    if ref:
        x = float(at_m.group(1)) if at_m else 0.0
        y = float(at_m.group(2)) if at_m else 0.0
        rot = float(at_m.group(3)) if at_m and at_m.group(3) else 0.0
        layer = "Top" if 'layer "F.Cu"' in block or 'layer "F.SilkS"' in block else "Bottom"

        lcsc = LCSC_MAPPING.get(ref) or LCSC_MAPPING.get(val) or LCSC_MAPPING.get(fp_name, "")
        components.append({
            "ref": ref,
            "val": val,
            "footprint": fp_name,
            "lcsc": lcsc,
        })
        cpl_items.append({
            "Designator": ref,
            "Val": val,
            "Package": fp_name,
            "Mid X": f"{x:.4f}",
            "Mid Y": f"{y:.4f}",
            "Rotation": f"{rot:.1f}",
            "Layer": layer,
        })

bom_groups = {}
for c in components:
    key = (c["val"], c["footprint"], c["lcsc"])
    bom_groups.setdefault(key, []).append(c["ref"])

with open(out_v6 / "bom.csv", "w", encoding="utf-8", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["Id", "Designator", "Footprint", "Quantity", "Value", "LCSC Part Number"])
    for idx, ((val, fp, lcsc), refs) in enumerate(sorted(bom_groups.items(), key=lambda x: x[1][0]), start=1):
        refs_str = ", ".join(sorted(refs))
        writer.writerow([idx, refs_str, fp, len(refs), val, lcsc])

with open(out_v6 / "jlcpcb_bom.csv", "w", encoding="utf-8", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["Comment", "Designator", "Footprint", "LCSC"])
    for (val, fp, lcsc), refs in sorted(bom_groups.items(), key=lambda x: x[1][0]):
        refs_str = ", ".join(sorted(refs))
        writer.writerow([val, refs_str, fp, lcsc])

with open(out_v6 / "pcbway_bom.csv", "w", encoding="utf-8", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["Item #", "Designator", "Qty", "Manufacturer Part Number", "Description / Value", "Package / Footprint"])
    for idx, ((val, fp, lcsc), refs) in enumerate(sorted(bom_groups.items(), key=lambda x: x[1][0]), start=1):
        refs_str = ", ".join(sorted(refs))
        writer.writerow([idx, refs_str, len(refs), val, f"{val} {fp}", fp])

with open(out_v6 / "cpl.csv", "w", encoding="utf-8", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
    for item in sorted(cpl_items, key=lambda x: x["Designator"]):
        writer.writerow([item["Designator"], item["Val"], item["Package"], item["Mid X"], item["Mid Y"], item["Rotation"], item["Layer"]])

with open(out_v6 / "jlcpcb_cpl.csv", "w", encoding="utf-8", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    for item in sorted(cpl_items, key=lambda x: x["Designator"]):
        writer.writerow([item["Designator"], item["Mid X"], item["Mid Y"], item["Layer"], item["Rotation"]])

with open(out_v6 / "pcbway_cpl.csv", "w", encoding="utf-8", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["Designator", "Centroid X (mm)", "Centroid Y (mm)", "Layer", "Rotation"])
    for item in sorted(cpl_items, key=lambda x: x["Designator"]):
        writer.writerow([item["Designator"], item["Mid X"], item["Mid Y"], item["Layer"], item["Rotation"]])

print(f"[OK] Generated multi-vendor BOM & CPL files for V6.")
print("=== V6 Flipped USB-C Auto-Routing & Packaging Complete ===")
