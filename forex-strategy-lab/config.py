# config.py — Constantes configurables del proyecto forex-strategy-lab
# Todos los parámetros centralizados aquí — nunca hardcodear en otros módulos.

import os
from datetime import datetime, timedelta

# ── Conexión MT4 / DWX Connect ZeroMQ ────────────────────────────────
MT4_HOST              = "localhost"
MT4_PORT_PUSH         = 32768    # PUSH: Python → EA (enviar comandos)
MT4_PORT_PULL         = 32769    # PULL: EA → Python (recibir respuestas)
MT4_PORT_SUB          = 32770    # SUB:  EA → Python (recibir ticks streaming)
MT4_RECONNECT_SECONDS = 30       # segundos entre reintentos de reconexión
MT4_RECONNECT_BACKOFF_MAX = 120  # techo del backoff exponencial (segundos)

# Timeouts ZMQ (milisegundos)
ZMQ_TIMEOUT_MS                   = 5_000   # timeout por intento de solicitud HIST
ZMQ_HIST_TIMEOUT_SIN_FALLBACK_MS = 8_000   # timeout por solicitud HIST sin fallback
ZMQ_HIST_REINTENTOS              = 3        # reintentos ante respuesta vacía del EA
ZMQ_PULL_LOG                     = False    # True = verboso en PULL socket

# Número de barras históricas a solicitar por timeframe
MT4_BARRAS_15M = 500
MT4_BARRAS_1H  = 300
MT4_BARRAS_4H  = 200

# ── Pares Forex disponibles ───────────────────────────────────────────
# Pares mayores + cruces JPY (activos en sesión asiática)
PARES_FOREX = [
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD",
    "USDCAD", "EURGBP", "NZDUSD", "USDCHF",
    "EURJPY", "GBPJPY", "AUDJPY", "CADJPY", "CHFJPY",
]

# ── Timeframes disponibles ────────────────────────────────────────────
TIMEFRAMES = ["1h", "4h", "1d"]

# ── Período de backtesting (años hacia atrás desde hoy) ───────────────
PERIODO_BACKTEST_AÑOS = 3


def obtener_fechas_backtest() -> tuple:
    """Retorna (fecha_inicio, fecha_fin) como strings 'YYYY-MM-DD'."""
    fecha_fin    = datetime.today()
    fecha_inicio = fecha_fin - timedelta(days=365 * PERIODO_BACKTEST_AÑOS)
    return fecha_inicio.strftime("%Y-%m-%d"), fecha_fin.strftime("%Y-%m-%d")


# ── Capital y gestión de riesgo ───────────────────────────────────────
CAPITAL_INICIAL       = 10_000   # USD
RIESGO_POR_OPERACION  = 0.01     # 1% del capital por operación

# ── Número de barras a solicitar a MT4 por timeframe ──────────────────
# Valores usados por el fetcher en señales en vivo y backtesting histórico.
# MT4 devuelve hasta el máximo disponible en caché del terminal.
MT4_BARRAS_BACKTEST_1H  = 1000   # ~42 días de datos horarios
MT4_BARRAS_BACKTEST_4H  = 500    # ~83 días de velas de 4h
MT4_BARRAS_BACKTEST_1D  = 750    # ~3 años de datos diarios

# ── Parámetros de indicadores por defecto ─────────────────────────────
PERIODO_EMA_RAPIDA = 20
PERIODO_EMA_LENTA  = 50
PERIODO_EMA_MACRO  = 200
PERIODO_RSI        = 14
RSI_SOBRECOMPRA    = 70
RSI_SOBREVENTA     = 30
PERIODO_ATR        = 14
RATIO_TP_SL        = 2.0     # TP = distancia_SL × RATIO_TP_SL

# SL/TP dinámico ATR — alineado con Pepperstone producción
SL_FOREX_ATR_MULT     = 0.8   # SL = ATR_15M × 0.8
SL_FOREX_ATR_MULT_JPY = 1.0   # JPY cruces: SL más holgado (mechas profundas carry trade)
TP_FOREX_ATR_MULT     = 1.6   # TP = ATR_15M × 1.6 (= SL × 2.0 — ratio R:R 1:2)
SL_FOREX_PIPS_MIN     = 8     # SL mínimo en pips (guardrail: evita stops ultra-ajustados)
SL_FOREX_PIPS_MAX     = 25    # SL máximo en pips (guardrail: evita stops excesivos)

# ── Estrategia Forex: umbrales y penalizaciones (idénticos a Pepperstone v3.7) ──
# Componentes de confianza base (100 puntos en total):
#   C1: EMA50 (1H) dirección    = 50 pts
#   C2: ATR estable (15M)       = 25 pts
#   C3: ADX ≥ umbral (15M)      = 25 pts
ADX_FOREX_UMBRAL          = 25   # ADX mínimo en 15M para confirmar tendencia

