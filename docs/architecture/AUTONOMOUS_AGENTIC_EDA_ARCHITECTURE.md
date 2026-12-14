# Arquitectura de Agencia EDA Autónoma, Generalista e Interactiva On-Premise

> **Documento:** `docs/architecture/AUTONOMOUS_AGENTIC_EDA_ARCHITECTURE.md`  
> **Rol:** Blueprint canónico de arquitectura, flujos de automatización, checklists de puertas de calidad y metodología de autoevaluación/decisión  
> **Estado:** Aprobado para implementación (Indexado en [`../roadmap.md`](../roadmap.md) y [`../README.md`](../README.md))  
> **Fecha:** `2026-12-13`  
> **Documentos relacionados:** [`ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md`](./ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md) · [`../PLAN_AUTONOMOUS_GENERALIST_EDA_AND_WEB_INTEGRATION.md`](../PLAN_AUTONOMOUS_GENERALIST_EDA_AND_WEB_INTEGRATION.md) · [`../UNIFIED_BACKEND_CONSOLIDATION_BLUEPRINT.md`](../UNIFIED_BACKEND_CONSOLIDATION_BLUEPRINT.md) · [`../RAG_HYGIENE_AND_IMMUNIZATION_BLUEPRINT.md`](../RAG_HYGIENE_AND_IMMUNIZATION_BLUEPRINT.md) · [`../../skills/_corpus-meta/ARCHITECTURE.md`](../../skills/_corpus-meta/ARCHITECTURE.md)

---

## 1. Síntesis de Investigación: Elementos del Codebase y Convergencia de Propuestas

La auditoría cruzada del código fuente y de las propuestas previas del repositorio demuestra que PulseLab ya posee los motores matemáticos y de reglas fundamentales, pero **operan en silos desconectados** respecto a la interfaz web (`webapp/`) y al modelo LLM local (`ollama-coder :11436`).

### 1.1 Inventario Consolidado de Capacidades y Brechas Detectadas

| Subsistema / Propuesta Existente | Lo que YA existe y funciona en el repositorio | Brecha / Desconexión a Resolver en la Nueva Arquitectura |
| :--- | :--- | :--- |
| **Bibliotecas KiCad 10 en Disco** (`knowledge/kicad_symbol_parser.py`, `bridge/kicad_footprint_parser.py`) | Instalación local KiCad 10.0.3 con **222 librerías `.kicad_sym`** y **156 librerías `.pretty` (`15,439` footprints `.kicad_mod`)**. `symbols_index.json` ya extrae `footprint_default` en `4,603 / 5,320` símbolos. | `build_symbol_index.py` solo indexa **29 de 222** librerías (omite `Diode`, `Connector`, `Power_Management`, `Battery_Management`, `Audio`, `Analog_ADC/DAC`, `Display`, `MCU_Nordic`, `STM32F4/G4/H7/WB`), no extrae `ki_fp_filters`, **no existe `footprints_index`** sobre los `15,439` `.kicad_mod`, y `pinouts_library.json` sobrescribe símbolos reales con `PinHeader` genéricos. |
| **Modelo Neutral y Corpus EE** (`skills/_corpus-meta/ARCHITECTURE.md`, `core/corpus_evaluator.py`, `skills/finding.schema.json`) | Traducción a modelo intermedio (`NeutralCircuit`, `NeutralComponent`, `NeutralPin`), reglas declarativas YAML (`decoupling_per_ic`, `power_on_reset`, `i2c_bus_pullups`, `boot_strap_pins`, `stackup_basics`) y esquema formal `Finding` con `suggested_fix`. | Ni `app/main.py`, ni `app/circuit_synthesizer.py`, ni `core/agent_pipeline.py`, ni `core/chat_session_manager.py` invocan `corpus_evaluator.py`. `SemanticReviewer` sigue emitiendo prosa libre con severidades inconsistentes, y `finding.schema.json` aún no cubre acciones físicas de PCB (`set_footprint`, `set_anchor`, `resize_board`, `reroute`). |
| **Auditoría Topológica y Paridad** (`core/kicad_audit.py`, `core/sch_pcb_crosscheck.py`) | 14 reglas estructurales (`R001..R014`) sobre S-expressions `.kicad_pcb` y verificador de paridad de referencias/redes `SCH ↔ PCB`. | `bridge/schematic_generator.py` usa cabecera KiCad 8 (`20231120`), inyecta incondicionalmente 6 símbolos fantasma (`H1..H4, LOGO1..LOGO2`) rompiendo la paridad cuando `mounting_holes=False`, y no inserta `PWR_FLAG` ni `(no_connect ...)` para pines libres (provocando falsos errores ERC en KiCad 10). |
| **Colocación 2D, Islas y Visión DFM** (`bridge/island_layout.py`, `core/auto_placement.py`, `core/visual_inference.py`, `knowledge/layout_reviewer.py`) | Algoritmo de islas jerárquicas + relajación por fuerzas Hooke/Coulomb + 9 pases geométricos (`VIS-001..VIS-009`) con radar DFM de 5 ejes (`clearance`, `signal_integrity`, `thermal`, `rf_compliance`, `ergonomics`). | `island_layout.py` y `auto_placement.py` usan tablas de tamaños distintas a los courtyards reales de los `.kicad_mod`; las violaciones `VIS-*` y colisiones no se realimentan a un bucle de restricciones espaciales del agente. |
| **Ruteo, Zonas y Primitivas de Producción** (`bridge/freerouting_bridge.py`, `core/copper_zone_manager.py`, `core/thermal_engine.py`, scripts `V8.2 Edge`) | Exportación DSN → FreeRouting CLI → importación SES, vertido dinámico `F.Cu`/`B.Cu`, matrices térmicas $3\times 3$ en EPAD, y flujo estricto validado a `0 DRC / 0 ERC` en scripts de producción. | `PulseLabEngine` (`core/service_kernel.py`) instancia `FreeRoutingBridge` sin llamarlo; `app/main.py` tiene `0` referencias a `PulseLabEngine`; falta promover `board.kicad_pro` estricto (`Ignored checks: None`), `Custom.pretty` local y el cosido automático de sub-islas de cobre (`ZONE_ISOLATION_AND_DRC_AUDIT.md`). |
| **Web Studio Interactivo** (`webapp/src/App.tsx`, `AIChatDrawer.tsx`, `LLMEnginePanel.tsx`, `app/main.py`) | Visores 2D Drag-and-Drop (`user_placed`), 3D Three.js, Esquemático, Tabla BOM Multiproveedor (JLCPCB + PCBWay + Mouser), Modal DRC y Chat multi-sesión con tarjetas `Apply Patch`. | `App.tsx` llama a `/prompt-to-circuit` (sintetizador one-shot sin RAG ni herramientas, con fallback a 5 presets fijos) y nunca usa `/agent/run`; las llamadas son HTTP bloqueantes sin streaming SSE/WS; el chat no tiene herramientas de búsqueda de componentes ni validación previa del patch. |
| **Aprendizaje e Inmunización RAG** (`RAG_HYGIENE_AND_IMMUNIZATION_BLUEPRINT.md`, `steward_validation_experience_bridge.md`, `autonomous_learning_curriculum.md`) | Gatekeeper `passed == True && drc_violations == 0`, huella SHA-256 en `manifest.json`, `DesignExperience` y generador SFT ChatML. | `vectors.npy` quedó obsoleto tras ampliar `components.json` (`39 -> 46`); falta el puente automático que promueva diseños verificados (`DRC=0, ERC=0, Paridad=100%`) desde sesiones reales a `experiences/` y `pattern_library.json`. |
| **Runtime LLM Local On-Premise** (`GTX 1080 8 GB` + `ollama-coder :11436`) | Modelo híbrido Gated Delta Net `Qwen3.8-9B Q4_K_M` (`25.7 t/s` en GPU, KV cache `q4_0` de solo `9 MiB / 1k tok` → **`num_ctx=32768` cabe en `~5.68 GB` VRAM**). | 4 clientes LLM fragmentados, puertos desalineados (`:11434` vs `:11436`), thrashing por `OLLAMA_MAX_LOADED_MODELS=1` al cambiar modelo/`num_ctx`, e *inercia de copia* al pedir reescrituras completas en lugar de micro-parches JSON. |

