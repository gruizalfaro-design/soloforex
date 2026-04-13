# fetcher.py — Descarga de datos históricos OHLCV exclusivamente desde MT4.
# Fuente: MT4 Pepperstone vía DWX Connect ZeroMQ.
# Fuente exclusiva: MT4 Pepperstone (DWX Connect ZeroMQ). Sin dependencias externas de datos.

import pandas as pd
from datetime import datetime

from config import (
    PERIODO_BACKTEST_AÑOS,
    PARES_FOREX,
    MT4_BARRAS_15M, MT4_BARRAS_1H, MT4_BARRAS_4H,
    MT4_BARRAS_BACKTEST_1H, MT4_BARRAS_BACKTEST_4H, MT4_BARRAS_BACKTEST_1D,
)

# Mapeo de timeframe string → (clave_mt4, n_barras_backtest)
_TF_BACKTEST = {
    "1h": ("1H",  MT4_BARRAS_BACKTEST_1H),
    "4h": ("4H",  MT4_BARRAS_BACKTEST_4H),
    "1d": ("1D",  MT4_BARRAS_BACKTEST_1D),
    "15m": ("15M", MT4_BARRAS_15M),
}


class ObtenerDatos:
    """
    Acceso a datos OHLCV exclusivamente desde MT4 vía DWX Connect.

    Uso para backtesting:
        fetcher = ObtenerDatos()
        df = fetcher.descargar("EURUSD", "1h")

    Uso para señales en vivo (multi-timeframe):
        datos = fetcher.obtener_multitf_mt4("EURUSD")
        # → {"15m": df, "1h": df, "4h": df}
    """

    def __init__(self):
        self._cache: dict = {}
        self._mt4         = None   # instancia MT4Source (lazy init)

    # ── Acceso lazy al cliente MT4 ───────────────────────────────────

    def _obtener_mt4(self):
        """Inicializa y conecta MT4Source bajo demanda."""
        if self._mt4 is None:
            from data.mt4_source import obtener_instancia
            self._mt4 = obtener_instancia()
        if not self._mt4.is_connected():
            self._mt4.connect()
        return self._mt4

    # ── Backtesting histórico desde MT4 ──────────────────────────────

    def descargar(self,
                  par: str,
                  timeframe: str = "1h",
                  periodo_años: int = PERIODO_BACKTEST_AÑOS) -> pd.DataFrame:
        """
        Obtiene barras históricas desde MT4 para el par y timeframe indicados.
        Retorna un DataFrame con columnas: Open, High, Low, Close, Volume.

        La cantidad de barras disponibles depende del historial cargado en
        el terminal MT4 (abrir el gráfico del par en MT4 para garantizar datos).

        Args:
            par:         Símbolo MT4 exacto (ej: EURUSD)
            timeframe:   "1h", "4h" o "1d"
            periodo_años: Se usa solo para dimensionar el número de barras pedidas
        """
        clave = f"{par}_{timeframe}"
        if clave in self._cache:
            return self._cache[clave].copy()

        tf_info = _TF_BACKTEST.get(timeframe)
        if tf_info is None:
            print(f"[ERROR] fetcher: timeframe '{timeframe}' no soportado")
            return pd.DataFrame()

        tf_mt4, n_barras_base = tf_info

        # Escalar barras según el período solicitado (máximo lo que MT4 puede tener)
        factor  = max(1, periodo_años)
        n_barras = min(n_barras_base * factor, 5000)

        mt4 = self._obtener_mt4()
        if mt4 is None:
            print(f"[ERROR] fetcher: no se pudo obtener instancia MT4")
            return pd.DataFrame()

        df = mt4.get_ohlcv(par, tf_mt4, n_barras)

        if df is None or df.empty:
            print(f"[ADVERTENCIA] Sin datos MT4 para {par} ({timeframe})")
            return pd.DataFrame()

        self._cache[clave] = df
        return df.copy()

    # ── Señales en vivo desde MT4 ────────────────────────────────────

    def obtener_multitf_mt4(self, par: str) -> dict:
        """
        Obtiene datos multi-timeframe desde MT4 para el par especificado.

        Retorna dict con claves "15m", "1h", "4h", cada una con un DataFrame
        OHLCV listo para calcular indicadores. El valor es None si el timeframe
        no pudo obtenerse (EA sin datos para ese gráfico).

        Args:
            par: Símbolo MT4 exacto (ej: EURUSD, GBPUSD)
        """
        mt4 = self._obtener_mt4()
        mapa_tf = {
            "15m": ("15M", MT4_BARRAS_15M),
            "1h":  ("1H",  MT4_BARRAS_1H),
            "4h":  ("4H",  MT4_BARRAS_4H),
        }
        resultado = {}
        for clave, (tf_mt4, n_barras) in mapa_tf.items():
            resultado[clave] = mt4.get_ohlcv(par, tf_mt4, n_barras)
        return resultado

    def estado_conexion_mt4(self) -> dict:
        """
        Retorna el estado de la conexión MT4.
        Retorna: {"conectado": bool, "ea_vivo": bool, "latencia_ms": int|None}
        """
        try:
            mt4 = self._obtener_mt4()
            if not mt4.is_connected():
                return {"conectado": False, "ea_vivo": False, "latencia_ms": None}
            liveness = mt4.get_ea_liveness()
            return {
                "conectado":   True,
                "ea_vivo":     liveness.get("ea_vivo", False),
                "latencia_ms": liveness.get("latencia_ms"),
                "cuenta":      liveness.get("cuenta"),
            }
        except Exception as e:
            return {"conectado": False, "ea_vivo": False, "error": str(e)}

    def limpiar_cache(self) -> None:
        """Vacía la caché en memoria."""
        self._cache.clear()

    def pares_disponibles(self) -> list:
        """Retorna la lista de pares configurados."""
        return PARES_FOREX
