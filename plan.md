# Plan Maestro — Flipper Killer: Adaptador `v1.0`, `V8.2 Edge Standalone` y `Sandwich UI Deck v1.0`

- **Última actualización (cierre de sesión):** `2026-12-09T22:21:00+01:00`
- **Conversación ID:** `c35a7f88-7018-44c4-97ec-6aac72c5eea5`
- **Estado:** Misiones 1 y 2 **COMPLETADAS AL 100% (`0` DRC / `0` ERC / `0` Paridad / `0` Pruebas Ignoradas)** · Misión 3 (`Sandwich UI Deck v1.0`) **PLANIFICADA Y LISTA PARA RETOMAR**

---

## 1. Inventario de Entregas Completadas y Preservadas

1. **Misión 1 — PCB Adaptadora `Flipper Killer GPIO Pitch Adapter v1.0`**
   - **Carpeta:** `output/flipper_killer_gpio_adapter_v1/` · **Script:** `scripts/build_flipper_gpio_adapter_v1.py`
   - **Función:** Convierte las 20 PCBs fabricadas en PCBWay (`#YJ1799334`, hueco `12.700 mm` = 4 pines) al paso real del Flipper Zero (`17.780 mm` = 6 pines, `65.42 × 12.00 × 1.60 mm`, directo `1:1` sin vías).
   - **Fix permanente en motor:** `FootprintPresets.flipper_zero_gpio` en `bridge/pcb_layout.py` actualizado por defecto a `gap_pins=6` (`17.780 mm`).

2. **Misión 2 — `Flipper Killer MK II V8.2 Edge Standalone` *(Versión Recomendada de Producción)***
   - **Carpeta:** `output/flipper_killer_production_v8_2_edge/` · **Script:** `scripts/build_flipper_killer_production_v8_2_edge.py`
   - *(Carpetas previas preservadas sin tocar: `output/flipper_killer_production_v8/` y `output/flipper_killer_production_v8_strict/`)*
   - **Mejoras cerradas:**
     - `J2` real (`17.780 mm` hueco, `58.420 mm` span) acercado a **`2.300 mm` del margen inferior** (`Y = 124.700 mm` sobre `Edge.Cuts = 127.000 mm`, `1.450 mm` cobre a borde).
     - `LED1` polaridad corregida (`Pad 1 K -> PWR_GND`, `Pad 2 A -> LED_RES_NET`).
     - `J1` USB-C (`TYPE-C-31-M-12`, `C165948`) rotado `180°` hacia el recorte superior.
     - `SW1` (`RST`) y `SW2` (`BOOT`) adaptados a `Button_Switch_SMD:SW_SPST_EVQP0` para usar los **`40 × Panasonic EVQ-P1D05M` en stock en almacén de PCBWay (`#YJ1799334`)** con `35.65 mm` libres a `J2` y `22.97 mm` a `J1`.
     - Modo Standalone RF completo (`D2 BAT54C`: `PWR_3V3_ESP + PWR_3V3_FLIPPER -> PWR_3V3_RF` + `GPIO1, 2, 38` para `CC1101` y `GPIO48, 47, 21` para `NRF24`, respetando `GPIO35..37` de la Octal PSRAM `N8R8`).
     - **Validación KiCad 10.0.3 Ultra-Estricta:** `369` pistas + `70` vías, **`0` violaciones DRC, `0` warnings, `0` errores de paridad esquemático-PCB, `0` errores/warnings ERC y `Ignored checks: None`**.

---

## 2. Plan Detallado para Retomar — Misión 3: `Flipper Killer Sandwich UI Deck v1.0`

### 2.1 Objetivo
Diseñar una PCB frontal en sándwich que se acople directamente sobre los **18 pines de `J2`** de `V8.2 Edge`, convirtiendo el conjunto en una **consola portátil autónoma Dual-ESP32-S3** con pantalla, 7 botones (`UP, DOWN, LEFT, RIGHT, A, B, SPECIAL`) y un puerto `2×8` (`2.54 mm`) con todos los GPIOs restantes expuestos para debug/expansión.

### 2.2 Geometría Mecánica 3D (`XY + Z`)
- **Acoplamiento vertical `1:1` sin espejado (`F.Cu` hacia arriba en ambas placas):**
  - `J2_MATE` en `Y = 124.700 mm`, `Pin 1 = (178.210, 124.700)` a `Pin 18 = (119.790, 124.700)` con tira macho soldada en `B.Cu` apuntando hacia el zócalo hembra de `V8.2` (`ΔZ = 11.0 mm` estándar).
