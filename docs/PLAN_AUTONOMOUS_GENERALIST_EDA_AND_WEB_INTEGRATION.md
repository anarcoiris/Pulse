# Plan Maestro de Implementación: Agencia EDA Generalista Autónoma, Catálogo KiCad 10 Total e Integración Web Studio

> **Documento:** `docs/PLAN_AUTONOMOUS_GENERALIST_EDA_AND_WEB_INTEGRATION.md`  
> **Fase de Roadmap:** **Phase 7 (Core Platform) / Phase C (Knowledge & Agent Autonomy)** — Indexado en [`roadmap.md`](./roadmap.md) y [`README.md`](./README.md)  
> **Blueprint de Referencia:** [`architecture/AUTONOMOUS_AGENTIC_EDA_ARCHITECTURE.md`](./architecture/AUTONOMOUS_AGENTIC_EDA_ARCHITECTURE.md) · [`architecture/ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md`](./architecture/ON_PREMISE_LLM_ARCHITECTURE_AUDIT.md)  
> **Fecha:** `2026-12-13`  
> **Estado:** Planificado y listo para ejecución incremental por Workstreams (`WS-1` .. `WS-6`)

---

## 1. Objetivo Global y Criterios de Éxito

Transformar PulseLab de un conjunto de motores potentes pero parcialmente desconectados (y con síntesis web dependiente de one-shot/presets) en un **sistema EDA autónomo, 100% generalista e interactivo on-premise**, capaz de:
1. Diseñar **cualquier esquema y su PCB** para **cualquier petición abierta del usuario**, descubriendo dinámicamente símbolos y footprints reales entre las **222 librerías `.kicad_sym`** y los **15,439 footprints `.kicad_mod`** instalados en KiCad 10.
2. Operar con **cero thrashing de VRAM** sobre hardware local (`GTX 1080 8 GB`, `ollama-coder :11436`, `qwen3.8-32k` con `num_ctx = 32,768` fijo en `~5.68 GB` VRAM) mediante memoria externa (`DesignWorkspace`), separación Supervisor ↔ Workers Atómicos y reparación por **micro-parches JSON** (sin *inercia de copia*).
3. Converger autónomamente en las puertas **`G0..G6`** (`0` errores topológicos, `0` críticos del corpus `skills/`, `0` errores KiCad 10 `ERC`, `0` colisiones de courtyard, `0` errores KiCad 10 `DRC --severity-all --schematic-parity` con `Ignored checks: None`).
4. Funcionar **en vivo en la interfaz web (`webapp/`)** con streaming SSE/WebSocket paso a paso, vista previa progresiva 2D/3D/SCH/BOM y co-diseño bidireccional (respetando posiciones arrastradas `user_placed` y parches interactivos en el chat).

---

## 2. Grafo de Dependencias entre Workstreams (`WS-1` .. `WS-6`)

```mermaid
flowchart LR
    WS1["WS-1: Gateway LLM Local Unificado & Config Hygiene (:11436, 32k fijo)"] --> WS3["WS-3: DesignWorkspace + Supervisor Autonomo + Micro-Patch Workers"]
    WS2["WS-2: Indexador KiCad 10 Total (222 .kicad_sym + 15,439 .kicad_mod) & FootprintRegistry"] --> WS3
    WS2 --> WS4["WS-4: Escalera Universal de Validacion (Gates G0-G6) & Expansion Corpus YAML (skills/)"]
    WS2 --> WS5["WS-5: Consolidacion Kernel CAD Determinista (PulseLabEngine + SCH KiCad 10 + FreeRouting + Zonas)"]
    WS3 --> WS6["WS-6: Integracion Web Studio Interactiva (SSE/WS Streaming + Co-Diseno + Puente RAG Inmunizado)"]
    WS4 --> WS3
    WS5 --> WS6
```

---

## 3. Especificación Detallada de Desarrollos por Workstream

### WS-1: Gateway LLM Local Unificado, Presupuesto `32k` y Saneamiento de Configuración
*Resuelve la fragmentación de los 4 clientes LLM, los puertos muertos (`:11434`/`:11439`), el método inexistente `PulseConfig.save()` y el thrashing de VRAM por `OLLAMA_MAX_LOADED_MODELS=1`.*

