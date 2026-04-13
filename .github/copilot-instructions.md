# Copilot Instructions — ForexOnlyMT4

Sistema de señales forex exclusivo para MT4 vía DWX Connect/ZeroMQ. Versión simplificada y enfocada de `AnalisisTradingView_Pepperstone/` — solo pares de divisas, sin índices/commodities/crypto.

Este repositorio contiene dos capas:
1. **`forex-strategy-lab/`** — laboratorio de backtesting y análisis ya implementado (CLI con `rich`)
2. **Producción prevista** — sistema Flask + Electron (aún no implementado; usar `AnalisisTradingView_Pepperstone/` como referencia)

---

## Convenciones universales (obligatorias)

- **Todo el código en español**: comentarios, nombres de variables/funciones, texto de UI. Sin excepciones.
- `try/except` en toda función crítica.
- Todas las constantes en `config.py` — nunca hardcodear en otros archivos.
- Imports siempre absolutos desde la raíz del subproyecto (`from config import ...`, `from strategies.base_strategy import ...`).
- Usar tickers MT4 (`EURUSD`, `GBPUSD`, `USDJPY`...) como identificadores primarios — nunca símbolos yfinance.
- **Librería de indicadores: `ta`** (no `pandas-ta`) — el proyecto usa Python 3.14 y `pandas-ta` no es compatible.
- **`matplotlib.use("Agg")`** al inicio de cualquier módulo que use matplotlib (entorno sin display).

---

## forex-strategy-lab — Arquitectura implementada

```
forex-strategy-lab/
  main.py                      ← CLI interactivo (rich) — punto de entrada
  config.py                    ← TODAS las constantes (nunca hardcodear aquí)
  data/
    fetcher.py                 ← ObtenerDatos — acceso lazy a MT4Source; caching en memoria
    mt4_source.py              ← MT4Source — wrapper DWX ZeroMQ; singleton vía obtener_instancia()
    DWX_ZeroMQ_Connector_v2_0_1_RC8.py  ← conector Darwinex — NO MODIFICAR
    news_filter.py             ← NewsFilter — scraping ForexFactory; modo backtesting vía ATR proxy
  indicators/
    indicators.py              ← funciones sueltas calcular_ema/rsi/macd/atr/adx + clase CandlePatterns
  strategies/
    base_strategy.py           ← EstrategiaBase (ABC) — contrato + RSI gate + helpers señal_buy/sell
    estrategia_forex.py        ← EstrategiaForexMT4 v3.7 — requiere datos multi-TF {"15m","1h","4h"}
  backtester/
    engine.py                  ← Motor — backtest candle-by-candle; llama fetcher+aplicar_todos+sizer
    position_sizer.py          ← PositionSizer — cálculo de lotes con pip value por par
  reports/
    report_generator.py        ← GeneradorReportes — HTML+gráficos vía jinja2+matplotlib/seaborn
  mt4_export/
    ea_generator.py            ← GeneradorEA — exporta código MQL4 desde parámetros de estrategia
  tradingview/
    estrategia_forex_v37.pine  ← equivalente Pine Script de la estrategia
    panel_confianza.pine       ← panel de confianza para TradingView
```

**`main.py` agrega `forex-strategy-lab/` al `sys.path`**, por lo que los imports son relativos a esa carpeta (ej: `from config import ...`, no `from forex_strategy_lab.config import ...`).

---

## Flujo de datos

```
MT4 (DWX ZMQ :32768/:32769/:32770)
  → data/mt4_source.py (MT4Source singleton)
    → data/fetcher.py (ObtenerDatos — lazy init, cache por par+TF)
      → backtester/engine.py (Motor.ejecutar_backtest)
          ↓ aplicar_todos(df)  [indicators/indicators.py]
          ↓ EstrategiaBase.calcular_señal / evaluar_multitf
          ↓ PositionSizer.calcular_lote
          → reports/report_generator.py (GeneradorReportes)
          → mt4_export/ea_generator.py (GeneradorEA → archivo .mq4)
```

Para **señales en vivo** (opción 5 del menú):  
`ObtenerDatos.obtener_multitf_mt4(par)` → `EstrategiaForexMT4.evaluar_multitf(datos, par)`

---

## Comandos

```bash
# Instalar dependencias (desde forex-strategy-lab/)
cd forex-strategy-lab
pip install -r requirements.txt

# Ejecutar la CLI
python main.py

# Tests (cuando existan)
python -m pytest tests/ -v
python -m pytest tests/test_estrategia_forex.py -v
python -m pytest tests/test_estrategia_forex.py::ClaseTest::metodo_test -v
```

---

## Estrategia forex v3.7

| Timeframe | Rol |
|-----------|-----|
| 15M | Entrada + cálculo ATR para SL/TP |
| 1H | Señal principal (EMA50, ADX, MACD) |
| 4H | Filtro de tendencia macro |

**Sistema de puntos** (enteros 0–100):
- C1: EMA50 dirección (1H) = 50 pts
- C2: ATR estable (15M) = 25 pts
- C3: ADX ≥ 25 (15M) = 25 pts
- Penalizaciones P1–P5: −20, −10, −25, −15, −15 pts
- Bonus B1, B2, F6: +10, +5, +5 pts

**Umbrales de confianza** (en `config.py`, como puntos enteros):
- `CONFIANZA_MINIMA = 80` — señal descartada si < 80
- `CONFIANZA_MINIMA_CONSERVADOR = 76` — entre 76–80 requiere patrón de vela confirmatorio
- `MODO_CONSERVADOR = True` por defecto

