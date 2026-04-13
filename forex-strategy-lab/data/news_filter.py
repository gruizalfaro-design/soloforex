# news_filter.py — Filtro de noticias de alto impacto para señales Forex.
#
# Modo live: intenta scraping de ForexFactory; si falla usa calendario recurrente.
# Modo backtesting: usa ATR > percentil 90 como proxy de alta volatilidad
#                   más las ventanas recurrentes de eventos (NFP, FOMC, CPI).

import calendar
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# ── Constantes de tiempo de bloqueo ──────────────────────────────────────────
_VENTANA_PRE_MIN  = 120   # bloquear 2 h antes de la noticia
_VENTANA_POST_MIN = 30    # bloquear 30 min después de la noticia

# ── Divisas afectadas por tipo de evento ─────────────────────────────────────
_DIVISAS_EVENTO = {
    "NFP":         {"USD"},
    "FOMC":        {"USD"},
    "CPI_USA":     {"USD"},
    "FOMC_ACTAS":  {"USD"},
    "BOE":         {"GBP"},
    "ECB":         {"EUR"},
    "BOJ":         {"JPY"},
    "RBA":         {"AUD"},
    "RBNZ":        {"NZD"},
    "BOC":         {"CAD"},
}

# FOMC se celebra ~8 veces/año — meses con reunión
_MESES_FOMC    = {1, 3, 5, 6, 7, 9, 11, 12}
# Meses con decisión de banco central europeo (ECB)
_MESES_ECB     = {1, 3, 4, 6, 7, 9, 10, 12}
# Meses con NFP (todos) y CPI USA (todos)
_HORA_NFP_UTC  = (13, 30)   # 08:30 EST → 13:30 UTC
_HORA_CPI_UTC  = (12, 30)   # 08:30 EST → 12:30 UTC (mismo que Canadá aprox)
_HORA_FOMC_UTC = (18, 0)    # 14:00 EDT → 18:00 UTC
_HORA_ECB_UTC  = (12, 45)   # ECB típico

# Percentil ATR para proxy de alta volatilidad en backtesting
_ATR_PERCENTIL_PROXY = 90