- [ ] **WS-1.1 Persistir configuración real en [`knowledge/pulse_config.py`](../knowledge/pulse_config.py):**
  - Implementar `PulseConfig.save()` con escritura atómica sobre `Pulse_cfg.json`.
  - Actualizar [`Pulse_cfg.json`](../Pulse_cfg.json) para apuntar por defecto al runtime activo `http://localhost:11436/v1` (y `/api/chat` nativo), modelo `qwen3.8-32k:latest`, `num_ctx: 32768`, `keep_alive: "30m"`.
- [ ] **WS-1.2 Crear [`knowledge/local_llm_gateway.py`](../knowledge/local_llm_gateway.py) como punto único de inferencia:**
  - Garantizar el **invariante `(model, num_ctx)` fijo** durante toda una sesión de diseño para evitar recargas de `17–60 s`.
  - Exponer `call_supervisor()` (`think="low"`, soporte de tool-calls estructuradas y streaming de tokens) y `call_atomic_json()` (`think=false`, `format=json_schema` GBNF nativo de Ollama, sin historial).
  - Incorporar reintentos con *exponential backoff* ante fallos transitorios CUDA/WDDM (`HTTP 500`), telemetría por llamada (`tokens_in/out`, `% ctx`, `load_s`, `tps`) y límite de seguridad pre-envío (`ContextBudget`).
- [ ] **WS-1.3 Unificar consumidores existentes sobre `LocalLLMGateway`:**
  - Refactorizar [`knowledge/llm_client.py`](../knowledge/llm_client.py), [`core/llm_service_manager.py`](../core/llm_service_manager.py), [`core/chat_session_manager.py`](../core/chat_session_manager.py) (eliminar el import fantasma `generate_circuit_from_prompt`) y [`app/circuit_synthesizer.py`](../app/circuit_synthesizer.py) para delegar en el gateway unificado.
- [ ] **WS-1.4 Desacoplar embeddings del bucle caliente:**
  - En [`knowledge/rag_engine.py`](../knowledge/rag_engine.py) y [`knowledge/embed_client.py`](../knowledge/embed_client.py), usar TF-IDF + FTS5 (`0` VRAM) mientras el modelo generativo 9B está cargado en un contenedor con `MAX_LOADED_MODELS=1`, ejecutando `nomic-embed-text` únicamente en comandos explícitos de indexación offline (`sanitize_and_rebuild_kb.py`) o en un proceso CPU ligero separado.

---

### WS-2: Catálogo Universal KiCad 10 (`222 .kicad_sym` + `15,439 .kicad_mod`) y `FootprintRegistry`
*Resuelve la escasez de footprints para ICs, los overrides erróneos de `pinouts_library.json` y la deuda técnica `FootprintRegistry` listada en `ARCHITECTURE_VIOLATIONS.md` y `roadmap.md`.*

- [ ] **WS-2.1 Ampliar [`knowledge/kicad_symbol_parser.py`](../knowledge/kicad_symbol_parser.py) y [`knowledge/build_symbol_index.py`](../knowledge/build_symbol_index.py):**
  - Extraer `ki_fp_filters` (lista de patrones glob de footprints compatibles) además de `footprint_default`, `pins`, `pin_types`, `description`, `keywords` y `datasheet`, heredando también propiedades en cadenas `(extends "...")`.
  - Indexar **las 222 librerías `.kicad_sym`** completas de KiCad 10 (eliminando el recorte a 29 librerías que dejaba fuera `Diode`, `Connector`, `Device`, `Switch`, `Power_Management`, `Battery_Management`, `Audio`, `Analog_ADC/DAC`, `Display`, `MCU_Nordic`, `MCU_ST_STM32F4/G4/H7/L4/WB`, `Transistor_*`, `Isolator`, `Memory_*`).
- [ ] **WS-2.2 Crear [`knowledge/build_footprint_index.py`](../knowledge/build_footprint_index.py):**
  - Escanear las **156 librerías `.pretty` (`15,439` `.kicad_mod`)** de KiCad 10 + `knowledge/footprints/Custom.pretty` usando [`bridge/kicad_footprint_parser.py`](../bridge/kicad_footprint_parser.py).
  - Persistir un índice rápido (`knowledge/data/kicad_catalog.sqlite` con FTS5, o JSON particionado con índice en memoria `< 50 ms`) que guarde por cada footprint: `lib_id`, `pad_count`, `numbered_pads` (conjunto exacto de números de pad: `"1".."41"`, `"A1"`, `"SH"`), `mount_type` (`smd` / `tht` / `hybrid`), `courtyard_w_mm`, `courtyard_h_mm`, `pitch_mm` y `keywords`.
