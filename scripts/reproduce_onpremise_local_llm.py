"""
scripts/reproduce_onpremise_local_llm.py
========================================
Reproducción empírica de los últimos resultados de diseño de PulseLab
(`Flipper Killer GPIO Adapter v1.0` y `Flipper Killer MK II V8.2 Edge Standalone`)
usando EXCLUSIVAMENTE el modelo LLM local on-premise (`ollama-coder :11436`,
`qwen3.8-16k:latest`, `num_ctx=16384` fijo), desacoplando:

  1. Capa Director / Supervisor: descompone la especificación en un DAG compacto
     de subsistemas + contrato de buses compartidos (sin historiales largos).
  2. Capa Workers Atómicos Sin Estado: 1 subsistema por llamada, contexto fresco
     (< 2,200 tok entrada), `think=false`, `format=json_schema` nativo Ollama.
  3. Capa Determinista + Reparación Quirúrgica: validación eléctrica/pinout en
     Python (0 tokens LLM); si hay fallos, repara solo el subsistema afectado.
  4. Compilación KiCad 10 (SCH + PCB + DRC + ERC + Paridad contra referencia).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.request
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from bridge.freerouting_bridge import FreeRoutingBridge
from bridge.kicad_bridge import KiCadBridge
from bridge.pcb_builder import PCBBuilder
from bridge.pcb_layout import PCBLayout, Trace, Zone
from bridge.schematic_generator import SchematicGenerator
from core.circuit_graph import CircuitGraph
from core.kicad_audit import run_audit
from core.sch_pcb_crosscheck import run_crosscheck

OLLAMA_NATIVE_URL = "http://localhost:11436/api/chat"
LOCAL_MODEL = "qwen3.8-16k:latest"
FIXED_NUM_CTX = 16384


# ─── Telemetry & Local LLM Gateway ───────────────────────────────────────────

@dataclass
class CallTelemetry:
    role: str
    task_id: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    ctx_util_pct: float
    load_s: float
    prompt_tps: float
    gen_tps: float
    wall_s: float
    done_reason: str
    thinking_chars: int


class LocalOllamaGateway:
    """Single fixed (model, num_ctx) gateway — zero VRAM thrashing, zero cloud calls."""

    def __init__(
        self,
        url: str = OLLAMA_NATIVE_URL,
        model: str = LOCAL_MODEL,
        num_ctx: int = FIXED_NUM_CTX,
        timeout_s: int = 180,
    ):
        self.url = url
        self.model = model
        self.num_ctx = num_ctx
        self.timeout_s = timeout_s
        self.calls: List[CallTelemetry] = []

    def call_json(
        self,
        *,
        role: str,
        task_id: str,
        system: str,
        user: str,
        json_schema: Dict[str, Any],
        num_predict: int = 2048,
        temperature: float = 0.1,
        think: bool = False,
    ) -> Dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "think": think,
            "format": json_schema,
            "keep_alive": "15m",
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": num_predict,
                "temperature": temperature,
            },
        }
        t0 = time.perf_counter()
        last_err: Optional[Exception] = None
        raw: Dict[str, Any] = {}
        for attempt in range(1, 4):
            try:
                req = urllib.request.Request(
                    self.url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
                last_err = None
                break
            except Exception as e:
                last_err = e
                print(f"  [LLM:{role}/{task_id}] attempt {attempt}/3 error: {e} — retrying in 4s...", flush=True)
                time.sleep(4.0)
        if last_err is not None:
            raise last_err
        wall_s = time.perf_counter() - t0

        msg = raw.get("message") or {}
        content = msg.get("content") or ""
        thinking = msg.get("thinking") or ""
        prompt_tok = int(raw.get("prompt_eval_count") or 0)
        comp_tok = int(raw.get("eval_count") or 0)
        load_s = float(raw.get("load_duration") or 0) / 1e9
        p_dur = max(float(raw.get("prompt_eval_duration") or 1) / 1e9, 1e-6)
        e_dur = max(float(raw.get("eval_duration") or 1) / 1e9, 1e-6)
        done_reason = str(raw.get("done_reason") or "")

        tel = CallTelemetry(
            role=role,
            task_id=task_id,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            total_tokens=prompt_tok + comp_tok,
            ctx_util_pct=round(100.0 * (prompt_tok + comp_tok) / self.num_ctx, 2),
            load_s=round(load_s, 2),
            prompt_tps=round(prompt_tok / p_dur, 1),
            gen_tps=round(comp_tok / e_dur, 1),
            wall_s=round(wall_s, 2),
            done_reason=done_reason,
            thinking_chars=len(thinking),
        )
        self.calls.append(tel)
        print(
            f"  [LLM:{role}/{task_id}] in={prompt_tok}t out={comp_tok}t "
            f"({tel.ctx_util_pct}% ctx) | load={tel.load_s}s gen={tel.gen_tps}t/s wall={tel.wall_s}s done={done_reason}",
            flush=True,
        )
        return json.loads(content)

    def summary(self) -> Dict[str, Any]:
        if not self.calls:
            return {}
        return {
            "model": self.model,
            "num_ctx": self.num_ctx,
            "total_calls": len(self.calls),
            "total_prompt_tokens": sum(c.prompt_tokens for c in self.calls),
            "total_completion_tokens": sum(c.completion_tokens for c in self.calls),
            "peak_call_tokens": max(c.total_tokens for c in self.calls),
            "peak_ctx_utilization_pct": max(c.ctx_util_pct for c in self.calls),
            "total_wall_s": round(sum(c.wall_s for c in self.calls), 2),
            "total_load_s": round(sum(c.load_s for c in self.calls), 2),
            "avg_gen_tps": round(sum(c.gen_tps for c in self.calls) / len(self.calls), 1),
            "calls": [asdict(c) for c in self.calls],
        }


# ─── Compact Canonical Pinout Cards (Zero-VRAM Pre-Fetch) ────────────────────

PINOUT_CARDS: Dict[str, Dict[str, Any]] = {
    "USB_C_HRO": {
        "footprint": "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12",
        "symbol": "Connector:USB_C_Receptacle_USB2.0_16P",
        "value": "TYPE-C-31-M-12",
        "pins": {
            "A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND", "SH": "SHIELD/GND",
            "A4": "VBUS", "A9": "VBUS", "B4": "VBUS", "B9": "VBUS",
            "A5": "CC1", "B5": "CC2",
            "A6": "D+", "B6": "D+", "A7": "D-", "B7": "D-",
            "A8": "SBU1 (NC)", "B8": "SBU2 (NC)",
        },
    },
    "BAT54C": {
        "footprint": "Package_TO_SOT_SMD:SOT-23",
        "symbol": "Diode:BAT54C",
        "value": "BAT54C",
        "pins": {"1": "Anode1 (Input A)", "2": "Anode2 (Input B)", "3": "Common_Cathode (OR Output)"},
    },
    "AMS1117_3V3": {
        "footprint": "Package_TO_SOT_SMD:SOT-223-3_TabPin2",
        "symbol": "Regulator_Linear:AMS1117-3.3",
        "value": "AMS1117-3.3",
        "pins": {"1": "GND", "2": "VOUT_3V3 (Tab)", "3": "VIN_5V"},
    },
    "ESP32_S3_WROOM_1U": {
        "footprint": "RF_Module:ESP32-S3-WROOM-1U",
        "symbol": "RF_Module:ESP32-S3-WROOM-1U",
        "value": "ESP32-S3-WROOM-1U-N8R8",
        "note": "Octal PSRAM N8R8 reserves pads 28(IO35), 29(IO36), 30(IO37) — MUST remain NC!",
        "pins": {
            "1": "GND", "2": "3V3", "3": "EN", "4": "IO4",
            "13": "IO19 (USB_D-)", "14": "IO20 (USB_D+)",
            "18": "IO10 (SPI_CS/SD_CS)", "19": "IO11 (SPI_MOSI)", "20": "IO12 (SPI_SCK)", "21": "IO13 (SPI_MISO)",
            "23": "IO21", "24": "IO47", "25": "IO48", "27": "IO0 (BOOT)",
            "28": "IO35 (PSRAM-NC)", "29": "IO36 (PSRAM-NC)", "30": "IO37 (PSRAM-NC)",
            "31": "IO38", "36": "RXD0", "37": "TXD0", "38": "IO2", "39": "IO1",
            "40": "GND", "41": "EPAD_GND",
        },
    },
    "SW_EVQP0": {
        "footprint": "Button_Switch_SMD:SW_SPST_EVQP0",
        "symbol": "Switch:SW_Push",
        "value": "EVQ-P1D05M",
        "pins": {"1": "SIGNAL", "2": "GND"},
    },
    "LED_0603": {
        "footprint": "LED_SMD:LED_0603_1608Metric",
        "symbol": "Device:LED",
        "value": "Green_LED",
        "pins": {"1": "K (Cathode -> GND)", "2": "A (Anode -> Resistor)"},
    },
    "MICROSD_DM3AT": {
        "footprint": "Custom:microSD_HC_Hirose_DM3AT-SF-PEJM5",
        "symbol": "Connector:Micro_SD_Card",
        "value": "DM3AT-SF-PEJM5",
        "pins": {
            "1": "DAT2 (NC)", "2": "CD/DAT3 (CS)", "3": "CMD (MOSI)", "4": "VDD (3V3)",
            "5": "CLK (SCK)", "6": "VSS (GND)", "7": "DAT0 (MISO)", "8": "DAT1 (NC)",
            "9": "DET_A (GND)", "10": "DET_B (GND)", "SH": "SHIELD (GND)",
        },
    },
    "FLIPPER_GPIO_18P": {
        "footprint": "Custom:Flipper_Zero_GPIO",
        "symbol": "Connector_Generic:Conn_02x09_Odd_Even",
        "value": "Flipper_Zero_GPIO_18P",
        "note": "Real Flipper Zero 18-pin header (8 pins + 17.78mm gap [6 empty] + 10 pins, span 58.42mm).",
        "pins": {
            "1": "+5V", "2": "PA7/SPI_MOSI", "3": "PA6/SPI_MISO", "4": "PC3/CC1101_CS",
            "5": "PA4/SPI_SCK", "6": "PB3/CC1101_GDO0", "7": "PC1/NRF24_CS", "8": "GND",
            "9": "+3V3", "10": "SWCLK (NC)", "11": "GND", "12": "SWDIO (NC)",
            "13": "PB6/UART_TX (->ESP_RX)", "14": "PB7/UART_RX (<-ESP_TX)", "15": "PC0 (NC)",
            "16": "PB2/NRF24_CE", "17": "1WIRE (NC)", "18": "GND",
        },
    },
    "FLIPPER_GPIO_GAP4": {
        "footprint": "Custom:Flipper_Zero_GPIO_Gap4",
        "symbol": "Connector_Generic:Conn_02x09_Odd_Even",
        "value": "Flipper_Killer_V4_18P_12.70mm",
        "note": "Manufactured batch #YJ1799334 header (8 pins + 12.70mm gap [4 empty] + 10 pins, span 53.34mm).",
        "pins": "Same 1..18 electrical signals as FLIPPER_GPIO_18P",
    },
    "CC1101_2X4": {
        "footprint": "Connector_PinHeader_2.54mm:PinHeader_2x04_P2.54mm_Vertical",
        "symbol": "Connector_Generic:Conn_02x04_Odd_Even",
        "value": "CC1101_2x4",
        "pins": {
            "1": "GND", "2": "VCC_3V3_RF", "3": "GDO0", "4": "CSN",
            "5": "SCK", "6": "MOSI", "7": "MISO", "8": "GDO2",
        },
    },
    "NRF24_2X4": {
        "footprint": "Connector_PinHeader_2.54mm:PinHeader_2x04_P2.54mm_Vertical",
        "symbol": "Connector_Generic:Conn_02x04_Odd_Even",
        "value": "NRF24_2x4",
        "pins": {
            "1": "GND", "2": "VCC_3V3_RF", "3": "CE", "4": "CSN",
            "5": "SCK", "6": "MOSI", "7": "MISO", "8": "IRQ",
        },
    },
}


# ─── JSON Schemas for Grammar-Constrained Decoding ───────────────────────────

SUPERVISOR_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "required": ["project_name", "board_width_mm", "board_height_mm", "shared_bus_nets", "subsystems"],
    "properties": {
        "project_name": {"type": "string"},
        "board_width_mm": {"type": "number"},
        "board_height_mm": {"type": "number"},
        "shared_bus_nets": {
            "type": "array",
            "items": {"type": "string"},
        },
        "subsystems": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "title", "goal", "part_keys", "required_nets"],
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "goal": {"type": "string"},
                    "part_keys": {"type": "array", "items": {"type": "string"}},
                    "required_nets": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}

SUBSYSTEM_COMPONENTS_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "required": ["subsystem_id", "components"],
    "properties": {
        "subsystem_id": {"type": "string"},
        "components": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["label", "etype", "value", "footprint", "pins"],
                "properties": {
                    "label": {"type": "string"},
                    "etype": {"type": "string"},
                    "value": {"type": "string"},
                    "symbol": {"type": "string"},
                    "footprint": {"type": "string"},
                    "pins": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                    },
                },
            },
        },
    },
}


# ─── Decoupled Orchestrator (Supervisor + Stateless Atomic Workers) ──────────

def _normalize_pin_dict(pins: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in (pins or {}).items():
        s = str(v).strip()
        if s.upper() in ("NC", "NONE", "UNCONNECTED", ""):
            continue
        out[str(k).strip()] = s
    return out


def _extract_subsystem_spec_slice(design_spec: str, sub_id: str, sub_title: str) -> str:
    """Extracts ONLY the paragraph/section relevant to this subsystem (saves ~60% prompt tokens)."""
    blocks = re.split(r"\n\s*\n", design_spec.strip())
    if len(blocks) <= 2:
        return design_spec.strip()
    tokens = [t.lower() for t in re.split(r"[^a-zA-Z0-9]+", f"{sub_id} {sub_title}") if len(t) >= 2]
    header = blocks[0]
    best_block = ""
    best_score = -1
    for b in blocks[1:]:
        bl = b.lower()
        score = sum(3 if sub_id.lower() in bl else (1 if t in bl else 0) for t in tokens)
        if score > best_score:
            best_score = score
            best_block = b
    return f"{header}\n\n{best_block}" if best_block else design_spec.strip()


def run_decoupled_synthesis(
    gw: LocalOllamaGateway,
    *,
    case_name: str,
    design_spec: str,
    available_part_keys: List[str],
    deterministic_validator,
    max_repairs_per_subsystem: int = 2,
) -> Dict[str, Any]:
    print(f"\n{'='*72}\n  REPRODUCCION LOCAL LLM (DESACOPLADA): {case_name}\n{'='*72}", flush=True)

    # ── LAYER 1: SUPERVISOR (Compact Decomposition) ──────────────────────────
    sup_sys = (
        "You are an EDA Design Supervisor. Decompose the hardware specification into "
        "small atomic subsystems (each 2-10 components) and a frozen shared_bus_nets contract. "
        "Use ONLY part_keys from the provided list. Keep board_width_mm (X horizontal) and "
        "board_height_mm (Y vertical) exact. Keep goals concise. Do NOT emit component pinouts yet."
    )
    sup_user = (
        f"HARDWARE SPECIFICATION:\n{design_spec}\n\n"
        f"AVAILABLE PINOUT CATALOG KEYS:\n{json.dumps(available_part_keys)}\n\n"
        "Output the compact JSON Design Contract Manifest."
    )
    manifest = gw.call_json(
        role="supervisor",
        task_id=f"{case_name}_plan",
        system=sup_sys,
        user=sup_user,
        json_schema=SUPERVISOR_SCHEMA,
        num_predict=1500,
        temperature=0.1,
        think=False,
    )
    subsystems = manifest.get("subsystems") or []
    print(f"  [Supervisor] Planned {len(subsystems)} atomic subsystem(s): {[s['id'] for s in subsystems]}", flush=True)

    # ── LAYER 2: STATELESS ATOMIC WORKERS (Fresh Context per Subsystem) ──────
    subsystem_outputs: Dict[str, List[Dict[str, Any]]] = {}
    repair_events: List[Dict[str, Any]] = []

    worker_sys = (
        "You are a Stateless Atomic PCB Subcircuit Worker. "
        "Synthesize EVERY component listed for your assigned subsystem — do NOT omit any resistor, capacitor, switch, LED, or connector. "
        "Use EXACT ref labels and EXACT net names from the subsystem brief & shared_bus_nets. "
        "Use ONLY physical pin numbers from the provided pinout cards (2-pin passives use pins '1' and '2'). "
        "Omit intentionally unconnected pins. Never invent components outside your subsystem."
    )

    for sub in subsystems:
        sub_id = sub["id"]
        # Pre-fetch ONLY pinout cards needed by this subsystem (zero VRAM RAG eviction)
        cards = {k: PINOUT_CARDS[k] for k in sub.get("part_keys", []) if k in PINOUT_CARDS}
        spec_slice = _extract_subsystem_spec_slice(design_spec, sub_id, sub.get("title", ""))
        worker_user = (
            f"PROJECT: {manifest.get('project_name')}\n"
            f"SUBSYSTEM: {sub_id} — {sub.get('title')}\n"
            f"GOAL:\n{sub.get('goal')}\n\n"
            f"REQUIRED NETS FOR THIS SUBSYSTEM:\n{json.dumps(sub.get('required_nets', []))}\n\n"
            f"PINOUT CARDS (ONLY FOR THIS SUBSYSTEM):\n{json.dumps(cards, ensure_ascii=False)}\n\n"
            f"SUBSYSTEM SPEC SLICE (implement EVERY component listed here):\n{spec_slice}\n\n"
            "Generate ONLY this subsystem's complete components JSON."
        )
        res = gw.call_json(
            role="atomic_worker",
            task_id=f"{case_name}_{sub_id}",
            system=worker_sys,
            user=worker_user,
            json_schema=SUBSYSTEM_COMPONENTS_SCHEMA,
            num_predict=2200,
            temperature=0.1,
            think=False,
        )
        subsystem_outputs[sub_id] = res.get("components") or []

    # ── LAYER 3: DETERMINISTIC GATEKEEPER + SURGICAL ATOMIC REPAIR ───────────
    def merge_all() -> List[Dict[str, Any]]:
        merged: List[Dict[str, Any]] = []
        seen_refs: set[str] = set()
        for sub_id, comps in subsystem_outputs.items():
            for c in comps:
                lbl = str(c.get("label", "")).strip()
                if not lbl or lbl in seen_refs:
                    continue
                seen_refs.add(lbl)
                c_clean = dict(c)
                c_clean["pins"] = _normalize_pin_dict(c.get("pins") or {})
                merged.append(c_clean)
        return merged

    merged_comps = merge_all()
    issues_by_sub = deterministic_validator(merged_comps, subsystem_outputs)

    for cycle in range(1, max_repairs_per_subsystem + 1):
        failing_subs = {sid: errs for sid, errs in issues_by_sub.items() if errs}
        if not failing_subs:
            break
        print(f"  [Gatekeeper] Cycle {cycle}: deterministic errors in {list(failing_subs.keys())}", flush=True)
        for sub_id, errs in failing_subs.items():
            sub_meta = next((s for s in subsystems if s["id"] == sub_id), {"id": sub_id, "part_keys": list(available_part_keys)})
            cards = {k: PINOUT_CARDS[k] for k in sub_meta.get("part_keys", []) if k in PINOUT_CARDS}
            if not cards:
                cards = {k: PINOUT_CARDS[k] for k in available_part_keys if k in PINOUT_CARDS}
            repair_user = (
                f"SURGICAL REPAIR FOR SUBSYSTEM: {sub_id}\n"
                f"CURRENT SUBSYSTEM COMPONENTS:\n{json.dumps(subsystem_outputs.get(sub_id, []), ensure_ascii=False)}\n\n"
                f"DETERMINISTIC VALIDATOR ERRORS TO FIX (FIX EVERY ONE):\n"
                + "\n".join(f"- {e}" for e in errs)
                + f"\n\nRELEVANT PINOUT CARDS:\n{json.dumps(cards, ensure_ascii=False)}\n\n"
                "Return the COMPLETE corrected components list for ONLY this subsystem."
            )
            repaired = gw.call_json(
                role="surgical_repair",
                task_id=f"{case_name}_{sub_id}_fix{cycle}",
                system=worker_sys,
                user=repair_user,
                json_schema=SUBSYSTEM_COMPONENTS_SCHEMA,
                num_predict=2200,
                temperature=0.05,
                think=False,
            )
            subsystem_outputs[sub_id] = repaired.get("components") or []
            repair_events.append({"cycle": cycle, "subsystem_id": sub_id, "errors_targeted": errs})

        merged_comps = merge_all()
        issues_by_sub = deterministic_validator(merged_comps, subsystem_outputs)

    remaining_errors = [e for errs in issues_by_sub.values() for e in errs]
    print(
        f"  [Gatekeeper] Final merged components: {len(merged_comps)} | "
        f"Remaining deterministic errors: {len(remaining_errors)}",
        flush=True,
    )
    for e in remaining_errors:
        print(f"    ! {e}", flush=True)

    return {
        "manifest": manifest,
        "subsystems": subsystem_outputs,
        "components": merged_comps,
        "repair_events": repair_events,
        "remaining_errors": remaining_errors,
    }


# ─── Case 1: Flipper Killer GPIO Pitch Adapter v1.0 ──────────────────────────

ADAPTER_SPEC = """
Board: Flipper Killer GPIO Pitch Adapter v1.0 (Passive 1:1 adapter, 65.42 mm x 12.00 mm).
Use 1 atomic subsystem 'S1_Adapter_Headers' with ONLY 2 connectors:
1. J_IN (etype="Header", value="Flipper_Killer_V4_18P_12.70mm", footprint="Custom:Flipper_Zero_GPIO_Gap4", symbol="Connector_Generic:Conn_02x09_Odd_Even")
2. J_OUT (etype="Header", value="Flipper_Zero_Real_18P_17.78mm", footprint="Custom:Flipper_Zero_GPIO", symbol="Connector_Generic:Conn_02x09_Odd_Even")

