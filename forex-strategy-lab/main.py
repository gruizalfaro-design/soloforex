# main.py — Punto de entrada del laboratorio de estrategias forex.
# Interfaz CLI interactiva con rich.

import os
import sys
import time

# Añadir el directorio del proyecto al path para que los imports funcionen
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.prompt import Prompt
from rich.text import Text

from config import PARES_FOREX, TIMEFRAMES, CAPITAL_INICIAL
from strategies.base_strategy import EstrategiaBase
from strategies.estrategia_forex import EstrategiaForexMT4
from utils.logger import configurar_logger, obtener_logger

consola = Console()


# ── Estrategia de ejemplo incluida en main ────────────────────────────────────

class EstrategiaEMACruce(EstrategiaBase):
    """
    Estrategia demo: cruce de EMA rápida (20) y EMA lenta (50).
    Señal BUY cuando EMA 20 cruza sobre EMA 50.
    Señal SELL cuando EMA 20 cruza bajo EMA 50.
    """

    def __init__(self, ema_rapida: int = 20, ema_lenta: int = 50):
        self._ema_rapida = ema_rapida
        self._ema_lenta  = ema_lenta

    def calcular_señal(self, df):
        col_rap = f"ema_{self._ema_rapida}"
        col_len = f"ema_{self._ema_lenta}"

        if not self.validar_datos(df, [col_rap, col_len]):
            return self.resultado_neutral("Indicadores EMA no disponibles")

        ema_rap_hoy  = df[col_rap].iloc[-1]
        ema_len_hoy  = df[col_len].iloc[-1]
        ema_rap_ayer = df[col_rap].iloc[-2]
        ema_len_ayer = df[col_len].iloc[-2]

        if ema_rap_ayer <= ema_len_ayer and ema_rap_hoy > ema_len_hoy:
            return self.señal_buy(0.72,
                                  f"Cruce alcista EMA {self._ema_rapida} sobre EMA {self._ema_lenta}",
                                  sl_pips=20, tp_pips=40)
        if ema_rap_ayer >= ema_len_ayer and ema_rap_hoy < ema_len_hoy:
            return self.señal_sell(0.72,
                                   f"Cruce bajista EMA {self._ema_rapida} bajo EMA {self._ema_lenta}",
                                   sl_pips=20, tp_pips=40)
        return self.resultado_neutral("Sin cruce de EMAs")

    def obtener_nombre(self):
        return f"EMA Cruce {self._ema_rapida}/{self._ema_lenta}"

    def obtener_parametros(self):
        return {
            "PeriodoEMARapida": self._ema_rapida,
            "PeriodoEMALenta":  self._ema_lenta,
        }


# ── Helpers de UI ─────────────────────────────────────────────────────────────

def mostrar_banner() -> None:
    consola.print(Panel.fit(
        "[bold green]🔬 forex-strategy-lab[/bold green]\n"
        "[dim]Backtesting · Análisis de estrategias forex · Exportación MQL4[/dim]",
        border_style="green",
        padding=(0, 2),
    ))


def mostrar_menu() -> None:
    tabla = Table(show_header=False, box=None, padding=(0, 3))
    tabla.add_row("[bold cyan]1[/bold cyan]", "Backtest individual (MT4)")
    tabla.add_row("[bold cyan]2[/bold cyan]", "Comparar todos los pares (MT4)")
    tabla.add_row("[bold cyan]3[/bold cyan]", "Generar reporte HTML")
    tabla.add_row("[bold cyan]4[/bold cyan]", "Exportar EA para MT4")
    tabla.add_row("[bold cyan]5[/bold cyan]", "[bold green]Monitor MT4 en vivo (Pepperstone)[/bold green]")
    tabla.add_row("[bold cyan]6[/bold cyan]", "[bold blue]Comparar runs anteriores[/bold blue]")
    tabla.add_row("[bold cyan]7[/bold cyan]", "[dim]Salir[/dim]")
    consola.print(tabla)


def seleccionar_par() -> str:
    consola.print(f"\nPares disponibles: [dim]{', '.join(PARES_FOREX)}[/dim]")
    par = Prompt.ask("Par forex", default="EURUSD").upper()
    if par not in PARES_FOREX:
        consola.print(f"[yellow]⚠  {par} no está en la lista — se intentará de todos modos.[/yellow]")
    return par