---

## 2. Arquitectura Objetivo: Agencia Autónoma con Memoria Externa (*Workspace-as-Memory*)

Para que un modelo local de 9B pueda diseñar **cualquier esquema y su PCB** sin reglas *ad hoc* y sin ahogarse en su ventana de contexto, se separan estrictamente **tres planos** sobre una ventana fija en VRAM de **`num_ctx = 32,768` tokens** (`qwen3.8-32k:latest` en `:11436`, `keep_alive="30m"`, cero recargas):

1. **Memoria Externa Persistente (`DesignWorkspace` en disco):** La fuente única de verdad (`SSOT`) vive en `output/workspaces/{project_id}/workspace.json`, **nunca en el historial de chat**. El LLM solo recibe en cada turno una **Proyección Compacta de Estado** (`<= 2,000` tokens) y consulta detalles bajo demanda mediante herramientas.
2. **Plano de Control — `AutonomousSupervisor` (`think="low"`, acceso a herramientas de consulta y delegación):** Interpreta cualquier petición abierta, detecta ambigüedades críticas para preguntar al usuario, descubre piezas reales en el catálogo KiCad 10 completo, particiona el diseño en un grafo acíclico (DAG) de bloques funcionales, evalúa el vector cuantitativo de calidad en cada puerta (`G0..G6`) y decide la siguiente acción (`ADVANCE`, `MICROPATCH`, `RECONSTRAIN_LAYOUT`, `REROUTE`, `ROLLBACK` o `ASK_USER`).
3. **Plano de Ejecución — `StatelessAtomicWorkers` (`think=false`, `format=json_schema`, contexto limpio `< 3,000` tok) + `DeterministicEDAKernel` (`0` tokens LLM):**
   - Los workers atómicos sintetizan un único bloque funcional con fichas reales extraídas de KiCad 10, o emiten una lista quirúrgica `PatchList` (`60–200` tokens) para resolver un conjunto acotado de `Findings`.
   - El kernel determinista (`PulseLabEngine`) aplica parches, valida paridad física Pin↔Pad, ejecuta `corpus_evaluator.py`, compila `.kicad_sch` y `.kicad_pcb` nativos KiCad 10, posiciona con restricciones, enruta con FreeRouting, vierte y cose planos de cobre, y ejecuta `kicad-cli` (`ERC`, `DRC --severity-all --schematic-parity`) y `visual_inference.py`.

