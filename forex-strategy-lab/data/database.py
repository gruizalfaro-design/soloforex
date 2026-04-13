# database.py — Persistencia SQLite para backtest runs y operaciones forex.
#
# Tablas:
#   trades         — operaciones individuales (backtest o señales live)
#   backtest_runs  — resúmenes de ejecuciones de backtesting
#
# Uso:
#   db = TradeDatabase()
#   db.guardar_run(resultado)          # resultado de Motor.ejecutar_backtest()
#   runs = db.comparar_runs()          # historial de runs para comparar

import logging
import os
import sqlite3
from datetime import datetime
from typing import Optional

from config import CAPITAL_INICIAL, RUTA_BASE_DATOS

_logger = logging.getLogger(__name__)

# ── DDL ───────────────────────────────────────────────────────────────────────

_DDL_TRADES = """
CREATE TABLE IF NOT EXISTS trades (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_entrada       TEXT,
    fecha_salida        TEXT,
    par                 TEXT    NOT NULL,
    timeframe           TEXT,
    estrategia          TEXT,
    direccion           TEXT    CHECK(direccion IN ('BUY','SELL')),
    precio_entrada      REAL,
    precio_salida       REAL,
    sl                  REAL,
    tp1                 REAL,
    tp2                 REAL,
    lotes               REAL,
    pips                REAL,
    pnl_usd             REAL,
    resultado           TEXT    CHECK(resultado IN ('WIN','LOSS','BE')),
    confianza           REAL,
    patron_detectado    TEXT,
    bloqueado_rsi_gate  INTEGER DEFAULT 0,
    bloqueado_noticias  INTEGER DEFAULT 0,
    ventana_apertura    INTEGER DEFAULT 0,
    origen              TEXT    DEFAULT 'backtest'
)
"""

_DDL_BACKTEST_RUNS = """
CREATE TABLE IF NOT EXISTS backtest_runs (
    id                              INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_run                       TEXT    NOT NULL,
    estrategia                      TEXT    NOT NULL,
    par                             TEXT    NOT NULL,
    timeframe                       TEXT    NOT NULL,
    capital_inicial                 REAL,
    capital_final                   REAL,
    total_trades                    INTEGER,
    win_rate                        REAL,
    profit_factor                   REAL,
    max_drawdown                    REAL,
    sharpe                          REAL,
    pnl_total                       REAL,
    pct_tp1                         REAL,
    pct_trailing                    REAL,
    señales_filtradas_apertura      INTEGER DEFAULT 0,
    señales_bloqueadas_rsi          INTEGER DEFAULT 0,
    señales_bloqueadas_noticias     INTEGER DEFAULT 0
)
"""


# ── Clase principal ───────────────────────────────────────────────────────────