- [ ] **WS-2.3 Implementar [`core/footprint_registry.py`](../core/footprint_registry.py) (SSOT de Resolución Física):**
  - `search_parts(query, category=None, limit=5)` → búsqueda híbrida por MPN exacto, `lib_id`, `keywords` y descripción + cruce con `ComponentDB` (`46+` partes con stock/precio Mouser/JLCPCB/PCBWay).
  - `resolve_part_card(symbol_id, preferred_footprint=None, mount_pref="smd")` → verifica `footprint_default` o filtra los `15,439` `.kicad_mod` por `ki_fp_filters` + **coincidencia exacta del conjunto de pines eléctricos con los pads del `.kicad_mod`**, devolviendo una `PartCard` verificada con `courtyard_mm` real y pines prefijados por rol (`power_in:VDD`, `ground:GND`) para impedir que el LLM use nombres de pin como nombres de red.
- [ ] **WS-2.4 Sanear y deprecar duplicados rotos en [`knowledge/pinouts_library.json`](../knowledge/pinouts_library.json):**
  - Corregir `Flipper_Zero` (`gap_pin8_to_pin9: 17.78`, `dict` canónico de 18 pines), `CC1101` (`2x04`), `nRF24` (`2x04`) y `BAT54C` (`1:A1, 2:A2, 3:K` en `components.json`).
  - Invertir la prioridad en `rag_engine._load_symbol_index()`: la geometría y pines oficiales de KiCad 10 + `Custom.pretty` mandan siempre; las notas curadas solo añaden metadatos auxiliares (`uart_programming`, `strapping_notes`) sin pisar footprints reales con `PinHeader_1x04/1x08`.

---

### WS-3: Memoria Externa `DesignWorkspace`, Supervisor Autónomo y Protocolo de Micro-Parches
*Resuelve el límite de contexto pequeño, la falta de autonomía multi-paso, los objetos `Net` tipados pendientes en `CircuitGraph` y la inercia de copia en reparaciones de modelos 9B.*

- [ ] **WS-3.1 Objetos `Net` de primera clase en [`core/circuit_graph.py`](../core/circuit_graph.py):**
  - Introducir `Net(name, role, nominal_voltage, net_class, locked=False)` sincronizado con `PlacedComponent.pins`, eliminando las fusiones frágiles por strings sueltos (`ARCHITECTURE_VIOLATIONS.md` §2) y añadiendo snapshots transaccionales `undo/redo`.
- [ ] **WS-3.2 Crear [`core/design_workspace.py`](../core/design_workspace.py) (*Workspace-as-Memory*):**
  - Persistir en `output/workspaces/{project_id}/workspace.json`: `intent_spec`, `bus_contract`, `dag_subsystems`, `circuit_graph`, `placement_constraints` (`edge`, `near`, `keepout`, `user_placed`), `open_findings`, `evaluation_vector_S`, `cost_history_J` y `checkpoints/` (snapshots por Gate).
  - Implementar `project_supervisor_view(max_tokens=2000)` (vista resumida del estado actual sin volcar JSONs crudos) más herramientas de zoom bajo demanda: `inspect_subsystem(id)`, `inspect_component(ref)`, `inspect_net(name)`, `inspect_findings(domain)`.
- [ ] **WS-3.3 Extender [`skills/finding.schema.json`](../skills/finding.schema.json) y crear el protocolo universal `PatchList`:**
  - Ampliar `suggested_fix.action` con operaciones tanto lógicas como físicas:
    `add_component`, `remove_component`, `rewire_pin`, `change_value`, `set_footprint`, `add_net_tie`, `set_placement_anchor`, `rotate_component`, `resize_board`, `reroute_nets`.
  - Crear aplicador transaccional `apply_patch_list(workspace, patches)` que valida cada operación contra `FootprintRegistry` y rechaza cualquier movimiento sobre componentes `user_placed == True`.