```mermaid
flowchart TD
    subgraph Client_Plane ["Plano Interactivo (Web Studio / CLI / FastMCP)"]
        USER["Usuario: Prompt Libre, Chat Co-Design o Drag & Drop 2D"]
        STREAM["Canal Tiempo Real SSE / WebSocket (Eventos de Paso, Findings, Patches, Vistas 2D/3D/SCH/BOM)"]
    end

    subgraph Memory_Plane ["Memoria Externa SSOT (DesignWorkspace en Disco)"]
        WS["workspace.json: Spec + BusContract + CircuitGraph (Typed Nets) + LayoutConstraints + OpenFindings + Checkpoints"]
        VIEW["Projector: Vista Compacta <= 2k tok (Resumen por Bloque + Findings Activos + Locks de Usuario)"]
    end

    subgraph Control_Plane ["Plano de Control Agentico (qwen3.8-32k, num_ctx=32768 fijo, think=low)"]
        SUP["AutonomousSupervisor: Planificacion DAG, Descubrimiento de Piezas, Autoevaluacion y Toma de Decisiones"]
    end

    subgraph Discovery_Tools ["Catalogo Universal On-Premise (0 VRAM LLM)"]
        K_IDX["Indice KiCad 10 Completo: 222 .kicad_sym (~20k simbolos) + 15,439 .kicad_mod + Custom.pretty"]
        SC_DB["ComponentDB + Mouser / JLCPCB / PCBWay + RAG TF-IDF / Reglas IPC-2221 + Experiences"]
    end

    subgraph Execution_Plane ["Plano de Ejecucion Atomica (think=false, format=json_schema, sin historial)"]
        W_SYNTH["SubcircuitSynthesisWorker (1 bloque funcional con fichas KiCad reales)"]
        W_PATCH["SurgicalMicroPatchWorker (Emite PatchList: ADD/REMOVE/SET_PIN/SET_FP/SET_VALUE)"]
        W_LAYOUT["LayoutConstraintWorker (Emite anclajes: edge, near, keepout, orientation, board_size)"]
    end

    subgraph Deterministic_Kernel ["Kernel Determinista y Puertas de Calidad (PulseLabEngine - 0 tokens LLM)"]
        APPLY["Transactional Patch Applier & Snapshot Manager (Respeta user_placed y locked_nets)"]
        G_ELEC["Gates G1-G3: Pin<->Pad Fisico + Grafo Topologico + Corpus YAML (skills/) + KiCad 10 ERC"]
        G_PHYS["Gates G4-G6: Placement con Anclajes + FreeRouting DSN/SES + Zonas/Stitching + KiCad 10 DRC Strict + Radar VIS-001..009"]
        LEARN["Immunized Experience Bridge (Promueve a experiences/ SOLO si DRC=0, ERC=0, Paridad=100%)"]
    end

    USER <--> STREAM
    STREAM <--> SUP
    WS --> VIEW --> SUP
    SUP <-->|"search_symbols / match_footprints / inspect_pins"| K_IDX
    SUP <-->|"search_supply_chain / query_rules"| SC_DB
    SUP -->|"Tarea atomica aislada"| W_SYNTH
    SUP -->|"Findings priorizados"| W_PATCH
    SUP -->|"Colisiones / Violaciones VIS-DRC"| W_LAYOUT
    W_SYNTH --> APPLY
    W_PATCH --> APPLY
    W_LAYOUT --> APPLY
    APPLY --> WS
    WS --> G_ELEC -->|"Pass G1-G3"| G_PHYS
    G_ELEC -->|"Findings estructurados"| WS
    G_PHYS -->|"Findings DRC/VIS"| WS
    G_PHYS -->|"Pass G4-G6"| STREAM
    G_PHYS -->|"Pass Total"| LEARN
```

---

## 3. Esquema Maestro del Procedimiento de Automatización End-to-End

Este diagrama consolida el flujo completo paso a paso para **cualquier** petición (desde *"Fuente buck 24V a 5V 3A con protección de inversión"* hasta *"Controladora CAN + STM32G4 + driver brushless trifásico"* o una edición interactiva sobre un diseño abierto):