def seleccionar_timeframe() -> str:
    consola.print(f"Timeframes: [dim]{', '.join(TIMEFRAMES)}[/dim]")
    return Prompt.ask("Timeframe", default="1h", choices=TIMEFRAMES)


def mostrar_resultados(resultados: dict) -> None:
    """Muestra los resultados del backtest en una tabla rich."""
    nombre = resultados.get("estrategia", "—")
    par    = resultados.get("par", "—")
    tf     = resultados.get("timeframe", "—")

    tabla = Table(
        title=f"Resultados  ·  [cyan]{nombre}[/cyan]  ·  {par} {tf}",
        show_header=True,
        header_style="bold magenta",
    )
    tabla.add_column("Métrica",  style="cyan",  no_wrap=True)
    tabla.add_column("Valor",    style="bold",  justify="right")

    ops = resultados.get("total_operaciones", 0)
    wr  = resultados.get("win_rate", 0)
    pf  = resultados.get("profit_factor", 0)
    dd  = resultados.get("max_drawdown", 0)
    sh  = resultados.get("sharpe", 0)
    pnl = resultados.get("pnl_total", 0)
    cf  = resultados.get("capital_final", CAPITAL_INICIAL)

    tabla.add_row("Total operaciones", str(ops))
    tabla.add_row("Win Rate",   f"[{'green' if wr >= 0.5 else 'red'}]{wr * 100:.1f}%[/]")
    tabla.add_row("Profit Factor", f"[{'green' if pf >= 1 else 'red'}]{pf:.2f}[/]")
    tabla.add_row("Max Drawdown",  f"[red]{dd * 100:.1f}%[/]")
    tabla.add_row("Sharpe Ratio",  f"[{'green' if sh >= 0 else 'red'}]{sh:.2f}[/]")
    tabla.add_row("PnL Total",     f"[{'green' if pnl >= 0 else 'red'}]${pnl:,.2f}[/]")
    tabla.add_row("Capital Final", f"${cf:,.2f}")

    if "error" in resultados:
        tabla.add_row("[red]Error[/red]", resultados["error"])

    consola.print()
    consola.print(tabla)


# ── Opciones del menú ─────────────────────────────────────────────────────────

def opcion_backtest_individual() -> dict:
    """Ejecuta un backtest y muestra resultados en consola."""
    consola.print("\n[bold]── Backtest Individual ──[/bold]")
    par       = seleccionar_par()
    timeframe = seleccionar_timeframe()
    estrategia = EstrategiaForexMT4(par)

    consola.print(f"\n[dim]Obteniendo {par} ({timeframe}) desde MT4 · estrategia: {estrategia.obtener_nombre()}[/dim]")

    from backtester.engine import Motor
    motor = Motor()

    with consola.status("[green]Ejecutando backtest...[/green]"):
        resultados = motor.ejecutar_backtest(estrategia, par, timeframe)

    mostrar_resultados(resultados)
    return resultados


def opcion_comparar_pares() -> list:
    """Ejecuta el backtest en todos los pares y muestra comparativa."""
    consola.print("\n[bold]── Comparar Todos los Pares ──[/bold]")
    timeframe  = seleccionar_timeframe()

    from backtester.engine import Motor
    motor   = Motor()
    todos   = []

    tabla_comp = Table(title=f"Comparativa — ForexMT4-v3.7 · {timeframe}")
    tabla_comp.add_column("Par",      style="cyan")
    tabla_comp.add_column("WinRate",  justify="right")
    tabla_comp.add_column("PF",       justify="right")
    tabla_comp.add_column("Drawdown", justify="right")
    tabla_comp.add_column("Sharpe",   justify="right")
    tabla_comp.add_column("PnL",      justify="right")
    tabla_comp.add_column("Ops",      justify="right")

    for par in PARES_FOREX:
        estrategia = EstrategiaForexMT4(par)
        with consola.status(f"[dim]Procesando {par}...[/dim]"):
            res = motor.ejecutar_backtest(estrategia, par, timeframe)
        todos.append(res)

        wr  = res.get("win_rate", 0)
        pf  = res.get("profit_factor", 0)
        dd  = res.get("max_drawdown", 0)
        sh  = res.get("sharpe", 0)
        pnl = res.get("pnl_total", 0)
        ops = res.get("total_operaciones", 0)

        tabla_comp.add_row(
            par,
            f"[{'green' if wr >= 0.5 else 'red'}]{wr * 100:.1f}%[/]",
            f"[{'green' if pf >= 1 else 'red'}]{pf:.2f}[/]",
            f"[red]{dd * 100:.1f}%[/]",
            f"[{'green' if sh >= 0 else 'red'}]{sh:.2f}[/]",
            f"[{'green' if pnl >= 0 else 'red'}]${pnl:,.0f}[/]",
            str(ops),
        )

    consola.print()
    consola.print(tabla_comp)
    return todos


