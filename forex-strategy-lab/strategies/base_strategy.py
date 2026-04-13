# base_strategy.py — Clase base abstracta para estrategias de trading forex.
# Todas las estrategias concretas deben heredar de EstrategiaBase e implementar
# los tres métodos abstractos.

from abc import ABC, abstractmethod
import pandas as pd

from config import RSI_SOBRECOMPRA, RSI_SOBREVENTA


class EstrategiaBase(ABC):
    """
    Clase abstracta que define el contrato para cualquier estrategia de trading.

    Ejemplo de implementación:

        class EstrategiaEMA(EstrategiaBase):
            def calcular_señal(self, df):
                ema_rap = df["ema_20"].iloc[-1]
                ema_len = df["ema_50"].iloc[-1]
                if ema_rap > ema_len:
                    return {"señal": "BUY", "confianza": 0.7, "razon": "EMA cruce alcista", "sl_pips": 20, "tp_pips": 40}
                return self.resultado_neutral("Sin señal")

            def obtener_nombre(self):
                return "EMA 20/50"

            def obtener_parametros(self):
                return {"PeriodoEMARapida": 20, "PeriodoEMALenta": 50}
    """

    @abstractmethod
    def calcular_señal(self, df: pd.DataFrame) -> dict:
        """
        Evalúa el DataFrame de velas y retorna la señal de trading.

        Parámetros:
            df: DataFrame con columnas OHLCV y los indicadores ya calculados.
                Usar indicadores.aplicar_todos(df) antes de llamar este método.

        Retorna dict con claves:
            señal      : "BUY" | "SELL" | "NEUTRAL"
            confianza  : float 0.0–1.0
            razon      : str   (descripción legible de la señal)
            sl_pips    : float (distancia del stop loss en pips, opcional)
            tp_pips    : float (distancia del take profit en pips, opcional)
        """

    @abstractmethod
    def obtener_nombre(self) -> str:
        """Retorna el nombre identificador de la estrategia (ej: 'EMA Cruce 20/50')."""

    @abstractmethod
    def obtener_parametros(self) -> dict:
        """
        Retorna el diccionario de parámetros configurables de la estrategia.
        Las claves se usan como nombres de inputs en el EA MQL4 exportado.

        Ejemplo: {"PeriodoEMARapida": 20, "PeriodoEMALenta": 50, "UmbralRSI": 55}
        """

    # ── Métodos de utilidad disponibles para todas las estrategias ────────

    def validar_datos(self, df: pd.DataFrame, columnas_requeridas: list) -> bool:
        """
        Verifica que el DataFrame tenga filas suficientes y las columnas requeridas.
        Llamar antes de acceder a cualquier valor para evitar errores por datos vacíos.
        """
        if df is None or df.empty or len(df) < 50:
            return False
        for col in columnas_requeridas:
            if col not in df.columns or df[col].isna().all():
                return False
        return True

    def resultado_neutral(self, razon: str = "Sin señal") -> dict:
        """Genera un resultado NEUTRAL estándar con la razón indicada."""
        return {
            "señal":             "NEUTRAL",
            "confianza":         0.0,
            "razon":             razon,
            "sl_pips":           0.0,
            "tp_pips":           0.0,
            "bloqueado_rsi_gate": False,
        }

    def señal_buy(self, confianza: float, razon: str,
                  sl_pips: float = 20.0, tp_pips: float = 40.0) -> dict:
        """Genera un resultado BUY estándar."""
        return {
            "señal":             "BUY",
            "confianza":         confianza,
            "razon":             razon,
            "sl_pips":           sl_pips,
            "tp_pips":           tp_pips,
            "bloqueado_rsi_gate": False,
        }

    def señal_sell(self, confianza: float, razon: str,
                   sl_pips: float = 20.0, tp_pips: float = 40.0) -> dict:
        """Genera un resultado SELL estándar."""
        return {
            "señal":             "SELL",
            "confianza":         confianza,
            "razon":             razon,
            "sl_pips":           sl_pips,
            "tp_pips":           tp_pips,
            "bloqueado_rsi_gate": False,
        }

    def aplicar_rsi_gate(self, df: pd.DataFrame, resultado: dict) -> dict:
        """
        Filtro de bloqueo duro por RSI extremo — se aplica ANTES de ejecutar la señal.

        Reglas:
            - BUY bloqueada si RSI > RSI_SOBRECOMPRA (>70): mercado sobrecomprado
            - SELL bloqueada si RSI < RSI_SOBREVENTA (<30): mercado sobrevendido

        Este es un HARD BLOCK: no reduce puntos, directamente invalida la señal.
        El resultado se convierte en NEUTRAL con bloqueado_rsi_gate=True.

        Todas las estrategias concretas deben llamar este método al final de
        calcular_señal() o evaluar_multitf() antes de retornar.
        """
        señal = resultado.get("señal", "NEUTRAL")
        if señal == "NEUTRAL":
            resultado.setdefault("bloqueado_rsi_gate", False)
            return resultado

        rsi_val = None
        try:
            if "rsi14" in df.columns:
                rsi_serie = df["rsi14"].dropna()
                if len(rsi_serie) > 0:
                    rsi_val = float(rsi_serie.iloc[-1])
        except Exception:
            pass

        if rsi_val is not None:
            if señal == "BUY" and rsi_val > RSI_SOBRECOMPRA:
                bloqueado = self.resultado_neutral(
                    f"RSI gate — BUY bloqueada (RSI={rsi_val:.0f} > {RSI_SOBRECOMPRA}, sobrecompra)"
                )
                bloqueado["bloqueado_rsi_gate"] = True
                return bloqueado
            if señal == "SELL" and rsi_val < RSI_SOBREVENTA:
                bloqueado = self.resultado_neutral(
                    f"RSI gate — SELL bloqueada (RSI={rsi_val:.0f} < {RSI_SOBREVENTA}, sobreventa)"
                )
                bloqueado["bloqueado_rsi_gate"] = True
                return bloqueado

        resultado.setdefault("bloqueado_rsi_gate", False)
        return resultado