```mermaid
flowchart TD
    START(["Inicio: Prompt Nuevo o Edicion en Chat / Canvas 2D"]) --> MODE{"Modo de Entrada?"}

    MODE -->|"Nuevo Diseno"| G0["Fase 0 / Gate G0: Analisis de Intencion, Restricciones Electricas/Mecanicas y Clarificacion"]
    G0 -->|"Ambiguedad bloqueante"| ASK["Preguntar al Usuario en Chat Web (max 2-3 preguntas clave)"]
    ASK --> G0
    G0 -->|"Requisitos claros"| DISC["Fase 1: Descubrimiento en Indice KiCad 10 (222 .kicad_sym + 15,439 .kicad_mod) y Supply Chain"]

    MODE -->|"Edicion Incremental (Chat Patch o Drag 2D)"| DELTA["Cargar DesignWorkspace Activo + Bloquear user_placed / locked_nets"]
    DELTA --> DISC

    DISC --> G1{"Gate G1: Resolucion Fisica Simbolo + Footprint + Mapa Pin<->Pad 100%?"}
    G1 -->|"Falta footprint o pin invalido"| ALT_FP["Buscar candidato compatible por ki_fp_filters + conteo exacto de pads o sintesis parametrico THT/SMD"]
    ALT_FP --> G1

    G1 -->|"OK"| DAG["Fase 2: Supervisor Compila Contrato de Buses Compartidos y DAG de Bloques Funcionales (<= 8-10 piezas/bloque)"]
    DAG --> SYNTH["Ejecutar SubcircuitSynthesisWorker por cada Bloque Pendiente (Sin Estado, format=json_schema)"]
    SYNTH --> MERGE["Fusion Transaccional en CircuitGraph (Objetos Net Tipados + Normalizacion de Rieles Power/GND)"]

    MERGE --> G2{"Gate G2: Topologia Universal + Corpus Declarativo EE (skills/*.yaml)?"}
    G2 -->|"Findings Critical/Error"| FIX_E["Auto-Fix Determinista (si confianza=1.0) o SurgicalMicroPatchWorker (SET_PIN / ADD_COMP / SET_VAL)"]
    FIX_E --> MERGE

    G2 -->|"OK"| SCH["Fase 3: Compilacion Esquematica KiCad 10 Nativa (Islands A4 + Simbolos Reales + PWR_FLAG + no_connect)"]
    SCH --> G3{"Gate G3: kicad-cli sch erc == 0 Errors?"}
    G3 -->|"Errores ERC"| FIX_ERC["Traducir JSON ERC a Findings -> MicroPatch o Ajuste de Atributos de Pin"]
    FIX_ERC --> MERGE

    G3 -->|"OK"| PLACE["Fase 4: AutoPlacement Jerarquico + Fuerza con Anclajes (Conectores Borde, Antenas Keepout, Desacoplo <=5mm)"]
    PLACE --> G4{"Gate G4: 0 Colisiones Courtyard + R001..R014 == 0 + Radar Pre-Ruteo VIS-001..006?"}
    G4 -->|"Colision o saturacion >65% area"| FIX_PL["LayoutConstraintWorker (rotar, mover anclaje) o Incrementar Tamano Placa (+10..15% si no es fijo)"]
    FIX_PL --> PLACE

    G4 -->|"OK"| ROUTE["Fase 5: Exportar board.kicad_pro Estricto + DSN -> FreeRouting CLI -> Importar SES -> Copper Pour Dinamico + Via Stitching"]
    ROUTE --> G5{"Gate G5: 0 Unrouted + kicad-cli pcb drc --severity-all --schematic-parity == 0 Errors?"}
    G5 -->|"Unrouted o DRC > 0"| TRIAGE_DRC{"Causa Raiz DRC?"}
    TRIAGE_DRC -->|"Isla cobre / starved thermal"| STITCH["Cosido Automatico de Sub-Isla GND/PWR o Ajuste Thermal/Solid Pad"] --> ROUTE
    TRIAGE_DRC -->|"Congestion / clearance / courtyard"| FIX_PL
    TRIAGE_DRC -->|"Discrepancia paridad SCH<->PCB"| SCH

    G5 -->|"OK"| G6["Fase 6 / Gate G6: Radar Visual Final VIS-001..009 + BOM Pricing (Mouser/JLCPCB/PCBWay) + Gerbers/CPL/3D"]
    G6 --> SYNC_UI(["Publicar Estado Final a Web Studio + Promover DesignExperience Inmunizada a RAG"])
```

---

## 4. Descubrimiento Universal de Componentes y Emparejamiento Físico Pin↔Pad

Para eliminar cualquier dependencia de diccionarios manuales como `PINOUT_CARDS`, toda pieza solicitada por el usuario pasa por un pipeline de resolución determinista sobre las **222 librerías de símbolos** y los **15,439 footprints** locales:

```mermaid
flowchart LR
    Q["Consulta del Agente: ej. 'INA219', 'STM32G431KB', 'Buck 5V 3A', 'Conector JST-PH 2P'"] --> S1["1. Busqueda Hibrida Simbolos (FTS5 Exacto + Keywords + Descripcion sobre 222 .kicad_sym)"]
    S1 --> CAND_S["Top-5 Simbolos Candidatos (lib_id, pin_count, footprint_default, ki_fp_filters)"]

    CAND_S --> S2{"2. Tiene footprint_default valido en disco?"}
    S2 -->|"Si (ej. Package_TO_SOT_SMD:SOT-23-8)"| PARSE_FP["Cargar .kicad_mod con KiCadFootprintParser"]
    S2 -->|"No (simbolo generico)"| FILT["Filtrar Indice de 15,439 .kicad_mod por ki_fp_filters + Conteo/Numeracion de Pads + Preferencia SMD/THT"]
    FILT --> PARSE_FP

    PARSE_FP --> XCHECK{"3. Verificacion Cruzada Pin<->Pad"}
    XCHECK -->|"Todo pin electrico del simbolo existe en pads del .kicad_mod (incl. EPAD)"| CARD["Emitir PartCard Verificada al Worker (Simbolo, Footprint, Courtyard WxH, Mapa Exacto Pin->Nombre->TipoElectrico)"]
    XCHECK -->|"Mismatch de numeracion (ej. A/K vs 1/2 o Tab)"| REMAP["Normalizador de Pines (Mapeo canonico KiCad o seleccion del siguiente .kicad_mod compatible)"]
    REMAP --> XCHECK

    CARD --> SC["4. Enriquecimiento Opcional Supply Chain (ComponentDB / Mouser / JLCPCB / PCBWay)"]
```

### Reglas Inquebrantables de Resolución de Piezas (`FootprintRegistry`)
1. **Prohibición de pines inventados:** Ningún worker puede conectar un pin que no figure en `PartCard.pins`.
2. **Prefijo semántico anti-colisión:** En `PartCard`, la función del pin se etiqueta como `role/pin_name` (`power_in:VDD`, `ground:VSS`, `bidirectional:SDA`) separada de las redes del proyecto (`PWR_3V3`, `PWR_GND`, `I2C1_SDA`), evitando que el modelo 9B copie `"GND"` o `"VCC"` como nombres literales de red.
3. **Extracción real de geometría (`CourtyardBox`):** El tamaño físico `(width_mm, height_mm, courtyard_bbox, pad_bboxes)` se extrae directamente del `.kicad_mod` elegido (y se cachea en `footprints_index.sqlite`), de modo que `AutoPlacementEngine` y `VisualInferenceEngine` conocen las dimensiones exactas de los **15,439** encapsulados sin tablas manuales.

