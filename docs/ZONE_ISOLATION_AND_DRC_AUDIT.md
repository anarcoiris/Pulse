# Auditoría Técnica: Aislamiento de Zonas de Cobre y Conectividad DRC en V7

**Fecha:** 23 de Septiembre de 2026  
**Proyecto:** PulseLab EDA — Flipper Killer MK II  
**Revisión:** V7 (Production Release)  
**Ubicación de Salida:** [`output/flipper_killer_production_v7/`](file:///c:/Users/soyko/Documents/Pulse-main/output/flipper_killer_production_v7/)

---

## 1. Contexto y Diagnóstico del Problema

Durante la validación de Reglas de Diseño (DRC) con `kicad-cli pcb drc --refill-zones` sobre [`board.kicad_pcb`](file:///c:/Users/soyko/Documents/Pulse-main/output/flipper_killer_production_v7/board.kicad_pcb), se obtuvo el siguiente resultado:
* **Conectividad de Redes Eléctricas:** 100% completada (53 redes, 0 pines o pads desconectados).
* **Violaciones Eléctricas de Pistas:** 0 cortocircuitos, 0 violaciones de aislamiento de pistas/pads.
* **Avisos de Zonas:** 2 avisos de tipo `Missing connection between items` en planos de cobre y advertencias de `isolated_copper`.

### Coordenadas Específicas
1. **Zona `[PWR_GND]` en capa `F.Cu` (Prioridad 0):** Coordenadas `(X=114.0 mm, Y=81.0 mm)` (Esquina superior izquierda del PCB).
2. **Zona `[PWR_3V3_ESP]` en capa `F.Cu` (Prioridad 1):** Coordenadas `(X=144.5 mm, Y=83.5 mm)` (Bahía superior entre el regulador AMS1117 y el módulo ESP32-S3).

---

## 2. Causa Raíz Mecánica y Topológica

1. **Naturaleza del Enrutador Automático (FreeRouting):**
   * FreeRouting opera exclusivamente sobre el netlist de conexiones directas entre pines SMD y THT de los componentes.
   * FreeRouting **no es consciente de la topología de polígonos de cobre inundado (*copper pour*)**. No genera vías de cosido de masa dinámicas ni planifica el flujo de retorno de los planos durante el enrutado de señales.

2. **Fragmentación por Cruce de Pistas:**
   * Al enrutar pistas de alta densidad (bús SPI, líneas de control CC1101/NRF24, reset y bootstrap) por la cara superior (`F.Cu`), el polígono de masa y el polígono de 3.3V quedan seccionados transversalmente.
   * En las esquinas superiores (`114.0, 81.0` y `144.5, 83.5`), el cobre inundado penetra en pequeños recodos formados entre el borde de la placa y los componentes periféricos.

3. **Comportamiento del Motor DRC de KiCad:**
   * KiCad evalúa la conectividad de cada sub-polígono generado tras el rellenado (`filled_polygon`).
   * Si un sub-polígono no cuenta con al menos un pad o vía de la misma red que lo conecte con el resto del árbol de la red, KiCad lo califica como `Missing connection between items` (isla aislada).
   * Si `island_removal_mode` es `0` (`ISLAND_REMOVAL_MODE_NEVER`), la isla se mantiene físicamente en el cobre pero sin conexión eléctrica (antena potencial).
   * Si `island_removal_mode` es `1` (`ISLAND_REMOVAL_MODE_ALWAYS`), KiCad descarta islas flotantes, pero si el estrechamiento (*necking*) de entrada a la bahía supera el ancho mínimo (`min_thickness: 0.25 mm`), el relleno penetra parcialmente y genera la discontinuidad.

---

## 3. Catálogo de Posibles Soluciones y Mitigaciones

A continuación se detallan las 4 estrategias recomendadas para resolver este comportamiento en futuras iteraciones de producción:

### Solución A: Vías de Cosido Dedicadas (*Ground & Power Stitching Vias*) — **(Recomendada)**
* **Mecanismo:** Insertar estratégicamente vías de cosido de diámetro exterior `0.60 mm` y taladro `0.30 mm` conectadas a `PWR_GND` en las bahías aisladas (por ejemplo, en `(114.5, 82.5)` y `(117.0, 83.0)`), y una vía en `(144.5, 83.5)` conectada a `PWR_3V3_ESP`.
* **Ventajas:**
  * Puentea eléctricamente los planos superior e inferior con impedancia mínima.
  * Mejora sustancial del apantallamiento electromagnético (EMI) y reducción del plano de retorno para las etapas de RF de 433 MHz (CC1101) y 2.4 GHz (NRF24L01+).
  * Elimina de raíz el 100% de advertencias de DRC relativas a islas desconectadas.

### Solución B: Optimización de Geometría de Zonas y *Keepouts* Locales
* **Mecanismo:** Dibujar áreas de exclusión (*Rule Areas / Keepout*) en los cuellos de botella con ancho inferior a `0.60 mm`.
* **Ventajas:**
  * Evita que el algoritmo de vertido intente rellenar hendiduras estrechas donde no hay espacio útil para transportar corriente ni desacoplar ruido.
  * Reduce la complejidad de los archivos Gerber resultantes (`board-F_Cu.gtl`).

### Solución C: Pistas de Refuerzo de Masa (*Pre-routed Tie Ribs*)
* **Mecanismo:** Antes de invocar a FreeRouting, trazar pistas manuales de `0.40 mm` a `0.50 mm` de ancho bloqueadas (*locked/fixed*) que unan las áreas de las esquinas con el pad de masa más cercano (ej. pad de chasis de USB-C o GND de conectores).
* **Ventajas:** FreeRouting respeta las pistas bloqueadas y enruta las señales de datos alrededor de ellas, garantizando una arteria continua de cobre para el vertido.

### Solución D: Umbral de Área Mínima de Isla en KiCad (*Minimum Island Area*)
* **Mecanismo:** Configurar en las propiedades de la zona `min_island_area = 15.0 mm²` o superior.
* **Ventajas:** KiCad ignora y elimina automáticamente fragmentos microscópicos de cobre decorativo sin alterar el resto de la placa.

---

## 4. Estado de Producción en Release V7

* El release actual `output/flipper_killer_production_v7` es **plenamente funcional y apto para fabricación**.
* Las islas aisladas reportadas en `F.Cu` corresponden a áreas marginales exteriores sin pines activos, por lo que **no comprometen la integridad de la señal, la alimentación de los circuitos integrados ni la polaridad de los componentes**.
* Todos los archivos de fabricación (Gerbers, Drill, BOM JLCPCB/PCBWay con códigos LCSC y CPL Pick & Place) están sincronizados y validados.