class NewsFilter:
    """
    Filtro de noticias de alto impacto para señales Forex.

    Flujo de uso en backtesting:
        filtro = NewsFilter()
        filtro.inicializar_backtesting(df)          # calcula proxy ATR
        safe   = filtro.is_safe_to_trade(ts, "EURUSD", atr_actual)

    Flujo de uso en live trading:
        filtro = NewsFilter()
        filtro.cargar_calendario_live()             # scraping o fallback
        safe   = filtro.is_safe_to_trade(ts, "EURUSD")
    """

    def __init__(
        self,
        ventana_pre_min: int  = _VENTANA_PRE_MIN,
        ventana_post_min: int = _VENTANA_POST_MIN,
    ):
        self._pre_min        = ventana_pre_min
        self._post_min       = ventana_post_min
        self._eventos_live: list[dict] = []   # eventos cargados en live
        self._atr_q90: Optional[float] = None # umbral ATR proxy backtesting
        self._modo_bt         = False          # True = modo backtesting activo

    # ── Inicialización por modo ───────────────────────────────────────────────

    def inicializar_backtesting(self, df: pd.DataFrame) -> None:
        """
        Activa el modo backtesting:
        - Calcula el percentil 90 de ATR como umbral proxy de alta volatilidad.
        - Las ventanas de eventos recurrentes siguen aplicando.
        """
        if "atr14" in df.columns:
            serie = df["atr14"].dropna()
            if len(serie) > 10:
                self._atr_q90 = float(np.percentile(serie, _ATR_PERCENTIL_PROXY))
                logger.debug("NewsFilter backtesting: ATR Q90 = %.6f", self._atr_q90)
        self._modo_bt = True

    def cargar_calendario_live(self, dias: int = 7) -> bool:
        """
        Intenta descargar el calendario de ForexFactory.
        Si falla, genera el calendario recurrente para las próximas semanas.
        Retorna True si el scraping tuvo éxito, False si usó fallback.
        """
        try:
            eventos = self._scrape_forexfactory()
            if eventos:
                self._eventos_live = eventos
                logger.info("NewsFilter: %d eventos cargados desde ForexFactory", len(eventos))
                return True
        except Exception as ex:
            logger.warning("NewsFilter: scraping ForexFactory falló — %s", ex)

        # Fallback: generar calendario recurrente para el mes actual y siguiente
        ahora = datetime.now(timezone.utc)
        self._eventos_live = (
            self._generar_recurrentes(ahora.year, ahora.month)
            + self._generar_recurrentes(
                ahora.year if ahora.month < 12 else ahora.year + 1,
                ahora.month + 1 if ahora.month < 12 else 1,
            )
        )
        logger.info("NewsFilter: usando calendario recurrente (%d eventos)", len(self._eventos_live))
        return False

    # ── Interfaz principal ────────────────────────────────────────────────────

    def is_safe_to_trade(
        self,
        dt,
        par: str,
        atr_actual: Optional[float] = None,
    ) -> bool:
        """
        Retorna True si es seguro abrir una operación en ese momento.

        Bloquea si:
          - Hay noticia de alto impacto en los próximos `ventana_pre_min` minutos
          - Una noticia ocurrió hace menos de `ventana_post_min` minutos
          - (backtesting) ATR actual supera el percentil 90 calculado

        Parámetros:
            dt          : datetime (tz-aware UTC) o pd.Timestamp de la vela
            par         : símbolo del par (p.ej. "EURUSD")
            atr_actual  : valor ATR de la vela actual (para proxy de backtesting)
        """
        dt_utc    = self._a_utc(dt)
        divisas   = self._divisas_del_par(par)

        # ── Proxy ATR (backtesting) ───────────────────────────────────────────
        if self._modo_bt and atr_actual is not None and self._atr_q90 is not None:
            if atr_actual > self._atr_q90:
                return False

        # ── Eventos recurrentes (backtesting: aplica siempre) ─────────────────
        eventos_rec = self._generar_recurrentes(dt_utc.year, dt_utc.month)
        if self._es_zona_noticia(dt_utc, divisas, eventos_rec):
            return False

        # ── Eventos live cargados ─────────────────────────────────────────────
        if self._eventos_live and self._es_zona_noticia(dt_utc, divisas, self._eventos_live):
            return False

        return True

    # ── Métodos privados ──────────────────────────────────────────────────────

    def _es_zona_noticia(
        self,
        dt_utc: datetime,
        divisas: set,
        eventos: list,
    ) -> bool:
        """Verifica si dt_utc cae dentro de la ventana de bloqueo de algún evento."""
        for ev in eventos:
            # Filtrar por divisa
            if ev.get("divisas") and not ev["divisas"].intersection(divisas):
                continue
            ev_dt = self._a_utc(ev["datetime"])
            delta = (ev_dt - dt_utc).total_seconds() / 60  # minutos hasta el evento
            # Pre-noticia: bloquear si el evento ocurre en los próximos X minutos
            if 0 <= delta <= self._pre_min:
                return True
            # Post-noticia: bloquear si el evento ocurrió hace menos de X minutos
            if -self._post_min <= delta < 0:
                return True
        return False

    def _scrape_forexfactory(self) -> list:
        """
        Intenta obtener el calendario de ForexFactory.
        Retorna lista de eventos o lanza excepción si falla.

        Nota: ForexFactory aplica protección anti-bot (Cloudflare).
        Este método funciona cuando el sitio lo permite; en producción
        considerar la API oficial de una fuente de datos económicos.
        """
        import requests
        from bs4 import BeautifulSoup

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
        resp = requests.get(
            "https://www.forexfactory.com/calendar",
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()

        soup   = BeautifulSoup(resp.text, "html.parser")
        filas  = soup.select("tr.calendar__row")
        hoy    = datetime.now(timezone.utc)
        eventos = []

        for fila in filas:
            # Impacto: solo alto (rojo)
            impacto_td = fila.select_one("td.calendar__impact span")
            if not impacto_td:
                continue
            clases = impacto_td.get("class", [])
            if not any("red" in c.lower() or "high" in c.lower() for c in clases):
                continue

            moneda_td  = fila.select_one("td.calendar__currency")
            titulo_td  = fila.select_one("td.calendar__event span.calendar__forecast")
            hora_td    = fila.select_one("td.calendar__time")
            fecha_span = fila.select_one("td.calendar__date span")

            moneda = moneda_td.get_text(strip=True) if moneda_td else ""
            titulo = titulo_td.get_text(strip=True) if titulo_td else "Evento"
            hora   = hora_td.get_text(strip=True)   if hora_td   else ""

            try:
                ev_dt = self._parsear_fecha_ff(fecha_span, hora, hoy)
                if ev_dt:
                    eventos.append({
                        "datetime": ev_dt,
                        "titulo":   titulo,
                        "divisas":  {moneda.upper()} if moneda else set(),
                        "fuente":   "forexfactory",
                    })
            except Exception:
                continue

        return eventos

    def _parsear_fecha_ff(self, fecha_span, hora_str: str, hoy: datetime) -> Optional[datetime]:
        """Parsea fecha y hora de ForexFactory (formato variable)."""
        try:
            hora_str = hora_str.strip()
            if not hora_str or hora_str.lower() in ("all day", "tentative"):
                return None
            hora_dt = datetime.strptime(hora_str, "%I:%M%p")
            # ForexFactory usa hora del Este (EST/EDT) → convertir a UTC
            hora_utc = hora_dt.replace(
                year=hoy.year, month=hoy.month, day=hoy.day, tzinfo=timezone.utc
            ) + timedelta(hours=4)  # aproximación EST+4
            return hora_utc
        except Exception:
            return None

    def _generar_recurrentes(self, ano: int, mes: int) -> list:
        """
        Genera el calendario de eventos de alto impacto recurrentes
        para el año/mes indicados.

        Eventos generados:
            - NFP (Non-Farm Payrolls): primer viernes del mes, 13:30 UTC
            - CPI USA: día ~12 del mes, 12:30 UTC
            - FOMC: tercer miércoles de meses FOMC, 18:00 UTC
            - ECB: tercer jueves de meses ECB, 12:45 UTC
        """
        eventos = []
        try:
            # NFP — primer viernes del mes
            v_nfp = self._primer_dia_de_semana(ano, mes, calendar.FRIDAY)
            if v_nfp:
                eventos.append(self._evento(
                    ano, mes, v_nfp, *_HORA_NFP_UTC, "NFP", {"USD"}
                ))

            # CPI USA — aproximadamente el día 12
            dia_cpi = min(12, calendar.monthrange(ano, mes)[1])
            eventos.append(self._evento(
                ano, mes, dia_cpi, *_HORA_CPI_UTC, "CPI_USA", {"USD"}
            ))

            # FOMC — tercer miércoles de los meses FOMC
            if mes in _MESES_FOMC:
                v_fomc = self._n_dia_de_semana(ano, mes, calendar.WEDNESDAY, 3)
                if v_fomc:
                    eventos.append(self._evento(
                        ano, mes, v_fomc, *_HORA_FOMC_UTC, "FOMC", {"USD"}
                    ))

            # ECB — tercer jueves de los meses ECB
            if mes in _MESES_ECB:
                v_ecb = self._n_dia_de_semana(ano, mes, calendar.THURSDAY, 3)
                if v_ecb:
                    eventos.append(self._evento(
                        ano, mes, v_ecb, *_HORA_ECB_UTC, "ECB", {"EUR"}
                    ))
        except Exception as ex:
            logger.debug("NewsFilter: error generando recurrentes %s/%s — %s", mes, ano, ex)

        return eventos

    @staticmethod
    def _evento(ano, mes, dia, hora, minuto, titulo, divisas) -> dict:
        """Crea un dict de evento normalizado con datetime UTC."""
        return {
            "datetime": datetime(ano, mes, dia, hora, minuto, tzinfo=timezone.utc),
            "titulo":   titulo,
            "divisas":  divisas,
            "fuente":   "recurrente",
        }

    @staticmethod
    def _primer_dia_de_semana(ano: int, mes: int, dia_semana: int) -> Optional[int]:
        """Retorna el primer día del mes que cae en `dia_semana` (0=Lunes, 4=Viernes)."""
        for d in range(1, 8):
            try:
                if datetime(ano, mes, d).weekday() == dia_semana:
                    return d
            except ValueError:
                break
        return None

    @staticmethod
    def _n_dia_de_semana(ano: int, mes: int, dia_semana: int, n: int) -> Optional[int]:
        """Retorna el n-ésimo `dia_semana` del mes (n=1 es el primero)."""
        count = 0
        for d in range(1, calendar.monthrange(ano, mes)[1] + 1):
            if datetime(ano, mes, d).weekday() == dia_semana:
                count += 1
                if count == n:
                    return d
        return None

    @staticmethod
    def _divisas_del_par(par: str) -> set:
        """Extrae las dos divisas de un símbolo de par (6 letras)."""
        norm = par.upper().replace("/", "").replace("-", "").replace("_", "")
        if len(norm) >= 6:
            return {norm[:3], norm[3:6]}
        return set()

    @staticmethod
    def _a_utc(dt) -> datetime:
        """Normaliza cualquier timestamp a datetime UTC aware."""
        if isinstance(dt, str):
            dt = pd.Timestamp(dt)
        if isinstance(dt, pd.Timestamp):
            if dt.tzinfo is None:
                dt = dt.tz_localize("UTC")
            else:
                dt = dt.tz_convert("UTC")
            return dt.to_pydatetime()
        if isinstance(dt, datetime):
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        return datetime.now(timezone.utc)