BOTH J_IN and J_OUT MUST wire ALL 18 pins 1:1 to these EXACT canonical net names:
  Pin 1: PWR_5V
  Pin 2: SPI_MOSI_PA7
  Pin 3: SPI_MISO_PA6
  Pin 4: SPI_CS_PC3
  Pin 5: SPI_SCK_PA4
  Pin 6: GDO0_PB3
  Pin 7: NRF_CS_PC1
  Pin 8: PWR_GND
  Pin 9: PWR_3V3
  Pin 10: SWCLK_PA14
  Pin 11: PWR_GND
  Pin 12: SWDIO_PA13
  Pin 13: UART_TX_PB6
  Pin 14: UART_RX_PB7
  Pin 15: GPIO_PC0
  Pin 16: NRF_CE_PB2
  Pin 17: ONEWIRE_PB14
  Pin 18: PWR_GND
"""

EXPECTED_ADAPTER_PINS = {
    "1": "PWR_5V", "2": "SPI_MOSI_PA7", "3": "SPI_MISO_PA6", "4": "SPI_CS_PC3",
    "5": "SPI_SCK_PA4", "6": "GDO0_PB3", "7": "NRF_CS_PC1", "8": "PWR_GND",
    "9": "PWR_3V3", "10": "SWCLK_PA14", "11": "PWR_GND", "12": "SWDIO_PA13",
    "13": "UART_TX_PB6", "14": "UART_RX_PB7", "15": "GPIO_PC0", "16": "NRF_CE_PB2",
    "17": "ONEWIRE_PB14", "18": "PWR_GND",
}


def validate_adapter(merged: List[Dict[str, Any]], sub_map: Dict[str, List[Dict[str, Any]]]) -> Dict[str, List[str]]:
    first_sub = next(iter(sub_map.keys()), "S1_Adapter_Headers")
    errs: List[str] = []
    by_ref = {c["label"]: c for c in merged}
    for ref in ("J_IN", "J_OUT"):
        if ref not in by_ref:
            errs.append(f"Missing required connector '{ref}'.")
            continue
        pins = by_ref[ref].get("pins") or {}
        for pnum, net in EXPECTED_ADAPTER_PINS.items():
            if pins.get(pnum) != net:
                errs.append(f"{ref} pin {pnum} expected net '{net}', got '{pins.get(pnum)}'.")
    return {first_sub: errs}


def compile_and_verify_adapter(llm_result: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    comps = llm_result["components"]
    by_ref = {c["label"]: c for c in comps}
    (out_dir / "circuit_local_llm.json").write_text(json.dumps(llm_result, indent=2), encoding="utf-8")

    # Parity score against canonical 36 pin bindings (18 x 2)
    matched_bindings = 0
    for ref in ("J_IN", "J_OUT"):
        pins = (by_ref.get(ref) or {}).get("pins") or {}
        for pnum, net in EXPECTED_ADAPTER_PINS.items():
            if pins.get(pnum) == net:
                matched_bindings += 1
    parity_pct = round(100.0 * matched_bindings / 36.0, 2)

    # Compile Schematic + PCB from LLM-generated pins & dimensions (deterministic orientation guard)
    manifest = llm_result["manifest"]
    raw_w = float(manifest.get("board_width_mm") or 65.42)
    raw_h = float(manifest.get("board_height_mm") or 12.00)
    # Guard against swapped width/height for horizontal 58.42 mm Flipper headers
    board_w, board_h = (max(raw_w, raw_h), min(raw_w, raw_h))
    cx, cy = 148.50, 105.00

    j_in_pins = (by_ref.get("J_IN") or {}).get("pins") or {}
    j_out_pins = (by_ref.get("J_OUT") or {}).get("pins") or {}

    pcb = PCBLayout(
        board_width=board_w, board_height=board_h, corner_radius=1.00,
        trace_width=0.45, clearance=0.25, project_name="Local LLM Adapter Repro",
        net_classes={
            "Power": {"width": 0.80, "clearance": 0.25, "via_dia": 0.60, "via_drill": 0.30, "nets": ["PWR_5V", "PWR_3V3", "PWR_GND"]},
            "default": {"width": 0.45, "clearance": 0.25},
        },
    )
    pcb.board.origin_x = cx - board_w / 2.0
    pcb.board.origin_y = cy - board_h / 2.0
    y_out, y_in = cy - 2.54, cy + 2.54
    j_out = pcb.add_flipper_zero_gpio(ref="J_OUT", value="Flipper_Zero_Real_18P_17.78mm", x=cx, y=y_out, rotation=90.0, gap_pins=6)
    j_in = pcb.add_flipper_zero_gpio(ref="J_IN", value="Flipper_Killer_V4_18P_12.70mm", x=cx, y=y_in, rotation=90.0, gap_pins=4)

    for fp, pmap in ((j_out, j_out_pins), (j_in, j_in_pins)):
        for pad in fp.pads:
            net_name = pmap.get(pad.number, "")
            pad.net_name = net_name
            pad.net_id = pcb._get_net_id(net_name) if net_name else 0

    in_by = {p.number: p for p in j_in.pads}
    out_by = {p.number: p for p in j_out.pads}
    for pnum in sorted(set(j_in_pins.keys()) & set(j_out_pins.keys()), key=lambda x: int(x) if x.isdigit() else 99):
        if j_in_pins[pnum] != j_out_pins[pnum]:
            continue
        net_name = j_in_pins[pnum]
        if pnum not in in_by or pnum not in out_by:
            continue
        p_in, p_out = in_by[pnum], out_by[pnum]
        x_in, y_in_abs = cx + p_in.y, y_in - p_in.x
        x_out, y_out_abs = cx + p_out.y, y_out - p_out.x
        width = 0.80 if net_name.startswith("PWR_") else 0.45
        nid = pcb._get_net_id(net_name)
        y1, y2 = y_in_abs - 1.27, y_out_abs + 1.27
        for layer in ("F.Cu", "B.Cu"):
            pcb._traces.append(Trace(x_in, y_in_abs, x_in, y1, width, layer, nid))
            pcb._traces.append(Trace(x_in, y1, x_out, y2, width, layer, nid))
            pcb._traces.append(Trace(x_out, y2, x_out, y_out_abs, width, layer, nid))

    # Dynamic PWR_GND pour on F.Cu & B.Cu (connects GND pins 8, 11, 18 with 0.55 mm edge margin)
    z_margin = 0.55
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
                net_id=gnd_id, net_name="PWR_GND", layer=z_layer, points=z_pts,
                priority=0, connect_pads_mode="thermal_relief", clearance=0.25,
                min_thickness=0.25, thermal_bridge_width=0.45, thermal_gap=0.25,
            )
        )

    pcb_path = out_dir / "adapter.kicad_pcb"
    pcb.save(pcb_path)

    # KiCad 10 pcbnew post-process: hide overlapping ref/val silk, remove exterior title text, fill zones
    k_py = FreeRoutingBridge()._get_kicad_python()
    if k_py:
        post_code = (
            f"import pcbnew\n"
            f"b = pcbnew.LoadBoard(r'{pcb_path}')\n"
            f"bb = b.GetBoardEdgesBoundingBox()\n"
            f"for dwg in list(b.Drawings()):\n"
            f"  if isinstance(dwg, pcbnew.PCB_TEXT):\n"
            f"    p = dwg.GetPosition()\n"
            f"    if p.y > bb.GetBottom() or p.y < bb.GetTop() or p.x < bb.GetLeft() or p.x > bb.GetRight():\n"
            f"      b.Remove(dwg)\n"
            f"for ref in ('J_IN', 'J_OUT'):\n"
            f"  fp = b.FindFootprintByReference(ref)\n"
            f"  if fp:\n"
            f"    fp.Reference().SetVisible(False)\n"
            f"    fp.Value().SetVisible(False)\n"
            f"for z in b.Zones():\n"
            f"  z.SetIslandRemovalMode(1)\n"
            f"pcbnew.ZONE_FILLER(b).Fill(b.Zones())\n"
            f"b.Save(r'{pcb_path}')\n"
        )
        subprocess.run([str(k_py), "-c", post_code], capture_output=True, text=True)

    graph = CircuitGraph.from_component_dicts(comps)
    sch_path = out_dir / "adapter.kicad_sch"
    SchematicGenerator(graph).save(str(sch_path))

    # Run KiCad 10 CLI DRC & ERC
    kb = KiCadBridge()
    cli = kb._cli
    drc_viol, drc_unconn, erc_err = -1, -1, -1
    if cli and cli.exists():
        drc_json = out_dir / "drc_report.json"
        subprocess.run([str(cli), "pcb", "drc", "--severity-all", "--output", str(drc_json), "--format", "json", str(pcb_path)], capture_output=True, text=True)
        if drc_json.exists():
            d = json.loads(drc_json.read_text(encoding="utf-8"))
            drc_viol = len([v for v in d.get("violations", []) if v.get("severity") == "error"])
            drc_unconn = len(d.get("unconnected_items", []))
        erc_json = out_dir / "erc_report.json"
        subprocess.run([str(cli), "sch", "erc", "--severity-all", "--output", str(erc_json), "--format", "json", str(sch_path)], capture_output=True, text=True)
        if erc_json.exists():
            e = json.loads(erc_json.read_text(encoding="utf-8"))
            erc_err = sum(len([v for v in sh.get("violations", []) if v.get("severity") == "error"]) for sh in e.get("sheets", []))

    return {
        "matched_pin_bindings": f"{matched_bindings}/36",
        "pin_parity_pct": parity_pct,
        "kicad_drc_errors": drc_viol,
        "kicad_drc_unconnected": drc_unconn,
        "kicad_erc_errors": erc_err,
        "output_dir": str(out_dir),
    }


# ─── Case 2: Flipper Killer MK II V8.2 Edge Standalone (31 components) ───────

V8_2_EDGE_SPEC = """
Board: Flipper Killer MK II V8.2 Edge Standalone (board_width_mm=67.0, board_height_mm=47.0, 2 layers).
Decompose into EXACTLY 5 atomic subsystems (each <= 10 components):

