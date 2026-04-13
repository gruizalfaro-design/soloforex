# indicators.py — Funciones de indicadores técnicos para análisis forex.
# Usa la librería 'ta' (compatible con Python 3.14 — NO usar pandas-ta).
# Convención de nombres: ema50, ema200, rsi14, atr14, adx14, macd_hist
# (idéntica a AnalisisTradingView_Pepperstone para compatibilidad).

import pandas as pd
from ta.trend import EMAIndicator, MACD, ADXIndicator
from ta.momentum import RSIIndicator, StochasticOscillator
from ta.volatility import AverageTrueRange, BollingerBands


def calcular_ema(df: pd.DataFrame, periodo: int,
                 columna_precio: str = "Close") -> pd.DataFrame:
    """
    Añade columna 'ema{periodo}' al DataFrame.
    Ejemplo: calcular_ema(df, 50) → columna 'ema50'.
    """
    try:
        indicador       = EMAIndicator(close=df[columna_precio], window=periodo)
        df[f"ema{periodo}"] = indicador.ema_indicator()
    except Exception as e:
        df[f"ema{periodo}"] = None
    return df


def calcular_rsi(df: pd.DataFrame, periodo: int = 14) -> pd.DataFrame:
    """Añade columna 'rsi{periodo}' al DataFrame (ej: 'rsi14')."""
    try:
        indicador = RSIIndicator(close=df["Close"], window=periodo)
        df[f"rsi{periodo}"] = indicador.rsi()
    except Exception:
        df[f"rsi{periodo}"] = None
    return df


def calcular_macd(df: pd.DataFrame,
                  rapido: int = 12,
                  lento: int = 26,
                  señal: int = 9) -> pd.DataFrame:
    """
    Añade columnas 'macd_linea', 'macd_signal' y 'macd_hist' al DataFrame.
    """
    try:
        indicador = MACD(
            close=df["Close"],
            window_fast=rapido, window_slow=lento, window_sign=señal,
        )
        df["macd_linea"]  = indicador.macd()
        df["macd_signal"] = indicador.macd_signal()
        df["macd_hist"]   = indicador.macd_diff()
    except Exception:
        df["macd_linea"]  = None
        df["macd_signal"] = None
        df["macd_hist"]   = None
    return df


def calcular_atr(df: pd.DataFrame, periodo: int = 14) -> pd.DataFrame:
    """Añade columna 'atr{periodo}' al DataFrame (ej: 'atr14')."""
    try:
        indicador = AverageTrueRange(
            high=df["High"], low=df["Low"], close=df["Close"], window=periodo,
        )
        df[f"atr{periodo}"] = indicador.average_true_range()
    except Exception:
        df[f"atr{periodo}"] = None
    return df


def calcular_adx(df: pd.DataFrame, periodo: int = 14) -> pd.DataFrame:
    """
    Añade columnas 'adx{periodo}', 'adx{periodo}_pos' (+DI) y 'adx{periodo}_neg' (-DI).
    ADX ≥ 25 indica tendencia fuerte.
    """
    try:
        indicador = ADXIndicator(
            high=df["High"], low=df["Low"], close=df["Close"], window=periodo,
        )
        df[f"adx{periodo}"]     = indicador.adx()
        df[f"adx{periodo}_pos"] = indicador.adx_pos()
        df[f"adx{periodo}_neg"] = indicador.adx_neg()
    except Exception:
        df[f"adx{periodo}"]     = None
        df[f"adx{periodo}_pos"] = None
        df[f"adx{periodo}_neg"] = None
    return df


def calcular_bollinger(df: pd.DataFrame,
                       periodo: int = 20,
                       desviaciones: float = 2.0) -> pd.DataFrame:
    """
    Añade columnas 'bb_superior', 'bb_media', 'bb_inferior' y 'bb_ancho'.
    bb_ancho cercano a 0 = compresión (posible breakout próximo).
    """
    try:
        indicador = BollingerBands(
            close=df["Close"], window=periodo, window_dev=desviaciones,
        )
        df["bb_superior"] = indicador.bollinger_hband()
        df["bb_media"]    = indicador.bollinger_mavg()
        df["bb_inferior"] = indicador.bollinger_lband()
        df["bb_ancho"]    = indicador.bollinger_wband()
    except Exception:
        df["bb_superior"] = None
        df["bb_media"]    = None
        df["bb_inferior"] = None
        df["bb_ancho"]    = None
    return df