- [ ] **WS-3.4 Implementar [`core/autonomous_agent.py`](../core/autonomous_agent.py) (Plano de Control + Workers Atómicos):**
  - `AutonomousSupervisor`: implementa la máquina de estados y matriz normativa de decisión de [`AUTONOMOUS_AGENTIC_EDA_ARCHITECTURE.md` §5](./architecture/AUTONOMOUS_AGENTIC_EDA_ARCHITECTURE.md) (cálculo de $J(\mathbf{S})$, avance de `G0` a `G6`, detección de oscilación por hash SHA-256, `rollback` automático al mejor checkpoint si $J$ empeora, y formulación de preguntas al usuario cuando hay ambigüedad bloqueante).
  - `SubcircuitSynthesisWorker`: sintetiza 1 bloque del DAG (`<= 8–10` piezas) recibiendo **solo** su contrato de bus y las `PartCards` verificadas por `FootprintRegistry`.
  - `SurgicalMicroPatchWorker`: recibe **solo** los componentes afectados + `Findings` priorizados y devuelve un `PatchList` (`<= 200` tokens), erradicando la reescritura de arrays completos.
  - `LayoutConstraintWorker`: traduce hallazgos `VIS-001..009` y congestión de ruteo en restricciones espaciales (`edge="top"`, `near="U1"`, `keepout="RF"`, `resize_pct=15`).

---

### WS-4: Escalera Universal de Validación (`Gates G0..G6`) y Expansión del Corpus `skills/`
*Elimina cualquier validador ad hoc por proyecto, unificando todos los auditores en el formato estándar `Finding`.*

- [ ] **WS-4.1 Crear [`core/verification_gatekeeper.py`](../core/verification_gatekeeper.py):**
  - Orquestar secuencialmente las puertas `G1` (Pin↔Pad `FootprintRegistry`), `G2` (topología universal + `core/corpus_evaluator.py`), `G3` (`kicad-cli sch erc` JSON → `Finding`), `G4` (`core/kicad_audit.py` `R001..R014` + `core/visual_inference.py` pre-ruteo), `G5` (`kicad-cli pcb drc --severity-all --schematic-parity` JSON → `Finding`) y `G6` (radar DFM completo + BOM schema v2).
  - Calcular el vector $\mathbf{S}$ y el coste escalar $J(\mathbf{S})$ en `< 50 ms` (fuera del tiempo de CLI externo).
- [ ] **WS-4.2 Expandir reglas declarativas generalistas en [`skills/`](../skills/) y [`core/corpus_evaluator.py`](../core/corpus_evaluator.py):**
  - `ee-fundamentals/rules/regulator_io_capacitors.yaml`: condensadores de entrada/salida obligatorios en reguladores LDO/Buck/Boost.
  - `ee-fundamentals/rules/led_current_limit_and_polarity.yaml`: resistencia serie obligatoria y orientación Ánodo/Cátodo coherente.
  - `schematic-rules/rules/usb_c_cc_pulldowns.yaml`: dos resistencias separadas de `5.1k` a `GND` en `CC1` y `CC2` para puertos USB-C UFP.
  - `schematic-rules/rules/uart_tx_rx_crossover.yaml` y `spi_cs_pullups.yaml`: cruce `TX ↔ RX` entre dispositivos punto a punto y pull-ups en líneas `CS` compartidas.
  - `schematic-rules/rules/crystal_load_caps.yaml`: condensadores de carga a `GND` en cristales pasivos `XTAL`.
  - `component-library/rules/mcu_reserved_pins.yaml`: tabla declarativa por familia MCU de pines internos prohibidos (ej. flash/PSRAM interna) y pines solo-entrada.
  - `pcb-rules/rules/antenna_copper_keepout.yaml`: exclusión de cobre/planos bajo antenas integradas en módulos RF.

---

### WS-5: Consolidación del Kernel CAD Determinista (`PulseLabEngine` Producción)
*Cierra la brecha entre lo que generaba `PCBBuilder`/`SchematicGenerator` genérico y la calidad `0 DRC / 0 ERC / 0 Paridad / 0 Ignoradas` alcanzada en los últimos diseños de producción.*

- [ ] **WS-5.1 Modernizar [`bridge/schematic_generator.py`](../bridge/schematic_generator.py) para `0 ERC` en KiCad 10:**
  - Actualizar versión S-expression a KiCad 10 (`20241228`) y formatear todos los valores con unidades legibles (`10k`, `100nF`, `MPN`).
  - **Eliminar la inyección incondicional de `H1..H4` y `LOGO1..LOGO2`** (líneas 284–312): emitir únicamente los símbolos mecánicos realmente presentes en el `CircuitGraph`/`PCBLayout`.
  - Incrustar definiciones reales `(symbol ...)` extraídas de las 222 librerías `.kicad_sym` (resolviendo `extends`), inyectar automáticamente `power:PWR_FLAG` en rieles alimentados por conectores/diodos, y colocar `(no_connect (at X Y))` exactos en todo pin `NC`.