---

## 5. Metodología de Autoevaluación, Rúbrica Cuantitativa y Toma de Decisiones

### 5.1 Vector de Estado de Calidad ($\mathbf{S}$)

Tras cada mutación del `DesignWorkspace`, el kernel calcula de forma determinista (`0` tokens LLM) el vector de evaluación:

$$\mathbf{S} = \bigl(C_{\text{lib}},\; E_{\text{topo}},\; E_{\text{corpus}}^{\text{crit}},\; E_{\text{erc}},\; E_{\text{place}},\; U_{\text{route}},\; E_{\text{drc}},\; P_{\text{parity}},\; V_{\text{score}}\bigr)$$

donde:
- $C_{\text{lib}} \in [0, 1]$: Fracción de componentes con símbolo `.kicad_sym`, footprint `.kicad_mod` en disco y `100%` de correspondencia física Pin↔Pad.
- $E_{\text{topo}} \in \mathbb{N}$: Errores topológicos universales (nets de 1 solo pin, cortos riel↔GND, IC sin alimentación/masa, refs duplicadas `R001..R012`).
- $E_{\text{corpus}}^{\text{crit}} \in \mathbb{N}$: Hallazgos `severity == "critical"` del motor declarativo `core/corpus_evaluator.py` (`skills/*.yaml`).
- $E_{\text{erc}} \in \mathbb{N}$: Errores severidad `error` devueltos por `kicad-cli sch erc`.
- $E_{\text{place}} \in \mathbb{N}$: Colisiones de courtyard OBB/AABB (`VIS-001`) + desbordes de contorno (`VIS-002/003`).
- $U_{\text{route}} \in \mathbb{N}$: Redes/pads sin enrutar (`unconnected_items`) tras FreeRouting + relleno de zonas.
- $E_{\text{drc}} \in \mathbb{N}$: Violaciones `error` en `kicad-cli pcb drc --severity-all --schematic-parity` (`Ignored checks: None`).
- $P_{\text{parity}} \in \{0, 1\}$: Coincidencia exacta `1:1` de referencias, footprints y netlist entre `.kicad_sch` y `.kicad_pcb`.
- $V_{\text{score}} \in [0, 100]$: Puntuación global del radar DFM de 5 ejes (`core/visual_inference.py`).

Función escalar de coste (para comprobar **progreso monótono** entre iteraciones y detectar bucles u oscilaciones):

$$J(\mathbf{S}) = 1000\,(1 - C_{\text{lib}}) + 100\,E_{\text{topo}} + 80\,E_{\text{corpus}}^{\text{crit}} + 60\,E_{\text{erc}} + 50\,E_{\text{place}} + 40\,U_{\text{route}} + 30\,E_{\text{drc}} + 100\,(1 - P_{\text{parity}}) + \max(0,\, 90 - V_{\text{score}})$$

Un diseño alcanza **Convergencia de Producción** si y solo si:

$$C_{\text{lib}} = 1 \;\land\; E_{\text{topo}} = 0 \;\land\; E_{\text{corpus}}^{\text{crit}} = 0 \;\land\; E_{\text{erc}} = 0 \;\land\; E_{\text{place}} = 0 \;\land\; U_{\text{route}} = 0 \;\land\; E_{\text{drc}} = 0 \;\land\; P_{\text{parity}} = 1 \;\land\; V_{\text{score}} \ge 85.0$$

### 5.2 Máquina de Estados de Toma de Decisiones del Supervisor

```mermaid
stateDiagram-v2
    [*] --> EvaluateState: Mutacion aplicada / Checkpoint creado

    EvaluateState --> AdvanceGate: Coste de la Gate actual == 0
    EvaluateState --> AutoFixDeterministic: Finding tiene suggested_fix determinista (confidence == 1.0)
    EvaluateState --> DispatchMicroPatch: Error electrico / pin / ERC / corpus (intentos_gate <= 3 y J disminuye)
    EvaluateState --> AdjustPlacementOrResize: Colision courtyard, unrouted > 0 o DRC clearance (intentos_layout <= 3)
    EvaluateState --> RollbackCheckpoint: J(S_t) > J(S_{t-1}) o hash de estado repetido (oscilacion detectada)
    EvaluateState --> EscalateOrAskUser: Presupuesto de reintentos agotado o conflicto con restriccion fija del usuario

    AutoFixDeterministic --> EvaluateState: Patch aplicado en <5ms
    DispatchMicroPatch --> EvaluateState: Micro-patch JSON (<=200 tok) aplicado
    AdjustPlacementOrResize --> EvaluateState: Re-place + FreeRouting + DRC
    RollbackCheckpoint --> DispatchMicroPatch: Restaurar mejor snapshot + cambiar estrategia (ej. otro footprint o pin GPIO alternativo)

    AdvanceGate --> ProductionReady: Gate == G6 superada
    AdvanceGate --> EvaluateState: Avanzar a Gate G_{k+1}

    EscalateOrAskUser --> [*]: Reportar diagnostico exacto + opciones 1-click en Web UI
    ProductionReady --> [*]: Exportar paquete + Promover DesignExperience si 0/0/0
```

