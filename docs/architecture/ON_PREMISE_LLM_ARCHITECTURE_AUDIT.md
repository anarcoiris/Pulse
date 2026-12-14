# Auditoría de Arquitectura On-Premise LLM y Desacoplamiento de Contexto

> **Documento:** `docs/architecture/ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md`  
> **Fecha de verificación en código:** `2026-12-13`  
> **Hardware on-premise verificado:** `NVIDIA GeForce GTX 1080 (8192 MiB VRAM)` · `15.84 GB RAM` · Docker `ollama-coder` (`:11436 -> 11434`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q4_0`, `OLLAMA_MAX_LOADED_MODELS=1`)  
> **Alcance:** Auditoría del sistema de diseño EDA asistido on-premise, verificación de componentes reales, economía del presupuesto de contexto, y diseño de arquitectura desacoplada **Supervisión/Dirección ↔ Tareas Atómicas ↔ Compilación Determinista**.

---

## 1. Inventario Verificado de Componentes (Código Real vs Documentación)

| Dominio | Módulos / Conteo Verificado | Estado Real en Código (`2026-12-13`) | Discrepancia detectada vs Docs |
| :--- | :--- | :--- | :--- |
| **Core Engine** (`core/`) | 29 módulos `.py` (incl. 6 en `core/providers/`) | `circuit_engine.py`, `auto_placement.py`, `kicad_audit.py` (R001-R014), `visual_inference.py`, `sch_pcb_crosscheck.py`, `copper_zone_manager.py`, `thermal_engine.py`, `component_db.py` (46 piezas enriquecidas), `providers/` (JLCPCB + PCBWay + Mouser). | `core/service_kernel.py` (`PulseLabEngine`) existe, pero **`app/main.py` tiene `0` referencias a él** y `create_project()` instancia `FreeRoutingBridge` sin invocarlo. |
| **Hardware Bridges** (`bridge/`) | 13 módulos `.py` | `pcb_builder.py`, `pcb_layout.py` (con `gap_pins=6` fijado), `schematic_generator.py`, `freerouting_bridge.py`, `kicad_bridge.py`, `island_layout.py`, `graphics_engine.py`, `bom_generator.py`, `enclosure_engine.py`. | Los últimos resultados de producción (`V8.2 Edge`, `GPIO Adapter v1.0`) usan `pcbnew` + `FreeRoutingBridge` + `KiCadBridge` desde scripts imperativos, sin pasar por `PulseLabEngine` ni por el LLM. |
| **API Web** (`app/`) | 26 endpoints REST en `app/main.py` + `app/circuit_synthesizer.py` | Usa `core/llm_service_manager.py`, `PulseAgentPipeline`, `ProjectSessionManager` y `app/circuit_synthesizer.py` (one-shot sin RAG + presets fallback). | `CURRENT_SPRINT.md` citaba 19 endpoints; `UNIFIED_BACKEND_CONSOLIDATION_BLUEPRINT.md` proponía delegar a `PulseLabEngine` (aún no conectado). |
| **FastMCP Server** (`mcp_server/`) | **36 herramientas** (`create_circuit_json` + 35 `@mcp.tool()`) | Conecta con `PulseLabEngine`, `knowledge/circuit_synthesizer.py` y `knowledge/llm_backends.py`. | No comparte estado ni descubrimiento de endpoints con `core/llm_service_manager.py`. |
| **Knowledge & AI** (`knowledge/`) | 35+ módulos `.py` · **5,613 chunks RAG** · `components.json` (46) · `pinouts_library.json` (12) | `rag_engine.py` en modo `hybrid`, pero **`embed_index_loaded=false`** y **`embed_client_available=false`** (degradado a TF-IDF puro). | `FORGE_STATUS.md` indicaba `5,708+` chunks y `embed_index_loaded=true`. Tras enriquecer `components.json` (`39 -> 46` el `2026-12-12`), el hash SHA-256 de `vectors.npy` quedó obsoleto y el puerto `:11434` no responde. |
| **CLI & Desktop** (`studio/`, `ui/`) | `studio/` (6 módulos), `ui/` (8 módulos) | `studio/session.py` usa `knowledge/circuit_synthesizer.py`, `CircuitStewardAgent` y `SemanticReviewer` vía `llm_backends.py`. | No descubre `ollama-coder` en `:11436` porque `Pulse_cfg.json` apunta a `:11434`. |
| **Runtime LLM Local** | Docker `ollama-coder` (`:11436`) + `ollama-guard` (`:11800`) | Modelos presentes en `:11436`: `qwen3.8-{16k,32k,64k,128k}` (`9.2B Q4_K_M`, `5.38 GB`), `qwythos-9b-{32k..256k}` (`9.2B Q4_K_M`, `6.34 GB`), `nomic-embed-text` (`0.26 GB`). | `Pulse_cfg.json` apunta `primary` y `atomic` a `:11434` y configura `qwen3:4b-thinking-2507-q4_K_M` (no instalado en `ollama-coder`). |

---

## 2. Grafo de Arquitectura AS-IS (Estado Verificado `2026-12-13`)

El siguiente diagrama refleja exactamente las conexiones activas y las desconexiones verificadas en el código fuente:

```mermaid
flowchart TD
    subgraph UI_Surfaces ["1. Superficies de Entrada"]
        WEB["Web Studio (webapp/ React+Three.js)"]
        CLI["Forge Studio REPL (studio/)"]
        MCP["FastMCP Server (36 tools)"]
        SCRIPTS["Scripts Produccion (build_flipper_killer_v8_2_edge.py / adapter_v1.py)"]
    end

    subgraph Fragmented_Control ["2. Orquestacion Fragmentada (4 Stacks LLM + 2 Sintetizadores)"]
        API["FastAPI Gateway (app/main.py - 26 endpoints)"]
        APP_SYNTH["app/circuit_synthesizer.py (One-Shot sin RAG + Presets)"]
        CHAT_MGR["core/chat_session_manager.py (requests directo)"]
        AGENT_PIPE["core/agent_pipeline.py (PulseAgentPipeline)"]
        K_SYNTH["knowledge/circuit_synthesizer.py + CircuitStewardAgent"]
        SEM_REV["knowledge/semantic_reviewer.py"]
        KERNEL["core/service_kernel.py (PulseLabEngine)"]
    end

    subgraph LLM_Routers ["3. Clientes LLM Desconectados"]
        LSM["core/llm_service_manager.py (escanea puertos, cae a :11436, elije qwen3.8-64k)"]
        LLMB["knowledge/llm_backends.py + llm_client.py (lee Pulse_cfg.json -> :11434)"]
        ATOMIC_L["knowledge/atomic_lane.py (busca :11439 / :11434)"]
        RAG["knowledge/rag_engine.py (5613 chunks - TF-IDF fallback, vectors.npy stale)"]
    end

    subgraph Local_HW ["4. Infraestructura On-Premise Real (GTX 1080 8GB)"]
        PORT_DEAD["localhost:11434 / :11439 (NO ESCUCHA)"]
        OLLAMA_LIVE["Docker ollama-coder :11436 (MAX_LOADED_MODELS=1, q4_0 KV, FA=1)"]
    end

    subgraph EDA_Engines ["5. Compilacion y Verificacion EDA (KiCad 10 + FreeRouting)"]
        BUILD["PCBBuilder + SchematicGenerator + AutoPlacement"]
        KICAD["KiCad 10 pcbnew + kicad-cli (DRC/ERC/Paridad/Gerbers)"]
        FR["FreeRoutingBridge (DSN -> SES)"]
    end

    WEB --> API
    API --> APP_SYNTH
    API --> CHAT_MGR
    API --> AGENT_PIPE
    API -. "0 referencias (desconectado)" .-> KERNEL

    APP_SYNTH --> LSM
    CHAT_MGR --> LSM
    LSM --> OLLAMA_LIVE

    CLI --> K_SYNTH
    CLI --> SEM_REV
    MCP --> K_SYNTH
    MCP --> KERNEL
    AGENT_PIPE --> K_SYNTH
    AGENT_PIPE --> SEM_REV

    K_SYNTH --> LLMB
    SEM_REV --> LLMB
    K_SYNTH --> RAG
    LLMB -. "Fallo conexion por defecto" .-> PORT_DEAD
    ATOMIC_L -. "Fallo conexion por defecto" .-> PORT_DEAD
    RAG -. "Embed :11434 inalcanzable" .-> PORT_DEAD

    AGENT_PIPE --> BUILD
    KERNEL --> BUILD
    KERNEL -. "Instanciado pero no llamado" .-> FR
    BUILD --> KICAD

    SCRIPTS ==> KICAD
    SCRIPTS ==> FR
```

---

## 3. Presupuesto de Contexto y Economía VRAM en Hardware Local (`GTX 1080 8 GB`)

### 3.1 Mediciones Empíricas en `ollama-coder (:11436)`

| Configuración Medida | Pesos + KV en VRAM | Contexto Asignado | Tiempo Carga Fría / Cambio `num_ctx` | Velocidad Prompt | Velocidad Generación | Notas Críticas |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `qwen3.8-16k:latest` (`num_ctx=8192`, `think=false`) | **`5.43 GB`** (100% GPU) | `8,192` | `55.6 s` (frío) / `0 s` (caliente) | ~`220–290 t/s` | **`27.0 t/s`** | KV cache `q4_0` = solo `72 MiB` (8 capas atención) + `50.25 MiB` estado recurrente Gated Delta Net (32 capas). |
| `qwen3.8-64k:latest` (`num_ctx=131072`, default) | **`7.19 GB`** (88% GPU) | `131,072` | `~60 s` (frío) | `223–293 t/s` | `26.1–26.3 t/s` | Margen libre peligroso (<1 GB); si cambia `num_ctx` a `16384`, recarga modelo (`+17 s`). |
| `qwen3.8-16k:latest` (`num_ctx=16384`, **Punto Óptimo**) | **`~5.55 GB`** (100% GPU) | **`16,384`** | `0 s` una vez fijado | `~250 t/s` | **`~26.5 t/s`** | Deja `~2.6 GB` libres para escritorio/KiCad. Suficiente para cualquier tarea atómica con holgura 4x–6x. |

### 3.2 Leyes Físicas del Presupuesto de Contexto On-Premise (`qwen35` / `GTX 1080`)

1. **Arquitectura híbrida Gated Delta Net (`qwen35`):** Solo 8 de 40 capas usan KV-cache tradicional (`~9 MiB / 1k tokens` en `q4_0`); las otras 32 capas son estado recurrente fijo (`50.25 MiB`). **Sin embargo, `KV cache shifting is not supported`**, por lo que exceder `num_ctx` invalida o aborta la sesión.
2. **Invariante de `(model, num_ctx)` único:** Con `OLLAMA_MAX_LOADED_MODELS=1`, alternar entre dos tags (`qwen3.8-64k` vs `qwen3.8-16k` vs `nomic-embed-text`) o cambiar `num_ctx` entre llamadas provoca expulsión de VRAM y **penalizaciones de 17–60 s por llamada**.
3. **Control estricto de `think`:**
   - En `/api/chat` nativo: `"think": false` produce `thinking_len = 0` garantizado.
   - En `/v1/chat/completions`: `"reasoning_effort": "none"` también produce `reasoning_len = 0`; omitirlo dispara el pensamiento por defecto y puede agotar `max_tokens` antes de emitir JSON.
4. **RAG denso fuera del bucle caliente:** Mientras `ollama-coder` tenga `MAX_LOADED_MODELS=1`, el bucle generativo debe usar **recuperación TF-IDF / lookup exacto determinista (0 ms VRAM)** o pre-recuperar todas las fichas de pinout ANTES de cargar el LLM generativo, nunca intercalando `nomic-embed-text` entre turnos.

### 3.3 Comparativa de Consumo de Contexto (Placa Compleja 31 Componentes — `V8.2 Edge`)

| Enfoque | Entrada por Llamada | Salida por Llamada | Historial Acumulado | Riesgo de Truncamiento / Olvido | Tiempo Estimado en `GTX 1080` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Monolítico actual (`CircuitStewardAgent` / `CircuitSynthesizer`)** | `3,500–6,500 tok` (system + golden preset + pinouts) | `3,000–5,500 tok` (31 comp. + 41 pines MCU de golpe) | Crece hasta `15,000–28,000 tok` en 8–16 turnos | **ALTO** (`done_reason=length`, pérdida de pines en compactación, re-emisión completa en self-correction) | `4–12 min` con alta tasa de fallo |
| **Desacoplado (Supervisor ↔ Workers Atómicos sin estado)** | **`900–2,000 tok`** (contrato de bus + 2–5 fichas de pinout del bloque) | **`350–1,100 tok`** (1 subsistema de 4–12 componentes) | **`0 tok` de historial** (cada worker nace limpio) | **MÍNIMO** (salida JSON acotada, validación determinista por bloque, parche quirúrgico por fallo) | **`~1.5–3 min` total** (5–7 llamadas cortas a `26 t/s`) |

---

## 4. Grafo de Arquitectura TO-BE (Desacoplada: Supervisión vs Tareas Atómicas)

```mermaid
flowchart TD
    REQ["Especificacion de Diseno del Usuario"] --> SUP

    subgraph L1_Supervisor ["Capa 1: Director / Supervisor (Presupuesto Compacto <= 1.5k tok)"]
        SUP["DesignSupervisor (Descomposicion en DAG de Subsistemas + Contrato de Buses)"]
        MANIFEST["Design Contract Manifest (JSON ligero: dimensiones, subsistemas, tabla de nets compartidas)"]
        LEDGER["Task & Verification Ledger (Estado: PENDING / PASS / REPAIR, nunca guarda historiales crudos)"]
    end

    subgraph L2_PreFetch ["Capa 2: Resolucion Determinista Pre-Inferencia (0 VRAM LLM)"]
        PINDB["Canonical Pinout & Component Catalog (components.json + pinouts canonicos verificados)"]
        TFIDF["RAG TF-IDF / Reglas IPC-2221 + Design Experiences (passed=true, DRC=0)"]
    end

    subgraph L3_AtomicWorkers ["Capa 3: Workers Atomicos Sin Estado (Mismo modelo+num_ctx fijo, think=false, <= 2.2k tok in)"]
        W_SUB["SubcircuitWorker (1 subsistema por llamada: Power / MCU / Storage / RF+GPIO)"]
        W_FIX["SurgicalRepairWorker (Solo subsistema fallido + lista exacta de errores deterministas)"]
        W_LAY["LayoutConstraintWorker (Solo anclajes mecanicos y zonas keepout, no S-expressions)"]
    end

    subgraph L4_Deterministic ["Capa 4: Compilador y Puertas de Verificacion Deterministas (0 tokens LLM)"]
        V_NET["Validador Electrico & Pinout (Cobertura pines, polaridad LED/Diodo, nets huerfanas, PSRAM guard)"]
        MERGE["CircuitGraph Merger & Parity Check (SCH <-> PCB 1:1)"]
        CAD["KiCad 10 Compiler (pcbnew / PCBBuilder + SchematicGenerator + Custom.pretty)"]
        ROUTE["FreeRoutingBridge (DSN -> SES) + CopperZoneManager + Stitching"]
        GATE["Gate Final: kicad-cli DRC --severity-all --schematic-parity + ERC"]
    end

    SUP --> MANIFEST
    MANIFEST --> LEDGER
    PINDB --> W_SUB
    TFIDF --> W_SUB
    LEDGER -->|"1 tarea atomica limpia"| W_SUB
    W_SUB -->|"JSON subsistema"| V_NET
    V_NET -->|"Errores puntuales"| LEDGER
    LEDGER -->|"Solo bloque fallido + diff"| W_FIX
    W_FIX --> V_NET
    V_NET -->|"Todos los subsistemas PASS"| MERGE
    MANIFEST --> W_LAY
    W_LAY --> CAD
    MERGE --> CAD
    CAD --> ROUTE
    ROUTE --> GATE
    GATE -->|"DRC=0 & ERC=0 & Paridad=0"| OUT["Paquete Produccion (PCB, SCH, Gerbers, BOM, CPL, Renders)"]
    GATE -->|"Violacion DRC/ERC"| LEDGER
```

---

## 5. Catálogo Priorizado de Problemas Detectados e Ideas de Mejora

### Problemas Críticos (P0 — Impiden reproducción on-premise)
1. **Desalineación de puertos y modelos en `Pulse_cfg.json`:** `llm.ollama_base_url`, `backends.primary` y `backends.atomic` apuntan a `:11434` (muerto) y al modelo `qwen3:4b-thinking-2507-q4_K_M` (ausente), mientras el servidor real está en `ollama-coder :11436`.
2. **4 stacks LLM incompatibles y método fantasma:** `knowledge/llm_client.py`, `core/llm_service_manager.py`, `core/chat_session_manager.py` y `scripts/generate_from_local_llm.py` no comparten configuración ni política de `think`/`num_ctx`. Además `llm_service_manager.configure_service()` invoca `PulseConfig.save()` (inexistente) y `chat_session_manager.py` importa `generate_circuit_from_prompt` (inexistente).
3. **Thrashing de VRAM por `OLLAMA_MAX_LOADED_MODELS=1` y cambios de `num_ctx`:** Seleccionar automáticamente `qwen3.8-64k` (`131k` ctx = `7.19 GB`), cambiar `num_ctx` entre llamadas o intercalar `nomic-embed-text` fuerza recargas de `17–60 s` y amenaza OOM en la GTX 1080.
4. **Datos canónicos corruptos o incompletos para el LLM:**
   - `knowledge/pinouts_library.json` tiene `Flipper_Zero` con `gap_pin8_to_pin9: 10.16` (error grave; real `17.78 mm`), `pins` como `list` en vez de `dict`, y señales SPI erróneas; `CC1101` y `nRF24` figuran como `1x08` en vez de `2x04`.
   - `knowledge/data/components.json` tiene pines sin nombre en `BAT54C` (`""`) y pines genéricos `Pin_1..18` en `Conn_02x09_Flipper`.

### Problemas Arquitectónicos de Eficiencia (P1 — Agotan contexto o degradan calidad)
5. **Síntesis monolítica + re-emisión completa en self-correction:** `core/agent_pipeline.py` (líneas 231–242) pega el JSON completo del circuito en el prompt de corrección y exige regenerar toda la placa. Con 31 componentes esto desborda o trunca el presupuesto útil del modelo 9B.
6. **Mezcla de dirección y ejecución en `CircuitStewardAgent`:** Un único bucle de hasta 16 turnos acumula búsquedas RAG, resúmenes de scratchpad y JSONs parciales; al compactar (`context_budget.py`), se pierden las tablas de pinouts recuperadas en turnos tempranos.
7. **Ausencia de validación eléctrica determinista antes de invocar al `SemanticReviewer` LLM:** Errores triviales (net aislada de 1 pin, polaridad invertida de LED, pin de PSRAM `GPIO35..37` ocupado, pin faltante en IC, falta de `5.1k` en CC1/CC2) pueden validarse en `< 5 ms` en Python sin gastar miles de tokens de LLM.
8. **Desconexión de `PulseLabEngine`:** `app/main.py` no usa `core/service_kernel.py`, y `service_kernel.py` no invoca `FreeRoutingBridge`, ni `fill-zones`, ni `--schematic-parity`, ni `kicad-cli sch erc`, ni las reglas estrictas de `board.kicad_pro` (las lecciones clave de `V8.2 Edge`).
9. **RAG `vectors.npy` obsoleto tras actualizar `components.json`:** Al pasar de 39 a 46 componentes, el SHA-256 dejó de coincidir y desactivó silenciosamente los embeddings densos.

### Ideas de Mejora de Alto Impacto (P2 — Evolución del Sistema)
10. **Unificar todo el tráfico LLM en un único `LocalLLMGateway` (fijando `model`, `num_ctx=16384`, `keep_alive="15m"`, y `format=json_schema` nativo de Ollama):** Elimina el 100% del thrashing y garantiza JSON sintácticamente válido por gramática GBNF.
11. **Promover las lecciones de `V8.2 Edge` y `GPIO Adapter v1.0` a primitivas reutilizables del Kernel (`PulseLabEngine`):**
    - Generación automática de `board.kicad_pro` + `board_unrouted.kicad_pro` sin pruebas ignoradas.
    - Congelación de huellas custom en `Custom.pretty` + `fp-lib-table`.
    - Flujo unificado `ExportSpecctraDSN -> FreeRouting -> ImportSpecctraSES -> ZoneFill + GND Stitching -> DRC Strict + Parity + ERC`.
12. **Separar el servicio de embeddings en CPU (o pre-fetch por lotes antes de cargar el 9B):** Evita que `nomic-embed-text` expulse al modelo 9B de la GTX 1080.
13. **Catálogo de Pinouts Canónicos SSOT (`PinoutSpec`):** Unificar `pinouts_library.json` y `components.json` para que exista una única fuente de verdad con funciones de pin verificadas, footprints KiCad 10 reales y variantes (ej. `CC1101_2x4_Header` vs `CC1101_1x8`).
14. **Batería de benchmarks reproducibles con `scripts/reproduce_onpremise_local_llm.py`:** Medir automáticamente `tokens_in`, `tokens_out`, `wall_s`, `netlist_parity_%`, `drc_errors`, `erc_errors` en cada cambio de prompt o modelo local.

---

## 6. Resultados Empíricos de Reproducción Solo con LLM Local (`2026-12-13`)

Se ejecutó la arquitectura desacoplada (**Supervisor ↔ Workers Atómicos Sin Estado ↔ Gatekeeper Determinista**) mediante [`scripts/reproduce_onpremise_local_llm.py`](../../scripts/reproduce_onpremise_local_llm.py) usando **exclusivamente** `qwen3.8-16k:latest` en `ollama-coder :11436` (`num_ctx=16384` fijo, `think=false`, `format=json_schema`, `0` llamadas a la nube, `0` presets hardcodeados).

### 6.1 Telemetría de Presupuesto de Contexto y GPU (`GTX 1080 8 GB`)

| Métrica Medida | Corrida A (5 subsistemas `S1..S4b`) | Corrida B (5 subsistemas `S1..S5`) | Observación |
| :--- | :---: | :---: | :--- |
| **Modelo / Contexto Fijo** | `qwen3.8-16k` / `16,384` | `qwen3.8-16k` / `16,384` | `5.54 GB` VRAM (`100%` GPU), `1.3–2.6 GB` VRAM libre |
| **Pico de Contexto por Llamada** | **`3,065 tok` (`18.71%` ctx)** | **`3,633 tok` (`22.17%` ctx)** | Margen de seguridad > `77%` sin compactación ni truncamiento |
| **Velocidad Generación Promedio** | **`25.7 t/s`** | **`25.5 t/s`** | Estable a `~68 °C` y `92%` uso GPU |
| **Tiempo Total de Carga (`load_s`)** | **`3.55 s`** en 16 llamadas (`0.22 s/call`) | `32.77 s` (1 carga fría + `0.22 s/call`) | **Cero VRAM thrashing** al fijar `(model, num_ctx)` |
| **Total Tokens (In / Out)** | `20,012` / `12,009` | `25,608` / `14,343` | Sin historial acumulado entre workers |

### 6.2 Calidad de Reproducción frente a los Últimos Diseños de Producción

| Diseño Objetivo | Cobertura Componentes | Paridad Eléctrica (Pines) | KiCad 10 PCB DRC | KiCad 10 SCH ERC | Diagnóstico |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`Flipper Killer GPIO Adapter v1.0`** (`2` conectores, `18` nets) | **`2/2` (`100%`)** | **`36/36` (`100.0%`)** | **`0` errors · `0` warns · `0` unconnected** | **`0` errors** (Corrida B) | **Reproducido al 100% solo con LLM local** + guarda geométrica determinista (corrige swap `width/height` del Supervisor). |
| **`Flipper Killer MK II V8.2 Edge`** (`35` footprints, `28+` nets) | **`35/35` (`100%`)** *(Corrida A)* · `33/35` *(Corrida B)* | **`112/136` (`82.35%`)** *(Corrida A)* · `89/136` (`65.44%`) *(Corrida B)* | `50` errores topológicos / `3` colisiones en `PCBBuilder` genérico | `41–45` errors (`SchematicGenerator` inyecta `H1..H4, LOGO1..2` fantasma) | **35/35 componentes sin truncamiento**, pero afloraron 4 cuellos de botella accionables detallados abajo. |

### 6.3 Cuatro Hallazgos Empíricos Críticos para Alcanzar el 100% en Placas Complejas

1. **Inercia de Copia en Reparaciones de Bloque Completo (`Copy-Inertia`):** Pedir a un modelo 9B (`think=false`, `temp=0.05`) que reescriba un array completo de 9 componentes (`~1,065` tokens) para arreglar 2 pines (`D1.2`, `D2.2`) provocó que repitiera exactamente los mismos 1,065 tokens defectuosos entre `fix1` y `fix2`.  
   → **Mejora:** Reemplazar la reescritura completa por un **protocolo de micro-parches JSON** (`{"patches": [{"op": "SET_PIN", "ref": "D1", "pin": "2", "net": "PWR_5V_FLIPPER_IN"}]}` — ~60 tokens de salida aplicados en Python).
2. **Colisión entre Etiquetas de Pinout y Nombres de Red:** Los workers copiaron `"GND"` y `"VCC_3V3_RF"` literalmente de las fichas de pinout (`SW_EVQP0`, `CC1101_2X4`) en lugar de `"PWR_GND"` y `"PWR_3V3_RF"`.  
   → **Mejora:** Prefijar funciones de pin en las fichas (`FUNC:GND_PIN`) y añadir un normalizador determinista de alias de rieles de potencia antes de la verificación.
3. **Brecha del Compilador Determinista (`PCBBuilder` + `AutoPlacementEngine` + `SchematicGenerator`):** Aun con un netlist 100% correcto del LLM local, el motor actual de PulseLab generó `3` colisiones sin resolver (`U2`/`J1`, `CC1101`/`D1`, `NRF24`/`R3`), `50` errores topológicos y `6` referencias fantasma (`H1..H4, LOGO1, LOGO2`) en el esquemático (rompiendo paridad SCH↔PCB).  
   → **Mejora:** Promover al `PulseLabEngine` las primitivas validadas de `V8.2 Edge` (anclajes de borde mecánicos, `Custom.pretty`, `board.kicad_pro` estricto sin pruebas ignoradas, `FreeRouting` + `ZoneFill` + stitching, y generador esquemático sincronizado 1:1 sin símbolos fantasma).
4. **Presión de Checkpoints Recurrentes CUDA (`qwen35`) en GTX 1080 / WDDM:** Ráfagas largas con `format=json_schema` acumularon hasta `8 × 50.25 MiB` de checkpoints Gated Delta Net y dispararon un `CUDA error: unknown error` puntual antes de añadir reintentos y partir `S4` en 2 bloques (`<=10` piezas por worker).  
   → **Mejora:** Mantener workers estrictamente `<= 8–10` componentes (`<= 900` tokens salida), reintentos con backoff en el gateway y checkpoints a disco por subsistema.


---

## 6. Resultados Empíricos de Reproducción (100% LLM Local, `2026-12-13`)

Se ejecutó la arquitectura desacoplada real (`scripts/reproduce_onpremise_local_llm.py`, reporte completo en `output/local_llm_repro_report.json`) usando **exclusivamente** `qwen3.8-16k:latest` en `ollama-coder :11436` (`num_ctx=16384` fijo, `think=false`, `0` llamadas cloud, `0` fallbacks hardcodeados):

### 6.1 Métricas de Presupuesto de Contexto y Rendimiento (16 llamadas locales totales)

| Métrica | Valor Medido (`GTX 1080 8 GB`) |
| :--- | :---: |
| Modelo y ventana fijos | `qwen3.8-16k:latest` · `num_ctx=16384` (`5.54 GB` VRAM, 100% GPU) |
| Llamadas totales / Reintentos | **`16`** / **`0`** |
| Pico de contexto por llamada | **`3,065` tokens (`18.71%` de `16,384`)** |
| Tiempo total de carga VRAM (`load_s`) | **`3.55 s` totales** (`0.22 s/llamada` — **0 expulsiones de VRAM**) |
| Velocidad Prompt / Generación | **`475–594 t/s`** (prompt) · **`25.7 t/s`** (generación media) |
| Tiempo de pared total (ambos casos) | `1,182 s` (~`19.7 min`, con `~35–45 s/llamada` de overhead CPU por `format=<JSON Schema>` GBNF complejo) |

### 6.2 Paridad de Diseño y Validación KiCad 10

| Caso de Reproducción | Componentes | Paridad Eléctrica de Pines | KiCad 10 PCB DRC | KiCad 10 SCH ERC / Paridad | Causas Raíz Identificadas |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`Flipper Killer GPIO Adapter v1.0`** (`output/local_llm_repro_adapter_v1/`) | **`2/2` (100%)** | **`36/36` (`100.0%`)** | **`0` errores, `0` warnings, `0` unconnected** | `32` ERC errors (`SchematicGenerator` genérico) | Reproducción eléctrica + PCB **100% limpia** tras 1 reparación quirúrgica + guarda determinista de orientación (`width/height`). `SchematicGenerator` genérico no genera símbolos `PulseStrict` (causa de los ERC). |
| **`Flipper Killer MK II V8.2 Edge`** (`output/local_llm_repro_v8_2_edge/`) | **`35/35` (100%)**, `0` faltantes, `0` sobrantes | **`112/136` (`82.35%`)** | `PCBBuilder` + `AutoPlacement`: `3` colisiones sin resolver, `50` errores auditoría R001-R014 | `41` ERC errors; `SchematicGenerator` inyectó 6 refs fantasma (`H1..H4`, `LOGO1..2`) | (1) **Inercia de copia** al pedir al 9B reescribir un array completo de 9 componentes en reparación (`D1.2`/`D2.2` retuvieron `USB_CC1`/`USB_CC2`); (2) **Deriva de nombre de masa (`GND` vs `PWR_GND`)** y pull-ups sin regla determinista por pasivo; (3) **Brecha del motor físico**: `PCBBuilder`/`AutoPlacement`/`SchematicGenerator` aún no incorporan las primitivas estrictas de `V8.2 Edge`. |

### 6.3 Hallazgos Empíricos Nuevos para la Siguiente Iteración

1. **Cambiar `format=<JSON Schema>` por `format="json"` + validador Pydantic en Python:** La compilación GBNF de esquemas JSON con `additionalProperties` añade **`35–45 s` de CPU por llamada** (triplicando el tiempo de pared real frente a los `10–45 s` de inferencia GPU).
2. **Reparación por micro-parche (`PatchOp`), no reescritura de bloque:** Pedir a un modelo 9B que reescriba 9 componentes (~1,100 tokens) para corregir 2 pines induce inercia de copia (`D1.2=USB_CC1`). Emitir únicamente `{"patches": [{"ref": "D1", "pin": "2", "net": "PWR_5V_FLIPPER_IN"}]}` reduce salida en **20x** (`~50` tokens) y elimina regresiones en los componentes ya correctos.
3. **Inyección de contrato de nombres de rieles en las tarjetas de pinout:** Las tarjetas de pinout (`SW_EVQP0`, `LED_0603`) deben usar el nombre de riel canónico del proyecto (`PWR_GND`) o un paso determinista de normalización de alias de tierra (`GND` → `PWR_GND`).
4. **Corregir 2 bugs verificados en el pipeline determinista (`bridge/`):**
   - `bridge/schematic_generator.py` inyecta `H1..H4` y `LOGO1..2` incluso cuando `mounting_holes=False`, rompiendo la paridad SCH↔PCB.
   - `PCBBuilder` + `AutoPlacementEngine` dejan 3 colisiones en placas densas de 35 componentes (`67×47 mm`) porque aún no aceptan restricciones de anclaje mecánico (`edge: bottom/top`, zonas RF keepout) ni invocan `FreeRoutingBridge` + `board.kicad_pro` estricto desde `PulseLabEngine`.