- [ ] **WS-5.2 Unificar colocación con dimensiones reales y restricciones en [`core/auto_placement.py`](../core/auto_placement.py) + [`bridge/island_layout.py`](../bridge/island_layout.py):**
  - Alimentar ambos motores con las dimensiones exactas `(courtyard_w_mm, courtyard_h_mm, pad_positions)` de `FootprintRegistry` (en lugar de heurísticas fijas).
  - Soportar restricciones declarativas `LayoutConstraints` (`edge_anchor: top|bottom|left|right`, `proximity_anchor: near U1`, `keepout_zones`, `fixed / user_placed`) y auto-expansión controlada del contorno cuando `auto_scalable == True` y exista colisión irresoluble.
- [ ] **WS-5.3 Promover el pipeline estricto de producción a [`core/service_kernel.py`](../core/service_kernel.py) (`PulseLabEngine`):**
  - Generar `board.kicad_pro` (y copia temporal pre-DSN) con clases de red del diseño y **`Ignored checks: None`** (todas las severidades críticas activas).
  - Congelar copia local de huellas utilizadas con `rule_area` o de `Custom` en `${KIPRJMOD}/Custom.pretty` + `fp-lib-table`.
  - Conectar formalmente `FreeRoutingBridge` (`export_dsn` → `run_freerouting` → `import_ses`, con fallback al router A* interno si Java/exe no está disponible).
  - Ejecutar `CopperZoneManager` dinámico + relleno real `pcbnew.ZONE_FILLER` (`island_removal_mode = 1`) + **detector/cosedor automático de sub-islas (`stitch_isolated_bays`)** + `thermal_engine` en EPADs.
  - Ejecutar `kicad-cli pcb drc --severity-all --schematic-parity` + `kicad-cli sch erc --severity-all` y exportar paquete llave en mano (Gerbers, Drills, BOM/CPL para JLCPCB y PCBWay, SVG 2D, Mesh 3D).

---

### WS-6: Integración Interactiva en Web Studio, Streaming en Vivo y Puente de Aprendizaje Inmunizado
*Conecta toda la capacidad autónoma a la interfaz web `webapp/` y cierra el ciclo de auto-mejora sin envenenar el RAG.*

- [ ] **WS-6.1 Refactorizar [`app/main.py`](../app/main.py) sobre `PulseLabEngine` + `AutonomousDesignAgent`:**
  - Hacer que `/api/v1/prompt-to-circuit`, `/api/v1/generate-pcb`, `/api/v1/update-component-position`, `/api/v1/chat/message`, `/api/v1/chat/apply-patch` y `/api/v1/agent/run` operen sobre el mismo `DesignWorkspace` y `PulseLabEngine` (eliminando la duplicación de código y el fallback silencioso a los 5 presets fijos cuando el usuario pide un circuito nuevo).
  - Añadir endpoint de streaming en tiempo real **`POST /api/v1/agent/stream` (SSE)** que emita eventos tipados (`STEP_UPDATE`, `QUESTION_FOR_USER`, `PART_RESOLVED`, `SUBSYSTEM_SYNTHESIZED`, `FINDING_DETECTED`, `PATCH_APPLIED`, `PREVIEW_2D_3D_UPDATED`, `RUN_COMPLETE`).
  - Añadir endpoint `GET /api/v1/library/search?q=...` para que el usuario también pueda buscar y previsualizar cualquiera de los `15,439` footprints y símbolos desde la UI web.
- [ ] **WS-6.2 Actualizar [`webapp/`](../webapp/) para agencia interactiva en vivo y compilar sin errores TypeScript:**
  - En [`webapp/src/App.tsx`](../webapp/src/App.tsx) y [`webapp/src/components/AIChatDrawer.tsx`](../webapp/src/components/AIChatDrawer.tsx): consumir `/api/v1/agent/stream`, mostrar barra de progreso por puertas `G0..G6` con telemetría de tokens/VRAM, refrescar progresivamente `SchematicViewer`, `PCBViewer2D`, `PCBViewer3D` y `BOMSupplyChainTable` conforme avanza el agente, y renderizar preguntas de clarificación interactivas cuando `G0` lo requiera.
  - Preservar `user_placed: true` al arrastrar componentes en [`PCBViewer2D.tsx`](../webapp/src/components/PCBViewer2D.tsx) (mostrando candado visual opcional para bloquear/desbloquear posición).
  - En [`LLMEnginePanel.tsx`](../webapp/src/components/LLMEnginePanel.tsx): reflejar estado real del `LocalLLMGateway` (`:11436`, `qwen3.8-32k`, VRAM y `% ctx` activo).
  - Corregir los errores de tipado TypeScript pendientes en `webapp/src/types.ts`, `BOMSupplyChainTable.tsx` (`Object.entries`), `EMPSimulator.tsx` y `components/ui/*` para que `npx tsc --noEmit` y `npm run build` pasen con `0` errores.
