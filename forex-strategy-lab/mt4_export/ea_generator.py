# ea_generator.py — Genera código MQL4 para Expert Advisors en MetaTrader 4.
# Toma los parámetros de una estrategia Python y produce un EA compilable en MT4.

import os
from datetime import datetime

from config import RIESGO_POR_OPERACION, RATIO_TP_SL, DIRECTORIO_EA


# ── Plantilla base del EA MQL4 ────────────────────────────────────────────────
_PLANTILLA_EA = """\
//+------------------------------------------------------------------+
//|  EA generado por forex-strategy-lab                              |
//|  Estrategia : {nombre_estrategia}                                |
//|  Generado   : {fecha_generacion}                                 |
//|                                                                  |
//|  ADVERTENCIA: Validar en Strategy Tester antes de cuenta real.   |
//+------------------------------------------------------------------+

#property copyright "forex-strategy-lab"
#property version   "1.0"
#property strict

//+------------------------------------------------------------------+
//|  Parámetros de la estrategia                                     |
//+------------------------------------------------------------------+
{parametros_externos}

//+------------------------------------------------------------------+
//|  Gestión de riesgo y capital                                     |
//+------------------------------------------------------------------+
extern double RiesgoPorOperacion = {riesgo};      // fracción del capital (0.01 = 1%)
extern double RatioTPSL          = {ratio_tp_sl}; // TP = SL × RatioTPSL
extern double ATR_Periodo        = 14;            // período del ATR para SL/TP
extern double ATR_Mult_SL        = 1.5;           // SL = ATR × ATR_Mult_SL
extern int    MagicNumber        = {magic_number};
extern bool   SoloModoDemos      = true;          // bloquea ejecución en cuentas reales

//+------------------------------------------------------------------+
//|  Variables internas                                              |
//+------------------------------------------------------------------+
int g_ticket_abierto = -1;

//+------------------------------------------------------------------+
//|  Inicialización                                                  |
//+------------------------------------------------------------------+
int OnInit()
{{
   if (SoloModoDemos && AccountInfoInteger(ACCOUNT_TRADE_MODE) != ACCOUNT_TRADE_MODE_DEMO)
   {{
      Alert("⚠  SoloModoDemos activo — adjuntar solo en cuenta demo.");
      return INIT_FAILED;
   }}
   Print("[INIT] EA '{nombre_estrategia}' listo. MagicNumber=", MagicNumber,
         " Riesgo=", RiesgoPorOperacion * 100, "%");
   return INIT_SUCCEEDED;
}}

//+------------------------------------------------------------------+
//|  Ciclo principal — ejecuta solo en cierre de nueva vela          |
//+------------------------------------------------------------------+
void OnTick()
{{
   // Ejecutar una sola vez por vela
   static datetime ultima_vela = 0;
   if (Time[0] == ultima_vela) return;
   ultima_vela = Time[0];

   // Si hay operación abierta, no abrir otra
   if (g_ticket_abierto > 0)
      if (OrderSelect(g_ticket_abierto, SELECT_BY_TICKET) && OrderCloseTime() == 0)
         return;

   // Calcular señal con la lógica de la estrategia
   int señal = CalcularSenal();
   if (señal == 0) return;

   // Calcular SL/TP con ATR
   double atr     = iATR(NULL, 0, (int)ATR_Periodo, 1);
   double sl_dist = atr * ATR_Mult_SL;
   double tp_dist = sl_dist * RatioTPSL;
   double lotes   = CalcularLotes(sl_dist);
   double precio  = (señal > 0) ? Ask : Bid;

   if (señal > 0)
   {{
      g_ticket_abierto = OrderSend(
         Symbol(), OP_BUY, lotes, precio, 3,
         precio - sl_dist, precio + tp_dist,
         "{nombre_estrategia}", MagicNumber, 0, clrGreen
      );
   }}
   else
   {{
      g_ticket_abierto = OrderSend(
         Symbol(), OP_SELL, lotes, precio, 3,
         precio + sl_dist, precio - tp_dist,
         "{nombre_estrategia}", MagicNumber, 0, clrRed
      );
   }}

   if (g_ticket_abierto < 0)
      Print("[ERROR] OrderSend falló: ", GetLastError());
   else
      Print("[ORDEN] ticket #", g_ticket_abierto,
            " tipo=", (señal > 0 ? "BUY" : "SELL"),
            " precio=", precio, " lotes=", lotes);
}}

//+------------------------------------------------------------------+
//|  Lógica de señal — IMPLEMENTAR AQUÍ                              |
//|  Retorna: +1 = BUY, -1 = SELL, 0 = sin señal                    |
//+------------------------------------------------------------------+
int CalcularSenal()
{{
   // ── Parámetros disponibles: {nombres_parametros} ─────────────────
   // TODO: traducir la lógica de '{nombre_estrategia}' a MQL4.
   //
   // Ejemplo — cruce EMA simple:
   //   double ema_rap = iMA(NULL, 0, 20, 0, MODE_EMA, PRICE_CLOSE, 1);
   //   double ema_len = iMA(NULL, 0, 50, 0, MODE_EMA, PRICE_CLOSE, 1);
   //   double ema_rap_ant = iMA(NULL, 0, 20, 0, MODE_EMA, PRICE_CLOSE, 2);
   //   double ema_len_ant = iMA(NULL, 0, 50, 0, MODE_EMA, PRICE_CLOSE, 2);
   //   if (ema_rap_ant <= ema_len_ant && ema_rap > ema_len) return  1; // BUY
   //   if (ema_rap_ant >= ema_len_ant && ema_rap < ema_len) return -1; // SELL
{logica_placeholder}
   return 0;
}}

//+------------------------------------------------------------------+
//|  Calcula el tamaño de lote según riesgo fijo del capital         |
//+------------------------------------------------------------------+
double CalcularLotes(double sl_distancia)
{{
   double capital_riesgo = AccountBalance() * RiesgoPorOperacion;
   double tick_value     = MarketInfo(Symbol(), MODE_TICKVALUE);
   double tick_size      = MarketInfo(Symbol(), MODE_TICKSIZE);
   double valor_pip      = tick_value / tick_size * Point;
   double pips_sl        = sl_distancia / Point;
   double lotes          = (pips_sl > 0 && valor_pip > 0)
                           ? capital_riesgo / (pips_sl * valor_pip)
                           : 0.01;
   return NormalizeDouble(MathMax(0.01, MathMin(lotes, 10.0)), 2);
}}

void OnDeinit(const int razon) {{
   Print("[DEINIT] EA '{nombre_estrategia}' desconectado. Razón: ", razon);
}}
"""