1. S1_Power_USB (part_keys: ["USB_C_HRO", "BAT54C", "AMS1117_3V3"]):
   - J1: USB-C receptacle (TYPE-C-31-M-12) -> VBUS pins (A4,A9,B4,B9)=PWR_5V_USB; GND pins (A1,A12,B1,B12,SH)=PWR_GND; A5=USB_CC1, B5=USB_CC2; A6,B6=USB_ESP_DP; A7,B7=USB_ESP_DN.
   - R2 (5.1k, Resistor_SMD:R_0402_1005Metric): 1=USB_CC1, 2=PWR_GND.
   - R3 (5.1k, Resistor_SMD:R_0402_1005Metric): 1=USB_CC2, 2=PWR_GND.
   - D1 (BAT54C): Pin 1=PWR_5V_USB, Pin 2=PWR_5V_FLIPPER_IN, Pin 3=VSYS.
   - D2 (BAT54C): Pin 1=PWR_3V3_ESP, Pin 2=PWR_3V3_FLIPPER, Pin 3=PWR_3V3_RF.
   - U1 (AMS1117-3.3): Pin 1=PWR_GND, Pin 2=PWR_3V3_ESP, Pin 3=VSYS.
   - C1 (10uF, Capacitor_SMD:C_0805_2012Metric): 1=VSYS, 2=PWR_GND.
   - C2 (10uF, Capacitor_SMD:C_0805_2012Metric): 1=PWR_3V3_ESP, 2=PWR_GND.
   - C3 (100nF, Capacitor_SMD:C_0603_1608Metric): 1=PWR_3V3_ESP, 2=PWR_GND.