def opcion_generar_reporte(resultados: dict) -> None:
    """Genera el reporte HTML para los resultados indicados."""
    if not resultados or not resultados.get("operaciones"):
        consola.print("[yellow]⚠  Ejecutar primero un backtest (opción 1 o 2).[/yellow]")
        return

    from reports.report_generator import GeneradorReportes
    gen  = GeneradorReportes()

    with consola.status("[green]Generando reporte HTML...[/green]"):
        ruta = gen.generar_html(resultados)

    if ruta:
        consola.print(f"[green]✓ Reporte guardado:[/green] [link]{ruta}[/link]")
    else:
        consola.print("[red]✗ Error al generar el reporte.[/red]")


def opcion_exportar_ea(estrategia: EstrategiaBase = None) -> None:
    """Genera el EA MQL4 para la estrategia indicada."""
    if estrategia is None:
        par = seleccionar_par()
        estrategia = EstrategiaForexMT4(par)

    from mt4_export.ea_generator import GeneradorEA
    gen    = GeneradorEA()
    codigo = gen.exportar_mql4(estrategia)
    ruta   = gen.guardar(codigo)

    if ruta:
        consola.print(f"[green]✓ EA MQL4 exportado:[/green] [link]{ruta}[/link]")
        consola.print("[dim]Abrir en MetaEditor (F4), compilar con F7 y adjuntar a un gráfico MT4.[/dim]")