**`EstrategiaBase` retorna float 0.0–1.0** en `confianza`; `EstrategiaForexMT4` convierte los puntos internos dividiéndolos por 100.

---

## Convenciones clave del código

### Timeframes — dos convenciones (no mezclar)
| Uso | Formato |
|-----|---------|
| Python (fetcher, motor, menú) | `"1h"`, `"4h"`, `"1d"`, `"15m"` |
| MT4 / DWX EA | `"1H"`, `"4H"`, `"1D"`, `"15M"` (mapeo en `_TF_MAP` de `mt4_source.py`) |

### CandlePatterns vive en `indicators/indicators.py`
No es un módulo separado. Los 6 patrones detectados: Hammer, ShootingStar, BullishEngulfing, BearishEngulfing, MorningStar, EveningStar. Añaden columnas `patron_alcista`, `patron_bajista`, `patron_bonus` al DataFrame.

### RSI gate — bloqueo duro en `EstrategiaBase`
`aplicar_rsi_gate(df, resultado)` debe llamarse al **final** de `calcular_señal()` o `evaluar_multitf()`. Convierte la señal en NEUTRAL si RSI > 70 en BUY o RSI < 30 en SELL. No reduce puntos — invalida completamente.

### `ObtenerDatos` — acceso a MT4
- Lazy init: el cliente MT4 se conecta en el primer `descargar()` u `obtener_multitf_mt4()`.
- Caché en memoria por `"par_timeframe"` — llamar `limpiar_cache()` si se necesitan datos frescos.
- Si MT4 no responde, retorna `pd.DataFrame()` vacío (no lanza excepciones).

### `NewsFilter` — dos modos
- **Live**: intenta scraping ForexFactory; si falla, usa calendario recurrente hardcodeado.
- **Backtesting**: inicializar con `news_filter.inicializar_backtesting(df)` para usar ATR > percentil 90 como proxy.

### `GeneradorEA` — exportación MQL4
`exportar_mql4(estrategia)` genera la estructura del EA pero deja `CalcularSenal()` como placeholder. El desarrollador debe completar la lógica MQL4 manualmente en MetaEditor.

### `DWX_ZeroMQ_Connector_v2_0_1_RC8.py`
**No modificar nunca.** Es el conector oficial Darwinex. Toda interacción va a través de `MT4Source`.

---

## Arquitectura de producción prevista (aún no implementada)

```
MT4 (DWX ZMQ :32768/:32769/:32770)
  → backend/data_sources/mt4_source.py
    → backend/engine.py  (DataFetcher → IndicatorEngine → StrategyEvaluator)
      → backend/strategy_forex.py
        → backend/alerts.py + backend/database.py
          → backend/api.py  ← Flask REST en :5002
            ↕ HTTP polling 10s
          frontend/          ← Electron dashboard
```

**Puerto Flask previsto:** 5002 (no colisiona con :5000 AnalisisTradingView ni :5001 Pepperstone).

### Módulos de referencia en `AnalisisTradingView_Pepperstone/`

| Archivo fuente | Qué reutilizar |
|----------------|----------------|
| `backend/data_sources/mt4_source.py` | Wrapper DWX Connect completo |
| `backend/trade_executor.py` | Puertas G0–G8, conversión SL/TP a POINTS DWX |
| `backend/position_sizer.py` | Sizing Kelly + tablas VP |
| `backend/trade_monitor.py` | Trailing 6-tier + breakeven |
| `backend/risk_manager.py` | Pausas por pérdida diaria/consecutiva |

### Convenciones críticas al implementar producción

- **DWX POINTS quirk**: SL/TP se envían a MT4 como POINTS (distancia × Point), **no** precios absolutos. Usar `_sl_a_puntos_dwx()` / `_tp_a_puntos_dwx()` del executor.
- **9 puertas de ejecución (G0–G8)**: respetar el patrón de `trade_executor.py`.
- **Singletons**: `DatabaseManager`, `DataFetcher`, `StrategyEvaluator`, `TradeExecutor` — una sola instancia en `api.py`/`main.py`.
- **Estado global**: inyectar en `api.py` vía `actualizar_estado()` / `registrar_executor()` — no usar variables globales directas.
- **`PYTHONUTF8=1`** en scripts batch Windows — `set VAR=value&&` sin espacio antes del `&&`.

---

## Archivos de referencia en el workspace

| Ruta | Propósito |
|------|-----------|
| `../AnalisisTradingView_Pepperstone/CLAUDE.md` | Referencia principal — arquitectura completa, convenciones, pitfalls |
| `../AnalisisTradingView_Pepperstone/.github/copilot-instructions.md` | Instrucciones detalladas del proyecto hermano |
| `../AnalisisTradingView_Pepperstone/backend/strategy_forex.py` | Estrategia forex de producción (referencia para portar) |
| `../AnalisisTradingView_Pepperstone/mql4/` | EA MT4 con la misma lógica en MQL4 |
| `../dwxconnect/` | Librería DWX Connect original |
| `../mql-zmq/` | Scripts ZeroMQ para MQL4 |

---

## Validación antes de reportar una tarea como lista

```bash
# Verificar imports desde forex-strategy-lab/
cd forex-strategy-lab && python -c "from strategies.estrategia_forex import EstrategiaForexMT4; print('OK')"
```

- JS/TS: `npm run lint` con exit 0.
- No hacer `git push --force` ni reseteos destructivos sin confirmación explícita.
