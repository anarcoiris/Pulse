"""
scripts/build_flipper_killer_production_v8.py
=============================================
Pipeline completo de producción para MISIÓN 2:
  Flipper Killer MK II — Release V8 Standalone (Plug & Play Flipper Zero + ESP32-S3 Standalone)

Mejoras integradas en V8 respecto a V4.2 (fabricada en PCBWay #YJ1799334) y V7:
  1. Conector J2 Flipper Zero Real (17.780 mm de hueco central = 6 pines vacíos, span 58.420 mm).
  2. Polaridad de LED1 corregida: Pad 1 (Cátodo K) -> PWR_GND, Pad 2 (Ánodo A) -> LED_RES_NET.
  3. Conector USB-C J1 (TYPE-C-31-M-12) rotado 180° mirando hacia el recorte exterior superior.
  4. Pulsadores SW1 (RESET) y SW2 (BOOT/MobileAP) actualizados a huella oficial de 4 pads
     `Button_Switch_SMD:SW_SPST_EVQP0` con modelo 3D STEP para aprovechar gratis el stock de
     40 × Panasonic EVQ-P1D05M custodiado en el almacén de PCBWay (#YJ1799334), reubicados con
     amplio margen espacial 3D (XY + Z):
       - > 31 mm libres respecto al conector J2 y carcasa/funda del Flipper Zero
       - > 22 mm libres respecto al puerto USB-C J1 y sobremolde de cables gruesos
       - > 5.1 mm libres respecto al zócalo vertical CC1101 (Z=8.5mm) y > 6.0 mm sobre U2 (ESP32-S3)
  5. Modo Standalone ESP32-S3 <-> CC1101 + nRF24L01+ sin Flipper Zero:
       - D2 (`BAT54C`, SOT-23): OR-ing automático `PWR_3V3_ESP` + `PWR_3V3_FLIPPER` -> `PWR_3V3_RF`
         (alimenta CC1101 y NRF24 por USB-C standalone sin inyectar corriente inversa al Flipper).
       - 6 GPIOs limpios del lado derecho del ESP32-S3-WROOM-1U-N8R8 (libres de Octal PSRAM IO35..37,
         libres de strapping pins y libres de JTAG):
           * IO1  (Pin 39) --[R_CC_CS 330R]--> CS_RF_CC1101   (+ R_PU_CC 10k a PWR_3V3_RF)
           * IO2  (Pin 38) --[R_CC_GDO0 330R]-> GDO0_RF_CC1101
           * IO38 (Pin 31) -------------------> GDO2_RF_CC1101 (CC1101 Pin 8)
           * IO48 (Pin 25) --[R_NRF_CS 330R]-> CS_RF_NRF24    (+ R_PU_NRF 10k a PWR_3V3_RF)
           * IO47 (Pin 24) --[R_NRF_CE 330R]-> CE_RF_NRF24    (+ R_PD_NRF 10k a PWR_GND)
           * IO21 (Pin 23) -------------------> IRQ_RF_NRF24   (NRF24 Pin 8)
"""

from __future__ import annotations
import csv
import json
import math
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from bridge.freerouting_bridge import FreeRoutingBridge
from bridge.kicad_bridge import KiCadBridge, find_kicad_footprint_dir
from bridge.pcb_layout import FootprintPresets

OUT_V7   = ROOT_DIR / "output" / "flipper_killer_production_v7"
OUT_V4_2 = ROOT_DIR / "output" / "flipper_killer_production_v4_2"
OUT_V8   = ROOT_DIR / "output" / "flipper_killer_production_v8"


NETCLASSES_V8 = {
    "power": {
        "width": 0.50,
        "clearance": 0.15,
        "via_dia": 0.70,
        "via_drill": 0.30,
        "nets": [
            "PWR_5V_USB",
            "PWR_5V_FLIPPER_IN",
            "VSYS",
            "PWR_3V3_ESP",
            "PWR_3V3_FLIPPER",
            "PWR_3V3_RF",
            "PWR_GND",
        ],
    },
    "spi_and_rf": {
        "width": 0.25,
        "clearance": 0.15,
        "via_dia": 0.60,
        "via_drill": 0.30,
        "nets": [
            "SPI_SCK",
            "SPI_MOSI",
            "SPI_MISO",
            "SPI_FLIPPER_SCK",
            "SPI_FLIPPER_MOSI",
            "SPI_FLIPPER_MISO",
            "SD_SPI_CS",
            "CS_RF_CC1101",
            "GDO0_RF_CC1101",
            "GDO2_RF_CC1101",
            "CS_RF_NRF24",
            "CE_RF_NRF24",
            "IRQ_RF_NRF24",
            "ESP_IO1_CC_CS",
            "ESP_IO2_CC_GDO0",
            "ESP_IO48_NRF_CS",
            "ESP_IO47_NRF_CE",
            "USB_ESP_DP",
            "USB_ESP_DN",
        ],
    },
}


