# engine.py — Motor de backtesting para estrategias forex.
# Simula operaciones sobre datos históricos usando una EstrategiaBase
# y calcula métricas de rendimiento.

import logging
import numpy as np
import pandas as pd
from datetime import timezone
from typing import Optional

from config import (
    CAPITAL_INICIAL,
    RIESGO_POR_OPERACION,
    RATIO_TP_SL,
    PERIODO_BACKTEST_AÑOS,
    POST_OPEN_CONFIANZA_MINIMA,
    obtener_fechas_backtest,
)
from data.fetcher import ObtenerDatos
from data.news_filter import NewsFilter
from indicators.indicators import aplicar_todos
from backtester.position_sizer import PositionSizer

_logger = logging.getLogger(__name__)


class Motor:
    """
    Motor de backtesting candle-by-candle para estrategias forex.

    Uso:
        motor     = Motor()
        resultado = motor.ejecutar_backtest(estrategia, "EURUSD", "1h")
    """

    # Número mínimo de velas de "calentamiento" antes de evaluar señales
    _VELAS_CALENTAMIENTO = 50

    # Ventanas de apertura (UTC) donde se exige confianza POST_OPEN_CONFIANZA_MINIMA
    # Londres: 07:00–07:30 | Nueva York: 13:00–13:30
    _VENTANAS_APERTURA_UTC = [(7, 0, 7, 30), (13, 0, 13, 30)]

    def __init__(self, capital_inicial: float = CAPITAL_INICIAL):
        self._capital_inicial = capital_inicial
        self._fetcher         = ObtenerDatos()
        self._sizer           = PositionSizer()
        self._news            = NewsFilter()

    def ejecutar_backtest(
        self,
        estrategia,
        par: str,
        timeframe: str = "1h",
        fecha_inicio: Optional[str] = None,
        fecha_fin: Optional[str] = None,
        callback_progreso=None,
    ) -> dict:
        """
        Ejecuta el backtest sobre datos históricos del par/timeframe.

        Retorna dict con claves:
            par, timeframe, estrategia, operaciones,
            win_rate, profit_factor, max_drawdown, sharpe,
            total_operaciones, pnl_total, capital_final,
            fecha_inicio, fecha_fin
        """
        if fecha_inicio is None or fecha_fin is None:
            fecha_inicio, fecha_fin = obtener_fechas_backtest()

        _logger.info(
            "Iniciando backtest %s %s → %s",
            par, timeframe, estrategia.obtener_nombre(),
        )
        try:
            df = self._fetcher.descargar(par, timeframe, PERIODO_BACKTEST_AÑOS)
            if df is None or df.empty:
                _logger.warning("Sin datos MT4 para %s (%s)", par, timeframe)
                return self._resultado_vacio(
                    par, timeframe, estrategia.obtener_nombre(), "Sin datos"
                )

            df = aplicar_todos(df)
            df = df.dropna().reset_index(drop=False)

            # Inicializar filtro de noticias en modo backtesting (proxy ATR)
            self._news.inicializar_backtesting(df)

            operaciones  = []
            capital      = self._capital_inicial
            en_operacion = False
            entrada      = {}
            total        = len(df)
            señales_filtradas_apertura  = 0
            señales_bloqueadas_rsi      = 0
            señales_bloqueadas_noticias = 0

            for i in range(self._VELAS_CALENTAMIENTO, total):
                if callback_progreso:
                    callback_progreso(int(i / total * 100))

                precio_actual = float(df.iloc[i]["Close"])

                # Evaluar cierre si hay operación abierta
                if en_operacion:
                    pnl, cerrada, motivo = self._gestionar_posicion(entrada, precio_actual)
                    if cerrada:
                        capital += pnl
                        operaciones.append({
                            "par":                  entrada["par"],
                            "timeframe":            entrada["timeframe"],
                            "tipo":                 entrada["tipo"],
                            "precio_entrada":       entrada["precio_entrada"],
                            "sl":                   entrada["sl_inicial"],
                            "tp1":                  entrada["tp1"],
                            "tp2":                  entrada["tp2"],
                            "tp":                   entrada["tp2"],
                            "lotes":                entrada["lotes_originales"],
                            "riesgo_usd":           entrada["riesgo_usd"],
                            "riesgo_pct_real":      entrada["riesgo_pct_real"],
                            "fecha_entrada":        entrada["fecha_entrada"],
                            "ventana_apertura":     entrada["ventana_apertura"],
                            "patron":               entrada["patron"],
                            "confianza":            entrada.get("confianza", 0.0),
                            "bloqueado_rsi_gate":   False,
                            "atr":                  entrada["atr"],
                            "tp1_alcanzado":        entrada["tp1_alcanzado"],
                            "cerrado_por_trailing": motivo == "trailing",
                            "motivo_cierre":        motivo,
                            "pnl":                  round(pnl, 2),
                            "resultado":            "WIN" if pnl > 0 else "LOSS",
                            "capital":              round(capital, 2),
                        })
                        en_operacion = False
                    continue

                # Evaluar señal de entrada en la ventana actual
                ventana    = df.iloc[:i].copy()
                resultado  = estrategia.calcular_señal(ventana)

                # Contabilizar bloqueos por RSI gate (antes de revisar NEUTRAL)
                if resultado.get("bloqueado_rsi_gate"):
                    señales_bloqueadas_rsi += 1

                señal      = resultado.get("señal", "NEUTRAL")

                if señal == "NEUTRAL":
                    continue

                # Determinar si la vela está en ventana de apertura
                ts_vela        = df.iloc[i].get("Datetime", None)
                en_apertura    = self._en_ventana_apertura(ts_vela)
                confianza_señal = float(resultado.get("confianza", 0.0))

                # Filtrar señales débiles en ventanas de apertura
                umbral = POST_OPEN_CONFIANZA_MINIMA / 100.0 if en_apertura else 0.0
                if en_apertura and confianza_señal < umbral:
                    señales_filtradas_apertura += 1
                    continue

                # Calcular niveles para gestión en 2 etapas (igual que Pepperstone)
                atr_actual = ventana["atr14"].iloc[-1] if "atr14" in ventana.columns else precio_actual * 0.001
                sl_dist    = max(atr_actual * 1.5, precio_actual * 0.0005)
                tp1_dist   = atr_actual * 1.0    # TP1 = ATR×1.0 → cierra 50%
                tp2_dist   = atr_actual * 2.0    # TP2 = ATR×2.0 → cierra resto

                # Filtro de noticias de alto impacto (proxy ATR en backtesting)
                if not self._news.is_safe_to_trade(ts_vela, par, atr_actual):
                    señales_bloqueadas_noticias += 1
                    continue

                # Tamaño de lote con PositionSizer (incluye límites de seguridad)
                sl_pips    = self._sizer.distancia_a_pips(sl_dist, par, precio_actual)
                tamaño     = self._sizer.calcular_lote(capital, sl_pips, par, precio_actual)
                riesgo_usd = self._sizer.riesgo_real_usd(tamaño, sl_pips, par, precio_actual)
                riesgo_pct = round(riesgo_usd / capital * 100, 3) if capital > 0 else 0.0

                fecha_str = str(df.iloc[i].get("Datetime", df.index[i]))

                # Leer patrón detectado por la estrategia (si viene en el resultado)
                patron = resultado.get("patron", None)

                if señal == "BUY":
                    sl_p  = precio_actual - sl_dist
                    tp1_p = precio_actual + tp1_dist
                    tp2_p = precio_actual + tp2_dist
                    entrada = {
                        "par":                  par,
                        "timeframe":            timeframe,
                        "tipo":                 "BUY",
                        "precio_entrada":       precio_actual,
                        "sl":                   sl_p,
                        "sl_inicial":           sl_p,
                        "tp":                   tp2_p,
                        "tp1":                  tp1_p,
                        "tp2":                  tp2_p,
                        "atr":                  atr_actual,
                        "lotes":                tamaño,
                        "lotes_originales":     tamaño,
                        "lotes_abiertos":       tamaño,
                        "riesgo_usd":           riesgo_usd,
                        "riesgo_pct_real":      riesgo_pct,
                        "indice_entrada":       i,
                        "fecha_entrada":        fecha_str,
                        "ventana_apertura":     en_apertura,
                        "patron":               patron,
                        "confianza":            confianza_señal,
                        "bloqueado_rsi_gate":   False,
                        "tp1_alcanzado":        False,
                        "trailing_nivel":       0,
                        "pnl_acumulado":        0.0,
                        "precio_max_favorable": precio_actual,
                    }
                    en_operacion = True

                elif señal == "SELL":
                    sl_p  = precio_actual + sl_dist
                    tp1_p = precio_actual - tp1_dist
                    tp2_p = precio_actual - tp2_dist
                    entrada = {
                        "par":                  par,
                        "timeframe":            timeframe,
                        "tipo":                 "SELL",
                        "precio_entrada":       precio_actual,
                        "sl":                   sl_p,
                        "sl_inicial":           sl_p,
                        "tp":                   tp2_p,
                        "tp1":                  tp1_p,
                        "tp2":                  tp2_p,
                        "atr":                  atr_actual,
                        "lotes":                tamaño,
                        "lotes_originales":     tamaño,
                        "lotes_abiertos":       tamaño,
                        "riesgo_usd":           riesgo_usd,
                        "riesgo_pct_real":      riesgo_pct,
                        "indice_entrada":       i,
                        "fecha_entrada":        fecha_str,
                        "ventana_apertura":     en_apertura,
                        "patron":               patron,
                        "confianza":            confianza_señal,
                        "bloqueado_rsi_gate":   False,
                        "tp1_alcanzado":        False,
                        "trailing_nivel":       0,
                        "pnl_acumulado":        0.0,
                        "precio_max_favorable": precio_actual,
                    }
                    en_operacion = True

            resultado = self._calcular_metricas(
                operaciones, capital, par, timeframe,
                estrategia.obtener_nombre(), fecha_inicio, fecha_fin,
                señales_filtradas_apertura, señales_bloqueadas_rsi,
                señales_bloqueadas_noticias,
            )
            self._persistir_backtest(resultado, estrategia.obtener_nombre())
            return resultado

        except Exception as e:
            return self._resultado_vacio(
                par, timeframe, estrategia.obtener_nombre(), str(e)
            )

    # ── Métodos privados ──────────────────────────────────────────────

    def _en_ventana_apertura(self, ts) -> bool:
        """
        Retorna True si el timestamp cae en la ventana de apertura de
        Londres (07:00–07:30 UTC) o Nueva York (13:00–13:30 UTC).
        Acepta pd.Timestamp, datetime, o string ISO.
        """
        if ts is None:
            return False
        try:
            if isinstance(ts, str):
                ts = pd.Timestamp(ts)
            if hasattr(ts, "tzinfo") and ts.tzinfo is None:
                ts = ts.tz_localize("UTC")
            elif hasattr(ts, "tzinfo") and ts.tzinfo is not None:
                ts = ts.tz_convert("UTC")
            hora, minuto = ts.hour, ts.minute
            for h_ini, m_ini, h_fin, m_fin in self._VENTANAS_APERTURA_UTC:
                inicio_min = h_ini * 60 + m_ini
                fin_min    = h_fin * 60 + m_fin
                actual_min = hora  * 60 + minuto
                if inicio_min <= actual_min < fin_min:
                    return True
        except Exception:
            pass
        return False

    def _gestionar_posicion(self, entrada: dict, precio: float) -> tuple:
        """
        Gestión completa de posición abierta: TP parcial en 2 etapas, trailing stop
        progresivo de 3 niveles y stop de emergencia tras TP1.

        Modifica `entrada` in-place (sl, lotes_abiertos, tp1_alcanzado, trailing_nivel,
        pnl_acumulado, precio_max_favorable).

        Retorna: (pnl_total, cerrada, motivo)
            motivo: 'sl' | 'trailing' | 'tp2' | 'emergencia' | 'tp1_parcial' (no cierra)
        """
        tipo   = entrada["tipo"]
        ent_p  = entrada["precio_entrada"]
        atr    = entrada["atr"]
        es_buy = tipo == "BUY"

        # ── Actualizar precio máximo favorable ───────────────────────
        if es_buy:
            entrada["precio_max_favorable"] = max(entrada["precio_max_favorable"], precio)
        else:
            entrada["precio_max_favorable"] = min(entrada["precio_max_favorable"], precio)

        # ── Trailing stop (3 niveles progresivos) ─────────────────────
        # Nivel 3 es dinámico — se actualiza en cada vela una vez activo
        sl_actual = entrada["sl"]
        nivel     = entrada["trailing_nivel"]

        if es_buy:
            if nivel == 3:
                # Dinámico: SL sigue precio − ATR×0.5
                nuevo_sl = precio - atr * 0.5
                if nuevo_sl > sl_actual:
                    entrada["sl"] = nuevo_sl
                    sl_actual     = nuevo_sl
            elif precio >= ent_p + atr * 1.5:
                nuevo_sl = precio - atr * 0.5
                if nuevo_sl > sl_actual:
                    entrada["sl"]            = nuevo_sl
                    entrada["trailing_nivel"] = 3
                    sl_actual                = nuevo_sl
            elif precio >= ent_p + atr * 1.0 and nivel < 2:
                nuevo_sl = ent_p + atr * 0.2
                if nuevo_sl > sl_actual:
                    entrada["sl"]            = nuevo_sl
                    entrada["trailing_nivel"] = 2
                    sl_actual                = nuevo_sl
            elif precio >= ent_p + atr * 0.5 and nivel < 1:
                nuevo_sl = ent_p - atr * 0.3
                if nuevo_sl > sl_actual:
                    entrada["sl"]            = nuevo_sl
                    entrada["trailing_nivel"] = 1
                    sl_actual                = nuevo_sl
        else:  # SELL — lógica simétrica
            if nivel == 3:
                nuevo_sl = precio + atr * 0.5
                if nuevo_sl < sl_actual:
                    entrada["sl"] = nuevo_sl
                    sl_actual     = nuevo_sl
            elif precio <= ent_p - atr * 1.5:
                nuevo_sl = precio + atr * 0.5
                if nuevo_sl < sl_actual:
                    entrada["sl"]            = nuevo_sl
                    entrada["trailing_nivel"] = 3
                    sl_actual                = nuevo_sl
            elif precio <= ent_p - atr * 1.0 and nivel < 2:
                nuevo_sl = ent_p - atr * 0.2
                if nuevo_sl < sl_actual:
                    entrada["sl"]            = nuevo_sl
                    entrada["trailing_nivel"] = 2
                    sl_actual                = nuevo_sl
            elif precio <= ent_p - atr * 0.5 and nivel < 1:
                nuevo_sl = ent_p + atr * 0.3
                if nuevo_sl < sl_actual:
                    entrada["sl"]            = nuevo_sl
                    entrada["trailing_nivel"] = 1
                    sl_actual                = nuevo_sl

        # ── TP1: cierre parcial del 50% ────────────────────────────────
        if not entrada["tp1_alcanzado"]:
            tp1 = entrada["tp1"]
            tp1_hit = (es_buy and precio >= tp1) or (not es_buy and precio <= tp1)
            if tp1_hit:
                lotes_tp1  = entrada["lotes_originales"] / 2.0
                factor_tp1 = lotes_tp1 * 100_000
                pnl_tp1 = round(
                    (tp1 - ent_p) * factor_tp1 if es_buy else (ent_p - tp1) * factor_tp1, 2
                )
                entrada["pnl_acumulado"]     += pnl_tp1
                entrada["lotes_abiertos"]     = lotes_tp1
                entrada["tp1_alcanzado"]      = True
                # Mover SL a breakeven — segunda mitad es "gratis"
                if es_buy:
                    entrada["sl"] = max(entrada["sl"], ent_p)
                else:
                    entrada["sl"] = min(entrada["sl"], ent_p)
                entrada["precio_max_favorable"] = tp1
                return 0.0, False, "tp1_parcial"

        # ── Stop de emergencia (solo después de TP1) ───────────────────
        if entrada["tp1_alcanzado"]:
            mov = abs(entrada["precio_max_favorable"] - ent_p)
            if mov > 0:
                reversion = (
                    (entrada["precio_max_favorable"] - precio) if es_buy
                    else (precio - entrada["precio_max_favorable"])
                )
                if reversion > 0.8 * mov:
                    factor_ab = entrada["lotes_abiertos"] * 100_000
                    pnl_resto = round(
                        (precio - ent_p) * factor_ab if es_buy else (ent_p - precio) * factor_ab, 2
                    )
                    return entrada["pnl_acumulado"] + pnl_resto, True, "emergencia"

        # ── SL (inicial o trailing) ────────────────────────────────────
        sl_tocado = (es_buy and precio <= sl_actual) or (not es_buy and precio >= sl_actual)
        if sl_tocado:
            factor_ab = entrada["lotes_abiertos"] * 100_000
            pnl_resto = round(
                (sl_actual - ent_p) * factor_ab if es_buy else (ent_p - sl_actual) * factor_ab, 2
            )
            motivo = "trailing" if entrada["trailing_nivel"] > 0 else "sl"
            return entrada["pnl_acumulado"] + pnl_resto, True, motivo

        # ── TP2: cierre del 50% restante ───────────────────────────────
        tp2 = entrada["tp2"]
        tp2_hit = (es_buy and precio >= tp2) or (not es_buy and precio <= tp2)
        if tp2_hit:
            factor_ab = entrada["lotes_abiertos"] * 100_000
            pnl_resto = round(
                (tp2 - ent_p) * factor_ab if es_buy else (ent_p - tp2) * factor_ab, 2
            )
            return entrada["pnl_acumulado"] + pnl_resto, True, "tp2"

        return 0.0, False, ""

    def _calcular_tamaño_lote(self,
                               capital: float,
                               sl_distancia: float,
                               precio: float) -> float:
        """
        Calcula el tamaño de lote según riesgo fijo del capital.
        Para pares con JPY el tamaño del pip es diferente.
        """
        riesgo_usd = capital * RIESGO_POR_OPERACION
        # Estimación del valor del pip (simplificada para pares USD)
        es_jpy    = precio > 50
        pip_size  = 0.01 if es_jpy else 0.0001
        pips_sl   = sl_distancia / pip_size
        valor_pip = 10.0  # USD por pip en lote estándar para majors USD

        lotes = riesgo_usd / (pips_sl * valor_pip) if pips_sl > 0 else 0.01
        return round(max(0.01, min(lotes, 10.0)), 2)

    def _calcular_metricas(
        self,
        operaciones: list,
        capital_final: float,
        par: str,
        timeframe: str,
        nombre_estrategia: str,
        fecha_inicio: str,
        fecha_fin: str,
        señales_filtradas_apertura: int = 0,
        señales_bloqueadas_rsi: int = 0,
        señales_bloqueadas_noticias: int = 0,
    ) -> dict:
        """Calcula todas las métricas de rendimiento del backtest."""
        if not operaciones:
            return self._resultado_vacio(
                par, timeframe, nombre_estrategia, "Sin operaciones generadas",
                señales_filtradas_apertura, señales_bloqueadas_rsi,
                señales_bloqueadas_noticias,
            )

        pnls      = [op["pnl"] for op in operaciones]
        ganancias = [p for p in pnls if p > 0]
        perdidas  = [p for p in pnls if p < 0]

        win_rate      = len(ganancias) / len(operaciones)
        profit_factor = (sum(ganancias) / abs(sum(perdidas))) if perdidas else float("inf")

        # Drawdown máximo sobre la curva de equity
        equity    = np.cumsum([self._capital_inicial] + pnls)
        pico      = np.maximum.accumulate(equity)
        drawdowns = (pico - equity) / pico
        max_dd    = float(drawdowns.max())

        # Sharpe ratio anualizado (simplificado)
        retornos = np.array(pnls) / self._capital_inicial
        sharpe   = (
            float(retornos.mean() / retornos.std() * np.sqrt(252))
            if retornos.std() > 0 else 0.0
        )

        # Métricas de gestión en 2 etapas
        n = len(operaciones)
        trades_tp1      = [op for op in operaciones if op.get("tp1_alcanzado")]
        trades_trailing = [op for op in operaciones if op.get("cerrado_por_trailing")]
        pct_tp1          = len(trades_tp1)      / n if n else 0.0
        pct_trailing     = len(trades_trailing) / n if n else 0.0

        # P&L adicional vs estrategia de TP único:
        # Para trades donde TP1 fue alcanzado pero NO se llegó al TP2, la gestión
        # evitó una pérdida potencial completa al SL original.
        pnl_adicional = 0.0
        for op in trades_tp1:
            if op.get("motivo_cierre") not in ("tp2",):
                atr_op    = op.get("atr", 0)
                lotes_op  = op.get("lotes", 0.01)
                # PnL de referencia con TP único: pérdida al SL original (peor caso)
                pnl_ref   = round(-(atr_op * 1.5) * lotes_op * 100_000, 2)
                pnl_adicional += op["pnl"] - pnl_ref

        # Métricas de tamaño de posición (PositionSizer)
        lotes_lista   = [op.get("lotes", 0) for op in operaciones]
        riesgo_lista  = [op.get("riesgo_pct_real", 0) for op in operaciones]
        lote_promedio        = round(sum(lotes_lista)  / n, 3) if n else 0.0
        riesgo_real_promedio = round(sum(riesgo_lista) / n, 3) if n else 0.0

        return {
            "par":                        par,
            "timeframe":                  timeframe,
            "estrategia":                 nombre_estrategia,
            "operaciones":                operaciones,
            "win_rate":                   round(win_rate, 4),
            "profit_factor":              round(min(profit_factor, 999.0), 2),
            "max_drawdown":               round(max_dd, 4),
            "sharpe":                     round(sharpe, 2),
            "total_operaciones":          len(operaciones),
            "pnl_total":                  round(sum(pnls), 2),
            "capital_final":              round(capital_final, 2),
            "fecha_inicio":               fecha_inicio,
            "fecha_fin":                  fecha_fin,
            "señales_filtradas_apertura": señales_filtradas_apertura,
            "señales_bloqueadas_rsi":     señales_bloqueadas_rsi,
            "pct_tp1":                    round(pct_tp1, 4),
            "pct_trailing_stop":          round(pct_trailing, 4),
            "pnl_adicional_gestion":      round(pnl_adicional, 2),
            "lote_promedio":              lote_promedio,
            "riesgo_real_promedio":       riesgo_real_promedio,
            "señales_bloqueadas_noticias": señales_bloqueadas_noticias,
        }

    def _resultado_vacio(self,
                          par: str,
                          timeframe: str,
                          nombre: str,
                          razon: str,
                          señales_filtradas_apertura: int = 0,
                          señales_bloqueadas_rsi: int = 0,
                          señales_bloqueadas_noticias: int = 0) -> dict:
        """Resultado vacío con indicación del error."""
        return {
            "par":                        par,
            "timeframe":                  timeframe,
            "estrategia":                 nombre,
            "operaciones":                [],
            "win_rate":                   0.0,
            "profit_factor":              0.0,
            "max_drawdown":               0.0,
            "sharpe":                     0.0,
            "total_operaciones":          0,
            "pnl_total":                  0.0,
            "capital_final":              self._capital_inicial,
            "fecha_inicio":               "",
            "fecha_fin":                  "",
            "señales_filtradas_apertura":  señales_filtradas_apertura,
            "señales_bloqueadas_rsi":      señales_bloqueadas_rsi,
            "señales_bloqueadas_noticias": señales_bloqueadas_noticias,
            "pct_tp1":                    0.0,
            "pct_trailing_stop":          0.0,
            "pnl_adicional_gestion":      0.0,
            "lote_promedio":              0.0,
            "riesgo_real_promedio":       0.0,
            "error":                      razon,
        }

    def _persistir_backtest(self, resultado: dict, nombre_estrategia: str) -> None:
        """
        Guarda el run y sus operaciones individuales en la base de datos.
        Los errores se absorben para no interrumpir el flujo del backtest.
        """
        try:
            if resultado.get("total_operaciones", 0) == 0:
                return

            from data.database import TradeDatabase
            db     = TradeDatabase()
            id_run = db.guardar_run(resultado)

            for op in resultado.get("operaciones", []):
                db.guardar_trade(op, estrategia=nombre_estrategia)

            filtradas = resultado.get("señales_filtradas_apertura", 0)
            bloq_rsi  = resultado.get("señales_bloqueadas_rsi", 0)
            bloq_news = resultado.get("señales_bloqueadas_noticias", 0)

            _logger.info(
                "Backtest guardado: run_id=%d %s %s %s trades=%d wr=%.1f%% pf=%.2f pnl=$%.2f",
                id_run,
                resultado.get("par"), resultado.get("timeframe"), nombre_estrategia,
                resultado.get("total_operaciones", 0),
                resultado.get("win_rate", 0) * 100,
                resultado.get("profit_factor", 0),
                resultado.get("pnl_total", 0),
            )
            if filtradas > 0:
                _logger.warning("Señales filtradas por ventana apertura: %d", filtradas)
            if bloq_rsi > 0:
                _logger.warning("Señales bloqueadas por RSI gate: %d", bloq_rsi)
            if bloq_news > 0:
                _logger.warning("Señales bloqueadas por noticias: %d", bloq_news)

        except Exception as e:
            _logger.warning("No se pudo persistir backtest en DB: %s", e)
