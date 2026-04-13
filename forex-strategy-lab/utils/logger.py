# logger.py — Logging estructurado JSON para forex-strategy-lab.
#
# Handlers configurados por configurar_logger():
#   - StreamHandler (stdout):              nivel INFO, formato legible
#   - TimedRotatingFileHandler (diario):   nivel DEBUG, formato JSON
#
# Niveles de uso:
#   DEBUG   → cálculos intermedios, valores de indicadores
#   INFO    → señales generadas, inicio/fin de backtest
#   WARNING → filtros activados (RSI gate, noticias, sesión asiática)
#   ERROR   → excepciones capturadas en funciones críticas

import json
import logging
import os
import sys
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler

from config import DIRECTORIO_LOGS


# ── Formateadores ─────────────────────────────────────────────────────────────

class _FormateadorJSON(logging.Formatter):
    """Serializa cada registro de log como una línea JSON (machine-readable)."""

    def format(self, registro: logging.LogRecord) -> str:
        entrada: dict = {
            "ts":      self.formatTime(registro, "%Y-%m-%dT%H:%M:%S"),
            "nivel":   registro.levelname,
            "logger":  registro.name,
            "modulo":  registro.module,
            "funcion": registro.funcName,
            "linea":   registro.lineno,
            "msg":     registro.getMessage(),
        }
        if registro.exc_info:
            entrada["excepcion"] = self.formatException(registro.exc_info)
        if registro.stack_info:
            entrada["stack"] = self.formatStack(registro.stack_info)
        return json.dumps(entrada, ensure_ascii=False)


_FMT_CONSOLA = "%(asctime)s %(levelname)-8s [%(name)s] %(message)s"
_FMT_FECHA   = "%Y-%m-%d %H:%M:%S"

# ── Estado interno ────────────────────────────────────────────────────────────

_inicializado: bool = False


# ── API pública ───────────────────────────────────────────────────────────────

def configurar_logger(nivel: int = logging.DEBUG) -> None:
    """
    Configura el sistema de logging global. Idempotente.

    Crea dos handlers sobre el logger raíz:
      - StreamHandler (stdout): nivel INFO, formato legible por humanos
      - TimedRotatingFileHandler: rota cada medianoche, guarda 30 días,
        formato JSON en logs/trading_YYYYMMDD.log

    Instala sys.excepthook para capturar excepciones no manejadas.
    """
    global _inicializado
    if _inicializado:
        return
    _inicializado = True

    os.makedirs(DIRECTORIO_LOGS, exist_ok=True)

    raiz = logging.getLogger()
    raiz.setLevel(nivel)

    # Evitar duplicar handlers si el entorno ya los añadió (p. ej. pytest)
    if raiz.handlers:
        raiz.handlers.clear()

    # ── Handler de consola ────────────────────────────────────────────
    handler_consola = logging.StreamHandler(sys.stdout)
    handler_consola.setLevel(logging.INFO)
    handler_consola.setFormatter(
        logging.Formatter(_FMT_CONSOLA, datefmt=_FMT_FECHA)
    )
    raiz.addHandler(handler_consola)

    # ── Handler de archivo (rotación diaria) ──────────────────────────
    nombre_archivo = os.path.join(
        DIRECTORIO_LOGS,
        f"trading_{datetime.today().strftime('%Y%m%d')}.log",
    )
    handler_archivo = TimedRotatingFileHandler(
        filename    = nombre_archivo,
        when        = "midnight",
        interval    = 1,
        backupCount = 30,
        encoding    = "utf-8",
    )
    handler_archivo.setLevel(logging.DEBUG)
    handler_archivo.setFormatter(_FormateadorJSON())
    handler_archivo.suffix = "%Y%m%d"
    raiz.addHandler(handler_archivo)

    # ── Captura de excepciones no manejadas ───────────────────────────
    _logger_exc = logging.getLogger("forex_lab.excepciones")

    def _manejador_global(tipo, valor, traza):
        if issubclass(tipo, KeyboardInterrupt):
            sys.__excepthook__(tipo, valor, traza)
            return
        _logger_exc.critical(
            "Excepción no manejada: %s", valor,
            exc_info=(tipo, valor, traza),
        )

    sys.excepthook = _manejador_global

    logger = logging.getLogger("forex_lab")
    logger.info(
        "Logger inicializado — nivel=%s archivo=%s",
        logging.getLevelName(nivel), nombre_archivo,
    )


def obtener_logger(nombre: str) -> logging.Logger:
    """
    Retorna un logger con el nombre dado.
    Si el sistema no fue configurado aún, lo inicializa automáticamente.
    """
    if not _inicializado:
        configurar_logger()
    return logging.getLogger(nombre)
