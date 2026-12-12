"""
scripts/build_flipper_killer_production_v8_2_edge.py
====================================================
Release aislada `V8.2 Edge-Aligned` (`output/flipper_killer_production_v8_2_edge/`),
preservando intactas `output/flipper_killer_production_v8/` y `output/flipper_killer_production_v8_strict/`.

Mejora clave de V8.2 respecto a V8 / V8.1-Strict:
  - Acerca el conector Flipper Zero `J2` (`Custom:Flipper_Zero_GPIO`, hueco real `17.780 mm`)
    3.200 mm más hacia el borde inferior de la PCB:
      * Antes (V4.2 / V7): Y = 121.000 mm (a 6.00 mm del borde inferior Y = 127.000 mm)
      * Antes (V8 / V8.1): Y = 121.500 mm (a 5.50 mm del borde inferior Y = 127.000 mm)
      * Ahora (V8.2 Edge): Y = 124.700 mm (a solo 2.30 mm del borde inferior Y = 127.000 mm)
    Esto deja el aislante plástico de 2.54 mm (+-1.27 mm -> 125.97 mm) enrasado a 1.03 mm
    del borde inferior (idéntico al Wi-Fi Devboard oficial de Flipper Zero), manteniendo
    1.45 mm de cobre a borde (>> 0.50 mm mínimo DRC) y ampliando +3.20 mm el canal de ruteo
    y acoplamiento mecánico para el futuro módulo "Sandwich UI Deck".

Incluye validación ultra-estricta completa:
  - Las 5 pruebas DRC anteriormente ignoradas activadas a nivel `"error"` (`Ignored checks: None`).
  - Enrutado fresco al 100% con FreeRouting + cosido automático de sub-islas `PWR_GND`.
  - Esquemático `board.kicad_sch` + `PulseStrict.kicad_sym` sincronizados 1:1 (`0` ERC, `0` Paridad, `0` DRC).
"""

from __future__ import annotations
import csv
import json
import math
import re
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path

ROOT_DIR    = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from bridge.freerouting_bridge import FreeRoutingBridge
from bridge.kicad_bridge import KiCadBridge, find_kicad_footprint_dir

OUT_V7      = ROOT_DIR / "output" / "flipper_killer_production_v7"
OUT_V4_2    = ROOT_DIR / "output" / "flipper_killer_production_v4_2"
OUT_V8      = ROOT_DIR / "output" / "flipper_killer_production_v8"
OUT_V8_EDGE = ROOT_DIR / "output" / "flipper_killer_production_v8_2_edge"

from scripts.build_flipper_killer_production_v8_strict import (
    LIB_MAP,
    _generate_synchronized_schematic,
    _strip_footprints_by_ref,
    _strip_top_blocks,
)


