# mt4_source.py — Fuente de datos MT4 para forex-strategy-lab
# Adaptado de AnalisisTradingView_Pepperstone para uso exclusivo con Pepperstone MT4.
# Envuelve DWX_ZeroMQ_Connector_v2_0_1_RC8.py con una interfaz limpia para solicitar
# datos OHLCV forex y enviar órdenes.
#
# Protocolo: PUSH socket para comandos → EA MT4; PULL socket para respuestas.
# Requiere DWX_ZeroMQ_Server_v2.0.1_RC8.mq4 corriendo en MT4 Pepperstone.
#
# NOTA DE TIMEFRAMES — valores enteros usados por MQL4 (DWX EA):
#   M15=15, M30=30, H1=60, H4=240, D1=1440

import time
import threading
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from threading import Lock

from config import (
    MT4_PORT_PUSH, MT4_PORT_PULL, MT4_PORT_SUB,
    MT4_HOST, MT4_RECONNECT_SECONDS, MT4_RECONNECT_BACKOFF_MAX,
    ZMQ_TIMEOUT_MS, ZMQ_HIST_TIMEOUT_SIN_FALLBACK_MS,
    ZMQ_HIST_REINTENTOS, ZMQ_PULL_LOG,
)

# ── Constantes de gestión de órdenes ─────────────────────────────────
MAGIC_NUMBER = 20250001   # identificador del EA en la plataforma MT4
MAX_LOT_SIZE = 10.0       # tamaño máximo de lote permitido

# Mapeo de identificadores de timeframe (string) → valor entero MQL4
_TF_MAP = {
    "1M":  1,
    "5M":  5,
    "15M": 15,
    "30M": 30,
    "1H":  60,
    "4H":  240,
    "1D":  1440,
}

# Mapeo inverso: valor MQL4 → sufijo que usa el EA en _symbol de respuesta HIST
_TF_MQL4_A_SUFIJO = {
    1:    "M1",
    5:    "M5",
    15:   "M15",
    30:   "M30",
    60:   "H1",
    240:  "H4",
    1440: "D1",
}

# Mapeo de intervalos de timeframe (string) → identificador interno
_TF_STR_MAP = {
    "1m":  "1M",
    "5m":  "5M",
    "15m": "15M",
    "30m": "30M",
    "1h":  "1H",
    "4h":  "4H",
    "1d":  "1D",
}

# Estimación de cuántas barras pedir por período (con buffer del 50%)
_PERIODO_A_BARRAS = {
    "1d":  150,
    "5d":  500,
    "7d":  600,
    "15d": 1000,
    "30d": 1500,
    "60d": 2000,
    "90d": 2500,
    "1mo": 1000,
    "3mo": 2500,
    "6mo": 4000,
}


class _DWXHistResponseTracker:
    """
    Handler para el conector DWX que detecta respuestas HIST vacías.
    Cuando el EA responde '_action: HIST' sin clave '_data', el conector
    imprime "No data found" y no actualiza _History_DB.
    Este handler intercepta esas respuestas para detectarlas inmediatamente
    en lugar de esperar el timeout completo.
    """

    def __init__(self):
        self._vacias = {}       # {symbol: timestamp de la última respuesta vacía}
        self._lock   = Lock()

    def onPullData(self, data):
        if isinstance(data, dict) and data.get('_action') == 'HIST':
            symbol = data.get('_symbol', '')
            if symbol and '_data' not in data:
                with self._lock:
                    self._vacias[symbol] = time.time()
                print(f"[MT4] EA: sin datos para {symbol} — abrir gráfico en MT4 para cargar historial")

    def fue_vacia(self, symbol: str, desde: float) -> bool:
        """Retorna True si recibimos una respuesta vacía para symbol después de 'desde'."""
        with self._lock:
            return self._vacias.get(symbol, 0.0) >= desde

    def limpiar(self, symbol: str):
        with self._lock:
            self._vacias.pop(symbol, None)