def calcular_stochastico(df: pd.DataFrame,
                         periodo_k: int = 14,
                         periodo_d: int = 3) -> pd.DataFrame:
    """
    Añade columnas 'stoch_k' y 'stoch_d'.
    Valores < 20 = zona de sobreventa; > 80 = sobrecompra.
    """
    try:
        indicador = StochasticOscillator(
            high=df["High"], low=df["Low"], close=df["Close"],
            window=periodo_k, smooth_window=periodo_d,
        )
        df["stoch_k"] = indicador.stoch()
        df["stoch_d"] = indicador.stoch_signal()
    except Exception:
        df["stoch_k"] = None
        df["stoch_d"] = None
    return df


def aplicar_todos(df: pd.DataFrame) -> pd.DataFrame:
    """
    Aplica todos los indicadores con sus parámetros por defecto al DataFrame.
    Función de conveniencia para backtesting o análisis rápido.
    """
    df = calcular_ema(df, 20)
    df = calcular_ema(df, 50)
    df = calcular_ema(df, 200)
    df = calcular_rsi(df)
    df = calcular_macd(df)
    df = calcular_atr(df)
    df = calcular_adx(df)
    df = calcular_bollinger(df)
    df = calcular_stochastico(df)
    return df


# ─────────────────────────────────────────────────────────────────────────────
# CandlePatterns — Detección de patrones de velas japonesas para Forex
# ─────────────────────────────────────────────────────────────────────────────

