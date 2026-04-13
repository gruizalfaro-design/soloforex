# estrategia_forex.py — Estrategia de divisas para forex-strategy-lab
# Porta la lógica de AnalisisTradingView_Pepperstone/backend/strategy_forex.py
# como clase que hereda de EstrategiaBase.
#
# Versión: 3.7 (idéntica a Pepperstone)
# Indicadores: EMA50 (1H), ATR14 (15M), ADX14 (15M)
# Requiere datos multi-timeframe: {"15m": df, "1h": df, "4h": df}

from datetime import datetime, timezone

import pandas as pd

from strategies.base_strategy import EstrategiaBase
from indicators.indicators import (
    calcular_ema, calcular_rsi, calcular_macd,
    calcular_atr, calcular_adx, CandlePatterns,
)
from config import (
    CONFIANZA_MINIMA, CONFIANZA_MINIMA_CONSERVADOR, MODO_CONSERVADOR,
    ZONA_GRIS_MIN, ZONA_GRIS_MAX, PATRON_BONUS_CONFIANZA,
    RATIO_TP_SL,
    SL_FOREX_ATR_MULT, SL_FOREX_ATR_MULT_JPY, TP_FOREX_ATR_MULT,
    SL_FOREX_PIPS_MIN, SL_FOREX_PIPS_MAX,
    ADX_FOREX_UMBRAL,
    RSI_FOREX_MOMENTUM_MIN, RSI_FOREX_MOMENTUM_MAX, RSI_FOREX_PENALIZACION,
    RSI_SLOPE_LOOKBACK, RSI_SLOPE_UMBRAL, RSI_SLOPE_PENALIZACION,
    EMA200_FOREX_PENALIZACION,
    MTF_PENALIZACION_FOREX,
    MACD_DIVERGENCIA_LOOKBACK, MACD_DIVERGENCIA_PENALIZACION,
    MACD_1H_FOREX_BONUS,
    ATR_EXPANSION_MIN_MULT, ATR_EXPANSION_BONUS,
    SESION_FOREX_FILTRO_ACTIVO,
    SESION_FOREX_EVITAR_UTC, SESION_FOREX_BONUS_RANGO_UTC,
    SESION_FOREX_PENALIZACION_ASIATICA, SESION_FOREX_BONUS_PUNTOS,
    PARES_ACTIVOS_SESION_ASIATICA,
)


def _preparar_df(df: pd.DataFrame) -> pd.DataFrame:
    """
    Aplica los indicadores necesarios al DataFrame si no están presentes.
    Acepta DataFrames con columnas en mayúsculas (Open/High/Low/Close/Volume).
    """
    df = df.copy()
    if "ema50" not in df.columns:
        df = calcular_ema(df, 50)
    if "ema200" not in df.columns:
        df = calcular_ema(df, 200)
    if "rsi14" not in df.columns:
        df = calcular_rsi(df)
    if "macd_hist" not in df.columns:
        df = calcular_macd(df)
    if "atr14" not in df.columns:
        df = calcular_atr(df)
    if "adx14" not in df.columns:
        df = calcular_adx(df)
    return df