- [ ] **WS-6.3 Puente de Aprendizaje Autónomo Inmunizado ([`knowledge/design_experience.py`](../knowledge/design_experience.py)):**
  - Implementar `DesignExperience.from_verified_workspace(workspace)` (completando la propuesta de [`docs/research/steward_validation_experience_bridge.md`](./research/steward_validation_experience_bridge.md) bajo las 5 reglas de [`RAG_HYGIENE_AND_IMMUNIZATION_BLUEPRINT.md`](./RAG_HYGIENE_AND_IMMUNIZATION_BLUEPRINT.md)):
    - **Gatekeeper estricto:** Solo promueve si `E_drc == 0 and E_erc == 0 and P_parity == 1 and E_corpus_crit == 0`; cualquier corrida incompleta va a `experiences/quarantine/`.
    - Extrae patrones de subcircuitos limpios y lecciones de remediación (`rule_id` que se activaron y cómo se resolvieron) para futura recuperación y promoción al corpus YAML cuando un `rule_id` se repita en $N \ge 3$ sesiones.

---

## 4. Batería de Validación y Aceptación End-to-End (Cero-Shot Generalista)

Para certificar que el sistema **no contiene lógica ad hoc** y funciona para cualquier dominio electrónico exclusivamente con el modelo local (`qwen3.8-32k` en `:11436`), la suite de aceptación ejecutará desde la API/Web Studio **3 diseños radicalmente distintos** sin intervención manual en código:

| Benchmark Cero-Shot | Petición de Prueba (Dominio Distinto) | Capacidades Verificadas | Criterio de Aceptación Estricto |
| :--- | :--- | :--- | :--- |
| **B1 — Potencia & Analógico** | *"Fuente buck síncrona 24V DC (bornera) a 5V 3A y LDO 3.3V con protección de polaridad inversa MOSFET P, filtro EMI de entrada y LEDs de estado por riel"* | Descubrimiento de IC regulador switching + inductor + diodo/MOSFET + bornera en los `15,439` `.kicad_mod`, pistas anchas de potencia, planos y vías térmicas. | `C_lib = 100%`, `0` críticos corpus, `0` ERC, `0` colisiones, FreeRouting `0` unrouted, **`0` DRC estricto**, `100%` paridad `SCH ↔ PCB`. |
| **B2 — MCU Distinto + Sensores + Bus** | *"Nodo industrial con STM32F411CEU6, transceptor CAN SN65HVD230 con terminación 120R seleccionable por jumper, sensor I2C BME280, conector SWD y USB-C"* | Uso de familia MCU no-ESP32 (`STM32`), cristal + caps de carga, bus diferencial CAN + jumper, USB-C `5.1k` CC1/CC2, pull-ups I2C. | `C_lib = 100%`, `0` críticos corpus, `0` ERC, `0` colisiones, **`0` DRC estricto**, `100%` paridad `SCH ↔ PCB`. |
| **B3 — Co-Diseño Interactivo Web** | Crear diseño en WebApp → arrastrar 2 conectores a bordes opuestos (`user_placed=true`) → pedir en `AIChatDrawer`: *"Añade un monitor de corriente I2C INA219 en la entrada de alimentación y un header de test de 4 pines"* → aplicar patch. | Streaming SSE en vivo, preservación exacta de coordenadas `user_placed`, búsqueda dinámica de `INA219` en KiCad 10 + Mouser/LCSC, micro-patch sin romper el resto del circuito y re-ruteo limpio. | Coordenadas `user_placed` intactas (`Δxy = 0.00 mm`), `INA219` integrado con shunt y pull-ups, **`0` DRC / `0` ERC / `100%` paridad**, UI `tsc --noEmit == 0`. |