def opcion_monitor_mt4() -> None:
    """
    Monitor de señales en vivo desde MT4 Pepperstone.
    Evalúa todos los pares cada 60 segundos usando la estrategia v3.7 completa.
    Presionar Ctrl+C para detener.
    """
    consola.print("\n[bold]── Monitor MT4 en Vivo (Pepperstone) ──[/bold]")

    from data.fetcher import ObtenerDatos
    fetcher = ObtenerDatos()

    # Verificar conexión MT4
    consola.print("[dim]Conectando a MT4 DWX Connect...[/dim]")
    estado = fetcher.estado_conexion_mt4()

    if not estado.get("conectado"):
        consola.print(
            "[red]✗ No se pudo conectar a MT4.[/red]\n"
            "[dim]Verificar que el EA DWX_ZeroMQ_Server_v2.0.1_RC8.mq4 esté cargado "
            "en MT4 Pepperstone con AutoTrading activado.[/dim]"
        )
        return

    consola.print(f"[green]✓ MT4 conectado[/green]", end="")
    if estado.get("ea_vivo"):
        consola.print(f" · EA activo · latencia {estado.get('latencia_ms')}ms")
    else:
        consola.print(" · [yellow]EA no responde (puede estar cargando)[/yellow]")

    consola.print("\n[dim]Evaluando pares · Ctrl+C para detener[/dim]\n")

    intervalo_segundos = 60
    try:
        while True:
            ts_inicio = time.time()

            # Tabla de señales del ciclo actual
            tabla = Table(
                title=f"Señales ForexMT4-v3.7 · {time.strftime('%H:%M:%S')}",
                show_header=True,
                header_style="bold magenta",
            )
            tabla.add_column("Par",        style="cyan", width=8)
            tabla.add_column("Señal",      width=6)
            tabla.add_column("Conf.",      justify="right", width=7)
            tabla.add_column("Precio",     justify="right", width=10)
            tabla.add_column("SL pips",    justify="right", width=8)
            tabla.add_column("TP pips",    justify="right", width=8)
            tabla.add_column("Razón",      no_wrap=False)

            señales_activas = 0

            for par in PARES_FOREX:
                try:
                    estrategia = EstrategiaForexMT4(par)
                    datos      = fetcher.obtener_multitf_mt4(par)

                    # Verificar que obtuvimos al menos 1H y 15M
                    df_1h  = datos.get("1h")
                    df_15m = datos.get("15m")

                    if df_1h is None or df_15m is None:
                        tabla.add_row(
                            par, "[dim]—[/dim]", "[dim]—[/dim]",
                            "[dim]—[/dim]", "[dim]—[/dim]", "[dim]—[/dim]",
                            "[dim]Sin datos del EA[/dim]",
                        )
                        continue

                    resultado = estrategia.evaluar_multitf(datos, par)
                    señal     = resultado.get("señal", "NEUTRAL")
                    confianza = resultado.get("confianza", 0.0)
                    precio    = resultado.get("precio", 0.0)
                    sl_pips   = resultado.get("sl_pips", 0.0)
                    tp_pips   = resultado.get("tp_pips", 0.0)
                    razon     = resultado.get("razon", "—")[:80]  # truncar para la tabla

                    color_señal = {
                        "BUY":     "[bold green]BUY ↑[/bold green]",
                        "SELL":    "[bold red]SELL ↓[/bold red]",
                        "NEUTRAL": "[dim]NEUT[/dim]",
                    }.get(señal, señal)

                    conf_str = f"{confianza * 100:.0f}%"
                    if confianza >= 0.76:
                        conf_str = f"[bold green]{conf_str}[/bold green]"
                    elif confianza >= 0.67:
                        conf_str = f"[yellow]{conf_str}[/yellow]"

                    if señal != "NEUTRAL":
                        señales_activas += 1

                    tabla.add_row(
                        par,
                        color_señal,
                        conf_str,
                        f"{precio:.5f}" if precio else "—",
                        f"{sl_pips:.1f}" if sl_pips else "—",
                        f"{tp_pips:.1f}" if tp_pips else "—",
                        razon,
                    )

                except Exception as e:
                    tabla.add_row(par, "[red]ERR[/red]", "—", "—", "—", "—", str(e)[:60])

            consola.print(tabla)
            consola.print(
                f"[dim]Señales activas: {señales_activas}/{len(PARES_FOREX)} · "
                f"Próximo ciclo en {intervalo_segundos}s[/dim]\n"
            )

            # Esperar hasta completar el intervalo
            transcurrido = time.time() - ts_inicio
            restante = max(0, intervalo_segundos - transcurrido)
            if restante > 0:
                time.sleep(restante)

    except KeyboardInterrupt:
        consola.print("\n[dim]Monitor detenido.[/dim]")
    finally:
        # Desconectar MT4 limpiamente
        try:
            fetcher._mt4.disconnect()
        except Exception:
            pass