class GeneradorEA:
    """
    Genera código MQL4 para MetaTrader 4 a partir de una estrategia Python.

    Uso:
        gen    = GeneradorEA()
        codigo = gen.exportar_mql4(mi_estrategia)
        ruta   = gen.guardar(codigo, "MiEA.mq4")
    """

    def exportar_mql4(self,
                      estrategia,
                      magic_number: int = 12345) -> str:
        """
        Genera el código MQL4 del EA para la estrategia dada.
        Retorna el código como string listo para guardar como .mq4.
        """
        parametros      = estrategia.obtener_parametros()
        ext_lines       = self._generar_parametros_externos(parametros)
        logica          = self._generar_logica_placeholder(parametros)
        nombres_params  = ", ".join(parametros.keys()) if parametros else "ninguno"

        return _PLANTILLA_EA.format(
            nombre_estrategia = estrategia.obtener_nombre(),
            fecha_generacion  = datetime.now().strftime("%d/%m/%Y %H:%M"),
            parametros_externos = ext_lines,
            riesgo            = RIESGO_POR_OPERACION,
            ratio_tp_sl       = RATIO_TP_SL,
            magic_number      = magic_number,
            nombres_parametros = nombres_params,
            logica_placeholder = logica,
        )

    def guardar(self,
                codigo_mql4: str,
                nombre_archivo: str = None) -> str:
        """
        Guarda el código MQL4 en el archivo indicado.
        Si nombre_archivo es None, genera uno con timestamp en DIRECTORIO_EA.
        Retorna la ruta del archivo guardado.
        """
        if nombre_archivo is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            nombre_archivo = os.path.join(DIRECTORIO_EA, f"EA_{ts}.mq4")

        try:
            os.makedirs(os.path.dirname(nombre_archivo), exist_ok=True)
            with open(nombre_archivo, "w", encoding="utf-8") as f:
                f.write(codigo_mql4)
            print(f"[OK] EA guardado en: {nombre_archivo}")
            return nombre_archivo
        except Exception as e:
            print(f"[ERROR] No se pudo guardar el EA: {e}")
            return ""

    # ── Métodos privados ──────────────────────────────────────────────

    def _generar_parametros_externos(self, parametros: dict) -> str:
        """Convierte el dict de parámetros Python a inputs extern de MQL4."""
        if not parametros:
            return "// Sin parámetros adicionales"

        lineas = []
        for nombre, valor in parametros.items():
            if isinstance(valor, bool):
                tipo    = "bool"
                val_str = "true" if valor else "false"
            elif isinstance(valor, int):
                tipo    = "int"
                val_str = str(valor)
            elif isinstance(valor, float):
                tipo    = "double"
                val_str = str(valor)
            else:
                tipo    = "string"
                val_str = f'"{valor}"'
            lineas.append(f"extern {tipo:<8} {nombre:<25} = {val_str};")

        return "\n".join(lineas)

    def _generar_logica_placeholder(self, parametros: dict) -> str:
        """Genera comentarios con los parámetros disponibles para facilitar la implementación."""
        if not parametros:
            return ""
        lineas = []
        for nombre, valor in parametros.items():
            lineas.append(f"   //   {nombre} = {valor}")
        return "\n".join(lineas)