class TradeDatabase:
    """
    Persistencia SQLite para forex-strategy-lab.

    Almacena operaciones individuales (tabla trades) y resúmenes de
    ejecuciones de backtesting (tabla backtest_runs).

    Uso básico:
        db = TradeDatabase()
        db.guardar_run(resultado_del_motor)
        runs = db.comparar_runs(par="EURUSD")
    """

    def __init__(self, ruta: str = RUTA_BASE_DATOS):
        self._ruta = ruta
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        self._inicializar_tablas()

    # ── Inicialización ─────────────────────────────────────────────────

    def _inicializar_tablas(self) -> None:
        try:
            with self._conexion() as con:
                con.execute(_DDL_TRADES)
                con.execute(_DDL_BACKTEST_RUNS)
        except Exception as e:
            _logger.error("Error inicializando tablas SQLite: %s", e)

    def _conexion(self) -> sqlite3.Connection:
        return sqlite3.connect(self._ruta, check_same_thread=False)

    # ── Escritura ──────────────────────────────────────────────────────

    def guardar_trade(
        self,
        operacion: dict,
        estrategia: str = None,
        origen: str = "backtest",
    ) -> int:
        """
        Persiste una operación en la tabla trades.

        Acepta el formato de dict que produce backtester/engine.py o
        señales live. Los campos no disponibles se guardan como NULL.

        Retorna el id insertado, o -1 si hubo error.
        """
        try:
            sql = """
                INSERT INTO trades (
                    fecha_entrada, fecha_salida, par, timeframe, estrategia,
                    direccion, precio_entrada, precio_salida, sl, tp1, tp2,
                    lotes, pips, pnl_usd, resultado, confianza,
                    patron_detectado, bloqueado_rsi_gate, bloqueado_noticias,
                    ventana_apertura, origen
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """
            valores = (
                operacion.get("fecha_entrada"),
                operacion.get("fecha_salida"),
                operacion.get("par"),
                operacion.get("timeframe"),
                estrategia or operacion.get("estrategia"),
                operacion.get("tipo") or operacion.get("direccion"),
                operacion.get("precio_entrada"),
                operacion.get("precio_salida"),
                operacion.get("sl"),
                operacion.get("tp1"),
                operacion.get("tp") or operacion.get("tp2"),
                operacion.get("lotes"),
                operacion.get("pips"),
                operacion.get("pnl") or operacion.get("pnl_usd"),
                operacion.get("resultado"),
                operacion.get("confianza"),
                operacion.get("patron") or operacion.get("patron_detectado"),
                int(bool(operacion.get("bloqueado_rsi_gate", False))),
                int(bool(operacion.get("bloqueado_noticias", False))),
                int(bool(operacion.get("ventana_apertura", False))),
                origen,
            )
            with self._conexion() as con:
                cursor = con.execute(sql, valores)
                return cursor.lastrowid
        except Exception as e:
            _logger.error("Error guardando trade en DB: %s", e)
            return -1

    def guardar_run(self, resultado: dict) -> int:
        """
        Persiste el resumen de un backtest en la tabla backtest_runs.

        Args:
            resultado: dict devuelto por Motor.ejecutar_backtest()

        Retorna el id insertado, o -1 si hubo error.
        """
        try:
            sql = """
                INSERT INTO backtest_runs (
                    fecha_run, estrategia, par, timeframe,
                    capital_inicial, capital_final, total_trades,
                    win_rate, profit_factor, max_drawdown, sharpe, pnl_total,
                    pct_tp1, pct_trailing,
                    señales_filtradas_apertura, señales_bloqueadas_rsi,
                    señales_bloqueadas_noticias
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """
            valores = (
                datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                resultado.get("estrategia", ""),
                resultado.get("par", ""),
                resultado.get("timeframe", ""),
                CAPITAL_INICIAL,
                resultado.get("capital_final"),
                resultado.get("total_operaciones"),
                resultado.get("win_rate"),
                resultado.get("profit_factor"),
                resultado.get("max_drawdown"),
                resultado.get("sharpe"),
                resultado.get("pnl_total"),
                resultado.get("pct_tp1"),
                resultado.get("pct_trailing_stop"),
                resultado.get("señales_filtradas_apertura", 0),
                resultado.get("señales_bloqueadas_rsi", 0),
                resultado.get("señales_bloqueadas_noticias", 0),
            )
            with self._conexion() as con:
                cursor = con.execute(sql, valores)
                return cursor.lastrowid
        except Exception as e:
            _logger.error("Error guardando run en DB: %s", e)
            return -1

    # ── Lectura ────────────────────────────────────────────────────────

    def obtener_historial(
        self,
        par: Optional[str] = None,
        estrategia: Optional[str] = None,
        limite: int = 100,
    ) -> list:
        """
        Retorna el historial de trades filtrado por par y/o estrategia,
        ordenado por fecha_entrada DESC.
        """
        try:
            condiciones, params = [], []
            if par:
                condiciones.append("par = ?")
                params.append(par)
            if estrategia:
                condiciones.append("estrategia LIKE ?")
                params.append(f"%{estrategia}%")
            where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
            sql   = f"SELECT * FROM trades {where} ORDER BY fecha_entrada DESC LIMIT ?"
            params.append(limite)
            with self._conexion() as con:
                con.row_factory = sqlite3.Row
                return [dict(f) for f in con.execute(sql, params).fetchall()]
        except Exception as e:
            _logger.error("Error obteniendo historial: %s", e)
            return []

    def comparar_runs(
        self,
        estrategia: Optional[str] = None,
        par: Optional[str] = None,
        limite: int = 50,
    ) -> list:
        """
        Retorna runs de backtest ordenados por fecha DESC.

        Útil para ver la evolución histórica de una estrategia/par y
        comparar el impacto de cambios de parámetros entre sesiones.

        Args:
            estrategia: filtra por coincidencia parcial (LIKE %valor%)
            par:        filtra por par exacto (ej: 'EURUSD')
            limite:     número máximo de runs a retornar
        """
        try:
            condiciones, params = [], []
            if estrategia:
                condiciones.append("estrategia LIKE ?")
                params.append(f"%{estrategia}%")
            if par:
                condiciones.append("par = ?")
                params.append(par)
            where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
            sql = f"""
                SELECT id, fecha_run, estrategia, par, timeframe,
                       capital_inicial, capital_final, total_trades,
                       win_rate, profit_factor, max_drawdown, sharpe, pnl_total,
                       pct_tp1, pct_trailing,
                       señales_filtradas_apertura, señales_bloqueadas_rsi,
                       señales_bloqueadas_noticias
                FROM backtest_runs {where}
                ORDER BY fecha_run DESC
                LIMIT ?
            """
            params.append(limite)
            with self._conexion() as con:
                con.row_factory = sqlite3.Row
                return [dict(f) for f in con.execute(sql, params).fetchall()]
        except Exception as e:
            _logger.error("Error en comparar_runs: %s", e)
            return []

    def total_runs(self) -> int:
        """Retorna el número total de runs guardados en backtest_runs."""
        try:
            with self._conexion() as con:
                return con.execute("SELECT COUNT(*) FROM backtest_runs").fetchone()[0]
        except Exception:
            return 0

    def total_trades(self) -> int:
        """Retorna el número total de trades guardados."""
        try:
            with self._conexion() as con:
                return con.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
        except Exception:
            return 0