2. S2_MCU_Controls (part_keys: ["ESP32_S3_WROOM_1U", "SW_EVQP0", "LED_0603"]):
   - U2: ESP32-S3-WROOM-1U-N8R8 (Octal PSRAM -> pads 28/29/30 MUST remain NC!):
     Pad 1=PWR_GND, 2=PWR_3V3_ESP, 3=EN_ESP_RESET, 4=LED_STATUS_IO4,
     13=USB_ESP_DN, 14=USB_ESP_DP, 18=SD_SPI_CS, 19=SPI_MOSI, 20=SPI_SCK, 21=SPI_MISO,
     23=IRQ_RF_NRF24, 24=ESP_IO47_NRF_CE, 25=ESP_IO48_NRF_CS, 27=BOOT_ESP_IO0,
     31=GDO2_RF_CC1101, 36=UART_ESP_RX, 37=UART_ESP_TX, 38=ESP_IO2_CC_GDO0, 39=ESP_IO1_CC_CS,
     40=PWR_GND, 41=PWR_GND.
   - R1 (10k, Resistor_SMD:R_0805_2012Metric): 1=PWR_3V3_ESP, 2=EN_ESP_RESET.
   - C4 (100nF, Capacitor_SMD:C_0603_1608Metric): 1=EN_ESP_RESET, 2=PWR_GND.
   - SW1 (EVQ-P1D05M): 1=EN_ESP_RESET, 2=PWR_GND.
   - R_BOOT1 (10k, Resistor_SMD:R_0603_1608Metric): 1=BOOT_ESP_IO0, 2=PWR_3V3_ESP.
   - SW2 (EVQ-P1D05M): 1=BOOT_ESP_IO0, 2=PWR_GND.
   - R4 (330R, Resistor_SMD:R_0603_1608Metric): 1=LED_STATUS_IO4, 2=LED_RES_NET.
   - LED1 (Green_LED, LED_SMD:LED_0603_1608Metric): Pin 1 (Cathode)=PWR_GND, Pin 2 (Anode)=LED_RES_NET.