- **Contorno en `"L"` con Bahía Lateral RF Libre en Z:**
  - Base inferior (`Y = 119.5 .. 127.0 mm`): ancho completo **`67.00 mm`** (`X = 115.5 .. 182.5 mm`) para cubrir los 18 pines de `J2`.
  - Cuerpo superior (`Y = 80.0 .. 119.5 mm`): recorte derecho en **`X = 173.4 mm`** (superficie frontal activa **`57.90 × 47.00 mm`**), dejando `CC1101` y `NRF24` (`X = 176.2 mm`) y sus antenas SMA/PCB **100% despejados verticalmente** sin elevar el perfil del sándwich.
  - **2 apoyos superiores anti-palanca:** Taladros `M2.5` en `(118.5, 83.0)` y `(170.5, 83.0)` para separadores de nylon `M2.5 × 11 mm` apoyados sobre máscara limpia de `V8.2`.

### 2.3 Distribución Frontal (`F.Cu`) e Interior (`B.Cu`)
- **`F.Cu` (Cara Exterior Usuario):**
  - **Izquierda (`X = 117.0 .. 132.5`):** Cruceta 4 direcciones (`SW_UP, SW_DOWN, SW_LEFT, SW_RIGHT`).
  - **Centro (`X = 133.5 .. 157.5`):** Pantalla `1.3"` (`240×240` IPS TFT SPI `ST7789`, `24 × 28 mm`, o `1.3"` OLED I2C).
  - **Derecha (`X = 158.5 .. 172.0`):** Botones `SW_A`, `SW_B` y `SW_SPECIAL` (`MENU/HOME/BOOT`).
  - **Borde Superior (`Y = 82.5`):** Puerto `J_USB_UI` (`TYPE-C-31-M-12` a `180°`) + Header de Expansión/Debug **`J_EXP` (`2×8` pines `2.54 mm`)**.
- **`B.Cu` (Cara Interior Sándwich, aire libre `11.0 mm`):**
  - **`U_UI`:** Segunda `ESP32-S3` (`ESP32-S3-WROOM-1-N16R2` con antena PCB integrada y `GPIO35..37` libres, o `1U-N8R8` para unificar BOM), LDO `AMS1117-3.3`, diodo OR-ing `BAT54C` (inyecta `5V` hacia `J2 Pin 1` para alimentar ambas placas desde un solo cable/batería) y desacoplos SMD.

### 2.4 Mapa de Pines de `U_UI` (`ESP32-S3 #2`) y Header `J_EXP` (`2×8`)
- **Enlace UART a `V8.2`:** `GPIO17 (TX1 -> J2.13 RX)` y `GPIO18 (RX1 <- J2.14 TX)`.
- **Bus SPI/RF Flipper sobre `J2`:** `GPIO11 (MOSI -> J2.2)`, `GPIO13 (MISO <- J2.3)`, `GPIO12 (SCK -> J2.5)`, `GPIO10 (CC_CS -> J2.4)`, `GPIO9 (CC_GDO0 <- J2.6)`, `GPIO14 (NRF_CS -> J2.7)`, `GPIO21 (NRF_CE -> J2.16)`.
- **Pantalla SPI Dedicada (`80 MHz`):** `GPIO38 (SCK)`, `GPIO39 (MOSI)`, `GPIO40 (CS)`, `GPIO41 (DC)`, `GPIO42 (RST)`, `GPIO45 (BLK PWM)`.
- **7 Botones (activos en LOW):** `GPIO4 (UP)`, `GPIO5 (DOWN)`, `GPIO6 (LEFT)`, `GPIO7 (RIGHT)`, `GPIO15 (A)`, `GPIO16 (B)`, `GPIO0 (SPECIAL / BOOT)`.
- **USB Nativo:** `GPIO19 (D-)`, `GPIO20 (D+)`.
- **Header `J_EXP` (`2×8`, `2.54 mm`):**
  - `Pin 1 = 3V3` · `Pin 2 = 5V`
  - `Pin 3 = GPIO8 (I2C_SDA)` · `Pin 4 = GPIO46 (I2C_SCL)`
  - `Pin 5 = GPIO43 (UART0_TXD)` · `Pin 6 = GPIO44 (UART0_RXD)`
  - `Pin 7 = GPIO1 (ADC1_CH0)` · `Pin 8 = GPIO2 (ADC1_CH1)`
  - `Pin 9 = GPIO3 (GPIO)` · `Pin 10 = GPIO47 (RMT / IR_TX)`
  - `Pin 11 = GPIO48 (RGB / PWM)` · `Pin 12 = UI_EN_RST`
  - `Pin 13 = J2_P17_1WIRE` · `Pin 14 = J2_P15_AUX`
  - `Pin 15 = GND` · `Pin 16 = GND`

### 2.5 Tres Decisiones Pendientes al Retomar la Sesión
1. **Pantalla:** `1.3"` IPS Color `240×240` SPI `ST7789` *(recomendada)* vs `1.3"`/`0.96"` OLED `128×64` I2C.
2. **Pulsadores (7 uds):** Cruceta compacta (`4.5–5.1 mm`) + `EVQ-P1D05M` (stock PCBWay) en `A/B/Especial`, o todos compactos / todos `EVQ-P1D05M`.
3. **Batería LiPo:** Solo USB-C vs añadir conector `JST-PH 2.0` + cargador LiPo `1S` + switch `ON/OFF` en `B.Cu`.
