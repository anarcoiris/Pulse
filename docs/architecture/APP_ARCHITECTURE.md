# PulseLab Architecture & Engineering Blueprint

PulseLab Forge is built as a highly modular, multi-target EDA and circuit synthesis platform, combining native desktop physics simulation, a unified FastAPI/FastMCP service kernel, and a modern Web Studio client.

---

## Architectural Philosophy

Unlike standard CAD packages, PulseLab operates across a dual execution model:
1. **Desktop Physics Loop (PyGame)**: Real-time interactive MNA (Modified Nodal Analysis) solver running at 60 FPS for fast component tuning, differential equations, and oscilloscope analysis without browser overhead.
2. **Unified Cloud/Web Studio (FastAPI + React + Three.js)**: Multi-viewport 2D/3D WebGL CAD interface, LLM generative synthesis co-pilot, automated supply-chain matching (JLCPCB/PCBWay), and DRC validation gates.

---

## System Layers

### 1. Presentation Layer
- **Desktop Simulator (`ui/` & `pulse_lab.py`)**: PyGame visual editor, interactive HUD, and real-time oscilloscope.
- **Web Studio (`webapp/`)**: React 19 + TypeScript + Vite + Tailwind CSS + Lucide Icons + Three.js / Canvas 2D.
- **Forge Studio REPL (`studio/`)**: Headless terminal REPL (`python -m studio`) for direct LLM synthesis and debugging.

### 2. Backend & Service Layer (`core/service_kernel.py` & `app/`)
- **`core/service_kernel.py`**: Singleton-capable `PulseLabEngine` consolidating schema validation, schematic/PCB creation, copper zones, DRC audit, and manufacturing export. *(Note: as of `2026-12-13`, `mcp_server/server.py` delegates to `PulseLabEngine`, while `app/main.py` still calls `PCBBuilder`/`FreeRoutingBridge`/`PulseAgentPipeline` directly and `PulseLabEngine.create_project()` does not yet invoke `FreeRoutingBridge` — see [`ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md`](./ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md)).*
- **`app/main.py`**: FastAPI REST API (**26 endpoints**) serving the Web Studio, multi-session co-pilot chat, supply-chain lookups, and LLM service controls.
- **`mcp_server/server.py`**: Local FastMCP server exposing **36** specialized EDA tools (`create_circuit_json` + 35 `@mcp.tool()`) to external LLM clients.

### 3. Compilation, CAD & Layout Bridges (`bridge/`)
- **`bridge/pcb_builder.py`**: Procedural KiCad 8+/10 S-expression PCB generator.
- **`bridge/schematic_generator.py`**: Automatic `.kicad_sch` builder with verified net labels and mounting holes.
- **`bridge/freerouting_bridge.py`**: Specctra DSN export, headless FreeRouting CLI auto-router, and SES back-annotation.
- **`bridge/graphics_engine.py`**: Vector artwork and logo polygon primitive renderer (`gr_poly`).
- **`bridge/kicad_bridge.py`**: Cross-platform CLI wrapper for `kicad-cli` (Gerber, Drill, SVG, DRC, ERC, 3D renders).
- **`bridge/pcb_layout.py`**: S-expression layout primitives, canonical `FootprintPresets.flipper_zero_gpio` (`gap_pins=6`, `17.78 mm`), and clearance overrides.

### 4. Physics Simulation & Quality Gates (`core/`)
- **`core/circuit_engine.py`**: Modified Nodal Analysis (MNA) solver handling non-linear devices, AC/DC sources, and RLC networks with Backward Euler integration.
- **`core/auto_placement.py`**: Physics-based force-directed auto-placement engine (Hooke attraction, Coulomb pin repulsion, courtyard envelopes, and mounting hole keep-outs).
- **`core/copper_zone_manager.py`**: Automated double-sided ground pour zones, thermal spokes, and inter-layer via stitching matrices.
- **`core/thermal_engine.py`**: Automated thermal via grid generators ($3 \times 3$) under high-power IC exposed pads (EPAD).
- **`core/sch_pcb_crosscheck.py`**: Net and symbol parity validator ensuring 100% agreement between schematic and PCB.
- **`core/kicad_audit.py`**: 14 topological pre-routing design rule audit gates (R001-R014).
- **`core/component_db.py` & `core/providers/`**: Live multi-supplier catalog (**46 enriched parts**) integrating JLCPCB, PCBWay quotes, and Mouser Search API v1 (`core/providers/mouser_fetcher.py` + `secrets.py`) with local caching.