# P1: RSI momentum (15M) — penaliza si contradice dirección EMA50
RSI_FOREX_MOMENTUM_MIN    = 45   # BUY: RSI debe ser ≥ 45
RSI_FOREX_MOMENTUM_MAX    = 55   # SELL: RSI debe ser ≤ 55
RSI_FOREX_PENALIZACION    = 20   # −20 pts si RSI contradice dirección

# P2: RSI slope — momentum desacelerando
RSI_SLOPE_LOOKBACK        = 3    # velas hacia atrás para medir pendiente RSI (igual que Pepperstone)
RSI_SLOPE_UMBRAL          = 2.0  # pendiente mínima para activar penalización (igual que Pepperstone)
RSI_SLOPE_PENALIZACION    = 5    # −5 pts si RSI pierde fuerza (igual que Pepperstone)

# P3: EMA200 macro (1H) — penaliza señal contra tendencia macro
EMA200_FOREX_PENALIZACION = 25   # −25 pts si precio está contra EMA200 en 1H

# P4: MTF H4 MACD — penaliza conflicto entre señal y timeframe superior
MTF_PENALIZACION_FOREX    = 15   # −15 pts si MACD 4H opone a la señal

# P5: Divergencia MACD 15M — penaliza agotamiento de momentum
MACD_DIVERGENCIA_LOOKBACK      = 10  # velas de lookback para detectar divergencia
MACD_DIVERGENCIA_PENALIZACION  = 15  # −15 pts si hay divergencia precio vs MACD

# B1: MACD 1H confirma dirección
MACD_1H_FOREX_BONUS       = 10   # +10 pts si MACD 1H hist confirma señal

# B2: ATR en expansión controlada (volatilidad favorable)
ATR_EXPANSION_MIN_MULT    = 1.10 # ATR_actual ≥ ATR_promedio × 1.10 (expansión real ≥10%)
ATR_EXPANSION_BONUS       = 5    # +5 pts si ATR en expansión con EMA50+ADX OK

# F6: Filtro de sesión forex
SESION_FOREX_FILTRO_ACTIVO         = True
SESION_FOREX_EVITAR_UTC            = (0, 7)    # 00–07 UTC: sesión asiática ilíquida
SESION_FOREX_BONUS_RANGO_UTC       = (12, 16)  # 12–16 UTC: overlap Londres-NY (igual que Pepperstone)
SESION_FOREX_PENALIZACION_ASIATICA = 10        # −10 pts en sesión asiática (igual que Pepperstone)
SESION_FOREX_BONUS_PUNTOS          = 5         # +5 pts en overlap Londres-NY
PARES_ACTIVOS_SESION_ASIATICA      = frozenset([
    "USDJPY", "EURJPY", "GBPJPY", "AUDJPY", "CADJPY", "CHFJPY",
    "AUDUSD", "NZDUSD",
])

# ── Umbrales de confianza (escala 0–100 puntos, alineados con Pepperstone producción) ─
ZONA_GRIS_MIN                 = 67   # umbral mínimo para emitir señal (igual que Pepperstone)
ZONA_GRIS_MAX                 = 75   # fin zona gris — por encima es zona fuerte (igual que Pepperstone)
CONFIANZA_MINIMA              = ZONA_GRIS_MIN   # señal descartada si confianza < 67
CONFIANZA_MINIMA_CONSERVADOR  = ZONA_GRIS_MAX   # entre 67–75 requiere patrón de vela confirmatorio
POST_OPEN_CONFIANZA_MINIMA    = 90   # ventana apertura Londres (07:00–07:30) y NY (13:00–13:30) UTC
MODO_CONSERVADOR              = True # bloquea señales 67–75 sin patrón validado
PATRON_BONUS_CONFIANZA        = 10   # bonus de confianza si hay patrón confirmatorio

# ── Directorio de salida para reportes y EAs exportados ───────────────
DIRECTORIO_REPORTES = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "reportes_output"
)
DIRECTORIO_EA = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "mt4_export", "output"
)
os.makedirs(DIRECTORIO_REPORTES, exist_ok=True)
os.makedirs(DIRECTORIO_EA, exist_ok=True)

# ── Logging y base de datos ────────────────────────────────────────────
DIRECTORIO_LOGS = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "logs"
)
RUTA_BASE_DATOS = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data", "forex_lab.db"
)
os.makedirs(DIRECTORIO_LOGS, exist_ok=True)