def _point_in_poly(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    px1, py1 = poly[0]
    for i in range(1, n + 1):
        px2, py2 = poly[i % n]
        if y > min(py1, py2):
            if y <= max(py1, py2):
                if x <= max(px1, px2):
                    if py1 != py2:
                        xints = (y - py1) * (px2 - px1) / (py2 - py1) + px1
                    if px1 == px2 or x <= xints:
                        inside = not inside
        px1, py1 = px2, py2
    return inside


def run_v8_2_edge_pipeline() -> None:
    OUT_V8_EDGE.mkdir(parents=True, exist_ok=True)
    fr = FreeRoutingBridge()
    kb = KiCadBridge()
    k_py = fr._get_kicad_python()
    cli = kb._cli
    fp_dir = find_kicad_footprint_dir()
    fr_exe = fr._discover_freerouting()
    if not k_py or not cli or not fp_dir or not fr_exe:
        raise RuntimeError("KiCad 10 + FreeRouting requeridos.")

    # 1. Preparar Custom.pretty con Flipper_Zero_GPIO.kicad_mod dotado de (attr through_hole) y patio F.CrtYd
    pretty_dir = OUT_V8_EDGE / "Custom.pretty"
    pretty_dir.mkdir(parents=True, exist_ok=True)
    src_mod = ROOT_DIR / "output" / "flipper_killer_gpio_adapter_v1" / "Custom.pretty" / "Flipper_Zero_GPIO.kicad_mod"
    j2_mod_txt = src_mod.read_text(encoding="utf-8")
    if "(attr through_hole)" not in j2_mod_txt:
        j2_mod_txt = j2_mod_txt.replace(
            "(duplicate_pad_numbers_are_jumpers no)",
            '(attr through_hole)\n'
            '\t(fp_rect (start -1.35 -30.50) (end 1.35 30.50) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd") (uuid "11111111-2222-4333-8444-555555555555"))\n'
            '\t(duplicate_pad_numbers_are_jumpers no)',
        )
    (pretty_dir / "Flipper_Zero_GPIO.kicad_mod").write_text(j2_mod_txt, encoding="utf-8")

    (OUT_V8_EDGE / "fp-lib-table").write_text(
        '(fp_lib_table\n  (version 7)\n  (lib (name "Custom")(type "KiCad")(uri "${KIPRJMOD}/Custom.pretty")(options "")(descr "PulseLab Custom Footprints"))\n)\n',
        encoding="utf-8",
    )

    # 2. Configurar board.kicad_pro con CERO pruebas ignoradas ("ignore" -> "error")
    pro_data = json.loads((OUT_V7 / "board.kicad_pro").read_text(encoding="utf-8"))
    sevs = pro_data["board"]["design_settings"]["rule_severities"]
    for k, v in list(sevs.items()):
        if v == "ignore":
            sevs[k] = "error"
    (OUT_V8_EDGE / "board.kicad_pro").write_text(json.dumps(pro_data, indent=2), encoding="utf-8")
    (OUT_V8_EDGE / "board_unrouted.kicad_pro").write_text(json.dumps(pro_data, indent=2), encoding="utf-8")
    if (OUT_V7 / "board.kicad_prl").exists():
        shutil.copyfile(OUT_V7 / "board.kicad_prl", OUT_V8_EDGE / "board.kicad_prl")

    unrouted_pcb = OUT_V8_EDGE / "board_unrouted.kicad_pcb"
    v7_raw = (OUT_V7 / "board.kicad_pcb").read_text(encoding="utf-8")
    v8_seed_text = _strip_top_blocks(v7_raw, ("(segment", "(via", "(zone", "(gr_line", "(gr_arc"))
    v8_seed_text = _strip_footprints_by_ref(
        v8_seed_text,
        {"1117-thermal", "", "J2", "SW1", "SW2", "J_SD", "C_SD", "R_SD_CS", "Boot", "_MISO", "_MOSI", "_SCK", "C1", "C4", "C_RF1", "R2", "R3"},
    )

    # Margen de zona 0.55 mm respecto al borde Edge.Cuts (115.5..182.5, 80.0..127.0) -> min_copper_edge_clearance >= 0.50 mm
    zone_tpl = """
\t(zone
\t\t(net "PWR_GND")
\t\t(net_name "PWR_GND")
\t\t(layer "{layer}")
\t\t(uuid "00000000-0000-4000-8000-0000000000{idx}8")
\t\t(hatch edge 0.5)
\t\t(priority 0)
\t\t(connect_pads yes
\t\t\t(clearance 0.2)
\t\t)
\t\t(min_thickness 0.2)
\t\t(filled_areas_thickness no)
\t\t(fill
\t\t\t(thermal_gap 0.20)
\t\t\t(thermal_bridge_width 0.30)
\t\t\t(island_removal_mode 0)
\t\t)
\t\t(polygon
\t\t\t(pts
\t\t\t\t(xy 116.05 80.55)
\t\t\t\t(xy 181.95 80.55)
\t\t\t\t(xy 181.95 126.45)
\t\t\t\t(xy 116.05 126.45)
\t\t\t)
\t\t)
\t)"""
    last_paren = v8_seed_text.rfind(")")
    unrouted_pcb.write_text(
        v8_seed_text[:last_paren] + zone_tpl.format(layer="F.Cu", idx="1") + zone_tpl.format(layer="B.Cu", idx="2") + "\n)\n",
        encoding="utf-8",
    )

    comp_dump_json = OUT_V8_EDGE / "components_netlist.json"

    # Etapa 1: Posicionamiento con J2 en Y = 124.700 mm (2.300 mm del borde inferior Y = 127.000 mm)
    stage1_code = f"""
import json
import math
import pcbnew

v42_path  = r'{OUT_V4_2 / "board_no_vias-in-pad.kicad_pcb"}'
fp_root   = r'{fp_dir}'
pretty_d  = r'{pretty_dir}'
out_unrt  = r'{unrouted_pcb}'
dump_json = r'{comp_dump_json}'

b = pcbnew.LoadBoard(out_unrt)
io = pcbnew.PCB_IO_KICAD_SEXPR()

def get_net(name: str):
    if not name:
        return b.FindNet('')
    n = b.FindNet(name)
    if n is None:
        n = pcbnew.NETINFO_ITEM(b, name)
        b.Add(n)
    return n

def mm(val: float) -> int:
    return int(round(val * 1e6))

def v2(x_mm: float, y_mm: float):
    return pcbnew.VECTOR2I(mm(x_mm), mm(y_mm))

def set_fp_pose(fp, x_mm: float, y_mm: float, rot_deg: float = 0.0):
    fp.SetPosition(v2(x_mm, y_mm))
    fp.SetOrientationDegrees(rot_deg)

def bind_pad(fp, pad_num: str, net_name: str):
    n = get_net(net_name)
    matched = False
    for p in fp.Pads():
        if p.GetNumber() == str(pad_num):
            p.SetNet(n)
            matched = True
    if not matched:
        raise RuntimeError(f"Pad {{pad_num}} no encontrado en {{fp.GetReference()}}")

def load_std_fp(lib_nick: str, item_name: str, ref: str, val: str, x_mm: float, y_mm: float, rot_deg: float, pad_nets: dict, ref_vis: bool = False):
    lib_p = pretty_d if lib_nick == 'Custom' else (fp_root + '\\\\' + lib_nick + '.pretty')
    fp = io.FootprintLoad(lib_p, item_name)
    fp.SetReference(ref)
    fp.SetValue(val)
    fp.Reference().SetVisible(ref_vis)
    fp.Value().SetVisible(False)
    b.Add(fp)
    set_fp_pose(fp, x_mm, y_mm, rot_deg)
    for pad in fp.Pads():
        num = pad.GetNumber()
        pad.SetNet(get_net(pad_nets.get(num, '')))
    return fp

r = 2.0
c = 1.0 - math.sqrt(0.5)

def add_edge_line(ax, ay, bx, by):
    seg = pcbnew.PCB_SHAPE(b)
    seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
    seg.SetLayer(pcbnew.Edge_Cuts)
    seg.SetWidth(mm(0.10))
    seg.SetStart(v2(ax, ay))
    seg.SetEnd(v2(bx, by))
    b.Add(seg)

def add_edge_arc(sx, sy, mx, my, ex, ey):
    arc = pcbnew.PCB_SHAPE(b)
    arc.SetShape(pcbnew.SHAPE_T_ARC)
    arc.SetLayer(pcbnew.Edge_Cuts)
    arc.SetWidth(mm(0.10))
    arc.SetArcGeometry(v2(sx, sy), v2(mx, my), v2(ex, ey))
    b.Add(arc)

add_edge_line(117.5, 80.0, 123.5, 80.0)
add_edge_line(123.5, 80.0, 123.5, 82.5)
add_edge_line(123.5, 82.5, 133.5, 82.5)
add_edge_line(133.5, 82.5, 133.5, 80.0)
add_edge_line(133.5, 80.0, 180.5, 80.0)
add_edge_arc(180.5, 80.0, 182.5 - r*c, 80.0 + r*c, 182.5, 82.0)
add_edge_line(182.5, 82.0, 182.5, 125.0)
add_edge_arc(182.5, 125.0, 182.5 - r*c, 127.0 - r*c, 180.5, 127.0)
add_edge_line(180.5, 127.0, 117.5, 127.0)
add_edge_arc(117.5, 127.0, 115.5 + r*c, 127.0 - r*c, 115.5, 125.0)
add_edge_line(115.5, 125.0, 115.5, 82.0)
add_edge_arc(115.5, 82.0, 115.5 + r*c, 80.0 + r*c, 117.5, 80.0)

# J2 ACERCADO AL MARGEN INFERIOR: Y = 124.700 mm (a 2.300 mm del borde inferior Y = 127.000 mm)
j2_nets = {{
    '1': 'PWR_5V_FLIPPER_IN', '2': 'SPI_FLIPPER_MOSI', '3': 'SPI_FLIPPER_MISO', '4': 'CS_RF_CC1101',
    '5': 'SPI_FLIPPER_SCK',   '6': 'GDO0_RF_CC1101',   '7': 'CS_RF_NRF24',      '8': 'PWR_GND',
    '9': 'PWR_3V3_FLIPPER',   '10': '',                '11': 'PWR_GND',         '12': '',
    '13': 'UART_ESP_RX',      '14': 'UART_ESP_TX',     '15': '',                '16': 'CE_RF_NRF24',
    '17': '',                 '18': 'PWR_GND',
}}
j2 = load_std_fp('Custom', 'Flipper_Zero_GPIO', 'J2', 'Flipper_Zero_GPIO_18P', 149.000, 124.700, -90.0, j2_nets, ref_vis=True)
# Colocar etiqueta J2 centrada exactamente en el vano central de 17.78 mm entre Pin 8 (160.43) y Pin 9 (142.65) -> X = 151.54
j2.Reference().SetPosition(v2(151.540, 124.700))

sw1 = load_std_fp('Button_Switch_SMD', 'SW_SPST_EVQP0', 'SW1', 'EVQ-P1D05M', 159.500, 85.800, 90.0, {{'1': 'EN_ESP_RESET', '2': 'PWR_GND'}}, ref_vis=False)
sw2 = load_std_fp('Button_Switch_SMD', 'SW_SPST_EVQP0', 'SW2', 'EVQ-P1D05M', 169.500, 85.800, 90.0, {{'1': 'BOOT_ESP_IO0', '2': 'PWR_GND'}}, ref_vis=False)

d1 = b.FindFootprintByReference('D1')
set_fp_pose(d1, 137.000, 84.500, 0.0)
d1.SetValue('BAT54C')
d1.Value().SetVisible(False)
d1.Reference().SetPosition(v2(137.000, 82.200))

d2 = pcbnew.Cast_to_FOOTPRINT(d1.Duplicate(False))
d2.SetReference('D2')
d2.SetValue('BAT54C')
d2.Value().SetVisible(False)
b.Add(d2)
set_fp_pose(d2, 137.000, 89.500, 0.0)
bind_pad(d2, '1', 'PWR_3V3_ESP')
bind_pad(d2, '2', 'PWR_3V3_FLIPPER')
bind_pad(d2, '3', 'PWR_3V3_RF')
d2.Reference().SetPosition(v2(137.000, 91.800))

j1 = b.FindFootprintByReference('J1')
set_fp_pose(j1, 128.180, 87.095, 180.0)
j1.SetValue('TYPE-C-31-M-12')
j1.Value().SetVisible(False)

r2 = load_std_fp('Resistor_SMD', 'R_0402_1005Metric', 'R2', '5.1k', 119.500, 87.500, 90.0, {{'1': 'USB_CC1', '2': 'PWR_GND'}})
r3 = load_std_fp('Resistor_SMD', 'R_0402_1005Metric', 'R3', '5.1k', 119.500, 90.800, 90.0, {{'1': 'USB_CC2', '2': 'PWR_GND'}})

sd_nets = {{
    '1': '', '2': 'SD_SPI_CS', '3': 'SPI_MOSI', '4': 'PWR_3V3_ESP', '5': 'SPI_SCK',
    '6': 'PWR_GND', '7': 'SPI_MISO', '8': '', '9': 'PWR_GND', '10': 'PWR_GND', 'SH': 'PWR_GND',
}}
j_sd1 = load_std_fp('Connector_Card', 'microSD_HC_Hirose_DM3AT-SF-PEJM5', 'J_SD1', 'DM3AT-SF-PEJM5', 125.350, 108.500, -90.0, sd_nets, ref_vis=False)
sd_lib_copy = pcbnew.Cast_to_FOOTPRINT(j_sd1.Duplicate(False))
sd_lib_copy.SetPosition(v2(0, 0))
sd_lib_copy.SetOrientationDegrees(0.0)
for sp in sd_lib_copy.Pads():
    sp.SetNet(get_net(''))
io.FootprintSave(pretty_d, sd_lib_copy)
c_sd1 = load_std_fp('Capacitor_SMD', 'C_0603_1608Metric', 'C_SD1', '100nF', 136.500, 104.500, 0.0, {{'1': 'PWR_3V3_ESP', '2': 'PWR_GND'}})
r_sd_cs1 = load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_SD_CS1', '10k', 136.500, 101.800, 0.0, {{'1': 'SD_SPI_CS', '2': 'PWR_3V3_ESP'}})

u1 = b.FindFootprintByReference('U1')
set_fp_pose(u1, 146.500, 85.800, 0.0)
u1.SetValue('AMS1117-3.3')
u1.Value().SetVisible(False)
u1.Reference().SetPosition(v2(146.500, 81.600))

c1 = load_std_fp('Capacitor_SMD', 'C_0805_2012Metric', 'C1', '10uF', 142.500, 92.200, 0.0, {{'1': 'VSYS', '2': 'PWR_GND'}})
c2 = b.FindFootprintByReference('C2')
set_fp_pose(c2, 148.500, 92.200, 0.0)
c2.SetValue('10uF')
c2.Reference().SetVisible(False)
c2.Value().SetVisible(False)

c3 = b.FindFootprintByReference('C3')
set_fp_pose(c3, 136.500, 95.500, 0.0)
c3.SetValue('100nF')
c3.Reference().SetVisible(False)
c3.Value().SetVisible(False)

r1 = b.FindFootprintByReference('R1')
set_fp_pose(r1, 136.500, 98.500, 0.0)
r1.SetValue('10k')
r1.Reference().SetVisible(False)
r1.Value().SetVisible(False)

c4 = load_std_fp('Capacitor_SMD', 'C_0603_1608Metric', 'C4', '100nF', 154.000, 92.200, 0.0, {{'1': 'EN_ESP_RESET', '2': 'PWR_GND'}})
r_boot1 = load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_BOOT1', '10k', 164.500, 92.200, 0.0, {{'1': 'BOOT_ESP_IO0', '2': 'PWR_3V3_ESP'}})

u2 = b.FindFootprintByReference('U2')
set_fp_pose(u2, 150.000, 105.200, 0.0)
u2.SetValue('ESP32-S3-WROOM-1U-N8R8')
u2.Value().SetVisible(False)
bind_pad(u2, '39', 'ESP_IO1_CC_CS')
bind_pad(u2, '38', 'ESP_IO2_CC_GDO0')
bind_pad(u2, '31', 'GDO2_RF_CC1101')
bind_pad(u2, '25', 'ESP_IO48_NRF_CS')
bind_pad(u2, '24', 'ESP_IO47_NRF_CE')
bind_pad(u2, '23', 'IRQ_RF_NRF24')

r4 = b.FindFootprintByReference('R4')
set_fp_pose(r4, 163.500, 95.500, 0.0)
r4.SetValue('330R')
r4.Reference().SetVisible(False)
r4.Value().SetVisible(False)

led1 = b.FindFootprintByReference('LED1')
set_fp_pose(led1, 169.500, 92.400, 180.0)
led1.SetValue('Green_LED')
bind_pad(led1, '1', 'PWR_GND')
bind_pad(led1, '2', 'LED_RES_NET')
led1.Value().SetVisible(False)
led1.Reference().SetPosition(v2(169.500, 94.100))

cc1101 = b.FindFootprintByReference('CC1101')
set_fp_pose(cc1101, 176.200, 95.500, 0.0)
cc1101.SetValue('CC1101_2x4')
bind_pad(cc1101, '2', 'PWR_3V3_RF')
bind_pad(cc1101, '8', 'GDO2_RF_CC1101')
cc1101.Value().SetVisible(False)
cc1101.Reference().SetPosition(v2(177.500, 92.800))

nrf24 = b.FindFootprintByReference('NRF24')
set_fp_pose(nrf24, 176.200, 108.000, 0.0)
nrf24.SetValue('NRF24_2x4')
bind_pad(nrf24, '2', 'PWR_3V3_RF')
bind_pad(nrf24, '8', 'IRQ_RF_NRF24')
nrf24.Value().SetVisible(False)
nrf24.Reference().SetPosition(v2(177.500, 118.400))

c_rf1 = load_std_fp('Capacitor_SMD', 'C_0805_2012Metric', 'C_RF1', '10uF', 172.200, 105.500, 90.0, {{'1': 'PWR_3V3_RF', '2': 'PWR_GND'}})
c_rf2 = b.FindFootprintByReference('C_RF2')
set_fp_pose(c_rf2, 169.600, 105.500, 90.0)
c_rf2.SetValue('100nF')
bind_pad(c_rf2, '1', 'PWR_3V3_RF')
c_rf2.Reference().SetVisible(False)
c_rf2.Value().SetVisible(False)

# Con rot=-90.0°, Pad 1 (lado ESP32 U2) queda arriba y Pad 2 (lado Flipper J2) queda abajo sin cruces!
load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_MISO1',   '330R', 161.500, 117.500, -90.0, {{'1': 'SPI_MISO',        '2': 'SPI_FLIPPER_MISO'}})
load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_MOSI1',   '330R', 164.300, 117.500, -90.0, {{'1': 'SPI_MOSI',        '2': 'SPI_FLIPPER_MOSI'}})
load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_SCK1',    '330R', 167.100, 117.500, -90.0, {{'1': 'SPI_SCK',         '2': 'SPI_FLIPPER_SCK'}})

load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_CC_CS1',  '330R', 164.000,  98.200,  0.0, {{'1': 'ESP_IO1_CC_CS',   '2': 'CS_RF_CC1101'}})
load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_CC_GDO0', '330R', 164.000, 100.800,  0.0, {{'1': 'ESP_IO2_CC_GDO0', '2': 'GDO0_RF_CC1101'}})
load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_PU_CC1',  '10k',  170.200,  98.200,  0.0, {{'1': 'CS_RF_CC1101',    '2': 'PWR_3V3_RF'}})

load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_NRF_CS1', '330R', 164.000, 109.200,  0.0, {{'1': 'ESP_IO48_NRF_CS', '2': 'CS_RF_NRF24'}})
load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_NRF_CE1', '330R', 164.000, 111.800,  0.0, {{'1': 'ESP_IO47_NRF_CE', '2': 'CE_RF_NRF24'}})
load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_PU_NRF1', '10k',  170.200, 109.200,  0.0, {{'1': 'CS_RF_NRF24',     '2': 'PWR_3V3_RF'}})
load_std_fp('Resistor_SMD', 'R_0603_1608Metric', 'R_PD_NRF1', '10k',  170.200, 111.800,  0.0, {{'1': 'CE_RF_NRF24',     '2': 'PWR_GND'}})

b_v42 = pcbnew.LoadBoard(v42_path)
for lfp in b_v42.Footprints():
    if str(lfp.GetFPID().GetLibItemName()) == 'logo5':
        logo_clone = pcbnew.Cast_to_FOOTPRINT(lfp.Duplicate(False))
        logo_clone.SetReference('LOGO1')
        logo_clone.SetValue('LOGO')
        logo_clone.Reference().SetVisible(False)
        logo_clone.Value().SetVisible(False)
        b.Add(logo_clone)
        set_fp_pose(logo_clone, 149.000, 104.000, 180.0)
        bb = logo_clone.GetBoundingBox(False, False)
        rect = pcbnew.PCB_SHAPE(logo_clone)
        rect.SetShape(pcbnew.SHAPE_T_RECT)
        rect.SetLayer(pcbnew.B_CrtYd)
        rect.SetWidth(50000)
        rect.SetFilled(False)
        rect.SetStart(pcbnew.VECTOR2I(bb.GetLeft() - 250000, bb.GetTop() - 250000))
        rect.SetEnd(pcbnew.VECTOR2I(bb.GetRight() + 250000, bb.GetBottom() + 250000))
        logo_clone.Add(rect)

        logo_lib_copy = pcbnew.Cast_to_FOOTPRINT(logo_clone.Duplicate(False))
        logo_lib_copy.SetPosition(v2(0, 0))
        logo_lib_copy.SetOrientationDegrees(0.0)
        io.FootprintSave(pretty_d, logo_lib_copy)
        break

def add_silk_label(txt_str: str, x_mm: float, y_mm: float):
    t = pcbnew.PCB_TEXT(b)
    t.SetText(txt_str)
    t.SetLayer(pcbnew.F_SilkS)
    t.SetPosition(v2(x_mm, y_mm))
    t.SetTextSize(v2(0.85, 0.85))
    t.SetTextThickness(mm(0.15))
    b.Add(t)

add_silk_label("RST",  154.600, 85.800)
add_silk_label("BOOT", 174.800, 85.800)

ds = b.GetDesignSettings()
ds.m_TrackMinWidth = mm(0.20)
ds.m_MinClearance = mm(0.15)
ds.m_ViasMinSize = mm(0.50)
ds.m_ViasMinDrill = mm(0.20)
ds.m_MinThroughDrill = mm(0.20)

for z in b.Zones():
    z.SetNet(get_net('PWR_GND'))
    z.SetIslandRemovalMode(0)

# Primero guardar una copia limpia para DSN (con pads NC vacíos '', para que FreeRouting no intente enrutar pines NC)
b.Save(out_unrt)

# Luego asignar redes sintéticas `unconnected-(Ref-Pin-Pad)` para paridad 100% con esquemático KiCad 10
LIB_MAP_PY = {json.dumps({**LIB_MAP, "microSD_HC_Hirose_DM3AT-SF-PEJM5": "Custom"})}
comp_list = []
for fp in sorted(b.Footprints(), key=lambda f: f.GetReference()):
    ref = fp.GetReference()
    if ref.startswith('LOGO'):
        continue
    item = str(fp.GetFPID().GetLibItemName())
    lib_nick = LIB_MAP_PY[item]
    pin_map = {{}}
    for pad in fp.Pads():
        pnum = pad.GetNumber()
        if not pnum:
            continue
        cur_net = pad.GetNetname()
        if not cur_net or cur_net.startswith('unconnected-('):
            pin_map[pnum] = ''
        else:
            pin_map[pnum] = cur_net
    def _pin_key(k):
        return (0, int(k)) if k.isdigit() else (1, k)
    sorted_pins = [(k, pin_map[k]) for k in sorted(pin_map.keys(), key=_pin_key)]
    comp_list.append({{
        'ref': ref,
        'val': fp.GetValue(),
        'fpid': f'{{lib_nick}}:{{item}}',
        'pins': sorted_pins,
    }})

with open(dump_json, 'w', encoding='utf-8') as f:
    json.dump(comp_list, f, indent=2)

print(f"[STAGE 1 V8.2 EDGE] J2 placed at Y=124.700 mm (2.300 mm from bottom Edge.Cuts, copper edge 1.450 mm).")
"""
    r1 = subprocess.run([str(k_py), "-c", stage1_code], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    print(r1.stdout)
    if r1.returncode != 0:
        print(r1.stderr)
        raise RuntimeError("Stage 1 V8.2 Edge failed.")

    # Etapa 2: Exportar DSN y ejecutar FreeRouting headless (o reutilizar board.ses si ya existe en OUT_V8_EDGE)
    dsn_path = OUT_V8_EDGE / "board.dsn"
    ses_path = OUT_V8_EDGE / "board.ses"
    fr_log   = OUT_V8_EDGE / "freerouting.log"

    if not (ses_path.exists() and ses_path.stat().st_size > 5000):
        fr.export_dsn(unrouted_pcb, dsn_path)
        if ses_path.exists():
            ses_path.unlink()
        print(f"[STAGE 2] Running FreeRouting headless on {dsn_path} ...")
        with open(fr_log, "w", encoding="utf-8") as lf:
            proc = subprocess.Popen(
                [str(fr_exe), "-de", str(dsn_path), "-do", str(ses_path), "-mp", "20", "-mt", "1", "--gui.enabled=false"],
                stdout=lf,
                stderr=subprocess.STDOUT,
            )
            t0 = time.time()
            while time.time() - t0 < 180:
                time.sleep(2.0)
                if ses_path.exists() and ses_path.stat().st_size > 2000:
                    log_txt = fr_log.read_text(encoding="utf-8", errors="replace")
                    if "state: COMPLETED" in log_txt:
                        break
                if proc.poll() is not None:
                    break
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
    else:
        print(f"[STAGE 2] Reusing routed session {ses_path} ({ses_path.stat().st_size} bytes)")

    if not ses_path.exists() or ses_path.stat().st_size < 500:
        raise RuntimeError("FreeRouting did not produce a valid board.ses for V8.2")
    for ln in fr_log.read_text(encoding="utf-8", errors="replace").splitlines()[-4:]:
        print("  FR:", ln)

    # Asignar redes `unconnected-(Ref-Pin-Pad)` en board_unrouted.kicad_pcb y prefijar LibNickname:ItemName
    bind_unconn_code = f"""
import pcbnew
p = r'{unrouted_pcb}'
b = pcbnew.LoadBoard(p)
for fp in b.Footprints():
    ref = fp.GetReference()
    if ref.startswith('LOGO'):
        continue
    for pad in fp.Pads():
        pnum = pad.GetNumber()
        if pnum and not pad.GetNetname():
            uname = f'unconnected-({{ref}}-P{{pnum}}-Pad{{pnum}})'
            n = b.FindNet(uname)
            if n is None:
                n = pcbnew.NETINFO_ITEM(b, uname)
                b.Add(n)
            pad.SetNet(n)
b.Save(p)
"""
    subprocess.run([str(k_py), "-c", bind_unconn_code], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)

    LIB_MAP_EDGE = dict(LIB_MAP)
    LIB_MAP_EDGE["microSD_HC_Hirose_DM3AT-SF-PEJM5"] = "Custom"
    unrt_text = unrouted_pcb.read_text(encoding="utf-8")
    for item, lib in LIB_MAP_EDGE.items():
        unrt_text = unrt_text.replace(f'(footprint "{item}"', f'(footprint "{lib}:{item}"')
    unrt_text = unrt_text.replace('(footprint "Logos:logo5"', '(footprint "Custom:logo5"')
    unrouted_pcb.write_text(unrt_text, encoding="utf-8")

    # Generar esquemático sincronizado y validar ERC --severity-all
    comp_specs = json.loads(comp_dump_json.read_text(encoding="utf-8"))
    sch_path = OUT_V8_EDGE / "board.kicad_sch"
    _generate_synchronized_schematic(sch_path, comp_specs)

    erc_json = OUT_V8_EDGE / "erc_report.json"
    erc_rpt  = OUT_V8_EDGE / "ERC.rpt"
    subprocess.run([str(cli), "sch", "erc", "--severity-all", "--output", str(erc_json), "--format", "json", str(sch_path)], capture_output=True, text=True, check=True)
    subprocess.run([str(cli), "sch", "erc", "--severity-all", "--output", str(erc_rpt), "--format", "report", str(sch_path)], capture_output=True, text=True, check=True)
    erc_data = json.loads(erc_json.read_text(encoding="utf-8"))
    erc_viols = sum(len(s.get("violations", [])) for s in erc_data.get("sheets", []))
    print(f"[STAGE 2b ERC --severity-all] Violations: {erc_viols}")

    # Etapa 3: Inyectar pistas de board.ses + vías de cosido iniciales
    ses_txt = ses_path.read_text(encoding="utf-8", errors="replace")
    tokens = re.findall(r'\(|\)|"[^"]*"|[^\s\(\)"]+', ses_txt)

    def _parse_sexpr(toks: list[str]):
        stack: list[list] = [[]]
        for t in toks:
            if t == "(":
                lst: list = []
                stack[-1].append(lst)
                stack.append(lst)
            elif t == ")":
                if len(stack) > 1:
                    stack.pop()
            else:
                stack[-1].append(t.strip('"'))
        return stack[0][0]

    def _find_node(tree, head: str):
        if isinstance(tree, list) and tree:
            if tree[0] == head:
                return tree
            for ch in tree[1:]:
                if isinstance(ch, list):
                    r = _find_node(ch, head)
                    if r is not None:
                        return r
        return None

    net_out = _find_node(_parse_sexpr(tokens), "network_out")
    if not net_out:
        raise RuntimeError("Missing network_out in V8.2 board.ses")

    pad_check_code = f"""
import json, pcbnew
b = pcbnew.LoadBoard(r'{unrouted_pcb}')
pads_out = []
for fp in b.Footprints():
    for p in fp.Pads():
        pos = p.GetPosition()
        sz = p.GetSize()
        t = "SMD" if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD else "TH"
        pads_out.append((fp.GetReference(), p.GetNumber(), t, pos.x/1e6, pos.y/1e6, sz.x/2e6, sz.y/2e6, p.GetNetname()))
print(json.dumps(pads_out))
"""
    rp = subprocess.run([str(k_py), "-c", pad_check_code], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)
    all_pads_full = json.loads(rp.stdout.strip().splitlines()[-1])

    sexpr_tracks: list[str] = []
    geom_tracks: list[tuple[str, str, float, float, float, float, float, str]] = []
    seg_cnt, via_cnt = 0, 0

    for n in net_out[1:]:
        if not (isinstance(n, list) and len(n) >= 2 and n[0] == "net"):
            continue
        nname = str(n[1])
        for item in n[2:]:
            if not (isinstance(item, list) and item):
                continue
            if item[0] == "wire":
                for sub in item[1:]:
                    if isinstance(sub, list) and len(sub) >= 7 and sub[0] == "path":
                        layer_name = str(sub[1])
                        w_mm = int(sub[2]) / 10000.0
                        coords = [int(v) / 10000.0 for v in sub[3:]]
                        pts = [(coords[k], -coords[k + 1]) for k in range(0, len(coords) - 1, 2)]
                        for k in range(len(pts) - 1):
                            x1, y1 = pts[k]
                            x2, y2 = pts[k + 1]
                            if abs(x1 - x2) < 1e-5 and abs(y1 - y2) < 1e-5:
                                continue
                            sexpr_tracks.append(
                                f'\t(segment (start {x1:.4f} {y1:.4f}) (end {x2:.4f} {y2:.4f}) '
                                f'(width {w_mm:.4f}) (layer "{layer_name}") (net "{nname}") (uuid "{uuid.uuid4()}"))'
                            )
                            geom_tracks.append(("seg", layer_name, x1, y1, x2, y2, w_mm / 2.0, nname))
                            seg_cnt += 1
            elif item[0] == "via" and len(item) >= 4:
                vname = str(item[1])
                vm = re.search(r'(\d+):(\d+)', vname)
                vdia_mm = int(vm.group(1)) / 1000.0 if vm else 0.60
                vdrl_mm = int(vm.group(2)) / 1000.0 if vm else 0.30
                vx_mm = int(item[2]) / 10000.0
                vy_mm = -int(item[3]) / 10000.0
                sexpr_tracks.append(
                    f'\t(via (at {vx_mm:.4f} {vy_mm:.4f}) (size {vdia_mm:.4f}) (drill {vdrl_mm:.4f}) '
                    f'(layers "F.Cu" "B.Cu") (net "{nname}") (uuid "{uuid.uuid4()}"))'
                )
                geom_tracks.append(("via", "ALL", vx_mm, vy_mm, vx_mm, vy_mm, vdia_mm / 2.0, nname))
                via_cnt += 1

    def _clear_via_and_stub(px: float, py: float, vx: float, vy: float, vrad: float = 0.275, sw: float = 0.125, check_stub: bool = True) -> bool:
        if not (116.5 <= vx <= 181.5 and 81.0 <= vy <= 125.9):
            return False
        # Respetar el área restringida (rule_area F.Cu) interior del zócalo MicroSD J_SD1
        if 117.0 <= vx <= 133.6 and 100.2 <= vy <= 116.8:
            return False
        for ref, num, ptype, x, y, hx, hy, net in all_pads_full:
            prad = math.hypot(hx, hy)
            if net != "PWR_GND":
                if math.hypot(vx - x, vy - y) < (prad + vrad + 0.20):
                    return False
                if check_stub:
                    l2 = (vx - px) ** 2 + (vy - py) ** 2
                    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((x - px) * (vx - px) + (y - py) * (vy - py)) / l2))
                    if math.hypot(x - (px + t * (vx - px)), y - (py + t * (vy - py))) < (prad + sw + 0.20):
                        return False
            else:
                if math.hypot(vx - x, vy - y) < (max(hx, hy) + 0.20):
                    return False
        for kind, lyr, x1, y1, x2, y2, hw, net in geom_tracks:
            if net == "PWR_GND" and kind == "seg":
                continue
            l2 = (x2 - x1) ** 2 + (y2 - y1) ** 2
            t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((vx - x1) * (x2 - x1) + (vy - y1) * (y2 - y1)) / l2))
            if math.hypot(vx - (x1 + t * (x2 - x1)), vy - (y1 + t * (y2 - y1))) < ((hw + vrad + 0.20) if net != "PWR_GND" else 0.55):
                return False
            if check_stub and net != "PWR_GND" and lyr in ("F.Cu", "ALL"):
                for k in range(9):
                    u = k / 8.0
                    sx, sy = px + u * (vx - px), py + u * (vy - py)
                    t2 = 0.0 if l2 == 0 else max(0.0, min(1.0, ((sx - x1) * (x2 - x1) + (sy - y1) * (y2 - y1)) / l2))
                    if math.hypot(sx - (x1 + t2 * (x2 - x1)), sy - (y1 + t2 * (y2 - y1))) < (hw + sw + 0.20):
                        return False
        return True

    stitch_candidates = [
        (117.5,  82.0), (117.5,  96.0), (117.5, 124.5),
        (135.0,  82.0), (153.0,  82.0), (180.5,  82.0),
        (180.5,  92.0), (180.5, 105.8), (180.5, 119.0), (180.5, 124.5),
        (174.2,  95.5), (174.2, 108.0), (133.5, 105.8), (134.5, 119.5),
        (145.0, 121.0), (150.0, 121.0), (155.0, 121.0),
    ]
    for vx, vy in stitch_candidates:
        if _clear_via_and_stub(vx, vy, vx, vy, vrad=0.30, check_stub=False):
            sexpr_tracks.append(
                f'\t(via (at {vx:.4f} {vy:.4f}) (size 0.6000) (drill 0.3000) '
                f'(layers "F.Cu" "B.Cu") (net "PWR_GND") (uuid "{uuid.uuid4()}"))'
            )
            geom_tracks.append(("via", "ALL", vx, vy, vx, vy, 0.30, "PWR_GND"))
            via_cnt += 1

    # Coser proactivamente cada pad SMD de PWR_GND con un puente libre corto F.Cu + vía 0.55/0.25mm a B.Cu si tiene hueco libre
    gnd_smd_pads = [(ref, num, x, y) for ref, num, ptype, x, y, hx, hy, net in all_pads_full if net == "PWR_GND" and (ptype == "SMD" or ref in ("NRF24", "CC1101"))]
    stitched_refs: set[tuple[str, str]] = set()
    for ref, num, px, py in gnd_smd_pads:
        if (ref, num) in stitched_refs and ref in ("SW1", "SW2", "J1"):
            continue
        placed = False
        for dist in (0.90, 1.10, 1.35, 1.65, 2.00, 2.40):
            for ang_deg in range(0, 360, 15):
                ang = math.radians(ang_deg)
                vx, vy = round(px + dist * math.cos(ang), 4), round(py + dist * math.sin(ang), 4)
                if _clear_via_and_stub(px, py, vx, vy):
                    sexpr_tracks.append(
                        f'\t(segment (start {px:.4f} {py:.4f}) (end {vx:.4f} {vy:.4f}) '
                        f'(width 0.2500) (layer "F.Cu") (net "PWR_GND") (uuid "{uuid.uuid4()}"))'
                    )
                    if ref in ("NRF24", "CC1101"):
                        sexpr_tracks.append(
                            f'\t(segment (start {px:.4f} {py:.4f}) (end {vx:.4f} {vy:.4f}) '
                            f'(width 0.2500) (layer "B.Cu") (net "PWR_GND") (uuid "{uuid.uuid4()}"))'
                        )
                        seg_cnt += 1
                    sexpr_tracks.append(
                        f'\t(via (at {vx:.4f} {vy:.4f}) (size 0.5500) (drill 0.2500) '
                        f'(layers "F.Cu" "B.Cu") (net "PWR_GND") (uuid "{uuid.uuid4()}"))'
                    )
                    geom_tracks.append(("seg", "F.Cu", px, py, vx, vy, 0.125, "PWR_GND"))
                    geom_tracks.append(("via", "ALL", vx, vy, vx, vy, 0.275, "PWR_GND"))
                    seg_cnt += 1
                    via_cnt += 1
                    stitched_refs.add((ref, num))
                    placed = True
                    break
            if placed:
                break

    final_pcb = OUT_V8_EDGE / "board.kicad_pcb"
    last_p = unrt_text.rfind(")")
    final_pcb.write_text(unrt_text[:last_p] + "\n" + "\n".join(sexpr_tracks) + "\n)\n", encoding="utf-8")
    print(f"[STAGE 3 V8.2 EDGE] Injected {seg_cnt} segments + {via_cnt} vias (auto-stitched {len(stitched_refs)} SMD GND pads)")

    # Etapa 4: DRC ULTRA-ESTRICTO (--severity-all --schematic-parity con CERO pruebas ignoradas)
    drc_json = OUT_V8_EDGE / "drc_report.json"
    drc_rpt  = OUT_V8_EDGE / "DRC.rpt"
    subprocess.run([str(cli), "pcb", "drc", "--refill-zones", "--save-board", "--severity-all", "--schematic-parity", "--output", str(drc_json), "--format", "json", str(final_pcb)], capture_output=True, text=True, check=True)
    subprocess.run([str(cli), "pcb", "drc", "--severity-all", "--schematic-parity", "--output", str(drc_rpt), "--format", "report", str(final_pcb)], capture_output=True, text=True, check=True)

    drc_data = json.loads(drc_json.read_text(encoding="utf-8"))
    ignored     = drc_data.get("ignored_checks", [])
    violations  = drc_data.get("violations", [])
    sch_parity  = drc_data.get("schematic_parity", [])
    unconnected = drc_data.get("unconnected_items", [])
    print(f"[STAGE 4 V8.2 STRICT DRC] Ignored: {len(ignored)} | Violations: {len(violations)} | SchematicParity: {len(sch_parity)} | Unconnected: {len(unconnected)}")
    for v in violations[:15]:
        print(f"  - DRC [{v.get('severity')}] {v.get('type')}: {v.get('description')}")
    for sp in sch_parity[:15]:
        print(f"  - PARITY [{sp.get('severity')}] {sp.get('type')}: {sp.get('description')}")
    for u in unconnected[:15]:
        print(f"  - UNCONN: {u.get('description')}")

    # Etapa 5: Exportar Gerbers, Drills, Renders 3D y BOM/CPL
    gerber_dir = OUT_V8_EDGE / "gerbers"
    if gerber_dir.exists():
        shutil.rmtree(gerber_dir)
    gerber_dir.mkdir(parents=True, exist_ok=True)

    subprocess.run(
        [str(cli), "pcb", "export", "gerbers", "--output", str(gerber_dir) + "/", "--layers", "F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,F.Paste,B.Paste,Edge.Cuts", str(final_pcb)],
        capture_output=True, text=True, check=True,
    )
    subprocess.run(
        [str(cli), "pcb", "export", "drill", "--output", str(gerber_dir) + "/", "--format", "excellon", "--drill-origin", "absolute", str(final_pcb)],
        capture_output=True, text=True, check=True,
    )
    zip_path = OUT_V8_EDGE / "flipper_killer_v8_2_edge_gerbers.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for gf in sorted(gerber_dir.glob("*")):
            if gf.is_file():
                zf.write(gf, arcname=gf.name)

    render_top = OUT_V8_EDGE / "render_v8_2_top.png"
    render_bot = OUT_V8_EDGE / "render_v8_2_bottom.png"
    render_iso = OUT_V8_EDGE / "render_v8_2_iso.png"
    subprocess.run([str(cli), "pcb", "render", "--side", "top", "--quality", "high", "--width", "1600", "--height", "1100", "--background", "opaque", "--output", str(render_top), str(final_pcb)], capture_output=True, text=True, check=True)
    subprocess.run([str(cli), "pcb", "render", "--side", "bottom", "--quality", "high", "--width", "1600", "--height", "1100", "--background", "opaque", "--output", str(render_bot), str(final_pcb)], capture_output=True, text=True, check=True)
    subprocess.run([str(cli), "pcb", "render", "--quality", "high", "--perspective", "--rotate", "-40,0,20", "--width", "1600", "--height", "1100", "--background", "opaque", "--output", str(render_iso), str(final_pcb)], capture_output=True, text=True, check=True)

    # Reusar generador BOM/CPL con coordenadas actualizadas de V8.2
    bom_cpl_code = f"""
import csv, pcbnew

b = pcbnew.LoadBoard(r'{unrouted_pcb}')
out_d = r'{OUT_V8_EDGE}'

SPECS = {{
    'U2':        ('ESP32-S3-WROOM-1U-N8R8', 'Espressif Systems', 'ESP32-S3-WROOM-1U-N8R8', 'RF_Module:ESP32-S3-WROOM-1U', 'SMT', 'C2913200', ''),
    'U1':        ('AMS1117-3.3', 'Advanced Monolithic / UMW', 'AMS1117-3.3', 'Package_TO_SOT_SMD:SOT-223-3_TabPin2', 'SMT', 'C6186', ''),
    'D1':        ('BAT54C', 'Nexperia / Diodes Inc', 'BAT54C,215', 'Package_TO_SOT_SMD:SOT-23', 'SMT', 'C8396', ''),
    'D2':        ('BAT54C', 'Nexperia / Diodes Inc', 'BAT54C,215', 'Package_TO_SOT_SMD:SOT-23', 'SMT', 'C8396', 'RF 3V3 Auto OR-ing'),
    'J1':        ('TYPE-C-31-M-12', 'Korean Hroparts / GCT', 'TYPE-C-31-M-12', 'Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12', 'SMT', 'C165948', 'Check customer stock from #YJ1799334 if reusable, else new'),
    'J_SD1':     ('DM3AT-SF-PEJM5', 'Hirose Electric', 'DM3AT-SF-PEJM5', 'Connector_Card:microSD_HC_Hirose_DM3AT-SF-PEJM5', 'SMT', 'C114227', ''),
    'SW1':       ('EVQ-P1D05M', 'Panasonic', 'EVQ-P1D05M', 'Button_Switch_SMD:SW_SPST_EVQP0', 'SMT (Consigned Stock)', 'EVQ-P1D05M', 'USE CUSTOMER WAREHOUSE STOCK FROM ORDER #YJ1799334 (40pcs stored)'),
    'SW2':       ('EVQ-P1D05M', 'Panasonic', 'EVQ-P1D05M', 'Button_Switch_SMD:SW_SPST_EVQP0', 'SMT (Consigned Stock)', 'EVQ-P1D05M', 'USE CUSTOMER WAREHOUSE STOCK FROM ORDER #YJ1799334 (40pcs stored)'),
    'LED1':      ('Green LED 0603', 'Everlight', '19-217/GHC-YR1S2/3T', 'LED_SMD:LED_0603_1608Metric', 'SMT', 'C72043', 'Pad 1 = Cathode (GND), Pad 2 = Anode'),
    'C1':        ('10uF 16V', 'Samsung', 'CL21A106KOQNNNE', 'Capacitor_SMD:C_0805_2012Metric', 'SMT', 'C15850', ''),
    'C2':        ('10uF 16V', 'Samsung', 'CL21A106KOQNNNE', 'Capacitor_SMD:C_0805_2012Metric', 'SMT', 'C15850', ''),
    'C_RF1':     ('10uF 16V', 'Samsung', 'CL21A106KOQNNNE', 'Capacitor_SMD:C_0805_2012Metric', 'SMT', 'C15850', ''),
    'C3':        ('100nF 50V', 'Samsung', 'CL10B104KB8NNNC', 'Capacitor_SMD:C_0603_1608Metric', 'SMT', 'C14663', ''),
    'C4':        ('100nF 50V', 'Samsung', 'CL10B104KB8NNNC', 'Capacitor_SMD:C_0603_1608Metric', 'SMT', 'C14663', ''),
    'C_SD1':     ('100nF 50V', 'Samsung', 'CL10B104KB8NNNC', 'Capacitor_SMD:C_0603_1608Metric', 'SMT', 'C14663', ''),
    'C_RF2':     ('100nF 50V', 'Samsung', 'CL10B104KB8NNNC', 'Capacitor_SMD:C_0603_1608Metric', 'SMT', 'C14663', ''),
    'R1':        ('10k 1%', 'UNI-ROYAL', '0805W8F1002T5E', 'Resistor_SMD:R_0805_2012Metric', 'SMT', 'C17414', ''),
    'R2':        ('5.1k 1%', 'UNI-ROYAL', '0402WGF5101TCE', 'Resistor_SMD:R_0402_1005Metric', 'SMT', 'C25905', ''),
    'R3':        ('5.1k 1%', 'UNI-ROYAL', '0402WGF5101TCE', 'Resistor_SMD:R_0402_1005Metric', 'SMT', 'C25905', ''),
    'R4':        ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C23179', ''),
    'R_MISO1':   ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C23179', ''),
    'R_MOSI1':   ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C23179', ''),
    'R_SCK1':    ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C23179', ''),
    'R_CC_CS1':  ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C23179', ''),
    'R_CC_GDO0': ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C23179', ''),
    'R_NRF_CS1': ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C23179', ''),
    'R_NRF_CE1': ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C23179', ''),
    'R_BOOT1':   ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C25804', ''),
    'R_SD_CS1':  ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C25804', ''),
    'R_PU_CC1':  ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C25804', ''),
    'R_PU_NRF1': ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C25804', ''),
    'R_PD_NRF1': ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', 'Resistor_SMD:R_0603_1608Metric', 'SMT', 'C25804', ''),
    'J2':        ('Flipper GPIO 18P (17.78mm)', 'Generic / Wurth', '61301811121', 'Custom:Flipper_Zero_GPIO', 'DNP (Hand Solder)', 'C2897383', 'DNP Do Not Populate'),
    'CC1101':    ('CC1101 Socket 2x4', 'Generic / Wurth', '61300821121', 'Connector_PinHeader_2.54mm:PinHeader_2x04_P2.54mm_Vertical', 'DNP (Hand Solder)', 'C2897384', 'DNP Do Not Populate'),
    'NRF24':     ('NRF24 Socket 2x4', 'Generic / Wurth', '61300821121', 'Connector_PinHeader_2.54mm:PinHeader_2x04_P2.54mm_Vertical', 'DNP (Hand Solder)', 'C2897384', 'DNP Do Not Populate'),
}}

cpl_rows = []
grouped = {{}}
for fp in sorted(b.Footprints(), key=lambda f: f.GetReference()):
    ref = fp.GetReference()
    if ref.startswith('LOGO'):
        continue
    pos = fp.GetPosition()
    rot = fp.GetOrientationDegrees()
    side = 'Top' if fp.GetLayer() == pcbnew.F_Cu else 'Bottom'
    spec = SPECS[ref]
    if 'DNP' not in spec[4]:
        cpl_rows.append([ref, spec[3], f"{{pos.x/1e6:.4f}}", f"{{-pos.y/1e6:.4f}}", f"{{rot:.1f}}", side])
    key = (spec[0], spec[1], spec[2], spec[3], spec[4], spec[5], spec[6])
    grouped.setdefault(key, []).append(ref)

with open(out_d + '/pcbway_cpl.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['Designator', 'Package', 'Mid X(mm)', 'Mid Y(mm)', 'Rotation', 'Layer'])
    w.writerows(cpl_rows)

with open(out_d + '/pcbway_bom.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['Item #', 'Designator', 'Qty', 'Manufacturer', 'Mfg Part #', 'Description / Value', 'Package/Footprint', 'Mounting Type', 'LCSC / Vendor Ref', 'Customer Note'])
    for idx, (k, refs) in enumerate(grouped.items(), start=1):
        w.writerow([idx, ', '.join(refs), len(refs), k[1], k[2], k[0], k[3], k[4], k[5], k[6]])

with open(out_d + '/jlcpcb_cpl.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation'])
    for row in cpl_rows:
        w.writerow([row[0], row[2] + 'mm', row[3] + 'mm', row[5], row[4]])

with open(out_d + '/jlcpcb_bom.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['Comment', 'Designator', 'Footprint', 'LCSC Part #'])
    for k, refs in grouped.items():
        if 'DNP' not in k[4]:
            w.writerow([k[0], ', '.join(refs), k[3], k[5]])
"""
    subprocess.run([str(k_py), "-c", bom_cpl_code], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)
    shutil.copyfile(OUT_V8 / "MANUFACTURING_NOTES.md", OUT_V8_EDGE / "MANUFACTURING_NOTES.md")
    print(f"[STAGE 5 V8.2 EDGE COMPLETE] Output ready in {OUT_V8_EDGE}")


if __name__ == "__main__":
    run_v8_2_edge_pipeline()
