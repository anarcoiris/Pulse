"""
scripts/build_flipper_gpio_adapter_v1.py
========================================
Generador de producción para MISIÓN 1 (Prioritaria):
  Flipper Killer Pitch Adapter v1.0 (100% pasivo, mapeo directo 1:1 sin vías de señal)

Convierte la huella GPIO fabricada en el lote PCBWay #YJ1799334 / T-2Y11W644080A
(`8 + [4 huecos = 12.70 mm] + 10`, span 53.34 mm) a la huella real del Flipper Zero
(`8 + [6 huecos = 17.78 mm] + 10`, span 58.42 mm; +2 pines = +5.08 mm).

Dimensiones mecánicas:
  - Contorno: 65.42 mm × 12.00 mm × 1.60 mm (esquinas redondeadas R = 1.00 mm),
    alineado al blueprint oficial de módulos de Flipper Devices (65.42 mm de ancho,
    3.50 mm de margen lateral desde centros de Pin 1 y Pin 18).
  - Compatible con 2 modos de montaje usando la misma PCB:
      1) Modo Shim Horizontal Desmontable (F.Cu arriba: tiras hembra 1x08+1x10 en J_IN,
         tiras macho 1x08+1x10 debajo en J_OUT hacia el Flipper Zero).
      2) Modo Puente Coplanar Vertical (B.Cu al frente: J_IN solapado con pines rectos
         detrás de J2 de la placa V4.2 y pines macho a 90° en J_OUT hacia el Flipper).
"""

from __future__ import annotations
import csv
import json
import shutil
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from bridge.pcb_layout import PCBLayout, FootprintPresets, Zone, Trace
from bridge.kicad_bridge import KiCadBridge
from bridge.freerouting_bridge import FreeRoutingBridge
from core.circuit_graph import CircuitGraph
from bridge.schematic_generator import SchematicGenerator


# 18 pines canónicos del Flipper Zero (8, 11 y 18 comparten plano PWR_GND)
CANONICAL_PINS: list[tuple[str, str, str, bool]] = [
    # (pin_num, net_name, short_silk_label, is_power)
    ("1",  "PWR_5V",           "5V",  True),
    ("2",  "SPI_MOSI_PA7",     "MO",  False),
    ("3",  "SPI_MISO_PA6",     "MI",  False),
    ("4",  "SPI_CS_PC3",       "CS",  False),
    ("5",  "SPI_SCK_PA4",      "CK",  False),
    ("6",  "GDO0_PB3",         "G0",  False),
    ("7",  "NRF_CS_PC1",       "C2",  False),
    ("8",  "PWR_GND",          "GD",  True),
    ("9",  "PWR_3V3",          "3V",  True),
    ("10", "SWCLK_PA14",       "SC",  False),
    ("11", "PWR_GND",          "GD",  True),
    ("12", "SWDIO_PA13",       "SD",  False),
    ("13", "UART_TX_PB6",      "TX",  False),
    ("14", "UART_RX_PB7",      "RX",  False),
    ("15", "GPIO_PC0",         "P0",  False),
    ("16", "NRF_CE_PB2",       "CE",  False),
    ("17", "ONEWIRE_PB14",     "1W",  False),
    ("18", "PWR_GND",          "GD",  True),
]


def _make_silk_text(
    text: str,
    x: float,
    y: float,
    layer: str = "F.SilkS",
    size: float = 0.75,
    thickness: float = 0.14,
    mirror: bool = False,
) -> str:
    just = " (justify mirror)" if mirror else ""
    return (
        f'  (gr_text "{text}" (at {x:.4f} {y:.4f}) '
        f'(layer "{layer}") (uuid "{uuid.uuid4()}") '
        f'(effects (font (size {size:.2f} {size:.2f}) (thickness {thickness:.2f})){just}))'
    )