### 5.3 Matriz Normativa de Decisión (Cuándo Avanzar, Iterar, Revertir o Preguntar)

| Situación Observada en $\mathbf{S}$ | Acción Obligatoria del Supervisor | Presupuesto Máx. | Regla Anti-Degradación / Invariante |
| :--- | :--- | :---: | :--- |
| **Ambigüedad crítica inicial** (ej. usuario pide *"controlador de motor"* sin especificar DC/BLDC/Stepper o rango de tensión) | `ASK_USER`: Formular máx. 2–3 preguntas concisas con opciones por defecto recomendadas (o asumir defaults explícitos si el usuario pidió generación directa). | `1` turno | No bloquear por detalles menores (ej. elegir `0603`/`0805` automáticamente). |
| **Finding determinista con `confidence == 1.0`** (ej. alias `"GND" -> "PWR_GND"`, falta `PWR_FLAG`, pin libre sin `no_connect`, swap `width/height` evidente) | `APPLY_DETERMINISTIC_AUTOFIX`: Aplicar en Python sin invocar al LLM. | Instantáneo (`0` tok) | Registrar el autofix en el log del workspace para trazabilidad. |
| **Fallo eléctrico o topológico (`G1..G3`)** (falta pull-up I2C, falta C desacoplo 100nF, pin IC erróneo, LED sin resistencia) | `DISPATCH_ATOMIC_MICROPATCH`: Enviar al `SurgicalMicroPatchWorker` **solo** los componentes implicados + los `Findings` ordenados por prioridad (`ee_fundamentals → schematic → component_library`). | `3` ciclos por Gate | **Prohibido reescribir el circuito completo.** Solo operaciones `ADD_COMPONENT`, `REMOVE_COMPONENT`, `REWIRING_PIN`, `CHANGE_VALUE`, `SET_FOOTPRINT`. |
| **Colisión de courtyards (`E_{\text{place}} > 0`) o congestión de ruteo (`U_{\text{route}} > 0`)** | 1º `ADJUST_LAYOUT_CONSTRAINTS` (rotar 90°/180°, separar islas). 2º Si $\sum A_{\text{courtyard}} / A_{\text{board}} > 0.55$ y el tamaño de placa **no** fue bloqueado por el usuario, `RESIZE_BOARD_ENVELOPE` ($+15\%$ ancho/alto) y re-ejecutar placement + FreeRouting. | `3` ciclos | **Invariante humano:** Jamás mover ni rotar un componente con `user_placed == True` o `fixed == True`. Mover los vecinos libres. |
| **DRC `isolated_copper` o `starved_thermal` post-ruteo (`G5`)** | Ejecutar pase determinista de **cosido de sub-islas (`stitch_isolated_bays`)** o promoción selectiva de pad GND a conexión sólida/vía cercana; rellenar zonas con `pcbnew.ZONE_FILLER`. | `2` pases | Mantener `island_removal_mode = 1` y margen de zona a `Edge.Cuts >= 0.50 mm`. |
| **Empeoramiento del coste $J(\mathbf{S}_t) > J(\mathbf{S}_{t-1})$ o estado repetido (`SHA-256` del netlist/layout ya visto)** | `ROLLBACK_TO_CHECKPOINT`: Revertir inmediatamente al snapshot de menor $J(\mathbf{S})$ y marcar el intento fallido en `attempted_fixes` para que el Supervisor pruebe una alternativa ortogonal (p.ej. reasignar a otro GPIO libre o cambiar encapsulado). | Inmediato | Impide la deriva destructiva y la *inercia de copia* observadas en modelos 9B. |
| **Agotamiento de presupuesto en una Gate sin converger a 0** | `REPORT_WITH_ACTIONABLE_PATCHES`: Entregar el mejor estado alcanzado (`argmin J`), mostrar los `Findings` residuales exactos en el `DRCReportModal` / `AIChatDrawer` y ofrecer tarjetas 1-click o pedir decisión al ingeniero. | Cierre limpio | **Nunca** guardar ni promover a `knowledge/experiences/` un diseño con $J > 0$ o `DRC/ERC > 0` (Inmunización RAG). |

---

## 6. Checklists Maestras de Verificación por Puerta (`G0` a `G6`)

Todo diseño —sea generado desde cero o editado interactivamente en la WebApp— debe superar secuencialmente estas 7 listas de comprobación:

### Checklist `G0` — Especificación, Intención y Contrato de Diseño
- [ ] **G0.1 Dominio de alimentación definido:** Fuente(s) de entrada (USB-C 5V, LiPo 1S, DC Barrel/Terminal 12–24V, bus externo) y riel(es) regulados (`3.3V`, `5V`, `1.8V`, `VMOT`) identificados con corriente estimada.
- [ ] **G0.2 Restricciones mecánicas registradas:** Dimensiones `[width_mm, height_mm]` marcadas como `fixed_by_user: true` (si el usuario dio medidas o es un shield/addon con conector fijo) o `auto_scalable: true`.
- [ ] **G0.3 Interfaces y periféricos inventariados:** Buses (`I2C`, `SPI`, `UART`, `USB D+/D-`, `CAN`, `PWM`, `ADC`, `SWD/JTAG`) listados en `shared_bus_nets` con convención de nombres canónica (`PWR_*`, `I2C_*`, `SPI_*`, `USB_*`).
- [ ] **G0.4 Partición DAG atómica:** Diseño dividido en bloques funcionales de `<= 8–10` componentes por bloque para garantizar `< 15%` de ocupación de contexto en cada worker.