class EstrategiaForexMT4(EstrategiaBase):
    """
    Estrategia forex v3.7 con confianza ponderada — idéntica a Pepperstone producción.

    Componentes de confianza base (100 puntos):
      C1: EMA50 dirección (1H)       = 50 pts
      C2: ATR estable (15M)          = 25 pts
      C3: ADX ≥ 25 (15M)            = 25 pts

    Penalizaciones post-base:
      P1: RSI momentum contradictorio (15M) = −20 pts
      P2: RSI slope decelerando (15M)       = −5 pts  (lookback=3, umbral=2.0)
      P3: EMA200 macro adversa (1H)         = −25 pts
      P4: MACD H4 opuesto                   = −15 pts
      P5: Divergencia MACD (15M)            = −15 pts

    Bonus post-penalización:
      B1: MACD 1H confirma                  = +10 pts
      B2: ATR en expansión controlada       = +5 pts
      F6: Overlap Londres-NY                = +5 pts

    Zona gris  (67–75%): requiere patrón de vela confirmatorio (MODO_CONSERVADOR).
    Zona fuerte (≥75%):  señal válida; patrón agrega +10 pts adicionales si presente.
    """

    def __init__(self, par: str = "EURUSD"):
        self._par        = par
        self._nombre     = f"ForexMT4-v3.7 ({par})"
        self._parametros = {
            "par":                   par,
            "version":               "3.7",
            "adx_umbral":            ADX_FOREX_UMBRAL,
            "rsi_momentum_min":      RSI_FOREX_MOMENTUM_MIN,
            "rsi_momentum_max":      RSI_FOREX_MOMENTUM_MAX,
            "confianza_minima":      CONFIANZA_MINIMA,
            "modo_conservador":      MODO_CONSERVADOR,
        }

    def obtener_nombre(self) -> str:
        return self._nombre

    def obtener_parametros(self) -> dict:
        return self._parametros

    # ── Interfaz simple (EstrategiaBase) ─────────────────────────────
    # Usa solo el DataFrame de entrada (1H) — para backtesting histórico.
    # Lógica simplificada sin MTF.

    def calcular_señal(self, df: pd.DataFrame) -> dict:
        """
        Evalúa señal usando un único DataFrame (1H).
        Incluye C1 (EMA50), C2 (ATR), C3 (ADX) y penalizaciones P1-P3.
        Para señales completas con MTF usar evaluar_multitf().
        """
        if df is None or len(df) < 60:
            return self.resultado_neutral("Datos insuficientes")

        try:
            df1h = _preparar_df(df)
            resultado = self._evaluar_df_unico(df1h, self._par)
            return self.aplicar_rsi_gate(df1h, resultado)
        except Exception as e:
            return self.resultado_neutral(f"Error en evaluación: {e}")

    # ── Interfaz MTF para señales en vivo desde MT4 ──────────────────

    def evaluar_multitf(self, datos: dict, ticker: str = None) -> dict:
        """
        Evaluación completa multi-timeframe v3.7.

        Args:
            datos:  dict con claves "15m", "1h", "4h" → pd.DataFrame OHLCV
            ticker: símbolo MT4 (si omitido usa self._par)

        Returns:
            dict con claves: señal, confianza, razon, precio, sl, tp, sl_pips, tp_pips
        """
        par = ticker or self._par

        df_1h  = datos.get("1h")
        df_15m = datos.get("15m")
        df_4h  = datos.get("4h")

        if df_1h is None or df_15m is None:
            return self.resultado_neutral("Datos insuficientes (1H o 15M faltantes)")

        try:
            df_1h  = _preparar_df(df_1h)
            df_15m = _preparar_df(df_15m)
            if df_4h is not None:
                df_4h = _preparar_df(df_4h)

            resultado = self._evaluar_forex_v37(par, df_1h, df_15m, df_4h)
            return self.aplicar_rsi_gate(df_15m, resultado)

        except Exception as e:
            return self.resultado_neutral(f"Error evaluar_multitf: {e}")

    # ── Lógica de evaluación interna ─────────────────────────────────

    def _evaluar_df_unico(self, df: pd.DataFrame, par: str) -> dict:
        """Evaluación simplificada usando un solo DataFrame."""
        df_valido = df.dropna(subset=["ema50"]) if "ema50" in df.columns else df
        if len(df_valido) < 5:
            return self.resultado_neutral("EMA50 sin datos suficientes")

        ult = df_valido.iloc[-1]
        ema50   = float(ult["ema50"])
        precio  = float(ult["Close"])

        atr_col = "atr14" if "atr14" in df.columns else None
        atr     = float(ult[atr_col]) if atr_col else precio * 0.001
        atr_prom = float(df[atr_col].iloc[-5:].mean()) if atr_col else atr
        atr_estable = atr <= atr_prom * 1.5 if atr_prom > 0 else True

        adx_15m = 0.0
        if "adx14" in df.columns:
            adx_s = df["adx14"].dropna()
            if len(adx_s) > 0:
                adx_15m = float(adx_s.iloc[-1])
        adx_ok = adx_15m >= ADX_FOREX_UMBRAL

        ema_buy  = precio > ema50
        ema_sell = precio < ema50

        conf_buy  = (50 if ema_buy  else 0) + (25 if atr_estable else 0) + (25 if adx_ok else 0)
        conf_sell = (50 if ema_sell else 0) + (25 if atr_estable else 0) + (25 if adx_ok else 0)

        # P1: RSI momentum
        rsi_val = 50.0
        if "rsi14" in df.columns:
            rsi_s = df["rsi14"].dropna()
            if len(rsi_s) > 0:
                rsi_val = float(rsi_s.iloc[-1])
                if ema_buy and rsi_val < RSI_FOREX_MOMENTUM_MIN:
                    conf_buy -= RSI_FOREX_PENALIZACION
                elif ema_sell and rsi_val > RSI_FOREX_MOMENTUM_MAX:
                    conf_sell -= RSI_FOREX_PENALIZACION

        # P3: EMA200 macro
        if "ema200" in df.columns:
            ema200_s = df["ema200"].dropna()
            if len(ema200_s) > 0:
                ema200 = float(ema200_s.iloc[-1])
                if ema_buy and precio < ema200:
                    conf_buy -= EMA200_FOREX_PENALIZACION
                elif ema_sell and precio > ema200:
                    conf_sell -= EMA200_FOREX_PENALIZACION

        # B3: Patrón de vela — aplicado como overlay después del score base
        patron_alcista = patron_bajista = None
        patron_bonus_pts = 0
        try:
            df_patron = CandlePatterns().detect(df)
            patron_alcista, patron_bajista, _ = CandlePatterns().patron_en_fila(df_patron)
        except Exception:
            pass

        conf_max = max(conf_buy, conf_sell)
        if conf_max < ZONA_GRIS_MIN:
            return self.resultado_neutral(
                f"Confianza insuficiente ({conf_max}%) — "
                f"EMA50 {'✓' if ema_buy or ema_sell else '✗'} | "
                f"ATR {'estable' if atr_estable else 'volátil'} | "
                f"ADX={adx_15m:.0f}"
            )

        señal     = "BUY" if conf_buy >= conf_sell else "SELL"
        confianza = min(100, conf_buy if señal == "BUY" else conf_sell)

        patron_activo = (patron_alcista if señal == "BUY" else patron_bajista) or None

        # Zona gris (67–75%): requiere patrón en MODO_CONSERVADOR
        if MODO_CONSERVADOR and ZONA_GRIS_MIN <= confianza < ZONA_GRIS_MAX:
            if patron_activo is None:
                return self.resultado_neutral(
                    f"Zona gris {confianza}% sin patrón confirmatorio | "
                    f"EMA50 {'✓' if ema_buy or ema_sell else '✗'} | ADX={adx_15m:.0f}"
                )
            confianza        = min(100, confianza + PATRON_BONUS_CONFIANZA)
            patron_bonus_pts = PATRON_BONUS_CONFIANZA
        elif patron_activo is not None:
            confianza        = min(100, confianza + PATRON_BONUS_CONFIANZA)
            patron_bonus_pts = PATRON_BONUS_CONFIANZA

        # SL/TP con multiplicadores alineados a Pepperstone
        sl_mult = SL_FOREX_ATR_MULT_JPY if precio > 50 else SL_FOREX_ATR_MULT
        sl_dist = max(atr * sl_mult, precio * 0.0005)
        tp_dist = atr * TP_FOREX_ATR_MULT

        patron_activo = (patron_alcista if señal == "BUY" else patron_bajista) or None
        razon_patron_txt = (
            f" | PATRON+{patron_bonus_pts}pts {patron_activo}" if patron_bonus_pts else ""
        )

        pip_size = 0.01 if precio > 50 else 0.0001
        sl_precio  = (precio - sl_dist) if señal == "BUY" else (precio + sl_dist)
        tp_precio  = (precio + tp_dist) if señal == "BUY" else (precio - tp_dist)
        tp1_precio = (precio + sl_dist * 1.5) if señal == "BUY" else (precio - sl_dist * 1.5)
        tp2_precio = tp_precio  # TP2 = objetivo final (= tp a R:R 2.0)

        return {
            "señal":          señal,
            "confianza":      confianza / 100.0,
            "razon":          (
                f"EMA50 {'>' if señal == 'BUY' else '<'} precio | "
                f"ADX={adx_15m:.0f} | RSI={rsi_val:.0f}"
                + razon_patron_txt
            ),
            "precio":         round(precio, 5),
            "sl":             round(sl_precio, 5),
            "tp":             round(tp_precio, 5),
            "tp1":            round(tp1_precio, 5),
            "tp2":            round(tp2_precio, 5),
            "sl_pips":        round(sl_dist / pip_size, 1),
            "tp_pips":        round(tp_dist / pip_size, 1),
            "patron":         patron_activo,
            "patron_alcista": patron_alcista,
            "patron_bajista": patron_bajista,
        }

    def _evaluar_forex_v37(
        self,
        par: str,
        df_1h: pd.DataFrame,
        df_15m: pd.DataFrame,
        df_4h: pd.DataFrame | None,
    ) -> dict:
        """Lógica completa v3.7 con todos los componentes y filtros MTF."""

        # ── Extraer valores base de 1H ─────────────────────────────────
        df1h_valido = df_1h.dropna(subset=["ema50"]) if "ema50" in df_1h.columns else df_1h
        if len(df1h_valido) < 5:
            return self.resultado_neutral("EMA50 (1H) sin datos suficientes")

        ult_1h  = df1h_valido.iloc[-1]
        ema50   = float(ult_1h["ema50"])

        ema200_1h = None
        if "ema200" in df_1h.columns:
            s = df_1h["ema200"].dropna()
            if len(s) > 0:
                ema200_1h = float(s.iloc[-1])

        macd_hist_1h = None
        if "macd_hist" in df_1h.columns:
            s = df_1h["macd_hist"].dropna()
            if len(s) > 0:
                macd_hist_1h = float(s.iloc[-1])

        # ── Extraer valores de 15M ─────────────────────────────────────
        df15m_valido = df_15m.dropna(subset=["atr14"]) if "atr14" in df_15m.columns else df_15m
        if len(df15m_valido) < 5:
            return self.resultado_neutral("ATR (15M) sin datos suficientes")

        ult_15m   = df15m_valido.iloc[-1]
        precio    = float(ult_15m["Close"])
        atr       = float(ult_15m["atr14"]) if "atr14" in df15m_valido.columns else 0.0
        atr_prom  = float(df15m_valido["atr14"].iloc[-5:].mean()) if "atr14" in df15m_valido.columns else 0.0
        atr_estable = atr <= atr_prom * 1.5 if atr_prom > 0 else True

        adx_15m = 0.0
        if "adx14" in df_15m.columns:
            s = df_15m["adx14"].dropna()
            if len(s) > 0:
                adx_15m = float(s.iloc[-1])
        adx_ok = adx_15m >= ADX_FOREX_UMBRAL

        # ── Confianza base C1+C2+C3 ───────────────────────────────────
        ema_buy  = precio > ema50
        ema_sell = precio < ema50

        conf_buy  = (50 if ema_buy  else 0) + (25 if atr_estable else 0) + (25 if adx_ok else 0)
        conf_sell = (50 if ema_sell else 0) + (25 if atr_estable else 0) + (25 if adx_ok else 0)

        # ── P1: RSI momentum ──────────────────────────────────────────
        rsi_15m = 50.0
        rsi_pen = False
        rsi_slope_pen = False
        if "rsi14" in df_15m.columns:
            rsi_s = df_15m["rsi14"].dropna()
            if len(rsi_s) > 0:
                rsi_15m = float(rsi_s.iloc[-1])
                if ema_buy and rsi_15m < RSI_FOREX_MOMENTUM_MIN:
                    conf_buy -= RSI_FOREX_PENALIZACION
                    rsi_pen   = True
                elif ema_sell and rsi_15m > RSI_FOREX_MOMENTUM_MAX:
                    conf_sell -= RSI_FOREX_PENALIZACION
                    rsi_pen    = True

                # P2: RSI slope
                if len(rsi_s) > RSI_SLOPE_LOOKBACK:
                    rsi_slope = rsi_15m - float(rsi_s.iloc[-(RSI_SLOPE_LOOKBACK + 1)])
                    if ema_buy and rsi_15m >= RSI_FOREX_MOMENTUM_MIN and rsi_slope < -RSI_SLOPE_UMBRAL:
                        conf_buy       -= RSI_SLOPE_PENALIZACION
                        rsi_slope_pen   = True
                    elif ema_sell and rsi_15m <= RSI_FOREX_MOMENTUM_MAX and rsi_slope > RSI_SLOPE_UMBRAL:
                        conf_sell      -= RSI_SLOPE_PENALIZACION
                        rsi_slope_pen   = True

        # ── P3: EMA200 macro ──────────────────────────────────────────
        ema200_pen = False
        if ema200_1h is not None:
            if ema_buy and precio < ema200_1h:
                conf_buy  -= EMA200_FOREX_PENALIZACION
                ema200_pen = True
            elif ema_sell and precio > ema200_1h:
                conf_sell -= EMA200_FOREX_PENALIZACION
                ema200_pen = True

        # ── P4: MTF H4 MACD ───────────────────────────────────────────
        if df_4h is not None and "macd_hist" in df_4h.columns:
            df4h_macd = df_4h.dropna(subset=["macd_hist"])
            if len(df4h_macd) >= 1:
                h4_hist = float(df4h_macd.iloc[-1]["macd_hist"])
                if conf_buy > conf_sell and h4_hist < 0:
                    conf_buy -= MTF_PENALIZACION_FOREX
                elif conf_sell > conf_buy and h4_hist > 0:
                    conf_sell -= MTF_PENALIZACION_FOREX

        # ── P5: Divergencia MACD (15M) ────────────────────────────────
        if "macd_hist" in df_15m.columns:
            df15m_macd = df_15m.dropna(subset=["macd_hist", "Close"])
            if len(df15m_macd) >= MACD_DIVERGENCIA_LOOKBACK:
                v = df15m_macd.iloc[-MACD_DIVERGENCIA_LOOKBACK:]
                p_ini, p_fin = float(v.iloc[0]["Close"]), float(v.iloc[-1]["Close"])
                h_ini, h_fin = float(v.iloc[0]["macd_hist"]), float(v.iloc[-1]["macd_hist"])
                if p_fin > p_ini and h_fin < h_ini and conf_buy > conf_sell:
                    conf_buy -= MACD_DIVERGENCIA_PENALIZACION
                elif p_fin < p_ini and h_fin > h_ini and conf_sell > conf_buy:
                    conf_sell -= MACD_DIVERGENCIA_PENALIZACION

        # ── B1: MACD 1H bonus ─────────────────────────────────────────
        macd1h_bonus = False
        if macd_hist_1h is not None:
            if conf_buy > conf_sell and macd_hist_1h > 0:
                conf_buy    += MACD_1H_FOREX_BONUS
                macd1h_bonus = True
            elif conf_sell > conf_buy and macd_hist_1h < 0:
                conf_sell   += MACD_1H_FOREX_BONUS
                macd1h_bonus = True

        # ── B2: ATR expansión ─────────────────────────────────────────
        atr_exp_bonus = False
        if atr_prom > 0 and atr >= atr_prom * ATR_EXPANSION_MIN_MULT:
            if conf_buy > conf_sell and ema_buy and adx_ok:
                conf_buy     += ATR_EXPANSION_BONUS
                atr_exp_bonus = True
            elif conf_sell > conf_buy and ema_sell and adx_ok:
                conf_sell    += ATR_EXPANSION_BONUS
                atr_exp_bonus = True

        # ── B3: Patrón de vela confirmatorio (15M) ───────────────────
        # Detectado ANTES de la decisión final — aplicado como overlay post-score
        # (mismo flujo que Pepperstone: _aplicar_patron después de evaluar_forex)
        patron_alcista = patron_bajista = None
        patron_fuerza_alcista = patron_fuerza_bajista = None
        try:
            df15m_patron = CandlePatterns().detect(df_15m)
            patron_alcista, patron_bajista, _, patron_fuerza_alcista, patron_fuerza_bajista = (
                CandlePatterns().patron_en_fila(df15m_patron)
            )
        except Exception:
            pass

        # ── F6: Filtro de sesión ──────────────────────────────────────
        ses_pen = ses_bonus = False
        if SESION_FOREX_FILTRO_ACTIVO:
            hora_utc = datetime.now(timezone.utc).hour
            es_asiatico = par in PARES_ACTIVOS_SESION_ASIATICA
            h_ini_ev, h_fin_ev = SESION_FOREX_EVITAR_UTC
            h_ini_bon, h_fin_bon = SESION_FOREX_BONUS_RANGO_UTC

            if not es_asiatico and h_ini_ev <= hora_utc < h_fin_ev:
                conf_buy  -= SESION_FOREX_PENALIZACION_ASIATICA
                conf_sell -= SESION_FOREX_PENALIZACION_ASIATICA
                ses_pen    = True
            elif h_ini_bon <= hora_utc < h_fin_bon:
                if conf_buy > conf_sell:
                    conf_buy  += SESION_FOREX_BONUS_PUNTOS
                elif conf_sell > conf_buy:
                    conf_sell += SESION_FOREX_BONUS_PUNTOS
                ses_bonus = True

        # ── Log diagnóstico ───────────────────────────────────────────
        print(
            f"[DIAG] {par} | precio={precio:.5f} EMA50={ema50:.5f} "
            f"({'>' if ema_buy else '<'}EMA50) | "
            f"ATR={atr:.5f} {'estable' if atr_estable else 'volátil'} | "
            f"ADX={adx_15m:.1f} {'✓' if adx_ok else '✗'} | "
            f"RSI={rsi_15m:.1f}{' −'+str(RSI_FOREX_PENALIZACION) if rsi_pen else ''}"
            f"{'−'+str(RSI_SLOPE_PENALIZACION)+' slope' if rsi_slope_pen else ''} | "
            f"EMA200={'−'+str(EMA200_FOREX_PENALIZACION) if ema200_pen else '✓'} | "
            f"MACD1H={'+'+str(MACD_1H_FOREX_BONUS) if macd1h_bonus else '—'} | "
            f"conf_buy={conf_buy} conf_sell={conf_sell}"
        )

        # ── Decisión final ────────────────────────────────────────────
        conf_max = max(conf_buy, conf_sell)
        if conf_max < ZONA_GRIS_MIN:
            return self.resultado_neutral(
                f"Confianza {conf_max}% < {ZONA_GRIS_MIN}% mínimo | "
                f"EMA50 {'✓' if ema_buy or ema_sell else '✗'} | "
                f"ATR {'estable' if atr_estable else 'volátil'} | "
                f"ADX={adx_15m:.0f}"
            )

        señal     = "BUY" if conf_buy >= conf_sell else "SELL"
        confianza = min(100, conf_buy if señal == "BUY" else conf_sell)

        patron_activo    = (patron_alcista if señal == "BUY" else patron_bajista) or None
        patron_fuerza    = (patron_fuerza_alcista if señal == "BUY" else patron_fuerza_bajista) or None
        patron_bonus_pts = 0

        # Zona gris (67–75%): requiere patrón en MODO_CONSERVADOR
        if MODO_CONSERVADOR and ZONA_GRIS_MIN <= confianza < ZONA_GRIS_MAX:
            if patron_activo is None:
                return self.resultado_neutral(
                    f"Zona gris {confianza}% sin patrón confirmatorio | "
                    f"EMA50 {'✓' if ema_buy or ema_sell else '✗'} | "
                    f"ADX={adx_15m:.0f}"
                )
            confianza        = min(100, confianza + PATRON_BONUS_CONFIANZA)
            patron_bonus_pts = PATRON_BONUS_CONFIANZA
        elif patron_activo is not None:
            # Zona fuerte (≥75%) con patrón → bonus adicional
            confianza        = min(100, confianza + PATRON_BONUS_CONFIANZA)
            patron_bonus_pts = PATRON_BONUS_CONFIANZA

        # ── SL/TP con multiplicadores alineados a Pepperstone ─────────
        # pip_size se calcula primero para aplicar guardrails en pips
        pip_size  = 0.01 if precio > 50 else 0.0001
        atr_sl    = atr if atr > 0 else precio * 0.001
        sl_mult   = SL_FOREX_ATR_MULT_JPY if precio > 50 else SL_FOREX_ATR_MULT
        sl_dist   = max(atr_sl * sl_mult, precio * 0.0005)

        # Guardrails: SL mínimo 8 pips / máximo 25 pips (idéntico a Pepperstone)
        sl_dist   = max(sl_dist, SL_FOREX_PIPS_MIN * pip_size)
        sl_dist   = min(sl_dist, SL_FOREX_PIPS_MAX * pip_size)

        tp_dist  = atr_sl * TP_FOREX_ATR_MULT

        # TP1 (parcial, R:R 1.5) y TP2 (objetivo final, R:R 2.0)
        tp1_dist = sl_dist * 1.5
        tp2_dist = sl_dist * 2.0

        # Escalar pips: pip_size ya calculado antes de los guardrails
        sl_pips    = round(sl_dist / pip_size, 1)
        tp_pips    = round(tp_dist / pip_size, 1)

        sl_precio  = (precio - sl_dist)  if señal == "BUY" else (precio + sl_dist)
        tp_precio  = (precio + tp_dist)  if señal == "BUY" else (precio - tp_dist)
        tp1_precio = (precio + tp1_dist) if señal == "BUY" else (precio - tp1_dist)
        tp2_precio = (precio + tp2_dist) if señal == "BUY" else (precio - tp2_dist)

        razon = (
            f"EMA50{'>' if señal == 'BUY' else '<'}precio ✓ (50%) | "
            f"ATR {'✓' if atr_estable else '✗'} (25%) | "
            f"ADX={adx_15m:.0f} {'✓' if adx_ok else '✗'} (25%) | "
            f"RSI={rsi_15m:.0f}{' −'+str(RSI_FOREX_PENALIZACION)+'%' if rsi_pen else ''}"
            f"{' slope−'+str(RSI_SLOPE_PENALIZACION)+'%' if rsi_slope_pen else ''} | "
            f"EMA200 {'−'+str(EMA200_FOREX_PENALIZACION)+'%' if ema200_pen else '✓'} | "
            f"MACD1H {'+'+str(MACD_1H_FOREX_BONUS)+'%' if macd1h_bonus else '—'}"
            f"{' | ATR-EXP+'+str(ATR_EXPANSION_BONUS)+'%' if atr_exp_bonus else ''}"
            f"{' | SES−'+str(SESION_FOREX_PENALIZACION_ASIATICA)+'%' if ses_pen else ''}"
            f"{' | SES+'+str(SESION_FOREX_BONUS_PUNTOS)+'%' if ses_bonus else ''}"
            f"{' | PATRON+'+str(patron_bonus_pts)+'pts '+str(patron_activo)+'('+str(patron_fuerza)+')' if patron_bonus_pts else ''}"
            f" | ATR={atr:.5f}"
        )

        return {
            "señal":                señal,
            "confianza":            confianza / 100.0,
            "razon":                razon,
            "precio":               round(precio, 5),
            "sl":                   round(sl_precio, 5),
            "tp":                   round(tp_precio, 5),
            "tp1":                  round(tp1_precio, 5),
            "tp2":                  round(tp2_precio, 5),
            "sl_pips":              sl_pips,
            "tp_pips":              tp_pips,
            "patron":               patron_activo,
            "patron_fuerza":        patron_fuerza,
            "patron_alcista":       patron_alcista,
            "patron_bajista":       patron_bajista,
            "timestamp":            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