def opcion_comparar_runs() -> None:
    """Muestra la evolución histórica de los runs de backtest guardados en la DB."""
    consola.print("\n[bold]── Comparar Runs Anteriores ──[/bold]")

    from data.database import TradeDatabase
    db    = TradeDatabase()
    total = db.total_runs()

    if total == 0:
        consola.print(
            "[yellow]⚠  No hay runs guardados. "
            "Ejecutar primero un backtest (opción 1 o 2).[/yellow]"
        )
        return

    consola.print(f"[dim]Base de datos: {total} run(s) guardados[/dim]")

    par_filtro = Prompt.ask(
        "Filtrar por par [Enter = todos]", default=""
    ).upper().strip() or None
    est_filtro = Prompt.ask(
        "Filtrar por estrategia [Enter = todas]", default=""
    ).strip() or None

    runs = db.comparar_runs(estrategia=est_filtro, par=par_filtro, limite=50)

    if not runs:
        consola.print("[yellow]⚠  No se encontraron runs con ese filtro.[/yellow]")
        return

    tabla = Table(
        title=f"Historial de Backtest Runs ({len(runs)} de {total} total)",
        show_header=True,
        header_style="bold magenta",
    )
    tabla.add_column("#",          style="dim",    width=5)
    tabla.add_column("Fecha",                      width=19)
    tabla.add_column("Estrategia",                 width=22, no_wrap=True)
    tabla.add_column("Par",        style="cyan",   width=8)
    tabla.add_column("TF",                         width=4)
    tabla.add_column("Trades",     justify="right", width=7)
    tabla.add_column("WinRate",    justify="right", width=8)
    tabla.add_column("PF",         justify="right", width=6)
    tabla.add_column("Drawdown",   justify="right", width=9)
    tabla.add_column("Sharpe",     justify="right", width=7)
    tabla.add_column("PnL",        justify="right", width=11)
    tabla.add_column("Cap. Final", justify="right", width=11)

    for run in runs:
        wr  = run.get("win_rate")  or 0.0
        pf  = run.get("profit_factor") or 0.0
        dd  = run.get("max_drawdown")  or 0.0
        sh  = run.get("sharpe")        or 0.0
        pnl = run.get("pnl_total")     or 0.0
        cf  = run.get("capital_final") or 0.0
        ops = run.get("total_trades")  or 0
        ts  = (run.get("fecha_run") or "—")[:19]
        est = (run.get("estrategia") or "—")[:22]

        tabla.add_row(
            str(run.get("id", "—")),
            ts,
            est,
            run.get("par", "—"),
            run.get("timeframe", "—"),
            str(ops),
            f"[{'green' if wr >= 0.5 else 'red'}]{wr * 100:.1f}%[/]",
            f"[{'green' if pf >= 1 else 'red'}]{pf:.2f}[/]",
            f"[red]{dd * 100:.1f}%[/]",
            f"[{'green' if sh >= 0 else 'red'}]{sh:.2f}[/]",
            f"[{'green' if pnl >= 0 else 'red'}]${pnl:,.2f}[/]",
            f"${cf:,.2f}",
        )

    consola.print()
    consola.print(tabla)

    # Resumen del mejor run si hay suficientes datos
    if len(runs) >= 3:
        mejor = max(runs, key=lambda r: r.get("sharpe") or -999)
        consola.print(
            f"\n[dim]Mejor run por Sharpe: [bold]#{mejor['id']}[/bold] "
            f"{mejor.get('par')} {mejor.get('timeframe')} · "
            f"Sharpe=[bold]{mejor.get('sharpe', 0):.2f}[/bold] · "
            f"PnL=${mejor.get('pnl_total', 0):,.2f} · "
            f"WR={mejor.get('win_rate', 0) * 100:.1f}%[/dim]"
        )

    # Trades individuales guardados
    total_trades = db.total_trades()
    if total_trades > 0:
        consola.print(
            f"[dim]Operaciones individuales en DB: {total_trades}[/dim]"
        )


# ── Bucle principal ───────────────────────────────────────────────────────────

def main() -> None:
    configurar_logger()
    logger = obtener_logger("forex_lab.main")
    logger.info("forex-strategy-lab iniciado")

    ultimos_resultados = {}

    while True:
        consola.print()
        mostrar_banner()
        mostrar_menu()

        opcion = Prompt.ask(
            "\nOpción",
            choices=["1", "2", "3", "4", "5", "6", "7"],
            default="5",
        )

        if opcion == "1":
            ultimos_resultados = opcion_backtest_individual()

        elif opcion == "2":
            lista = opcion_comparar_pares()
            if lista:
                ultimos_resultados = max(lista, key=lambda r: r.get("sharpe", -999))

        elif opcion == "3":
            opcion_generar_reporte(ultimos_resultados)

        elif opcion == "4":
            opcion_exportar_ea()

        elif opcion == "5":
            opcion_monitor_mt4()

        elif opcion == "6":
            opcion_comparar_runs()

        elif opcion == "7":
            logger.info("forex-strategy-lab finalizado por el usuario")
            consola.print("\n[dim]Hasta luego.[/dim]")
            break


if __name__ == "__main__":
    main()