### Checklist `G1` — Resolución Física de Biblioteca KiCad 10 (`Symbol ↔ Footprint ↔ Pads`)
- [ ] **G1.1 Existencia de símbolo real:** Todo `symbol` (`Lib:Name`) existe en las 222 librerías `.kicad_sym` locales o en la librería estricta del proyecto.
- [ ] **G1.2 Existencia de footprint real:** Todo `footprint` (`Lib:Name`) existe como `.kicad_mod` real entre los `15,439` footprints de KiCad 10 o en `Custom.pretty` local.
- [ ] **G1.3 Correspondencia física `100%` Pin↔Pad:** Todo número de pin conectado en `component.pins` existe en `footprint.pads` (incluyendo pads alfanuméricos `A1..B12`, `SH`, `EP`/`41`).
- [ ] **G1.4 Cobertura explícita de pines de IC/MCU:** Ningún pin de alimentación (`power_in`) o masa (`ground`) del símbolo ha quedado sin asignar; los pines funcionales no usados están explícitamente marcados como `NC` (no omitidos por truncamiento).

### Checklist `G2` — Integridad Topológica y Corpus Declarativo EE (`skills/`)
- [ ] **G2.1 Sin redes muertas (`R003`):** `0` redes con un único pin conectado (salvo pines marcados explícitamente `NC`).
- [ ] **G2.2 Sin cortocircuitos de pasivos o rieles (`R006`):** Ningún componente de 2 pines tiene ambos terminales en la misma red; ningún riel `PWR_*` está unido directamente a `PWR_GND`.
- [ ] **G2.3 Desacoplo por IC (`ee_fundamentals.decoupling.per_ic_100nf`):** Todo IC/MCU activo dispone de condensador cerámico de desacoplo (`100nF`) entre su pin `VCC/VDD` y `GND`, más condensador bulk (`10uF–22uF`) a la entrada/salida de cada regulador.
- [ ] **G2.4 Reset, Boot-Strap y Pines Reservados (`schematic.power_on_reset`, `boot_strap_pins`):** Pines `EN/NRST` con pull-up + filtro RC según familia MCU; pines de strapping sin cargas que impidan el arranque; pines internos reservados (ej. `GPIO35..37` en ESP32-S3 Octal PSRAM) libres (`NC`).
- [ ] **G2.5 Buses y periféricos (`i2c_bus_pullups` y reglas de interfaz):** Líneas `SDA`/`SCL` con resistencias pull-up a `VCC` (nunca a `GND`); conectores USB-C UFP con **dos** resistencias independientes de `5.1k` a `GND` en `CC1` y `CC2`; `UART TX ↔ RX` cruzados correctamente; cada LED con resistencia limitadora en serie y polaridad `Ánodo → Señal/VCC`, `Cátodo → GND`.

### Checklist `G3` — Compilación Esquemática KiCad 10 y `ERC`
- [ ] **G3.1 Formato nativo KiCad 10:** Cabecera `(version 20241228)`, valores humanos formateados (`10k`, `100nF`, `AMS1117-3.3`, nunca `0.0` ni `1e-07`), disposición espacial agrupada por islas en A4/A3.
- [ ] **G3.2 Sincronía de elementos mecánicos:** `H1..H4` y `LOGO*` se emiten en `.kicad_sch` **única y exclusivamente** si están instanciados en el `.kicad_pcb` (`0` símbolos fantasma).
- [ ] **G3.3 Directivas ERC limpias:** Símbolos `PWR_FLAG` inyectados en rieles alimentados por conectores pasivos/diodos OR-ing; directivas `(no_connect (at X Y))` colocadas exactamente sobre cada pin `NC`.
- [ ] **G3.4 Verificación CLI oficial:** `kicad-cli sch erc --severity-all --format json` devuelve **`0` errores**.

### Checklist `G4` — Posicionamiento 2D, Courtyards, Térmica y Pre-Routing (`R001..R014` + `VIS-001..006`)
- [ ] **G4.1 Cero solapamientos (`VIS-001`):** `0` intersecciones entre cajas OBB/AABB de courtyards IPC-7351B (`F.CrtYd` / `B.CrtYd`), incluyendo taladros de montaje `M2.5`/`M3`.
- [ ] **G4.2 Conectores y módulos RF en perímetro (`VIS-002`, `VIS-003`, `VIS-006`):** Conectores exteriores (USB-C, RJ45, JST, headers de acoplamiento) orientados hacia el borde correspondiente; antenas PCB/SMA en borde con zona `keepout` libre de cobre en `F.Cu` y `B.Cu`.
- [ ] **G4.3 Proximidad de desacoplo y cristal (`VIS-004`):** Condensadores de `100nF` situados a distancia Manhattan `<= 6.0 mm` de los pines de alimentación de su IC; cristales osciladores junto a los pines `XTAL`.
- [ ] **G4.4 Auditoría estructural `kicad_audit.py`:** Reglas `R001..R012` y `R014` con **`0` errores**; pads térmicos EPAD con matriz de vías térmicas (`core/thermal_engine.py`).
- [ ] **G4.5 Preservación de edición humana:** Todo componente con `user_placed == True` conserva intactas sus coordenadas `[x, y]` y `rotation`.