class MT4Source:
    """
    Interfaz limpia sobre DWX_ZeroMQ_Connector para solicitar datos OHLCV
    y enviar órdenes a MT4 Pepperstone vía ZeroMQ.
    """

    def __init__(self):
        self._connector           = None     # instancia de DWX_ZeroMQ_Connector
        self._conectado           = False
        self._lock                = Lock()   # protege acceso concurrente a _History_DB
        self._ts_ultimo_intento   = 0.0      # timestamp del último intento de reconexión
        self._backoff_actual      = MT4_RECONNECT_SECONDS
        self._hist_tracker        = _DWXHistResponseTracker()

    # ── Ciclo de vida ──────────────────────────────────────────────────

    def connect(self) -> bool:
        """
        Conecta al EA DWX en MT4 iniciando el conector ZMQ.
        Retorna True si la conexión se establece, False en caso contrario.
        """
        try:
            from data.DWX_ZeroMQ_Connector_v2_0_1_RC8 import DWX_ZeroMQ_Connector

            self._connector = DWX_ZeroMQ_Connector(
                _ClientID          = "forex-strategy-lab",
                _host              = MT4_HOST,
                _PUSH_PORT         = MT4_PORT_PUSH,
                _PULL_PORT         = MT4_PORT_PULL,
                _SUB_PORT          = MT4_PORT_SUB,
                _verbose           = ZMQ_PULL_LOG,
                _poll_timeout      = ZMQ_TIMEOUT_MS,
                _pulldata_handlers = [self._hist_tracker],
            )
            time.sleep(0.5)
            self._conectado = True
            print(f"[MT4] Conectado a Pepperstone en {MT4_HOST}:{MT4_PORT_PUSH}/{MT4_PORT_PULL}")
            return True
        except Exception as e:
            print(f"[ERROR] MT4Source.connect: {e}")
            self._conectado = False
            return False

    def disconnect(self) -> None:
        """Cierra el conector ZMQ y detiene el thread de polling (con timeout)."""
        try:
            if self._connector is not None:
                hilo = threading.Thread(
                    target=self._connector._DWX_ZMQ_SHUTDOWN_, daemon=True
                )
                hilo.start()
                hilo.join(timeout=5)
                if hilo.is_alive():
                    print("[AVISO] MT4 ZMQ shutdown tardó >5s — forzando cierre")
                self._connector = None
            self._conectado = False
            print("[MT4] Desconectado del conector DWX.")
        except Exception as e:
            print(f"[AVISO] MT4Source.disconnect: {e}")

    def is_connected(self) -> bool:
        """Retorna True si el socket PUSH está activo."""
        try:
            if self._connector is None:
                return False
            return self._connector._PUSH_SOCKET_STATUS.get("state", False)
        except Exception:
            return False

    def get_ea_liveness(self) -> dict:
        """
        Sondea si el EA DWX está procesando comandos.
        Retorna: {"ea_vivo": bool, "cuenta": dict|None, "latencia_ms": int|None}
        Cachea el resultado 30 segundos.
        """
        ahora = time.time()
        if hasattr(self, "_liveness_cache"):
            ts, resultado = self._liveness_cache
            if ahora - ts < 30:
                return resultado

        resultado = {"ea_vivo": False, "cuenta": None, "latencia_ms": None}

        if not self.is_connected():
            self._liveness_cache = (ahora, resultado)
            return resultado

        try:
            self._connector.account_info_DB.clear()
            inicio = time.time()
            self._connector._DWX_MTX_GET_ACCOUNT_INFO_()

            while time.time() - inicio < 1.5:
                if self._connector.account_info_DB:
                    latencia_ms = int((time.time() - inicio) * 1000)
                    cuenta_raw = list(self._connector.account_info_DB.values())
                    cuenta = cuenta_raw[0][-1] if cuenta_raw and cuenta_raw[0] else None
                    resultado = {"ea_vivo": True, "cuenta": cuenta, "latencia_ms": latencia_ms}
                    break
                time.sleep(0.05)

        except Exception as e:
            print(f"[AVISO] MT4Source.get_ea_liveness: {e}")

        self._liveness_cache = (time.time(), resultado)
        return resultado

    def reconectar(self) -> bool:
        """
        Intenta reconectar con backoff exponencial: 30s → 60s → 120s (cap).
        Retorna True si la reconexión fue exitosa.
        """
        ahora = time.time()
        if ahora - self._ts_ultimo_intento < self._backoff_actual:
            return False

        self._ts_ultimo_intento = ahora
        print(f"[MT4] Reconectando (backoff={self._backoff_actual}s)...")

        try:
            self.disconnect()
        except Exception:
            pass

        time.sleep(2)
        exito = self.connect()

        if exito:
            self._backoff_actual = MT4_RECONNECT_SECONDS
        else:
            self._backoff_actual = min(self._backoff_actual * 2, MT4_RECONNECT_BACKOFF_MAX)

        return exito

    def podar_market_data(self, max_ticks: int = 50, conservar: int = 10) -> int:
        """
        Elimina ticks antiguos de _Market_Data_DB para evitar crecimiento ilimitado.
        Retorna la cantidad total de ticks eliminados.
        """
        if not self._connector:
            return 0
        eliminados = 0
        try:
            for sym, ticks in list(self._connector._Market_Data_DB.items()):
                if len(ticks) > max_ticks:
                    keys_ordenadas = sorted(ticks.keys())
                    for k in keys_ordenadas[:-conservar]:
                        del ticks[k]
                        eliminados += 1
        except Exception as e:
            print(f"[AVISO] podar_market_data: {e}")
        return eliminados

    # ── Datos de mercado ───────────────────────────────────────────────

    def get_ohlcv(self, ticker_mt4: str, timeframe_str: str, n_bars: int) -> pd.DataFrame | None:
        """
        Solicita barras históricas OHLCV al EA DWX Connect.

        Args:
            ticker_mt4:    Símbolo MT4 exacto (ej: EURUSD, GBPUSD)
            timeframe_str: Timeframe como string — "15M", "1H", "4H", "1D"
            n_bars:        Número de barras históricas a recuperar

        Returns:
            DataFrame con columnas Open/High/Low/Close/Volume e índice datetime,
            o None si falla tras todos los reintentos.
        """
        if not self.is_connected() and not self.reconectar():
            print(f"[MT4] Sin conexión — no se pueden obtener barras de {ticker_mt4}")
            return None

        try:
            tf_mql4 = _TF_MAP.get(timeframe_str.upper())
            if tf_mql4 is None:
                print(f"[ERROR] MT4Source.get_ohlcv: timeframe '{timeframe_str}' no soportado")
                return None

            tf_minutos  = tf_mql4
            minutos_tot = int(n_bars * tf_minutos * 1.8)
            # Buffer de 12h para cubrir diferencias de zona horaria VM↔MT4
            end_dt   = datetime.now() + timedelta(hours=12)
            start_dt = end_dt - timedelta(minutes=minutos_tot)
            start_str = start_dt.strftime("%Y.%m.%d %H:%M:00")
            end_str   = end_dt.strftime("%Y.%m.%d %H:%M:00")

            # Suscribir al símbolo si no está activo en Market Watch
            if ticker_mt4 not in self._connector._Market_Data_DB:
                self._connector._DWX_MTX_SUBSCRIBE_MARKETDATA_(ticker_mt4)
                self._connector._DWX_MTX_SEND_TRACKPRICES_REQUEST_([ticker_mt4])
                time.sleep(1.5)  # dar tiempo al EA para procesar SUBSCRIBE + TRACK_PRICES

            timeout_s    = ZMQ_HIST_TIMEOUT_SIN_FALLBACK_MS / 1000.0
            max_intentos = ZMQ_HIST_REINTENTOS

            tf_sufijo = _TF_MQL4_A_SUFIJO.get(tf_mql4, str(tf_mql4))
            hist_keys = [ticker_mt4, f"{ticker_mt4}_{tf_mql4}", f"{ticker_mt4}_{tf_sufijo}"]

            for intento in range(1, max_intentos + 1):
                # Limpiar datos previos para evitar retornar datos rancios
                with self._lock:
                    for k in hist_keys:
                        if k in self._connector._History_DB:
                            del self._connector._History_DB[k]
                self._hist_tracker.limpiar(ticker_mt4)

                ts_solicitud = time.time()
                self._connector._DWX_MTX_SEND_HIST_REQUEST_(
                    _symbol    = ticker_mt4,
                    _timeframe = tf_mql4,
                    _start     = start_str,
                    _end       = end_str,
                )

                if intento > 1:
                    print(f"[MT4] HIST reintento {intento}/{max_intentos} — {ticker_mt4} {timeframe_str}")

                inicio = time.time()
                while time.time() - inicio < timeout_s:
                    with self._lock:
                        datos_raw = None
                        for k in hist_keys:
                            datos_raw = self._connector._History_DB.get(k)
                            if datos_raw:
                                break
                    if datos_raw:
                        df = self._convertir_a_dataframe(datos_raw, n_bars)
                        if df is not None and not df.empty:
                            if intento > 1:
                                print(f"[MT4] Datos recibidos en intento {intento} — {ticker_mt4}")
                            print(
                                f"[DATA] ✅ {ticker_mt4} {timeframe_str} → {len(df)} velas | "
                                f"último cierre: {df['Close'].iloc[-1]:.5f} | "
                                f"última vela: {df.index[-1].strftime('%Y-%m-%d %H:%M')}"
                            )
                            return df
                        break  # datos_raw presente pero vacío → reintentar

                    if self._hist_tracker.fue_vacia(ticker_mt4, ts_solicitud):
                        break

                    time.sleep(0.05)

            print(f"[AVISO] MT4Source: timeout esperando {ticker_mt4} TF:{timeframe_str} "
                  f"(tras {max_intentos} intentos)")
            return None

        except Exception as e:
            print(f"[ERROR] MT4Source.get_ohlcv({ticker_mt4}, {timeframe_str}): {e}")
            return None

    _TICK_FRESHNESS_MAX_S = 60

    def get_price(self, ticker_mt4: str) -> dict | None:
        """
        Retorna el precio BID/ASK actual para el símbolo.
        Se suscribe automáticamente si el símbolo no está en Market Watch.
        Retorna: {"bid": float, "ask": float, "timestamp": str} o None.
        """
        if not self.is_connected():
            return None

        try:
            if ticker_mt4 not in self._connector._Market_Data_DB:
                self._connector._DWX_MTX_SUBSCRIBE_MARKETDATA_(ticker_mt4)
                self._connector._DWX_MTX_SEND_TRACKPRICES_REQUEST_([ticker_mt4])
                time.sleep(0.5)

            resultado = self._extraer_tick_fresco(ticker_mt4)
            if resultado:
                return resultado

            # Tick stale — forzar re-suscripción
            print(f"[PRICE] {ticker_mt4} tick stale o ausente — re-suscribiendo")
            if ticker_mt4 in self._connector._Market_Data_DB:
                self._connector._Market_Data_DB[ticker_mt4].clear()
            self._connector._DWX_MTX_SUBSCRIBE_MARKETDATA_(ticker_mt4)
            self._connector._DWX_MTX_SEND_TRACKPRICES_REQUEST_([ticker_mt4])
            time.sleep(1.0)

            resultado = self._extraer_tick_fresco(ticker_mt4)
            if resultado:
                print(f"[PRICE] {ticker_mt4} tick fresco obtenido tras re-suscripción ✓")
            return resultado

        except Exception as e:
            print(f"[ERROR] MT4Source.get_price({ticker_mt4}): {e}")
            return None

    def _extraer_tick_fresco(self, ticker_mt4: str) -> dict | None:
        """Busca el tick BID/ASK más reciente en _Market_Data_DB."""
        mdb = self._connector._Market_Data_DB.get(ticker_mt4, {})
        if not mdb:
            return None

        ticks_validos = {k: v for k, v in mdb.items()
                         if isinstance(v, (tuple, list)) and len(v) == 2}
        if not ticks_validos:
            return None

        ts_reciente = max(ticks_validos.keys())

        try:
            for fmt in ("%Y.%m.%d %H:%M:%S", "%Y-%m-%d %H:%M:%S",
                        "%Y.%m.%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S.%f"):
                try:
                    t_tick = datetime.strptime(str(ts_reciente), fmt)
                    break
                except ValueError:
                    continue
            else:
                t_tick = None

            if t_tick is not None:
                diff_s     = abs((datetime.now() - t_tick).total_seconds())
                minutos_mod = diff_s % 3600
                if minutos_mod > self._TICK_FRESHNESS_MAX_S and diff_s < 43200:
                    return None
        except Exception:
            pass

        bid, ask = ticks_validos[ts_reciente][0], ticks_validos[ts_reciente][1]
        return {"bid": float(bid), "ask": float(ask), "timestamp": ts_reciente}

    # ── Envío de órdenes ─────────────────────────────────────────────

    def enviar_orden(self, symbol: str, action: str, lot: float,
                     price: float, sl: float, tp: float,
                     comment: str = "ForexLab") -> dict:
        """
        Envía una orden de mercado a MT4 vía DWX Connect.
        Retorna: {"status": "ok", "ticket": N} o {"status": "error", "message": "..."}
        """
        try:
            if lot > MAX_LOT_SIZE:
                return {"status": "error",
                        "message": f"Lote {lot} supera el máximo {MAX_LOT_SIZE}"}

            if action not in ("BUY", "SELL"):
                return {"status": "error", "message": f"Acción inválida: {action}"}

            if not self.is_connected():
                if not self.reconectar():
                    return {"status": "error", "message": "Sin conexión a MT4"}

            orden = {
                "_action":  "OPEN",
                "_type":    0 if action == "BUY" else 1,
                "_symbol":  symbol,
                "_price":   price,
                "_SL":      0,
                "_TP":      0,
                "_comment": comment,
                "_lots":    lot,
                "_magic":   MAGIC_NUMBER,
                "_ticket":  0,
            }

            self._connector._set_response_(None)
            self._connector._DWX_MTX_SEND_COMMAND_(**orden)
            print(f"[MT4] Orden enviada: {action} {lot} {symbol} SL={sl} TP={tp}")

            timeout_s = max(ZMQ_TIMEOUT_MS / 1000.0, 10.0)
            inicio    = time.time()
            while time.time() - inicio < timeout_s:
                resp = self._connector._get_response_()
                if resp and isinstance(resp, dict):
                    resp_action = resp.get("_action", "")
                    if resp_action in ("HIST", "GET_ACCOUNT_INFORMATION"):
                        self._connector._set_response_(None)
                        time.sleep(0.05)
                        continue
                    ticket = resp.get("_ticket", 0)
                    if ticket and int(ticket) > 0:
                        print(f"[MT4] Ticket confirmado: #{ticket}")
                        return {"status": "ok", "ticket": int(ticket)}
                    error_msg = resp.get("_response", resp.get("_message", ""))
                    if error_msg:
                        return {"status": "error",
                                "message": f"MT4 respondió sin ticket: {error_msg}"}
                time.sleep(0.05)

            print(f"[MT4] ⚠ Timeout {timeout_s}s esperando ticket — orden puede estar pendiente")
            return {"status": "pending", "ticket": 0,
                    "message": "Timeout esperando confirmación de MT4"}

        except Exception as e:
            print(f"[ERROR] MT4Source.enviar_orden: {e}")
            return {"status": "error", "message": str(e)}

    def obtener_ordenes_abiertas_mt4(self) -> dict | None:
        """
        Consulta a MT4 las posiciones actualmente abiertas vía DWX.
        Retorna dict {ticket_str: {...}} o None si falla.
        """
        try:
            if not self.is_connected():
                return None

            self._connector._set_response_(None)
            self._connector._DWX_MTX_GET_ALL_OPEN_TRADES_()

            inicio = time.time()
            while time.time() - inicio < 5.0:
                resp = self._connector._get_response_()
                if resp and isinstance(resp, dict):
                    resp_action = resp.get("_action", "")
                    if resp_action in ("HIST", "GET_ACCOUNT_INFORMATION", "OPEN", "CLOSE"):
                        self._connector._set_response_(None)
                        time.sleep(0.1)
                        continue
                    if resp_action == "OPEN_TRADES" and "_trades" in resp:
                        trades = resp["_trades"]
                        print(f"[MT4] Órdenes abiertas: {len(trades)} posiciones")
                        return trades
                    return resp
                time.sleep(0.1)

            print("[MT4] Timeout obteniendo órdenes abiertas")
            return None

        except Exception as e:
            print(f"[ERROR] MT4Source.obtener_ordenes_abiertas_mt4: {e}")
            return None

    # ── Helpers internos ──────────────────────────────────────────────

    def _convertir_a_dataframe(self, datos_raw: list | dict, n_bars: int) -> pd.DataFrame | None:
        """
        Convierte la respuesta de _History_DB al formato DataFrame esperado
        (columnas Open/High/Low/Close/Volume con índice datetime).
        """
        try:
            if isinstance(datos_raw, dict):
                barras = list(datos_raw.values())
            elif isinstance(datos_raw, list):
                barras = datos_raw
            else:
                return None

            if not barras:
                return None

            registros = []
            for barra in barras:
                try:
                    ts = _parsear_fecha_mt4(str(barra.get("time", "")))
                    registros.append({
                        "Datetime": ts,
                        "Open":     float(barra["open"]),
                        "High":     float(barra["high"]),
                        "Low":      float(barra["low"]),
                        "Close":    float(barra["close"]),
                        "Volume":   float(barra.get("tick_volume", barra.get("real_volume", 0))),
                    })
                except (KeyError, ValueError, TypeError):
                    continue

            if not registros:
                return None

            df = pd.DataFrame(registros).set_index("Datetime").sort_index()

            if len(df) > n_bars:
                df = df.iloc[-n_bars:]

            return df

        except Exception as e:
            print(f"[ERROR] MT4Source._convertir_a_dataframe: {e}")
            return None


def _parsear_fecha_mt4(ts_str: str) -> datetime:
    """Parsea timestamp MT4 (epoch UNIX o string YYYY.MM.DD HH:MM) a datetime."""
    try:
        return datetime.fromtimestamp(int(ts_str))
    except (ValueError, OSError):
        pass
    formatos = [
        "%Y.%m.%d %H:%M",
        "%Y.%m.%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ]
    for fmt in formatos:
        try:
            return datetime.strptime(ts_str, fmt)
        except ValueError:
            continue
    raise ValueError(f"Formato de fecha MT4 no reconocido: '{ts_str}'")


# ── Instancia singleton reutilizada por el fetcher ───────────────────
_instancia_mt4 = MT4Source()


def obtener_instancia() -> MT4Source:
    """Retorna la instancia singleton de MT4Source."""
    return _instancia_mt4