def run_v8_pipeline() -> None:
    OUT_V8.mkdir(parents=True, exist_ok=True)
    fr = FreeRoutingBridge()
    kb = KiCadBridge()
    k_py = fr._get_kicad_python()
    cli = kb._cli
    fp_dir = find_kicad_footprint_dir()
    if not k_py or not cli or not fp_dir:
        raise RuntimeError("KiCad 10 (pcbnew + kicad-cli + footprints) requerido.")

    # Copiar la huella canónica verificada Flipper_Zero_GPIO.kicad_mod (17.78mm) desde Misión 1 a Custom.pretty
    pretty_dir = OUT_V8 / "Custom.pretty"
    pretty_dir.mkdir(parents=True, exist_ok=True)
    src_mod = ROOT_DIR / "output" / "flipper_killer_gpio_adapter_v1" / "Custom.pretty" / "Flipper_Zero_GPIO.kicad_mod"
    shutil.copyfile(src_mod, pretty_dir / "Flipper_Zero_GPIO.kicad_mod")
    (OUT_V8 / "fp-lib-table").write_text(
        '(fp_lib_table\n  (version 7)\n  (lib (name "Custom")(type "KiCad")(uri "${KIPRJMOD}/Custom.pretty")(options "")(descr "PulseLab Custom Footprints"))\n)\n',
        encoding="utf-8",
    )

    # Si ya existe un board.ses reciente (>5KB), preservar su timestamp para reutilizarlo sin re-lanzar FreeRouting
    dsn_path = OUT_V8 / "board.dsn"
    ses_path = OUT_V8 / "board.ses"
    fr_log   = OUT_V8 / "freerouting.log"
    reuse_existing_ses = ses_path.exists() and ses_path.stat().st_size > 5000
    for cfg_fn in ("board.kicad_pro", "board.kicad_prl", "board.kicad_sch"):
        src = OUT_V7 / cfg_fn
        if src.exists():
            shutil.copyfile(src, OUT_V8 / cfg_fn)

    unrouted_pcb = OUT_V8 / "board_unrouted.kicad_pcb"

    # Pre-limpiar pistas, vías, zonas y dibujos antiguos en S-expr antes de abrir en pcbnew (evita SWIG PCB_TRACK* leak)
    v7_raw = (OUT_V7 / "board.kicad_pcb").read_text(encoding="utf-8")
    def _strip_top_blocks(sexpr: str, heads: tuple[str, ...]) -> str:
        out_chars = []
        i, n = 0, len(sexpr)
        while i < n:
            matched = False
            if sexpr[i] == "(":
                for h in heads:
                    if sexpr.startswith(h, i) and (i + len(h) < n and sexpr[i + len(h)].isspace()):
                        # saltar bloque balanceado
                        depth, in_q = 0, False
                        while i < n:
                            ch = sexpr[i]
                            if ch == '"' and (i == 0 or sexpr[i - 1] != "\\"):
                                in_q = not in_q
                            elif not in_q:
                                if ch == "(":
                                    depth += 1
                                elif ch == ")":
                                    depth -= 1
                                    if depth == 0:
                                        i += 1
                                        break
                            i += 1
                        matched = True
                        break
            if not matched:
                out_chars.append(sexpr[i])
                i += 1
        return "".join(out_chars)

    v8_seed_text = _strip_top_blocks(v7_raw, ("(segment", "(via", "(zone", "(gr_line", "(gr_arc"))
    zone_tpl = """
\t(zone
\t\t(net "PWR_GND")
\t\t(net_name "PWR_GND")
\t\t(layer "{layer}")
\t\t(uuid "00000000-0000-4000-8000-0000000000{idx}8")
\t\t(hatch edge 0.5)
\t\t(priority 0)
\t\t(connect_pads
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
\t\t\t\t(xy 115.9 80.4)
\t\t\t\t(xy 182.1 80.4)
\t\t\t\t(xy 182.1 126.6)
\t\t\t\t(xy 115.9 126.6)
\t\t\t)
\t\t)
\t)"""
    last_paren = v8_seed_text.rfind(")")
    v8_seed_text = (
        v8_seed_text[:last_paren]
        + zone_tpl.format(layer="F.Cu", idx="1")
        + zone_tpl.format(layer="B.Cu", idx="2")
        + "\n)\n"
    )
    unrouted_pcb.write_text(v8_seed_text, encoding="utf-8")

    # Etapa 1: Construcción geométrica y netlist de V8 en pcbnew a partir de la semilla limpia
    stage1_code = f"""
import math
import pcbnew

v42_path  = r'{OUT_V4_2 / "board_no_vias-in-pad.kicad_pcb"}'
sw_lib    = r'{fp_dir / "Button_Switch_SMD.pretty"}'
pretty_d  = r'{pretty_dir}'
out_unrt  = r'{unrouted_pcb}'

b = pcbnew.LoadBoard(out_unrt)
io = pcbnew.PCB_IO_KICAD_SEXPR()

# Eliminar footprints auxiliares antiguos si existen
for fp in list(b.Footprints()):
    if fp.GetReference() in ('1117-thermal', ''):
        b.Remove(fp)

# Helper para obtener/crear red eléctrica en el BOARD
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

# 2. Definir nuevo contorno cerrado Edge.Cuts: 67.00 mm x 47.00 mm (X=[115.5, 182.5], Y=[80.0, 127.0], R=2.0mm)
#    con recorte superior para labio USB-C en X=[123.5, 133.5], Y=80.0->82.5
x0, x1 = 115.5, 182.5
y0, y1 = 80.0, 127.0
r = 2.0
c = 1.0 - math.sqrt(0.5)  # 0.2928932188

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

# Cadena cerrada exacta Edge.Cuts (12 tramos)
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

# 3. Reemplazar J2 por la huella canónica REAL del Flipper Zero (hueco 17.780 mm = 6 pines vacíos, span 58.420 mm)
old_j2 = b.FindFootprintByReference('J2')
if old_j2:
    b.Remove(old_j2)
j2 = io.FootprintLoad(pretty_d, 'Flipper_Zero_GPIO')
j2.SetReference('J2')
j2.SetValue('Flipper_Zero_GPIO_18P')
b.Add(j2)
j2_nets = {{
    '1':  'PWR_5V_FLIPPER_IN',
    '2':  'SPI_FLIPPER_MOSI',
    '3':  'SPI_FLIPPER_MISO',
    '4':  'CS_RF_CC1101',
    '5':  'SPI_FLIPPER_SCK',
    '6':  'GDO0_RF_CC1101',
    '7':  'CS_RF_NRF24',
    '8':  'PWR_GND',
    '9':  'PWR_3V3_FLIPPER',
    '10': 'NC_SWC_10',
    '11': 'PWR_GND',
    '12': 'NC_SIO_12',
    '13': 'UART_ESP_RX',
    '14': 'UART_ESP_TX',
    '15': 'NC_GPIO15_15',
    '16': 'CE_RF_NRF24',
    '17': 'NC_1W_17',
    '18': 'PWR_GND',
}}
for pad in j2.Pads():
    nname = j2_nets[pad.GetNumber()]
    pad.SetNet(get_net('' if nname.startswith('NC_') else nname))

j2.Reference().SetVisible(True)
j2.Value().SetVisible(False)
set_fp_pose(j2, 149.000, 121.500, -90.0)
j2.Reference().SetPosition(v2(149.000, 124.200))

# 4. Sustituir SW1 y SW2 por huella oficial 4-pad Button_Switch_SMD:SW_SPST_EVQP0 (Panasonic EVQ-P1D05M)
for old_ref in ('SW1', 'SW2'):
    old_fp = b.FindFootprintByReference(old_ref)
    if old_fp:
        b.Remove(old_fp)

def add_evqp0_switch(ref: str, val: str, x_mm: float, y_mm: float, rot_deg: float, net1: str, net2: str):
    fp = io.FootprintLoad(sw_lib, 'SW_SPST_EVQP0')
    fp.SetReference(ref)
    fp.SetValue(val)
    fp.Value().SetVisible(False)
    b.Add(fp)
    set_fp_pose(fp, x_mm, y_mm, rot_deg)
    bind_pad(fp, '1', net1)
    bind_pad(fp, '2', net2)
    fp.Reference().SetVisible(False)  # usamos etiquetas claras RST y BOOT en F.SilkS sin pisar LED1
    return fp

sw1 = add_evqp0_switch('SW1', 'EVQ-P1D05M', 159.500, 85.800, 90.0, 'EN_ESP_RESET', 'PWR_GND')
sw2 = add_evqp0_switch('SW2', 'EVQ-P1D05M', 169.500, 85.800, 90.0, 'BOOT_ESP_IO0', 'PWR_GND')

# 5. Clonar D1 (BAT54C SOT-23) para crear D2 (OR-ing automático PWR_3V3_ESP + PWR_3V3_FLIPPER -> PWR_3V3_RF)
d1 = b.FindFootprintByReference('D1')
set_fp_pose(d1, 137.000, 84.500, 0.0)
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

# 6. Posicionar etapa USB-C, MicroSD, LDO y MCU con márgenes amplios 3D (XY + Z)
j1 = b.FindFootprintByReference('J1')
set_fp_pose(j1, 128.180, 87.095, 180.0)
j1.Value().SetVisible(False)

r2 = b.FindFootprintByReference('R2')
set_fp_pose(r2, 119.500, 87.500, 90.0)
r3 = b.FindFootprintByReference('R3')
set_fp_pose(r3, 119.500, 90.800, 90.0)

j_sd = b.FindFootprintByReference('J_SD')
set_fp_pose(j_sd, 125.350, 108.500, -90.0)
j_sd.Value().SetVisible(False)

c_sd = b.FindFootprintByReference('C_SD')
set_fp_pose(c_sd, 136.500, 104.500, 0.0)
r_sd_cs = b.FindFootprintByReference('R_SD_CS')
set_fp_pose(r_sd_cs, 136.500, 101.800, 0.0)

u1 = b.FindFootprintByReference('U1')
set_fp_pose(u1, 146.500, 85.800, 0.0)
u1.Value().SetVisible(False)
u1.Reference().SetPosition(v2(146.500, 81.600))

c1 = b.FindFootprintByReference('C1')
set_fp_pose(c1, 142.500, 92.200, 0.0)
c2 = b.FindFootprintByReference('C2')
set_fp_pose(c2, 148.500, 92.200, 0.0)
c3 = b.FindFootprintByReference('C3')
set_fp_pose(c3, 136.500, 95.500, 0.0)
r1 = b.FindFootprintByReference('R1')
set_fp_pose(r1, 136.500, 98.500, 0.0)
c4 = b.FindFootprintByReference('C4')
set_fp_pose(c4, 154.000, 92.200, 0.0)
boot_r = b.FindFootprintByReference('Boot')
set_fp_pose(boot_r, 164.500, 92.200, 0.0)

u2 = b.FindFootprintByReference('U2')
set_fp_pose(u2, 150.000, 105.200, 0.0)
u2.Value().SetVisible(False)

# Enlazar los 6 GPIOs derechos limpios de U2 (ESP32-S3-WROOM-1U-N8R8) para control RF Standalone
bind_pad(u2, '39', 'ESP_IO1_CC_CS')
bind_pad(u2, '38', 'ESP_IO2_CC_GDO0')
bind_pad(u2, '31', 'GDO2_RF_CC1101')
bind_pad(u2, '25', 'ESP_IO48_NRF_CS')
bind_pad(u2, '24', 'ESP_IO47_NRF_CE')
bind_pad(u2, '23', 'IRQ_RF_NRF24')

# 7. Corregir POLARIDAD DE LED1: Pad 1 (Cátodo K) -> PWR_GND, Pad 2 (Ánodo A) -> LED_RES_NET
r4 = b.FindFootprintByReference('R4')
set_fp_pose(r4, 163.500, 95.500, 0.0)

led1 = b.FindFootprintByReference('LED1')
set_fp_pose(led1, 169.500, 92.400, 180.0)  # Ánodo (Pad 2) a la izq hacia R4, Cátodo (Pad 1) a la der hacia GND
bind_pad(led1, '1', 'PWR_GND')
bind_pad(led1, '2', 'LED_RES_NET')
led1.Value().SetVisible(False)
led1.Reference().SetPosition(v2(173.000, 92.400))

# 8. Módulos RF CC1101 y NRF24 alimentados desde PWR_3V3_RF (Standalone + Flipper) y con GDO2/IRQ conectados
cc1101 = b.FindFootprintByReference('CC1101')
set_fp_pose(cc1101, 176.200, 95.500, 0.0)
bind_pad(cc1101, '2', 'PWR_3V3_RF')
bind_pad(cc1101, '8', 'GDO2_RF_CC1101')
cc1101.Value().SetVisible(False)

nrf24 = b.FindFootprintByReference('NRF24')
set_fp_pose(nrf24, 176.200, 108.000, 0.0)
bind_pad(nrf24, '2', 'PWR_3V3_RF')
bind_pad(nrf24, '8', 'IRQ_RF_NRF24')
nrf24.Value().SetVisible(False)

c_rf1 = b.FindFootprintByReference('C_RF1')
set_fp_pose(c_rf1, 172.200, 105.500, 90.0)
bind_pad(c_rf1, '1', 'PWR_3V3_RF')

c_rf2 = b.FindFootprintByReference('C_RF2')
set_fp_pose(c_rf2, 169.600, 105.500, 90.0)
bind_pad(c_rf2, '1', 'PWR_3V3_RF')

# 9. Resistencias de aislamiento SPI y nuevas resistencias RF Standalone (todas 0603 clonadas de R4/Boot)
r_miso = b.FindFootprintByReference('_MISO')
r_mosi = b.FindFootprintByReference('_MOSI')
r_sck  = b.FindFootprintByReference('_SCK')
set_fp_pose(r_miso, 161.500, 117.200, 90.0)
set_fp_pose(r_mosi, 164.300, 117.200, 90.0)
set_fp_pose(r_sck,  167.100, 117.200, 90.0)

def clone_0603_res(template_fp, ref: str, val: str, x_mm: float, y_mm: float, rot_deg: float, net1: str, net2: str):
    fp = pcbnew.Cast_to_FOOTPRINT(template_fp.Duplicate(False))
    fp.SetReference(ref)
    fp.SetValue(val)
    fp.Value().SetVisible(False)
    b.Add(fp)
    set_fp_pose(fp, x_mm, y_mm, rot_deg)
    bind_pad(fp, '1', net1)
    bind_pad(fp, '2', net2)
    fp.Reference().SetVisible(False)  # mantener serigrafía ultra limpia en matriz densa 0603
    return fp

# Columna ordenada en la plaza derecha X=164.0..170.0 entre U2 (X<=159.8) y CC1101/NRF24 (X>=174.9)
clone_0603_res(r4,     'R_CC_CS',   '330', 164.000,  98.200, 0.0, 'ESP_IO1_CC_CS',   'CS_RF_CC1101')
clone_0603_res(r4,     'R_CC_GDO0', '330', 164.000, 100.800, 0.0, 'ESP_IO2_CC_GDO0', 'GDO0_RF_CC1101')
clone_0603_res(boot_r, 'R_PU_CC',   '10k', 170.200,  98.200, 0.0, 'CS_RF_CC1101',    'PWR_3V3_RF')

clone_0603_res(r4,     'R_NRF_CS',  '330', 164.000, 109.200, 0.0, 'ESP_IO48_NRF_CS', 'CS_RF_NRF24')
clone_0603_res(r4,     'R_NRF_CE',  '330', 164.000, 111.800, 0.0, 'ESP_IO47_NRF_CE', 'CE_RF_NRF24')
clone_0603_res(boot_r, 'R_PU_NRF',  '10k', 170.200, 109.200, 0.0, 'CS_RF_NRF24',     'PWR_3V3_RF')
clone_0603_res(boot_r, 'R_PD_NRF',  '10k', 170.200, 111.800, 0.0, 'CE_RF_NRF24',     'PWR_GND')

# 10. Rescatar el logotipo trasero B.SilkS (`logo5`) de V4.2 (board_no_vias-in-pad) centrado en el dorso
try:
    b_v42 = pcbnew.LoadBoard(v42_path)
    for lfp in b_v42.Footprints():
        if str(lfp.GetFPID().GetLibItemName()) == 'logo5':
            logo_clone = pcbnew.Cast_to_FOOTPRINT(lfp.Duplicate(False))
            logo_clone.SetReference('LOGO_BACK')
            logo_clone.Reference().SetVisible(False)
            logo_clone.Value().SetVisible(False)
            b.Add(logo_clone)
            set_fp_pose(logo_clone, 149.000, 103.500, 180.0)
            break
except Exception as e:
    print("Logo skip:", e)

# Etiquetas claras de usuario en F.SilkS para botones y LED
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

# Reglas de diseño mínimas
ds = b.GetDesignSettings()
ds.m_TrackMinWidth = mm(0.15)
ds.m_MinClearance = mm(0.15)
ds.m_ViasMinSize = mm(0.50)
ds.m_ViasMinDrill = mm(0.20)
ds.m_MinThroughDrill = mm(0.20)

# Ocultar referencias minúsculas de pasivos 0402/0603/0805 que causaban silk_overlap y dejar visibles ICs/conectores principales
for p_ref in ('C1','C2','C3','C4','C_SD','C_RF1','C_RF2','R1','R2','R3','R4','R_SD_CS','Boot','_MISO','_MOSI','_SCK'):
    pfp = b.FindFootprintByReference(p_ref)
    if pfp:
        pfp.Reference().SetVisible(False)
        pfp.Value().SetVisible(False)

led1.Reference().SetPosition(v2(169.500, 94.100))
cc1101.Reference().SetPosition(v2(177.500, 92.800))
nrf24.Reference().SetPosition(v2(177.500, 118.400))

for z in b.Zones():
    z.SetNet(get_net('PWR_GND'))
    z.SetIslandRemovalMode(0)

b.Save(out_unrt)

# 11. AUDITORÍA AUTOMÁTICA 3D (XY + Z) DE MÁRGENES ESPACIALES Y PINOUT
def pad_xy(fp, num):
    for p in fp.Pads():
        if p.GetNumber() == str(num):
            pos = p.GetPosition()
            return pos.x / 1e6, pos.y / 1e6
    raise RuntimeError(f"Missing pad {{num}} on {{fp.GetReference()}}")

j2_p1, j2_p8, j2_p9, j2_p18 = pad_xy(j2, '1'), pad_xy(j2, '8'), pad_xy(j2, '9'), pad_xy(j2, '18')
j2_gap  = round(j2_p8[0] - j2_p9[0], 3)
j2_span = round(j2_p1[0] - j2_p18[0], 3)
print(f"[CHECK J2] Pin1={{j2_p1}} Pin8={{j2_p8}} Pin9={{j2_p9}} Pin18={{j2_p18}} | Gap={{j2_gap}} mm | Span={{j2_span}} mm")
assert abs(j2_gap - 17.780) < 0.002, f"J2 gap error: {{j2_gap}}"
assert abs(j2_span - 58.420) < 0.002, f"J2 span error: {{j2_span}}"

# Verificar polaridad LED1
led_nets = {{p.GetNumber(): p.GetNetname() for p in led1.Pads()}}
print(f"[CHECK LED1] Pads={{led_nets}}")
assert led_nets['1'] == 'PWR_GND' and led_nets['2'] == 'LED_RES_NET', f"LED1 polarity wrong: {{led_nets}}"

# Verificar distancias 3D (XY + Z) de SW1 y SW2 a J2 (Flipper), J1 (USB-C), CC1101 y U2
for sw_ref, sw_fp in [('SW1', sw1), ('SW2', sw2)]:
    sx, sy = sw_fp.GetPosition().x / 1e6, sw_fp.GetPosition().y / 1e6
    dist_j2_y   = 121.500 - (sy + 3.25)   # borde cuerpo switch a centro pines J2
    dist_usb_x  = (sx - 3.00) - 133.530   # borde izq cuerpo switch a carcasa USB-C J1
    dist_u2_y   = 95.120 - (sy + 3.25)    # borde inf cuerpo switch a escudo U2
    dist_cc_y   = 94.200 - (sy + 3.25)    # borde inf cuerpo switch a zócalo CC1101 (Z=8.5mm)
    print(f"[3D CLEARANCE {{sw_ref}}] to_J2_Flipper={{dist_j2_y:.2f}}mm | to_USB_J1={{dist_usb_x:.2f}}mm | to_ESP32_U2={{dist_u2_y:.2f}}mm | to_CC1101_Z8.5={{dist_cc_y:.2f}}mm")
    assert dist_j2_y  >= 25.0, f"{{sw_ref}} too close to Flipper J2: {{dist_j2_y}}"
    assert dist_usb_x >= 18.0, f"{{sw_ref}} too close to USB-C J1: {{dist_usb_x}}"
    assert dist_u2_y  >= 5.0,  f"{{sw_ref}} too close to ESP32 U2: {{dist_u2_y}}"
    assert dist_cc_y  >= 4.5,  f"{{sw_ref}} too close to CC1101 socket: {{dist_cc_y}}"

print("[STAGE 1 V8 UNROUTED + 3D CLEARANCE ASSERTIONS PASSED 100%]")
"""
    r1 = subprocess.run([str(k_py), "-c", stage1_code], capture_output=True, text=True)
    print(r1.stdout)
    if r1.returncode != 0:
        print(r1.stderr)
        raise RuntimeError("Stage 1 V8 placement failed.")

    # Etapa 2: Exportar DSN sólo si hace falta re-enrutar en FreeRouting
    fr_exe = fr._discover_freerouting()
    if not fr_exe:
        raise RuntimeError("No se encontró freerouting.exe")

    need_route = not reuse_existing_ses
    if need_route:
        fr.export_dsn(unrouted_pcb, dsn_path)
        if ses_path.exists():
            ses_path.unlink()
        print(f"[STAGE 2] Running FreeRouting headless on {dsn_path} ...")
        import time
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
        print(f"[STAGE 2] Reusing fresh routed session {ses_path} ({ses_path.stat().st_size} bytes)")

    if not ses_path.exists() or ses_path.stat().st_size < 500:
        print(fr_log.read_text(encoding="utf-8", errors="replace")[-3000:])
        raise RuntimeError("FreeRouting did not produce a valid board.ses")
    print(f"[STAGE 2 RESULT] SES ready ({ses_path.stat().st_size} bytes)")
    for ln in fr_log.read_text(encoding="utf-8", errors="replace").splitlines()[-6:]:
        print("  FR:", ln)

    # Etapa 3: Inyectar las 338 pistas y 30 vías de board.ses directamente en S-expr KiCad 10 (0.01s, cero bloqueos GUI)
    import re, uuid
    final_pcb = OUT_V8 / "board.kicad_pcb"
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

    ses_ast = _parse_sexpr(tokens)
    net_out = _find_node(ses_ast, "network_out")
    if not net_out:
        raise RuntimeError("No se encontró (network_out ...) en board.ses")

    unrt_text = unrouted_pcb.read_text(encoding="utf-8")

    # Extraer coordenadas de todos los pads no-GND desde pcbnew para verificar vías de cosido sin colisiones
    pad_check_code = f"""
import json, pcbnew
b = pcbnew.LoadBoard(r'{unrouted_pcb}')
pads_out = []
for fp in b.Footprints():
    for p in fp.Pads():
        pos = p.GetPosition()
        sz = p.GetSize()
        pads_out.append((pos.x/1e6, pos.y/1e6, max(sz.x, sz.y)/2e6, p.GetNetname()))
print(json.dumps(pads_out))
"""
    rp = subprocess.run([str(k_py), "-c", pad_check_code], capture_output=True, text=True, check=True)
    all_pads_list = json.loads(rp.stdout.strip().splitlines()[-1])

    sexpr_tracks: list[str] = []
    all_track_pts: list[tuple[float, float, float, float, str]] = []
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
                            all_track_pts.append((x1, y1, x2, y2, nname))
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
                all_track_pts.append((vx_mm, vy_mm, vx_mm, vy_mm, nname))
                via_cnt += 1

    # Malla densa de candidatos de vías de cosido PWR_GND para unir todas las bahías F.Cu <-> B.Cu sin colisiones
    stitch_candidates = [
        (117.5,  82.0), (117.5,  96.0), (117.5, 124.5),
        (135.0,  82.0), (153.0,  82.0), (180.5,  82.0),
        (180.5,  92.0), (180.5, 105.8), (180.5, 119.0), (180.5, 124.5),
        (174.2,  95.5), (174.2, 108.0), (133.5, 105.8), (134.5, 118.0),
        (145.0, 118.5), (150.0, 118.5), (155.0, 118.5),
        (148.5, 103.5), (150.0, 105.2), (151.5, 106.8),
    ]
    for vx, vy in stitch_candidates:
        clear = True
        for px, py, prad, pnet in all_pads_list:
            if pnet != "PWR_GND" and math.hypot(vx - px, vy - py) < (prad + 0.60):
                clear = False
                break
            if pnet == "PWR_GND" and math.hypot(vx - px, vy - py) < (prad + 0.35):
                clear = False
                break
        if clear:
            for x1, y1, x2, y2, tn in all_track_pts:
                if tn == "PWR_GND":
                    continue
                l2 = (x2 - x1) ** 2 + (y2 - y1) ** 2
                tp = 0.0 if l2 == 0 else max(0.0, min(1.0, ((vx - x1) * (x2 - x1) + (vy - y1) * (y2 - y1)) / l2))
                px, py = x1 + tp * (x2 - x1), y1 + tp * (y2 - y1)
                if math.hypot(vx - px, vy - py) < 0.70:
                    clear = False
                    break
        if clear:
            sexpr_tracks.append(
                f'\t(via (at {vx:.4f} {vy:.4f}) (size 0.6000) (drill 0.3000) '
                f'(layers "F.Cu" "B.Cu") (net "PWR_GND") (uuid "{uuid.uuid4()}"))'
            )
            via_cnt += 1

    # Puentes libres directos (pista F.Cu + vía PWR_GND) para coser las 5 islas SMD de masa con B.Cu
    gnd_island_bridges = [
        (171.030, 111.800, 172.080, 111.800),  # R_PD_NRF.2 -> B.Cu sub-plano derecho
        (172.200, 104.550, 173.300, 104.550),  # C_RF1.2 (F.Cu principal) <-> B.Cu sub-plano derecho
        (133.070, 112.830, 133.907, 112.978),  # J_SD.SH -> B.Cu principal
        (137.280, 104.500, 138.130, 104.500),  # C_SD.2 -> B.Cu principal
        (154.780,  92.200, 155.630,  92.200),  # C4.2 -> B.Cu principal
        (149.450,  92.200, 150.500,  92.200),  # C2.2 -> B.Cu principal
    ]
    for px, py, vx, vy in gnd_island_bridges:
        sexpr_tracks.append(
            f'\t(segment (start {px:.4f} {py:.4f}) (end {vx:.4f} {vy:.4f}) '
            f'(width 0.2500) (layer "F.Cu") (net "PWR_GND") (uuid "{uuid.uuid4()}"))'
        )
        sexpr_tracks.append(
            f'\t(via (at {vx:.4f} {vy:.4f}) (size 0.5500) (drill 0.2500) '
            f'(layers "F.Cu" "B.Cu") (net "PWR_GND") (uuid "{uuid.uuid4()}"))'
        )
        seg_cnt += 1
        via_cnt += 1

    last_p = unrt_text.rfind(")")
    routed_sexpr = unrt_text[:last_p] + "\n" + "\n".join(sexpr_tracks) + "\n)\n"
    final_pcb.write_text(routed_sexpr, encoding="utf-8")
    print(f"[STAGE 3] Injected {seg_cnt} segments + {via_cnt} vias into {final_pcb}")

    # Etapa 4: Rellenado headless nativo de zonas (--refill-zones --save-board) + DRC estricto con kicad-cli
    drc_json = OUT_V8 / "drc_report.json"
    drc_rpt  = OUT_V8 / "DRC.rpt"
    subprocess.run([str(cli), "pcb", "drc", "--refill-zones", "--save-board", "--output", str(drc_json), "--format", "json", str(final_pcb)], capture_output=True, text=True, check=True)
    subprocess.run([str(cli), "pcb", "drc", "--output", str(drc_rpt), "--format", "report", str(final_pcb)], capture_output=True, text=True, check=True)
    drc_data = json.loads(drc_json.read_text(encoding="utf-8"))
    violations  = drc_data.get("violations", [])
    unconnected = drc_data.get("unconnected_items", [])
    print(f"[STAGE 4 DRC] Violations: {len(violations)} | Unconnected: {len(unconnected)}")
    for u in unconnected[:15]:
        print("  - UNCONN:", u.get("description"))
    for v in violations[:15]:
        print(f"  - [{v.get('severity')}] {v.get('type')}: {v.get('description')}")

    # Etapa 5: Exportar Gerbers, Drills, Renders 3D (Top, Bottom, Isometric Z-check) y BOM/CPL PCBWay + JLCPCB
    gerber_dir = OUT_V8 / "gerbers"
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
    zip_path = OUT_V8 / "flipper_killer_v8_standalone_gerbers.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for gf in sorted(gerber_dir.glob("*")):
            if gf.is_file():
                zf.write(gf, arcname=gf.name)

    render_top = OUT_V8 / "render_v8_top.png"
    render_bot = OUT_V8 / "render_v8_bottom.png"
    render_iso = OUT_V8 / "render_v8_iso.png"
    subprocess.run([str(cli), "pcb", "render", "--side", "top", "--quality", "high", "--width", "1600", "--height", "1100", "--background", "opaque", "--output", str(render_top), str(final_pcb)], capture_output=True, text=True, check=True)
    subprocess.run([str(cli), "pcb", "render", "--side", "bottom", "--quality", "high", "--width", "1600", "--height", "1100", "--background", "opaque", "--output", str(render_bot), str(final_pcb)], capture_output=True, text=True, check=True)
    subprocess.run([str(cli), "pcb", "render", "--quality", "high", "--perspective", "--rotate", "-40,0,20", "--width", "1600", "--height", "1100", "--background", "opaque", "--output", str(render_iso), str(final_pcb)], capture_output=True, text=True, check=True)

    # Exportar CPL y BOM sincronizados desde pcbnew con nota explícita de stock en almacén de PCBWay (#YJ1799334)
    bom_cpl_code = f"""
import csv, pcbnew

b = pcbnew.LoadBoard(r'{final_pcb}')
out_d = r'{OUT_V8}'

SPECS = {{
    'U2':        ('ESP32-S3-WROOM-1U-N8R8', 'Espressif Systems', 'ESP32-S3-WROOM-1U-N8R8', 'RF_Module:ESP32-S3-WROOM-1U', 'SMT', 'C2913200', ''),
    'U1':        ('AMS1117-3.3', 'Advanced Monolithic / UMW', 'AMS1117-3.3', 'SOT-223-3_TabPin2', 'SMT', 'C6186', ''),
    'D1':        ('BAT54C', 'Nexperia / Diodes Inc', 'BAT54C,215', 'SOT-23', 'SMT', 'C8396', ''),
    'D2':        ('BAT54C', 'Nexperia / Diodes Inc', 'BAT54C,215', 'SOT-23', 'SMT', 'C8396', 'RF 3V3 Auto OR-ing'),
    'J1':        ('TYPE-C-31-M-12', 'Korean Hroparts / GCT', 'TYPE-C-31-M-12', 'USB_C_Receptacle_HRO_TYPE-C-31-M-12', 'SMT', 'C165948', 'Check customer stock from #YJ1799334 if reusable, else new'),
    'J_SD':      ('DM3AT-SF-PEJM5', 'Hirose Electric', 'DM3AT-SF-PEJM5', 'microSD_HC_Hirose_DM3AT-SF-PEJM5', 'SMT', 'C114227', ''),
    'SW1':       ('EVQ-P1D05M', 'Panasonic', 'EVQ-P1D05M', 'Button_Switch_SMD:SW_SPST_EVQP0', 'SMT (Consigned Stock)', 'EVQ-P1D05M', 'USE CUSTOMER WAREHOUSE STOCK FROM ORDER #YJ1799334 (40pcs stored)'),
    'SW2':       ('EVQ-P1D05M', 'Panasonic', 'EVQ-P1D05M', 'Button_Switch_SMD:SW_SPST_EVQP0', 'SMT (Consigned Stock)', 'EVQ-P1D05M', 'USE CUSTOMER WAREHOUSE STOCK FROM ORDER #YJ1799334 (40pcs stored)'),
    'LED1':      ('Green LED 0603', 'Everlight', '19-217/GHC-YR1S2/3T', 'LED_0603_1608Metric', 'SMT', 'C72043', 'Pad 1 = Cathode (GND), Pad 2 = Anode'),
    'C1':        ('10uF 16V', 'Samsung', 'CL21A106KOQNNNE', '0805', 'SMT', 'C15850', ''),
    'C2':        ('10uF 16V', 'Samsung', 'CL21A106KOQNNNE', '0805', 'SMT', 'C15850', ''),
    'C_RF1':     ('10uF 16V', 'Samsung', 'CL21A106KOQNNNE', '0805', 'SMT', 'C15850', ''),
    'C3':        ('100nF 50V', 'Samsung', 'CL10B104KB8NNNC', '0603', 'SMT', 'C14663', ''),
    'C4':        ('100nF 50V', 'Samsung', 'CL10B104KB8NNNC', '0603', 'SMT', 'C14663', ''),
    'C_SD':      ('100nF 50V', 'Samsung', 'CL10B104KB8NNNC', '0603', 'SMT', 'C14663', ''),
    'C_RF2':     ('100nF 50V', 'Samsung', 'CL10B104KB8NNNC', '0603', 'SMT', 'C14663', ''),
    'R1':        ('10k 1%', 'UNI-ROYAL', '0805W8F1002T5E', '0805', 'SMT', 'C17414', ''),
    'R2':        ('5.1k 1%', 'UNI-ROYAL', '0402WGF5101TCE', '0402', 'SMT', 'C25905', ''),
    'R3':        ('5.1k 1%', 'UNI-ROYAL', '0402WGF5101TCE', '0402', 'SMT', 'C25905', ''),
    'R4':        ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', '0603', 'SMT', 'C23179', ''),
    '_MISO':     ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', '0603', 'SMT', 'C23179', ''),
    '_MOSI':     ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', '0603', 'SMT', 'C23179', ''),
    '_SCK':      ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', '0603', 'SMT', 'C23179', ''),
    'R_CC_CS':   ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', '0603', 'SMT', 'C23179', ''),
    'R_CC_GDO0': ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', '0603', 'SMT', 'C23179', ''),
    'R_NRF_CS':  ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', '0603', 'SMT', 'C23179', ''),
    'R_NRF_CE':  ('330R 1%', 'UNI-ROYAL', '0603WAF3300T5E', '0603', 'SMT', 'C23179', ''),
    'Boot':      ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', '0603', 'SMT', 'C25804', ''),
    'R_SD_CS':   ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', '0603', 'SMT', 'C25804', ''),
    'R_PU_CC':   ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', '0603', 'SMT', 'C25804', ''),
    'R_PU_NRF':  ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', '0603', 'SMT', 'C25804', ''),
    'R_PD_NRF':  ('10k 1%', 'UNI-ROYAL', '0603WAF1002T5E', '0603', 'SMT', 'C25804', ''),
    'J2':        ('Flipper GPIO 18P (17.78mm)', 'Generic / Wurth', '61301811121', 'Custom:Flipper_Zero_GPIO', 'DNP (Hand Solder)', 'C2897383', 'DNP Do Not Populate'),
    'CC1101':    ('CC1101 Socket 2x4', 'Generic / Wurth', '61300821121', 'PinHeader_2x04_P2.54mm_Vertical', 'DNP (Hand Solder)', 'C2897384', 'DNP Do Not Populate'),
    'NRF24':     ('NRF24 Socket 2x4', 'Generic / Wurth', '61300821121', 'PinHeader_2x04_P2.54mm_Vertical', 'DNP (Hand Solder)', 'C2897384', 'DNP Do Not Populate'),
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
    subprocess.run([str(k_py), "-c", bom_cpl_code], capture_output=True, text=True, check=True)
    print(f"[STAGE 5 COMPLETE] Output ready in {OUT_V8}")


if __name__ == "__main__":
    run_v8_pipeline()
