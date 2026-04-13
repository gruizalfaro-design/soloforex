# position_sizer.py — Calculador de tamaño de lote con gestión de riesgo por par Forex.
# Implementa la fórmula correcta de valor de pip según la moneda cotizada,
# con límites de seguridad para proteger el capital.

from config import RIESGO_POR_OPERACION


# ── Tablas de clasificación de pares ─────────────────────────────────────────
# Pares donde USD es la moneda cotizada → valor de pip fijo $10 / lote estándar
_PARES_USD_COTIZACION = {"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD"}

# Pares donde USD es la moneda base → valor de pip varía con el precio
_PARES_USD_BASE       = {"USDJPY", "USDCAD", "USDCHF"}

# Tamaño de pip por par (en precio)
_PIP_SIZE = {
    "USDJPY": 0.01,    # 2 decimales para el JPY
    "default": 0.0001, # 4 decimales para el resto
}

# Lote máximo absoluto — sin importar el cálculo
_LOTE_MAXIMO = 2.0
# Lote mínimo absoluto
_LOTE_MINIMO = 0.01
# Riesgo máximo como porcentaje del capital (capa extra de seguridad)
_RIESGO_MAXIMO_PCT = 0.03  # 3%


class PositionSizer:
    """
    Calcula el tamaño de lote óptimo según el riesgo disponible, el par
    y la distancia al stop loss.

    Uso:
        sizer   = PositionSizer()
        sl_pips = sizer.distancia_a_pips(0.0030, "EURUSD")
        lotes   = sizer.calcular_lote(10000, sl_pips, "EURUSD")
        riesgo  = sizer.riesgo_real_usd(lotes, sl_pips, "EURUSD")
    """

    # ── Interfaz pública ─────────────────────────────────────────────────

    def calcular_lote(
        self,
        capital: float,
        sl_pips: float,
        par: str,
        precio_actual: float = None,
        riesgo_pct: float = None,
    ) -> float:
        """
        Calcula el tamaño de lote en función del riesgo porcentual y el SL en pips.

        Parámetros:
            capital      : Capital total disponible en USD
            sl_pips      : Distancia al stop loss en pips
            par          : Símbolo del par (ej: "EURUSD", "USDJPY")
            precio_actual: Precio actual — necesario para pares USD/XXX
            riesgo_pct   : % del capital a arriesgar (default: RIESGO_POR_OPERACION)

        Retorna:
            Tamaño de lote redondeado a 2 decimales, entre 0.01 y 2.0
        """
        if riesgo_pct is None:
            riesgo_pct = RIESGO_POR_OPERACION

        riesgo_usd = capital * riesgo_pct
        vp         = self.valor_pip_por_lote(par, precio_actual)

        if sl_pips > 0 and vp > 0:
            lotes = riesgo_usd / (sl_pips * vp)
        else:
            return _LOTE_MINIMO

        # Límite de riesgo: no superar el 3% del capital
        riesgo_max  = capital * _RIESGO_MAXIMO_PCT
        lotes_max_r = riesgo_max / (sl_pips * vp) if (sl_pips > 0 and vp > 0) else _LOTE_MAXIMO
        lotes       = min(lotes, lotes_max_r)

        return round(max(_LOTE_MINIMO, min(_LOTE_MAXIMO, lotes)), 2)

    def valor_pip_por_lote(self, par: str, precio_actual: float = None) -> float:
        """
        Valor en USD de 1 pip para 1 lote estándar (100,000 unidades).

        Reglas:
            USD como cotización (EUR/USD…): $10 fijo
            USD/JPY: (0.01 / precio_actual) × 100,000
            USD/CAD, USD/CHF: (0.0001 / precio_actual) × 100,000
            Otros (cruces): $10 como aproximación
        """
        clave = self._normalizar(par)

        if clave in _PARES_USD_COTIZACION:
            return 10.0

        if clave in _PARES_USD_BASE:
            pip = _PIP_SIZE.get(clave, _PIP_SIZE["default"])
            if precio_actual and precio_actual > 0:
                return (pip / precio_actual) * 100_000
            # Fallback si no hay precio: aproximaciones razonables
            fallbacks = {"USDJPY": 9.09, "USDCAD": 7.50, "USDCHF": 10.80}
            return fallbacks.get(clave, 10.0)

        # Pares cruzados (EUR/GBP, etc.) — aproximación
        return 10.0

    def riesgo_real_usd(
        self,
        lotes: float,
        sl_pips: float,
        par: str,
        precio_actual: float = None,
    ) -> float:
        """Retorna el riesgo real en USD para un tamaño de lote dado."""
        vp = self.valor_pip_por_lote(par, precio_actual)
        return round(lotes * sl_pips * vp, 2)

    def distancia_a_pips(
        self,
        sl_distancia: float,
        par: str,
        precio_actual: float = None,
    ) -> float:
        """
        Convierte una distancia de precio (en precio) a pips.

        Ejemplo:
            EURUSD: 0.0030 → 30 pips
            USDJPY: 0.30   → 30 pips  (pip = 0.01)
        """
        clave    = self._normalizar(par)
        pip_size = _PIP_SIZE.get(clave, _PIP_SIZE["default"])
        return sl_distancia / pip_size if pip_size > 0 else 0.0

    # ── Método privado ───────────────────────────────────────────────────

    @staticmethod
    def _normalizar(par: str) -> str:
        """Normaliza el símbolo a 6 letras mayúsculas sin separadores."""
        return par.upper().replace("/", "").replace("_", "").replace("-", "")[:6]