class CandlePatterns:
    """
    Detecta los 6 patrones de velas más relevantes en tendencias Forex.

    Uso:
        df = CandlePatterns().detect(df)
        # df ahora tiene columnas: patron_alcista, patron_bajista, patron_bonus

    Bonus de confianza:
        +10 pts si hay patrón alcista alineado con señal BUY
        +10 pts si hay patrón bajista alineado con señal SELL
    """

    # Factor de tolerancia para calcular tamaño de cuerpo/mechas
    _CUERPO_PEQUENO_RATIO = 0.35  # cuerpo <= 35% del rango total = "pequeño"
    _MECHA_MULT_MIN       = 2.0   # mecha dominante >= 2× cuerpo
    _MECHA_SUP_MAX        = 0.15  # mecha opuesta <= 15% del rango

    BONUS_PATRON = 10  # puntos de confianza que aporta un patrón confirmatorio

    def detect(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Agrega las columnas 'patron_alcista', 'patron_bajista', 'patron_bonus',
        'patron_fuerza_alcista' y 'patron_fuerza_bajista' al DataFrame.
        Requiere columnas Open, High, Low, Close.

        Columnas añadidas:
          patron_alcista:        str (nombre del patrón) o None
          patron_bajista:        str (nombre del patrón) o None
          patron_bonus:          10 si hay patrón detectado, 0 si no
          patron_fuerza_alcista: "fuerte" | "moderado" | "débil" | None
          patron_fuerza_bajista: "fuerte" | "moderado" | "débil" | None

        Clasificación de fuerza (idéntica a Pepperstone):
          fuerte:  patrones de 1 vela (Hammer, InvertedHammer, DragonflyDoji, ShootingStar)
          moderado: patrones de 2 velas (BullishEngulfing, BearishEngulfing)
          débil:   patrones de 3 velas (MorningStar, EveningStar)
        """
        # Mapeo nombre → fuerza (alineado con Pepperstone pattern_detector.py)
        _FUERZA_PATRON = {
            "Hammer":           "fuerte",
            "InvertedHammer":   "fuerte",
            "DragonflyDoji":    "fuerte",
            "ShootingStar":     "fuerte",
            "BullishEngulfing": "moderado",
            "BearishEngulfing": "moderado",
            "MorningStar":      "débil",
            "EveningStar":      "débil",
        }

        if df is None or len(df) < 3:
            df["patron_alcista"]        = None
            df["patron_bajista"]        = None
            df["patron_bonus"]          = 0
            df["patron_fuerza_alcista"] = None
            df["patron_fuerza_bajista"] = None
            return df

        try:
            df = df.copy()
            n  = len(df)

            alcistas = [None] * n
            bajistas = [None] * n

            # Calcular métricas vectorizadas para eficiencia
            o = df["Open"].values
            h = df["High"].values
            l = df["Low"].values
            c = df["Close"].values

            rango  = h - l                            # rango total de la vela
            cuerpo = abs(c - o)                        # tamaño del cuerpo
            alcista_flag = c > o                       # vela alcista (verde)

            for i in range(2, n):
                rango_i  = rango[i]
                if rango_i < 1e-10:
                    continue

                cuerpo_i     = cuerpo[i]
                cuerpo_ratio = cuerpo_i / rango_i

                # ── Mechas ───────────────────────────────────────────────────
                if alcista_flag[i]:
                    mecha_inf_i = o[i] - l[i]
                    mecha_sup_i = h[i] - c[i]
                else:
                    mecha_inf_i = c[i] - l[i]
                    mecha_sup_i = h[i] - o[i]

                # ── HAMMER (alcista) ─────────────────────────────────────────
                # Cuerpo pequeño arriba, mecha inferior larga, mecha superior mínima
                if (cuerpo_ratio <= self._CUERPO_PEQUENO_RATIO
                        and cuerpo_i > 0
                        and mecha_inf_i >= self._MECHA_MULT_MIN * cuerpo_i
                        and mecha_sup_i <= self._MECHA_SUP_MAX * rango_i):
                    alcistas[i] = "Hammer"

                # ── SHOOTING STAR (bajista) ──────────────────────────────────
                # Cuerpo pequeño abajo, mecha superior larga, mecha inferior mínima
                elif (cuerpo_ratio <= self._CUERPO_PEQUENO_RATIO
                        and cuerpo_i > 0
                        and mecha_sup_i >= self._MECHA_MULT_MIN * cuerpo_i
                        and mecha_inf_i <= self._MECHA_SUP_MAX * rango_i):
                    bajistas[i] = "ShootingStar"

                # ── BULLISH ENGULFING (alcista) ──────────────────────────────
                # Vela actual alcista envuelve completamente el cuerpo de la anterior bajista
                if (i >= 1
                        and alcista_flag[i]
                        and not alcista_flag[i - 1]
                        and c[i - 1] < o[i - 1]       # anterior bajista
                        and o[i] <= c[i - 1]           # apertura actual ≤ cierre anterior
                        and c[i] >= o[i - 1]           # cierre actual ≥ apertura anterior
                        and cuerpo[i] > cuerpo[i - 1]):
                    alcistas[i] = "BullishEngulfing"

                # ── BEARISH ENGULFING (bajista) ──────────────────────────────
                # Vela actual bajista envuelve completamente el cuerpo de la anterior alcista
                elif (i >= 1
                        and not alcista_flag[i]
                        and alcista_flag[i - 1]
                        and c[i - 1] > o[i - 1]        # anterior alcista
                        and o[i] >= c[i - 1]           # apertura actual ≥ cierre anterior
                        and c[i] <= o[i - 1]           # cierre actual ≤ apertura anterior
                        and cuerpo[i] > cuerpo[i - 1]):
                    bajistas[i] = "BearishEngulfing"

                # ── MORNING STAR (alcista) — 3 velas ────────────────────────
                # V1: bajista | V2: indecisión (cuerpo pequeño) | V3: alcista > 50% V1
                if i >= 2:
                    v1_bajista  = not alcista_flag[i - 2] and cuerpo[i - 2] > 0
                    v2_indeciso = (rango[i - 1] > 0
                                   and cuerpo[i - 1] / rango[i - 1] <= 0.35)
                    v3_alcista  = alcista_flag[i] and cuerpo[i] > 0
                    v3_cierra_mitad = c[i] > (o[i - 2] + c[i - 2]) / 2

                    if v1_bajista and v2_indeciso and v3_alcista and v3_cierra_mitad:
                        alcistas[i] = "MorningStar"

                # ── EVENING STAR (bajista) — 3 velas ────────────────────────
                # V1: alcista | V2: indecisión | V3: bajista que cierra < 50% V1
                if i >= 2:
                    v1_alcista  = alcista_flag[i - 2] and cuerpo[i - 2] > 0
                    v2_indeciso = (rango[i - 1] > 0
                                   and cuerpo[i - 1] / rango[i - 1] <= 0.35)
                    v3_bajista  = not alcista_flag[i] and cuerpo[i] > 0
                    v3_cierra_mitad = c[i] < (o[i - 2] + c[i - 2]) / 2

                    if v1_alcista and v2_indeciso and v3_bajista and v3_cierra_mitad:
                        bajistas[i] = "EveningStar"

                # ── INVERTED HAMMER (alcista) ────────────────────────────────
                # Cuerpo pequeño abajo, mecha superior larga (≥ 2× cuerpo), mecha inferior mínima
                # Requiere al menos una vela bajista previa (contexto bajista)
                if (alcistas[i] is None
                        and cuerpo_ratio <= self._CUERPO_PEQUENO_RATIO
                        and cuerpo_i > 0
                        and mecha_sup_i >= self._MECHA_MULT_MIN * cuerpo_i
                        and mecha_inf_i <= self._MECHA_SUP_MAX * rango_i
                        and i >= 1
                        and not alcista_flag[i - 1]):
                    alcistas[i] = "InvertedHammer"

                # ── DRAGONFLY DOJI (alcista) ─────────────────────────────────
                # Cuerpo ínfimo, mecha inferior muy larga (≥ 60% del rango), mecha superior mínima
                if (alcistas[i] is None
                        and cuerpo_ratio <= 0.10
                        and mecha_inf_i / rango_i >= 0.60
                        and mecha_sup_i <= 0.10 * rango_i):
                    alcistas[i] = "DragonflyDoji"

            df["patron_alcista"] = pd.array(alcistas, dtype=object)
            df["patron_bajista"] = pd.array(bajistas, dtype=object)
            df["patron_bonus"]   = [
                self.BONUS_PATRON if (a or b) else 0
                for a, b in zip(alcistas, bajistas)
            ]
            df["patron_fuerza_alcista"] = pd.array(
                [_FUERZA_PATRON.get(a) if a else None for a in alcistas], dtype=object
            )
            df["patron_fuerza_bajista"] = pd.array(
                [_FUERZA_PATRON.get(b) if b else None for b in bajistas], dtype=object
            )

        except Exception as e:
            print(f"[CandlePatterns] Error detectando patrones: {e}")
            df["patron_alcista"]        = None
            df["patron_bajista"]        = None
            df["patron_bonus"]          = 0
            df["patron_fuerza_alcista"] = None
            df["patron_fuerza_bajista"] = None

        return df

    def patron_en_fila(self, df: pd.DataFrame) -> tuple:
        """
        Atajo para leer el patrón de la última fila del DataFrame.
        Retorna (patron_alcista, patron_bajista, patron_bonus,
                 patron_fuerza_alcista, patron_fuerza_bajista).
        """
        if df is None or len(df) == 0:
            return None, None, 0, None, None
        ult = df.iloc[-1]
        alc = ult.get("patron_alcista", None)
        baj = ult.get("patron_bajista", None)
        bon = int(ult.get("patron_bonus", 0))
        fza = ult.get("patron_fuerza_alcista", None)
        fzb = ult.get("patron_fuerza_bajista", None)
        # Tratar NaN como None (pandas convierte None→NaN en columnas object)
        alc = None if (alc is None or isinstance(alc, float)) else alc
        baj = None if (baj is None or isinstance(baj, float)) else baj
        fza = None if (fza is None or isinstance(fza, float)) else fza
        fzb = None if (fzb is None or isinstance(fzb, float)) else fzb
        return alc, baj, bon, fza, fzb