### 5. Knowledge, Skills & AI Subsystems (`knowledge/` & `skills/`)
- **`knowledge/rag_engine.py`**: Dense embedding + TF-IDF hybrid RAG (**5,613 chunks**) over IPC-2221 standards, KiCad symbol pinouts, design experiences, and component catalogs.
- **`knowledge/llm_client.py` & `knowledge/llm_backends.py`**: Multi-provider LLM client (`Pulse_cfg.json`) supporting local Ollama/llama.cpp and optional cloud fallbacks, alongside `core/llm_service_manager.py` for Web API discovery.
- **`knowledge/circuit_synthesizer.py` & `knowledge/circuit_agent.py`**: RAG-informed circuit synthesizer and multi-turn `CircuitStewardAgent` with `ContextBudget` (`knowledge/context_budget.py`).
- **`app/circuit_synthesizer.py`**: Web API one-shot synthesizer with deterministic fallback presets.
- **`skills/`**: Domain-separated EE rules (power-on-reset, decoupling, I2C pullups, boot strapping).

---

## Verified System Topology & Decoupled On-Premise Architecture

For the complete verified AS-IS vs TO-BE architecture audit, hardware VRAM/context-budget math (`GTX 1080 8 GB` + `ollama-coder :11436`), and prioritized improvement roadmap, see [`ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md`](./ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md). For the full generalist autonomous architecture, end-to-end automation flowcharts, `G0..G6` checklists, self-evaluation decision state machine, and Web Studio co-design specification, see [`AUTONOMOUS_AGENTIC_EDA_ARCHITECTURE.md`](./AUTONOMOUS_AGENTIC_EDA_ARCHITECTURE.md) and [`../PLAN_AUTONOMOUS_GENERALIST_EDA_AND_WEB_INTEGRATION.md`](../PLAN_AUTONOMOUS_GENERALIST_EDA_AND_WEB_INTEGRATION.md).

```mermaid
flowchart LR
    subgraph Clients ["Clients & Interfaces"]
        WEB["Web Studio (webapp/)"]
        REPL["CLI Studio (studio/)"]
        MCP["FastMCP (36 tools)"]
        DESK["PyGame Sim (ui/)"]
    end

    subgraph Orchestration ["Decoupled On-Premise AI Orchestration (Target)"]
        SUP["Supervisor / Director (Compact Contract + Task Ledger)"]
        WORKERS["Stateless Atomic Workers (1 subsystem/call, think=false, fixed num_ctx)"]
        DET_VAL["Deterministic Electrical & Pinout Gate (0 LLM tokens)"]
    end

    subgraph Core_EDA ["Core EDA & Bridges"]
        KERNEL["PulseLabEngine / CircuitGraph / AutoPlacement"]
        BRIDGES["PCBBuilder + SchematicGenerator + FreeRoutingBridge + KiCadBridge"]
        SUPPLY["ComponentDB (46) + JLCPCB / PCBWay / Mouser"]
        RAG["RAG KB (5,613 chunks) + Canonical Pinouts"]
    end

    subgraph Runtime ["Local Execution"]
        OLLAMA["Local Ollama (ollama-coder :11436, Qwen3.8-9B Q4_K_M)"]
        KICAD["KiCad 10 CLI + pcbnew + FreeRouting"]
    end

    Clients --> SUP
    SUP --> WORKERS
    RAG --> WORKERS
    WORKERS <--> OLLAMA
    WORKERS --> DET_VAL
    DET_VAL -->|Fail diff| SUP
    DET_VAL -->|Pass| KERNEL
    KERNEL --> BRIDGES
    KERNEL --> SUPPLY
    BRIDGES --> KICAD
```