### Checklist `G5` — Enrutamiento, Planos de Cobre, Cosido y `DRC` Estricto + Paridad
- [ ] **G5.1 Reglas de proyecto emparejadas:** `board.kicad_pro` generado antes de exportar Specctra DSN con clases de red (`Default` señal `0.20–0.25 mm`, `Power` `>= 0.50 mm`, `USB_Diff` `90 Ohm`) y **`Ignored checks: None`** (todas las reglas críticas en nivel `"error"`).
- [ ] **G5.2 Congelación local de huellas:** Copia normalizada de footprints personalizados guardada en `${KIPRJMOD}/Custom.pretty` + `fp-lib-table` para `0` avisos `lib_footprint_mismatch`.
- [ ] **G5.3 Ruteo 100% completado (`VIS-007`):** FreeRouting DSN → SES importado con `0` redes pendientes (`unconnected_items == 0`) y `0` vías colgantes (`via_dangling`).
- [ ] **G5.4 Vertido dinámico y cosido de masa (`VIS-005`, `VIS-009`):** Zonas `PWR_GND` en `F.Cu` y `B.Cu` con margen `>= 0.50 mm` a `Edge.Cuts`, sin `filled_polygon` estáticos crudos, rellenadas con `pcbnew.ZONE_FILLER`, `island_removal_mode = 1` y vías de cosido en bahías seccionadas.
- [ ] **G5.5 Puerta final KiCad 10 CLI:** `kicad-cli pcb drc --severity-all --schematic-parity --format json` devuelve **`0` violaciones DRC, `0` pads sin conectar y `0` discrepancias de paridad `SCH ↔ PCB`**.

### Checklist `G6` — DFM, Cadena de Suministro y Paquete de Fabricación
- [ ] **G6.1 Serigrafía y legibilidad:** Textos `F.SilkS`/`B.SilkS` con altura `>= 0.80 mm`, grosor `>= 0.15 mm`, dentro de `Edge.Cuts` y sin pisar pads de soldadura descubiertos.
- [ ] **G6.2 Radar Visual DFM:** `visual_score >= 85%` en los 5 ejes (`clearance`, `signal_integrity`, `thermal`, `rf_compliance`, `ergonomics`).
- [ ] **G6.3 Honestidad de BOM y Stock (`schema v2`):** BOM enriquecida con `MPN` real, footprint verificado y estado/precio honesto (`data_source` explícito) en Mouser, JLCPCB/LCSC y PCBWay.
- [ ] **G6.4 Paquete CAM completo:** Gerbers RS-274X (9 capas), Excellon Drills, `bom.csv`, `cpl.csv` (rotaciones normalizadas `0..360°`), vistas SVG 2D y renders PNG/3D WebGL sincronizados.

---

## 7. Protocolo Interactivo en Tiempo Real con la WebApp (`webapp/` ↔ `app/main.py`)

Para que la interfaz web funcione de forma fluida con el modelo local sin bloqueos HTTP ni pérdida de estado entre el chat, el visor 2D/3D y el editor de BOM:

```mermaid
sequenceDiagram
    participant U as Usuario (Web Studio)
    participant UI as App.tsx + AIChatDrawer + PCBViewer2D
    participant API as FastAPI (/api/v1/agent/stream & /workspace)
    participant SUP as AutonomousSupervisor (qwen3.8-32k)
    participant KER as PulseLabEngine + KiCad 10 + FreeRouting

    U->>UI: Escribe prompt o cambio en Chat ("Disena nodo LoRa SX1262 + RP2040 + LiPo USB-C")
    UI->>API: POST /api/v1/agent/stream (SSE / WebSocket)
    API-->>UI: event: STEP_START (G0: Analizando requisitos...)
    API->>SUP: Proyeccion compacta DesignWorkspace
    SUP->>KER: search_symbols("RP2040", "SX1262", "MCP73831") + match_footprints()
    KER-->>SUP: PartCards verificadas (15,439 .kicad_mod)
    API-->>UI: event: LIBRARY_RESOLVED (14 piezas con footprints KiCad 10 reales)

    loop Por cada Bloque del DAG (Power, MCU, RF, Conectores)
        SUP->>SUP: SubcircuitSynthesisWorker (format=json_schema, think=false)
        SUP->>KER: Aplicar bloque + Gate G1/G2 (corpus_evaluator)
        API-->>UI: event: SUBSYSTEM_READY (Actualiza SchematicViewer y BOM parcial en vivo)
    end

    SUP->>KER: Compilar SCH (Gate G3 ERC) + AutoPlacement (Gate G4 VIS)
    API-->>UI: event: LAYOUT_PREVIEW (Renderiza PCBViewer2D y PCBViewer3D preliminar)
    SUP->>KER: FreeRouting DSN->SES + Zonas + Stitching + KiCad DRC Strict (Gate G5)

    alt Si DRC o ERC detecta Finding
        KER-->>SUP: Finding estructurado (ej. clearance o pull-up)
        API-->>UI: event: SELF_HEALING ("Corrigiendo Finding R003 / DRC clearance...")
        SUP->>KER: Aplicar MicroPatch o LayoutConstraint -> Re-verificar
    end

    KER-->>API: Convergencia 0 DRC / 0 ERC / 100% Paridad + Vectores 2D/3D + BOM
    API-->>UI: event: RUN_COMPLETE (Confetti + Badge 0 DRC + Gerbers listos)

    U->>UI: Arrastra conector USB-C en PCBViewer2D (user_placed = true)
    UI->>API: POST /api/v1/update-component-position
    API->>KER: Bloquear J1 + Re-colocar vecinos si hay colision + Re-rutar FreeRouting + DRC
    API-->>UI: Layout 2D/3D re-enrutado respetando posicion exacta del usuario
```