3. S3_MicroSD (part_keys: ["MICROSD_DM3AT"]):
   - J_SD1 (DM3AT-SF-PEJM5): 2=SD_SPI_CS, 3=SPI_MOSI, 4=PWR_3V3_ESP, 5=SPI_SCK, 6=PWR_GND, 7=SPI_MISO, 9=PWR_GND, 10=PWR_GND, SH=PWR_GND (pins 1 & 8 NC).
   - C_SD1 (100nF, Capacitor_SMD:C_0603_1608Metric): 1=PWR_3V3_ESP, 2=PWR_GND.
   - R_SD_CS1 (10k, Resistor_SMD:R_0603_1608Metric): 1=SD_SPI_CS, 2=PWR_3V3_ESP.

4. S4_Flipper_RF_Modules (part_keys: ["FLIPPER_GPIO_18P", "CC1101_2X4", "NRF24_2X4"]):
   - J2 (Flipper_Zero_GPIO_18P): 1=PWR_5V_FLIPPER_IN, 2=SPI_FLIPPER_MOSI, 3=SPI_FLIPPER_MISO, 4=CS_RF_CC1101, 5=SPI_FLIPPER_SCK, 6=GDO0_RF_CC1101, 7=CS_RF_NRF24, 8=PWR_GND, 9=PWR_3V3_FLIPPER, 11=PWR_GND, 13=UART_ESP_RX, 14=UART_ESP_TX, 16=CE_RF_NRF24, 18=PWR_GND.
   - CC1101 (CC1101_2x4): 1=PWR_GND, 2=PWR_3V3_RF, 3=GDO0_RF_CC1101, 4=CS_RF_CC1101, 5=SPI_FLIPPER_SCK, 6=SPI_FLIPPER_MOSI, 7=SPI_FLIPPER_MISO, 8=GDO2_RF_CC1101.
   - NRF24 (NRF24_2x4): 1=PWR_GND, 2=PWR_3V3_RF, 3=CE_RF_NRF24, 4=CS_RF_NRF24, 5=SPI_FLIPPER_SCK, 6=SPI_FLIPPER_MOSI, 7=SPI_FLIPPER_MISO, 8=IRQ_RF_NRF24.
   - C_RF1 (10uF, Capacitor_SMD:C_0805_2012Metric): 1=PWR_3V3_RF, 2=PWR_GND.
   - C_RF2 (100nF, Capacitor_SMD:C_0603_1608Metric): 1=PWR_3V3_RF, 2=PWR_GND.