def build_adapter(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)

    board_w = 65.42
    board_h = 12.00
    cx = 148.50
    cy = 105.00

    power_nets = ["PWR_5V", "PWR_3V3", "PWR_GND"]
    signal_nets = [n for _, n, _, is_p in CANONICAL_PINS if not is_p]

    net_classes = {
        "Power": {
            "width": 0.80,
            "clearance": 0.25,
            "via_dia": 0.60,
            "via_drill": 0.30,
            "nets": power_nets,
        },
        "default": {
            "width": 0.45,
            "clearance": 0.25,
        },
    }

    pcb = PCBLayout(
        board_width=board_w,
        board_height=board_h,
        corner_radius=1.00,
        trace_width=0.45,
        clearance=0.25,
        project_name="Flipper Killer GPIO Adapter v1.0",
        net_classes=net_classes,
    )
    pcb.board.origin_x = cx - board_w / 2.0   # 115.790 mm
    pcb.board.origin_y = cy - board_h / 2.0   # 99.000 mm

    y_out = cy - 2.54  # 102.460 mm -> Flipper Zero real (hueco 17.78 mm, 6 pines vacíos)
    y_in  = cy + 2.54  # 107.540 mm -> Placa fabricada V4.2 (hueco 12.70 mm, 4 pines vacíos)

    # rot=+90° coloca Pin 1 (+5V) a la IZQUIERDA (X < cx) y Pin 18 (GND) a la DERECHA (X > cx)
    j_out = pcb.add_flipper_zero_gpio(
        ref="J_OUT",
        value="Flipper_Zero_Real_18P_17.78mm",
        x=cx,
        y=y_out,
        rotation=90.0,
        gap_pins=6,
    )
    j_in = pcb.add_flipper_zero_gpio(
        ref="J_IN",
        value="Flipper_Killer_V4_18P_12.70mm",
        x=cx,
        y=y_in,
        rotation=90.0,
        gap_pins=4,
    )

    pin_net_map = {pnum: net for pnum, net, _, _ in CANONICAL_PINS}
    pin_pwr_map = {pnum: is_p for pnum, _, _, is_p in CANONICAL_PINS}
    pin_lbl_map = {pnum: lbl for pnum, _, lbl, _ in CANONICAL_PINS}

    for fp in (j_out, j_in):
        for pad in fp.pads:
            net_name = pin_net_map[pad.number]
            pad.net_name = net_name
            pad.net_id = pcb._get_net_id(net_name)
            # Ocultar textos automáticos fuera de contorno (usaremos serigrafía medida dentro del borde)

    # Calcular coordenadas globales exactas de cada pin y trazar rutas 45° espejadas en F.Cu y B.Cu (0 vías)
    # Con rot=+90° en KiCad (X_global = fp.x + y_local, Y_global = fp.y - x_local):
    # Verificaremos además con pcbnew.LoadBoard() tras guardar.
    in_pads_by_num  = {p.number: p for p in j_in.pads}
    out_pads_by_num = {p.number: p for p in j_out.pads}

    in_pads_by_num  = {p.number: p for p in j_in.pads}
    out_pads_by_num = {p.number: p for p in j_out.pads}

    for pnum, net_name, lbl, is_pwr in CANONICAL_PINS:
        p_in  = in_pads_by_num[pnum]
        p_out = out_pads_by_num[pnum]
        # En KiCad con rot=+90.0°: X_global = fp.x + pad.y_local, Y_global = fp.y - pad.x_local
        x_in,  y_in_abs  = cx + p_in.y,  y_in - p_in.x
        x_out, y_out_abs = cx + p_out.y, y_out - p_out.x
        width = 0.80 if is_pwr else 0.45
        nid = pcb._get_net_id(net_name)

        # Ruta limpia en 3 tramos (salida vertical 1.27 mm -> diagonal exacta 45° de 2.54x2.54 mm -> llegada vertical 1.27 mm)
        y1 = y_in_abs - 1.27    # 106.270 mm
        y2 = y_out_abs + 1.27   # 103.730 mm

        for layer in ("F.Cu", "B.Cu"):
            pcb._traces.append(Trace(x_in,  y_in_abs, x_in,  y1,        width, layer, nid))
            pcb._traces.append(Trace(x_in,  y1,       x_out, y2,        width, layer, nid))
            pcb._traces.append(Trace(x_out, y2,       x_out, y_out_abs, width, layer, nid))

        # Serigrafía individual de cada pin (>=0.80mm x 0.15mm para cumplir DRC text_height/text_thickness de KiCad 10)
        for silk_layer, is_back in (("F.SilkS", False), ("B.SilkS", True)):
            pcb._text_items.append(
                _make_silk_text(lbl, x_out, pcb.board.origin_y + 1.05, layer=silk_layer, size=0.80, thickness=0.15, mirror=is_back)
            )
            pcb._text_items.append(
                _make_silk_text(lbl, x_in, pcb.board.origin_y + board_h - 1.05, layer=silk_layer, size=0.80, thickness=0.15, mirror=is_back)
            )

    # Etiquetas centrales en el hueco libre entre Pin 8 (X=137.07..139.61) y Pin 9 (X=152.31..154.85)
    gap_cx = (139.61 + 152.31) / 2.0  # 145.96 mm (centro exacto del vano libre sin pistas)
    for silk_layer, is_back in (("F.SilkS", False), ("B.SilkS", True)):
        pcb._text_items.append(
            _make_silk_text("FLIPPER 17.78", gap_cx, cy - 3.70, layer=silk_layer, size=0.80, thickness=0.15, mirror=is_back)
        )
        pcb._text_items.append(
            _make_silk_text("PULSE ADAPTER", gap_cx, cy, layer=silk_layer, size=0.80, thickness=0.15, mirror=is_back)
        )
        pcb._text_items.append(
            _make_silk_text("BOARD 12.70", gap_cx, cy + 3.70, layer=silk_layer, size=0.80, thickness=0.15, mirror=is_back)
        )
        # Marcadores inequívocos de Pin 1 y Pin 18 en márgenes laterales libres (X=117.30 y X=179.70)
        pcb._text_items.append(
            _make_silk_text("1", pcb.board.origin_x + 1.35, cy, layer=silk_layer, size=0.90, thickness=0.16, mirror=is_back)
        )
        pcb._text_items.append(
            _make_silk_text("18", pcb.board.origin_x + board_w - 1.50, cy, layer=silk_layer, size=0.85, thickness=0.15, mirror=is_back)
        )

    # Planos de masa PWR_GND en F.Cu y B.Cu con margen 0.45 mm respecto a Edge.Cuts
    z_margin = 0.45
    z_pts = [
        (pcb.board.origin_x + z_margin, pcb.board.origin_y + z_margin),
        (pcb.board.origin_x + board_w - z_margin, pcb.board.origin_y + z_margin),
        (pcb.board.origin_x + board_w - z_margin, pcb.board.origin_y + board_h - z_margin),
        (pcb.board.origin_x + z_margin, pcb.board.origin_y + board_h - z_margin),
    ]
    gnd_id = pcb._get_net_id("PWR_GND")
    for z_layer in ("F.Cu", "B.Cu"):
        pcb._zones.append(
            Zone(
                net_id=gnd_id,
                net_name="PWR_GND",
                layer=z_layer,
                points=z_pts,
                priority=0,
                connect_pads_mode="thermal_relief",
                clearance=0.25,
                min_thickness=0.25,
                thermal_bridge_width=0.45,
                thermal_gap=0.25,
            )
        )

    # Vías de cosido PWR_GND en zonas libres (fuera de textos de serigrafía y con >1.0mm de holgura a pistas)
    stitch_coords = [
        (pcb.board.origin_x + 1.40, cy - 3.60),
        (pcb.board.origin_x + 1.40, cy + 3.60),
        (pcb.board.origin_x + board_w - 1.40, cy - 3.60),
        (pcb.board.origin_x + board_w - 1.40, cy + 3.60),
        (141.30, cy - 1.90),
        (141.30, cy + 1.90),
        (150.60, cy - 1.90),
        (150.60, cy + 1.90),
    ]
    for vx, vy in stitch_coords:
        pcb.add_via(vx, vy, size=0.60, drill=0.30, net="PWR_GND")

    # Crear carpeta Custom.pretty + fp-lib-table (pcbnew exportará las huellas exactas bit-a-bit tras el post-procesado)
    pretty_dir = out_dir / "Custom.pretty"
    pretty_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "fp-lib-table").write_text(
        '(fp_lib_table\n  (version 7)\n  (lib (name "Custom")(type "KiCad")(uri "${KIPRJMOD}/Custom.pretty")(options "")(descr "PulseLab Custom Footprints"))\n)\n',
        encoding="utf-8",
    )

    pcb_path = out_dir / "adapter.kicad_pcb"
    pcb.save(pcb_path)

    # Generar esquemático sincronizado (.kicad_sch) 1:1 con J_IN y J_OUT
    comp_dicts = [
        {
            "label": "J_IN",
            "etype": "Header",
            "value": "Flipper_Killer_V4_18P_12.70mm",
            "symbol": "Connector_Generic:Conn_02x09_Odd_Even",
            "footprint": "Custom:Flipper_Zero_GPIO_Gap4",
            "pins": pin_net_map,
        },
        {
            "label": "J_OUT",
            "etype": "Header",
            "value": "Flipper_Zero_Real_18P_17.78mm",
            "symbol": "Connector_Generic:Conn_02x09_Odd_Even",
            "footprint": "Custom:Flipper_Zero_GPIO",
            "pins": pin_net_map,
        },
    ]
    graph = CircuitGraph.from_component_dicts(comp_dicts)
    sch_path = out_dir / "adapter.kicad_sch"
    SchematicGenerator(graph).save(str(sch_path))

    # Post-procesado nativo con KiCad 10 pcbnew:
    # 1. Eliminar texto de título automático exterior al contorno (cy + height + 3)
    # 2. Ocultar Value en F.Fab si asoma y activar IslandRemovalMode(1) + rellenar zonas reales
    # 3. Verificar matemáticamente las coordenadas globales de todos los pines
    k_py = FreeRoutingBridge()._get_kicad_python()
    if not k_py:
        raise RuntimeError("No se encontró el intérprete Python de KiCad 10 (pcbnew).")

    post_script = f"""
import pcbnew

pcb_file = r'{pcb_path}'
b = pcbnew.LoadBoard(pcb_file)
bb = b.GetBoardEdgesBoundingBox()

# Eliminar cualquier gr_text fuera del contorno Edge.Cuts
to_remove = []
for dwg in b.Drawings():
    if isinstance(dwg, pcbnew.PCB_TEXT):
        pos = dwg.GetPosition()
        if pos.y > bb.GetBottom() or pos.y < bb.GetTop() or pos.x < bb.GetLeft() or pos.x > bb.GetRight():
            to_remove.append(dwg)
for dwg in to_remove:
    b.Remove(dwg)

# Ocultar propiedades Reference/Value de J_IN y J_OUT en seda para evitar solapes
for ref in ('J_IN', 'J_OUT'):
    fp = b.FindFootprintByReference(ref)
    if fp:
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)

# Configurar eliminación automática de islas flotantes y rellenar zonas
for z in b.Zones():
    z.SetIslandRemovalMode(1)
    z.SetMinThickness(int(0.25 * 1e6))

zf = pcbnew.ZONE_FILLER(b)
zf.Fill(b.Zones())

# Exportar copias exactas de las huellas a Custom.pretty para 0 warnings de lib_footprint_mismatch
io = pcbnew.PCB_IO_KICAD_SEXPR()
for ref in ('J_OUT', 'J_IN'):
    fp = b.FindFootprintByReference(ref)
    if fp:
        fp_clone = pcbnew.Cast_to_FOOTPRINT(fp.Duplicate(False))
        fp_clone.SetOrientationDegrees(0.0)
        fp_clone.SetPosition(pcbnew.VECTOR2I(0, 0))
        fp_name = fp.GetFPID().GetLibItemName()
        fp_clone.SetFPID(pcbnew.LIB_ID('Custom', str(fp_name)))
        io.FootprintSave(r'{pretty_dir}', fp_clone)

b.Save(pcb_file)

# Verificación geométrica estricta de pines clave
j_in  = b.FindFootprintByReference('J_IN')
j_out = b.FindFootprintByReference('J_OUT')

def pad_xy(fp, num):
    p = fp.FindPadByNumber(str(num))
    pos = p.GetPosition()
    return round(pos.x / 1e6, 3), round(pos.y / 1e6, 3)

in1, in8, in9, in18     = pad_xy(j_in, 1),  pad_xy(j_in, 8),  pad_xy(j_in, 9),  pad_xy(j_in, 18)
out1, out8, out9, out18 = pad_xy(j_out, 1), pad_xy(j_out, 8), pad_xy(j_out, 9), pad_xy(j_out, 18)

gap_in   = round(in9[0] - in8[0], 3)
span_in  = round(in18[0] - in1[0], 3)
gap_out  = round(out9[0] - out8[0], 3)
span_out = round(out18[0] - out1[0], 3)

print(f"BOARD_EDGES: W={{round(bb.GetWidth()/1e6, 3)}} mm x H={{round(bb.GetHeight()/1e6, 3)}} mm")
print(f"J_IN  (Board V4): Pin1={{in1}}, Pin8={{in8}}, Pin9={{in9}}, Pin18={{in18}} | Gap={{gap_in}} mm | Span={{span_in}} mm")
print(f"J_OUT (Flipper) : Pin1={{out1}}, Pin8={{out8}}, Pin9={{out9}}, Pin18={{out18}} | Gap={{gap_out}} mm | Span={{span_out}} mm")

assert abs(gap_in - 12.700) < 0.002, f"Expected J_IN gap 12.700, got {{gap_in}}"
assert abs(span_in - 53.340) < 0.002, f"Expected J_IN span 53.340, got {{span_in}}"
assert abs(gap_out - 17.780) < 0.002, f"Expected J_OUT gap 17.780, got {{gap_out}}"
assert abs(span_out - 58.420) < 0.002, f"Expected J_OUT span 58.420, got {{span_out}}"
assert out1[0] < out8[0] < out9[0] < out18[0], "Pin 1..18 left-to-right ordering violated!"
assert in1[0] < in8[0] < in9[0] < in18[0], "J_IN Pin 1..18 left-to-right ordering violated!"
print("[GEOMETRY ASSERTIONS PASSED 100%]")
"""
    r = subprocess.run([str(k_py), "-c", post_script], capture_output=True, text=True)
    print(r.stdout)
    if r.returncode != 0:
        print(r.stderr)
        raise RuntimeError(f"Error en post-procesado pcbnew (exit {r.returncode})")

    # Ejecutar DRC estricto con kicad-cli
    kb = KiCadBridge()
    cli = kb._cli
    drc_json = out_dir / "drc_report.json"
    drc_rpt  = out_dir / "DRC.rpt"
    subprocess.run(
        [str(cli), "pcb", "drc", "--severity-all", "--output", str(drc_json), "--format", "json", str(pcb_path)],
        capture_output=True, text=True, check=True,
    )
    subprocess.run(
        [str(cli), "pcb", "drc", "--severity-all", "--output", str(drc_rpt), "--format", "report", str(pcb_path)],
        capture_output=True, text=True, check=True,
    )
    drc_data = json.loads(drc_json.read_text(encoding="utf-8"))

    # Exportar Gerbers RS-274X + Excellon Drill + SVG preview
    gerber_dir = out_dir / "gerbers"
    if gerber_dir.exists():
        shutil.rmtree(gerber_dir)
    gerber_dir.mkdir(parents=True, exist_ok=True)

    subprocess.run(
        [
            str(cli), "pcb", "export", "gerbers",
            "--output", str(gerber_dir) + "/",
            "--layers", "F.Cu,B.Cu,F.Mask,B.Mask,F.SilkS,B.SilkS,F.Paste,B.Paste,Edge.Cuts",
            str(pcb_path),
        ],
        capture_output=True, text=True, check=True,
    )
    subprocess.run(
        [
            str(cli), "pcb", "export", "drill",
            "--output", str(gerber_dir) + "/",
            "--format", "excellon",
            "--drill-origin", "absolute",
            str(pcb_path),
        ],
        capture_output=True, text=True, check=True,
    )

    svg_top = out_dir / "preview_top.svg"
    svg_bot = out_dir / "preview_bottom.svg"
    subprocess.run(
        [
            str(cli), "pcb", "export", "svg",
            "--output", str(svg_top),
            "--layers", "F.Cu,F.Mask,F.SilkS,Edge.Cuts",
            "--page-size-mode", "2",
            str(pcb_path),
        ],
        capture_output=True, text=True, check=True,
    )
    subprocess.run(
        [
            str(cli), "pcb", "export", "svg",
            "--output", str(svg_bot),
            "--layers", "B.Cu,B.Mask,B.SilkS,Edge.Cuts",
            "--mirror",
            "--page-size-mode", "2",
            str(pcb_path),
        ],
        capture_output=True, text=True, check=True,
    )

    # Renders 3D PNG fotorrealistas con kicad-cli pcb render
    render_top = out_dir / "render_top.png"
    render_bot = out_dir / "render_bottom.png"
    render_iso = out_dir / "render_iso.png"
    subprocess.run(
        [str(cli), "pcb", "render", "--side", "top", "--quality", "high", "--width", "1600", "--height", "600", "--background", "opaque", "--output", str(render_top), str(pcb_path)],
        capture_output=True, text=True, check=True,
    )
    subprocess.run(
        [str(cli), "pcb", "render", "--side", "bottom", "--quality", "high", "--width", "1600", "--height", "600", "--background", "opaque", "--output", str(render_bot), str(pcb_path)],
        capture_output=True, text=True, check=True,
    )
    subprocess.run(
        [str(cli), "pcb", "render", "--quality", "high", "--perspective", "--rotate", "-35,0,15", "--width", "1600", "--height", "800", "--background", "opaque", "--output", str(render_iso), str(pcb_path)],
        capture_output=True, text=True, check=True,
    )

    # Crear paquete ZIP listo para subir directamente a PCBWay / JLCPCB (solo fabricación PCB pasiva)
    zip_path = out_dir / "flipper_killer_adapter_v1_gerbers.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for gf in sorted(gerber_dir.glob("*")):
            if gf.is_file():
                zf.write(gf, arcname=gf.name)

    # Guardar BOM de referencia de conectores THT para soldadura manual
    bom_path = out_dir / "bom_hand_solder.csv"
    with open(bom_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Item #", "Designator", "Qty", "Description", "Pitch", "Mounting Mode A (Detachable Shim)", "Mounting Mode B (Low-Profile Coplanar Bridge)"])
        w.writerow([1, "J_IN (Bank 8P + Bank 10P)", 1, "Entrada Placa Fabricada V4.2 (hueco 12.70 mm)", "2.54 mm", "1x08 + 1x10 Female Socket Vertical (en F.Cu, recortar patillas a ras en B.Cu)", "1x08 + 1x10 Pin Header Recto puenteado directamente a J2 de la placa V4.2"])
        w.writerow([2, "J_OUT (Bank 8P + Bank 10P)", 1, "Salida Flipper Zero Real (hueco 17.78 mm)", "2.54 mm", "1x08 + 1x10 Male Pin Header Vertical (en B.Cu apuntando hacia abajo al Flipper)", "1x08 + 1x10 Male Pin Header Acodado 90° apuntando hacia abajo al Flipper"])

    # Notas de fabricación y montaje para PCBWay / JLCPCB
    notes_path = out_dir / "MANUFACTURING_NOTES.md"
    notes_path.write_text(
        """# Manufacturing & Assembly Notes — Flipper Killer GPIO Pitch Adapter v1.0

## 1. Propósito
Adaptador pasivo `1:1` sin vías de señal (doble cobre `F.Cu` + `B.Cu`) para conectar las 20 unidades fabricadas del lote PCBWay `#YJ1799334` / `T-2Y11W644080A` (`J2` con separación central de `12.70 mm` = 4 pines vacíos) al conector superior real del **Flipper Zero** (separación central de `17.78 mm` = 6 pines vacíos, `+5.08 mm`).

## 2. Parámetros Recomendados de Pedido (PCBWay / JLCPCB — Solo PCB)
- **Archivo a subir**: `flipper_killer_adapter_v1_gerbers.zip`
- **Dimensiones**: `65.42 mm × 12.00 mm` (esquinas redondeadas `R = 1.00 mm`)
- **Capas**: `2 Layers` (`F.Cu`, `B.Cu`)
- **Material / Espesor**: `FR-4 TG130-150`, **`1.6 mm`**, cobre **`1 oz`**
- **Acabado Superficial**: `HASL Lead-Free` o `ENIG`
- **Máscara / Serigrafía**: `Matte Black` (o `Green`) con serigrafía `White`
- **Ensamblaje SMT (PCBA)**: **NO requerido** (placa 100% pasiva THT para soldar tiras estándar de `2.54 mm`).

## 3. Modos de Soldadura y Uso (Misma PCB compatible con ambos)
1. **Modo A — Shim Horizontal Desmontable (Recomendado para intercambiar las 20 placas)**:
   - En `J_OUT` (`FLIPPER 17.78`): soldar por `B.Cu` tiras de pines **macho rectos verticales** (`1x08` + `1x10`, paso `2.54 mm`) apuntando hacia abajo (entran en el Flipper Zero).
   - En `J_IN` (`BOARD 12.70`): soldar por `F.Cu` tiras **hembra verticales** (`1x08` + `1x10`, paso `2.54 mm`) apuntando hacia arriba, cortando al ras las puntas sobresalientes en `B.Cu`.
   - En cada placa `Flipper Killer V4.2`: soldar pines **macho acodados 90°** (`1x08` + `1x10`) en `J2` apuntando hacia el borde inferior. La cara del gran logotipo (`B.SilkS`) queda mirando al frente (pantalla del Flipper) y los componentes/USB-C elevado quedan libres hacia atrás.
2. **Modo B — Puente Coplanar Vertical de Bajo Perfil**:
   - Solapar `J_IN` por la cara trasera plana (`B.Cu`) del `J2` de la placa `V4.2` uniendo ambas placas con pines rectos, y soldar pines macho acodados `90°` en `J_OUT` apuntando hacia el Flipper Zero.
""",
        encoding="utf-8",
    )

    return {
        "pcb_path": pcb_path,
        "sch_path": sch_path,
        "zip_path": zip_path,
        "svg_top": svg_top,
        "svg_bot": svg_bot,
        "render_top": render_top,
        "render_bot": render_bot,
        "render_iso": render_iso,
        "notes_path": notes_path,
        "drc_data": drc_data,
    }


if __name__ == "__main__":
    target_dir = ROOT_DIR / "output" / "flipper_killer_gpio_adapter_v1"
    res = build_adapter(target_dir)
    drc = res["drc_data"]
    violations = drc.get("violations", [])
    unconnected = drc.get("unconnected_items", [])
    print("=================================================================")
    print(f"  PCB:         {res['pcb_path']}")
    print(f"  SCH:         {res['sch_path']}")
    print(f"  GERBER ZIP:  {res['zip_path']}")
    print(f"  DRC Errors / Warnings: {len(violations)} | Unconnected: {len(unconnected)}")
    for v in violations:
        print(f"    - [{v.get('severity')}] {v.get('type')}: {v.get('description')}")
    for u in unconnected:
        print(f"    - [UNCONNECTED] {u.get('description')}")
    print("=================================================================")