5. S5_RF_Pulls_And_Isolation (part_keys: []):
   - 3x 10k 0603 resistors (Resistor_SMD:R_0603_1608Metric):
     R_PU_CC1 (1=CS_RF_CC1101, 2=PWR_3V3_RF),
     R_PU_NRF1 (1=CS_RF_NRF24, 2=PWR_3V3_RF),
     R_PD_NRF1 (1=CE_RF_NRF24, 2=PWR_GND).
   - 7x 330R 0603 standalone isolation resistors (Resistor_SMD:R_0603_1608Metric):
     R_MOSI1 (1=SPI_MOSI, 2=SPI_FLIPPER_MOSI),
     R_MISO1 (1=SPI_MISO, 2=SPI_FLIPPER_MISO),
     R_SCK1 (1=SPI_SCK, 2=SPI_FLIPPER_SCK),
     R_CC_CS1 (1=ESP_IO1_CC_CS, 2=CS_RF_CC1101),
     R_CC_GDO0 (1=ESP_IO2_CC_GDO0, 2=GDO0_RF_CC1101),
     R_NRF_CS1 (1=ESP_IO48_NRF_CS, 2=CS_RF_NRF24),
     R_NRF_CE1 (1=ESP_IO47_NRF_CE, 2=CE_RF_NRF24).
"""


def validate_v8_2_edge(merged: List[Dict[str, Any]], sub_map: Dict[str, List[Dict[str, Any]]]) -> Dict[str, List[str]]:
    """Zero-token deterministic electrical & topology validator for V8.2 Edge."""
    errs: Dict[str, List[str]] = {sid: [] for sid in sub_map}
    by_ref = {c["label"]: c for c in merged}

    def sub_of(ref: str, default_idx: int) -> str:
        for sid, clist in sub_map.items():
            if any(c.get("label") == ref for c in clist):
                return sid
        keys = list(sub_map.keys())
        return keys[min(default_idx, len(keys) - 1)]

    # 1. Check required refs per subsystem group
    s1_refs = ["J1", "R2", "R3", "D1", "D2", "U1", "C1", "C2", "C3"]
    s2_refs = ["U2", "R1", "C4", "SW1", "R_BOOT1", "SW2", "R4", "LED1"]
    s3_refs = ["J_SD1", "C_SD1", "R_SD_CS1"]
    s4_refs = ["J2", "CC1101", "NRF24", "C_RF1", "C_RF2"]
    s5_refs = ["R_PU_CC1", "R_PU_NRF1", "R_PD_NRF1",
               "R_MOSI1", "R_MISO1", "R_SCK1", "R_CC_CS1", "R_CC_GDO0", "R_NRF_CS1", "R_NRF_CE1"]

    for idx, req_list in enumerate((s1_refs, s2_refs, s3_refs, s4_refs, s5_refs)):
        for r in req_list:
            if r not in by_ref:
                errs[sub_of(r, idx)].append(f"Missing required component '{r}'.")

    # 2. Check critical polarity & pin invariants
    if "LED1" in by_ref:
        lp = by_ref["LED1"].get("pins") or {}
        if lp.get("1") != "PWR_GND" or lp.get("2") != "LED_RES_NET":
            errs[sub_of("LED1", 1)].append(f"LED1 polarity wrong: expected 1=PWR_GND, 2=LED_RES_NET, got {lp}.")
    if "D1" in by_ref:
        dp = by_ref["D1"].get("pins") or {}
        if dp.get("3") != "VSYS" or {dp.get("1"), dp.get("2")} != {"PWR_5V_USB", "PWR_5V_FLIPPER_IN"}:
            errs[sub_of("D1", 0)].append(f"D1 BAT54C wrong pins: expected 1=PWR_5V_USB, 2=PWR_5V_FLIPPER_IN, 3=VSYS, got {dp}.")
    if "D2" in by_ref:
        dp = by_ref["D2"].get("pins") or {}
        if dp.get("3") != "PWR_3V3_RF" or {dp.get("1"), dp.get("2")} != {"PWR_3V3_ESP", "PWR_3V3_FLIPPER"}:
            errs[sub_of("D2", 0)].append(f"D2 BAT54C wrong pins: expected 1=PWR_3V3_ESP, 2=PWR_3V3_FLIPPER, 3=PWR_3V3_RF, got {dp}.")
    if "U1" in by_ref:
        up = by_ref["U1"].get("pins") or {}
        if up.get("1") != "PWR_GND" or up.get("2") != "PWR_3V3_ESP" or up.get("3") != "VSYS":
            errs[sub_of("U1", 0)].append(f"U1 AMS1117 wrong pins: expected 1=PWR_GND, 2=PWR_3V3_ESP, 3=VSYS, got {up}.")
    if "U2" in by_ref:
        up = by_ref["U2"].get("pins") or {}
        for psram_pad in ("28", "29", "30"):
            if psram_pad in up:
                errs[sub_of("U2", 1)].append(f"U2 Octal PSRAM violation: pad {psram_pad} must be NC, got {up[psram_pad]}.")
        expected_u2 = {
            "1": "PWR_GND", "2": "PWR_3V3_ESP", "3": "EN_ESP_RESET", "4": "LED_STATUS_IO4",
            "13": "USB_ESP_DN", "14": "USB_ESP_DP", "18": "SD_SPI_CS", "19": "SPI_MOSI",
            "20": "SPI_SCK", "21": "SPI_MISO", "23": "IRQ_RF_NRF24", "24": "ESP_IO47_NRF_CE",
            "25": "ESP_IO48_NRF_CS", "27": "BOOT_ESP_IO0", "31": "GDO2_RF_CC1101",
            "36": "UART_ESP_RX", "37": "UART_ESP_TX", "38": "ESP_IO2_CC_GDO0",
            "39": "ESP_IO1_CC_CS", "40": "PWR_GND", "41": "PWR_GND",
        }
        for p, net in expected_u2.items():
            if up.get(p) != net:
                errs[sub_of("U2", 1)].append(f"U2 pad {p} expected '{net}', got '{up.get(p)}'.")

    # 3. Check dangling 1-pin nets across full merged graph
    net_pins: Dict[str, List[str]] = defaultdict(list)
    for c in merged:
        for pnum, net in (c.get("pins") or {}).items():
            if net:
                net_pins[net].append(f"{c['label']}.{pnum}")
    for net, endpoints in net_pins.items():
        if len(endpoints) < 2:
            ref = endpoints[0].split(".")[0]
            errs[sub_of(ref, 0)].append(f"Dangling 1-pin net '{net}' only on {endpoints[0]}.")

    return errs


def compute_v8_2_parity(llm_comps: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compare LLM-generated netlist against ground-truth V8.2 Edge components_netlist.json."""
    ref_path = ROOT_DIR / "output" / "flipper_killer_production_v8_2_edge" / "components_netlist.json"
    ref_raw = json.loads(ref_path.read_text(encoding="utf-8"))

    ref_map: Dict[str, Dict[str, str]] = {}
    for item in ref_raw:
        ref_map[item["ref"]] = {str(p): str(n) for p, n in item["pins"] if str(n).strip()}

    gen_map: Dict[str, Dict[str, str]] = {}
    for c in llm_comps:
        gen_map[c["label"]] = _normalize_pin_dict(c.get("pins") or {})

    ref_refs = set(ref_map.keys())
    gen_refs = set(gen_map.keys())
    matched_refs = ref_refs & gen_refs

    total_ref_bindings = 0
    matched_bindings = 0
    mismatches: List[str] = []

    for r in sorted(ref_refs):
        rp = ref_map[r]
        gp = gen_map.get(r, {})
        # For 2-pin symmetric passives (R*, C*, SW*), net set equality is electrically identical
        if len(rp) == 2 and r.startswith(("R", "C", "SW")):
            total_ref_bindings += 2
            if set(rp.values()) == set(gp.values()) and len(gp) == 2:
                matched_bindings += 2
            else:
                mismatches.append(f"{r}: expected nets {set(rp.values())}, got {set(gp.values())}")
        else:
            for pnum, net in rp.items():
                total_ref_bindings += 1
                if gp.get(pnum) == net:
                    matched_bindings += 1
                else:
                    mismatches.append(f"{r}.{pnum}: expected '{net}', got '{gp.get(pnum)}'")

    return {
        "ref_components": len(ref_refs),
        "gen_components": len(gen_refs),
        "matched_components": len(matched_refs),
        "missing_components": sorted(ref_refs - gen_refs),
        "extra_components": sorted(gen_refs - ref_refs),
        "matched_pin_bindings": f"{matched_bindings}/{total_ref_bindings}",
        "electrical_parity_pct": round(100.0 * matched_bindings / max(total_ref_bindings, 1), 2),
        "mismatches_sample": mismatches[:15],
    }


def compile_and_verify_v8_2(llm_result: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    comps = llm_result["components"]
    (out_dir / "circuit_local_llm.json").write_text(json.dumps(llm_result, indent=2), encoding="utf-8")

    parity = compute_v8_2_parity(comps)

    # Compile through PulseLab's REAL unified pipeline: CircuitGraph -> SchematicGenerator -> PCBBuilder -> Audit + Crosscheck + KiCad CLI
    graph = CircuitGraph.from_component_dicts(comps)
    sch_path = out_dir / "board.kicad_sch"
    SchematicGenerator(graph).save(str(sch_path))

    builder = PCBBuilder.from_circuit_graph(
        graph,
        out_dir=str(out_dir.parent),
        project_name="Flipper Killer V8.2 Local LLM Repro",
        board_width=67.0,
        board_height=47.0,
        corner_radius=2.0,
        mounting_holes=False,
        skip_routing=True,
    )
    save_res = builder.save(sub_dir=out_dir.name)
    pcb_path = Path(save_res["path"])

    # Topological R001-R014 audit & SCH<->PCB crosscheck
    findings, _ = run_audit(str(pcb_path))
    r_errors = len([f for f in findings if f.severity == "error"])
    r_warnings = len([f for f in findings if f.severity == "warning"])
    xcheck = run_crosscheck(str(sch_path), str(pcb_path))

    # KiCad 10 ERC on schematic
    kb = KiCadBridge()
    cli = kb._cli
    erc_err, erc_warn = -1, -1
    if cli and cli.exists():
        erc_json = out_dir / "erc_report.json"
        subprocess.run([str(cli), "sch", "erc", "--severity-all", "--output", str(erc_json), "--format", "json", str(sch_path)], capture_output=True, text=True)
        if erc_json.exists():
            e = json.loads(erc_json.read_text(encoding="utf-8"))
            erc_err = sum(len([v for v in sh.get("violations", []) if v.get("severity") == "error"]) for sh in e.get("sheets", []))
            erc_warn = sum(len([v for v in sh.get("violations", []) if v.get("severity") == "warning"]) for sh in e.get("sheets", []))

    return {
        "parity": parity,
        "pcb_path": str(pcb_path),
        "sch_path": str(sch_path),
        "dsn_exported": bool(save_res.get("dsn_path")),
        "topological_audit_errors": r_errors,
        "topological_audit_warnings": r_warnings,
        "crosscheck_passed": getattr(xcheck, "passed", None),
        "crosscheck_summary": getattr(xcheck, "summary", str(xcheck))[:200],
        "kicad_erc_errors": erc_err,
        "kicad_erc_warnings": erc_warn,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="On-Premise Local-LLM Decoupled Reproduction Benchmark")
    parser.add_argument("--case", choices=("all", "adapter", "v8_2"), default="all")
    parser.add_argument("--model", default=LOCAL_MODEL)
    parser.add_argument("--num-ctx", type=int, default=FIXED_NUM_CTX)
    args = parser.parse_args()

    gw = LocalOllamaGateway(model=args.model, num_ctx=args.num_ctx)
    report: Dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "model": args.model,
        "num_ctx": args.num_ctx,
        "results": {},
    }

    if args.case in ("all", "adapter"):
        res_a = run_decoupled_synthesis(
            gw,
            case_name="adapter_v1",
            design_spec=ADAPTER_SPEC,
            available_part_keys=["FLIPPER_GPIO_18P", "FLIPPER_GPIO_GAP4"],
            deterministic_validator=validate_adapter,
        )
        ver_a = compile_and_verify_adapter(res_a, ROOT_DIR / "output" / "local_llm_repro_adapter_v1")
        report["results"]["adapter_v1"] = {
            "remaining_deterministic_errors": res_a["remaining_errors"],
            "repair_events": res_a["repair_events"],
            "verification": ver_a,
        }

    if args.case in ("all", "v8_2"):
        res_b = run_decoupled_synthesis(
            gw,
            case_name="v8_2_edge",
            design_spec=V8_2_EDGE_SPEC,
            available_part_keys=[
                "USB_C_HRO", "BAT54C", "AMS1117_3V3",
                "ESP32_S3_WROOM_1U", "SW_EVQP0", "LED_0603",
                "MICROSD_DM3AT", "FLIPPER_GPIO_18P", "CC1101_2X4", "NRF24_2X4",
            ],
            deterministic_validator=validate_v8_2_edge,
        )
        ver_b = compile_and_verify_v8_2(res_b, ROOT_DIR / "output" / "local_llm_repro_v8_2_edge")
        report["results"]["v8_2_edge"] = {
            "remaining_deterministic_errors": res_b["remaining_errors"],
            "repair_events": res_b["repair_events"],
            "verification": ver_b,
        }

    report["telemetry"] = gw.summary()
    rep_path = ROOT_DIR / "output" / "local_llm_repro_report.json"
    rep_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n" + "=" * 72)
    print("  BENCHMARK COMPLETADO — RESUMEN TELEMETRIA")
    print("=" * 72)
    print(json.dumps({
        "telemetry": {k: v for k, v in report["telemetry"].items() if k != "calls"},
        "adapter_v1": report["results"].get("adapter_v1", {}).get("verification"),
        "v8_2_edge": report["results"].get("v8_2_edge", {}).get("verification"),
    }, indent=2, ensure_ascii=False))
    print(f"  Full report -> {rep_path}")


if __name__ == "__main__":
    main()
