# report_generator.py — Generación de reportes HTML y gráficos para resultados de backtest.
# Usa jinja2 para el HTML, matplotlib y seaborn para los gráficos.

import os
from datetime import datetime

import matplotlib
matplotlib.use("Agg")  # modo sin ventana — requerido en entornos sin display
import matplotlib.pyplot as plt
import seaborn as sns
import numpy as np
from jinja2 import Template

from config import DIRECTORIO_REPORTES, CAPITAL_INICIAL


# ── Plantilla HTML embebida ───────────────────────────────────────────────────
_PLANTILLA_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Reporte — {{ estrategia }} {{ par }}</title>
<style>
  body  { font-family: 'Segoe UI', Arial, sans-serif; background: #0d1117; color: #e6edf3; margin: 0; padding: 20px; }
  h1    { color: #00c853; border-bottom: 2px solid #00c853; padding-bottom: 8px; }
  h2    { color: #58a6ff; margin-top: 30px; }
  .metricas { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 20px 0; }
  .tarjeta  { background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 16px; text-align: center; }
  .tarjeta .valor { font-size: 2em; font-weight: bold; color: #00c853; }
  .tarjeta .valor.negativo { color: #ff1744; }
  .tarjeta .etiqueta { font-size: 0.82em; color: #8b949e; margin-top: 4px; }
  table { width: 100%; border-collapse: collapse; margin: 15px 0; font-size: 0.9em; }
  th    { background: #21262d; padding: 10px; text-align: left; border-bottom: 2px solid #30363d; }
  td    { padding: 7px 10px; border-bottom: 1px solid #21262d; }
  tr:hover td { background: #161b22; }
  .win  { color: #00c853; font-weight: bold; }
  .loss { color: #ff1744; font-weight: bold; }
  img   { max-width: 100%; border-radius: 8px; margin: 10px 0; display: block; }
  .footer { margin-top: 40px; color: #8b949e; font-size: 0.82em; text-align: center; border-top: 1px solid #21262d; padding-top: 15px; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 0.8em; }
  .badge-buy    { background: #0d3321; color: #00c853; }
  .badge-sell   { background: #3d1212; color: #ff1744; }
  .badge-patron { background: #1a1a3e; color: #a78bfa; border: 1px solid #4c1d95; }
  .patron-stats { background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 16px; margin: 10px 0; }
</style>
</head>
<body>
<h1>📊 Reporte de Backtest</h1>
<p>
  <strong>Estrategia:</strong> {{ estrategia }} &nbsp;|&nbsp;
  <strong>Par:</strong> {{ par }} &nbsp;|&nbsp;
  <strong>Timeframe:</strong> {{ timeframe }} &nbsp;|&nbsp;
  <strong>Período:</strong> {{ fecha_inicio }} → {{ fecha_fin }}
</p>

<div class="metricas">
  <div class="tarjeta">
    <div class="valor {{ 'negativo' if win_rate < 0.5 else '' }}">{{ "%.1f"|format(win_rate * 100) }}%</div>
    <div class="etiqueta">Win Rate</div>
  </div>
  <div class="tarjeta">
    <div class="valor {{ 'negativo' if profit_factor < 1 else '' }}">{{ "%.2f"|format(profit_factor) }}</div>
    <div class="etiqueta">Profit Factor</div>
  </div>
  <div class="tarjeta">
    <div class="valor negativo">{{ "%.1f"|format(max_drawdown * 100) }}%</div>
    <div class="etiqueta">Max Drawdown</div>
  </div>
  <div class="tarjeta">
    <div class="valor {{ 'negativo' if sharpe < 0 else '' }}">{{ "%.2f"|format(sharpe) }}</div>
    <div class="etiqueta">Sharpe Ratio</div>
  </div>
  <div class="tarjeta">
    <div class="valor">{{ total_operaciones }}</div>
    <div class="etiqueta">Total Operaciones</div>
  </div>
  <div class="tarjeta">
    <div class="valor {{ 'negativo' if pnl_total < 0 else '' }}">${{ "%.2f"|format(pnl_total) }}</div>
    <div class="etiqueta">PnL Total</div>
  </div>
</div>

{% if grafico_equity %}
<h2>📈 Curva de Equity</h2>
<img src="{{ grafico_equity }}" alt="Curva de equity">
{% endif %}

{% if grafico_distribucion %}
<h2>📉 Distribución de PnL por Operación</h2>
<img src="{{ grafico_distribucion }}" alt="Distribución de PnL">
{% endif %}

{% if señales_bloqueadas_noticias is defined and señales_bloqueadas_noticias > 0 %}
<p style="color:#8b949e;font-size:0.88em;">
  📰 <strong>{{ señales_bloqueadas_noticias }}</strong> trades evitados por noticias de alto impacto
  (NFP / FOMC / CPI | proxy ATR > percentil 90)
</p>
{% endif %}

{% if señales_filtradas_apertura is defined and señales_filtradas_apertura > 0 %}
<p style="color:#8b949e;font-size:0.88em;">
  ⚠ <strong>{{ señales_filtradas_apertura }}</strong> señales filtradas por ventana de apertura
  (London 07:00–07:30 / NY 13:00–13:30 UTC — confianza < {{ post_open_conf | default(90) }}%)
</p>
{% endif %}

{% if señales_bloqueadas_rsi is defined and señales_bloqueadas_rsi > 0 %}
{% set total_eval = total_operaciones + señales_bloqueadas_rsi %}
<p style="color:#8b949e;font-size:0.88em;">
  🚫 <strong>{{ señales_bloqueadas_rsi }}</strong> señales bloqueadas por RSI gate
  ({{ "%.1f"|format(señales_bloqueadas_rsi / total_eval * 100) }}% del total evaluado)
  — RSI &gt; 70 bloqueó BUY, RSI &lt; 30 bloqueó SELL
</p>
{% endif %}

{% if pct_tp1 is defined %}
<div class="patron-stats" style="margin:10px 0;">
  <strong>📊 Gestión en 2 Etapas</strong>
  <br>
  <span style="color:#00c853;">TP1 alcanzado:</span>
  <strong>{{ "%.1f"|format(pct_tp1 * 100) }}%</strong> de las operaciones
  &nbsp;|&nbsp;
  <span style="color:#a78bfa;">Trailing stop:</span>
  <strong>{{ "%.1f"|format(pct_trailing_stop * 100) }}%</strong>
  &nbsp;|&nbsp;
  <span style="color:#58a6ff;">P&amp;L adicional vs TP único:</span>
  <strong class="{{ 'win' if pnl_adicional_gestion >= 0 else 'loss' }}">${{ "%.2f"|format(pnl_adicional_gestion) }}</strong>
</div>
{% endif %}

{% if lote_promedio is defined %}
<div class="patron-stats" style="margin:10px 0;">
  <strong>📐 Gestión de Posición (PositionSizer)</strong>
  <br>
  <span style="color:#8b949e;">Lote promedio:</span>
  <strong>{{ "%.2f"|format(lote_promedio) }}</strong>
  &nbsp;|&nbsp;
  <span style="color:#8b949e;">Riesgo real promedio:</span>
  <strong>{{ "%.3f"|format(riesgo_real_promedio) }}%</strong>
  <span style="color:#8b949e;font-size:0.82em;">(límites: 0.01 – 2.0 lotes | máx 3% capital)</span>
</div>
{% endif %}

{% set ganadores_con_patron = operaciones | selectattr("resultado", "equalto", "WIN") | selectattr("patron") | list %}
{% if ganadores_con_patron %}
<h2>🕯️ Patrones en Trades Ganadores</h2>
<div class="patron-stats">
  {% set conteo = {} %}
  {% for op in ganadores_con_patron %}
    {% if op.patron %}
      {% set _ = conteo.update({op.patron: conteo.get(op.patron, 0) + 1}) %}
    {% endif %}
  {% endfor %}
  <p style="margin:0 0 10px 0;color:#8b949e;">
    {{ ganadores_con_patron|length }} de {{ operaciones|selectattr("resultado","equalto","WIN")|list|length }}
    trades ganadores tuvieron patrón confirmatorio (+10 pts)
  </p>
  {% for patron, cnt in conteo.items() | sort(attribute=1, reverse=True) %}
  <span class="badge badge-patron" style="margin:3px;">{{ patron }}: {{ cnt }}</span>
  {% endfor %}
</div>
{% endif %}

<h2>📋 Historial de Operaciones (últimas 50)</h2>
<table>
  <tr>
    <th>#</th><th>Fecha</th><th>Tipo</th>
    <th>Entrada</th><th>SL</th><th>TP</th>
    <th>Lotes</th><th>Riesgo%</th><th>Patrón</th><th>RSI Gate</th><th>Motivo Cierre</th><th>PnL</th><th>Capital</th><th>Resultado</th>
  </tr>
  {% for op in operaciones[-50:]|reverse %}
  {% set motivo = op.get("motivo_cierre", "-") %}
  <tr>
    <td>{{ loop.index }}</td>
    <td>{{ op.get("fecha_entrada", "-") }}</td>
    <td><span class="badge badge-{{ op.tipo|lower }}">{{ op.tipo }}</span></td>
    <td>{{ "%.5f"|format(op.precio_entrada) }}</td>
    <td>{{ "%.5f"|format(op.sl) }}</td>
    <td>{{ "%.5f"|format(op.tp) }}</td>
    <td>{{ op.lotes }}</td>
    <td style="font-size:0.82em;color:#8b949e;">{{ "%.2f"|format(op.get("riesgo_pct_real", 0)) }}%</td>
    <td>
      {% if op.get("patron") %}
      <span class="badge badge-patron">{{ op.patron }}</span>
      {% else %}—{% endif %}
    </td>
    <td style="color:#00c853;font-size:0.85em;" title="Pasó el RSI gate">✓</td>
    <td style="font-size:0.82em;color:{% if motivo=='tp2' %}#00c853{% elif motivo=='trailing' %}#a78bfa{% elif motivo=='emergencia' %}#ff9800{% else %}#8b949e{% endif %}">
      {{ motivo }}{% if op.get("tp1_alcanzado") %} <span title="TP1 alcanzado" style="color:#00c853;">①</span>{% endif %}
    </td>
    <td class="{{ 'win' if op.pnl > 0 else 'loss' }}">${{ "%.2f"|format(op.pnl) }}</td>
    <td>${{ "%.2f"|format(op.get("capital", 0)) }}</td>
    <td class="{{ 'win' if op.resultado == 'WIN' else 'loss' }}">{{ op.resultado }}</td>
  </tr>
  {% else %}
  <tr><td colspan="14" style="text-align:center;color:#8b949e;">Sin operaciones</td></tr>
  {% endfor %}
</table>

<div class="footer">
  Generado por <strong>forex-strategy-lab</strong> · {{ fecha_generacion }}
</div>
</body>
</html>"""


class GeneradorReportes:
    """
    Genera reportes HTML con gráficos de equity y distribución de PnL.

    Uso:
        gen = GeneradorReportes()
        ruta = gen.generar_html(resultados)
        print(f"Reporte guardado en: {ruta}")
    """

    def __init__(self, directorio_salida: str = DIRECTORIO_REPORTES):
        self._directorio = directorio_salida
        os.makedirs(directorio_salida, exist_ok=True)
        sns.set_theme(style="dark_background", palette="muted")

    def generar_html(self,
                     resultados: dict,
                     nombre_archivo: str = None) -> str:
        """
        Genera el reporte HTML completo y retorna la ruta al archivo.
        Si nombre_archivo es None, genera uno con timestamp automático.
        """
        if nombre_archivo is None:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            par = resultados.get("par", "par")
            tf  = resultados.get("timeframe", "tf")
            nombre_archivo = os.path.join(
                self._directorio, f"reporte_{par}_{tf}_{ts}.html"
            )

        try:
            operaciones = resultados.get("operaciones", [])
            ruta_equity = None
            ruta_dist   = None

            if operaciones:
                ruta_equity = self._guardar_grafico(
                    self.generar_grafico_equity(operaciones), "equity"
                )
                ruta_dist = self._guardar_grafico(
                    self.generar_grafico_distribucion(operaciones), "distribucion"
                )

            plantilla = Template(_PLANTILLA_HTML)
            html = plantilla.render(
                **resultados,
                grafico_equity=ruta_equity,
                grafico_distribucion=ruta_dist,
                fecha_generacion=datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            )

            with open(nombre_archivo, "w", encoding="utf-8") as f:
                f.write(html)

            return nombre_archivo

        except Exception as e:
            print(f"[ERROR] Error generando reporte HTML: {e}")
            return ""

    def generar_grafico_equity(self, operaciones: list) -> plt.Figure:
        """Genera la curva de equity acumulada."""
        pnls   = [op["pnl"] for op in operaciones]
        equity = [CAPITAL_INICIAL + sum(pnls[: i + 1]) for i in range(len(pnls))]
        eje_x  = list(range(len(equity)))

        fig, ax = plt.subplots(figsize=(12, 4))
        ax.plot(eje_x, equity, color="#00c853", linewidth=1.5, label="Equity")
        ax.axhline(CAPITAL_INICIAL, color="#8b949e", linestyle="--",
                   alpha=0.5, label=f"Capital inicial (${CAPITAL_INICIAL:,})")
        ax.fill_between(eje_x, CAPITAL_INICIAL, equity,
                        where=[e >= CAPITAL_INICIAL for e in equity],
                        alpha=0.12, color="#00c853")
        ax.fill_between(eje_x, CAPITAL_INICIAL, equity,
                        where=[e < CAPITAL_INICIAL for e in equity],
                        alpha=0.12, color="#ff1744")
        ax.set_title("Curva de Equity", color="#e6edf3", pad=10)
        ax.set_ylabel("Capital (USD)", color="#8b949e")
        ax.set_xlabel("Operación #", color="#8b949e")
        ax.legend(fontsize=9)
        fig.patch.set_facecolor("#0d1117")
        ax.set_facecolor("#161b22")
        plt.tight_layout()
        return fig

    def generar_grafico_distribucion(self, operaciones: list) -> plt.Figure:
        """Genera un gráfico de barras con el PnL de cada operación."""
        pnls    = [op["pnl"] for op in operaciones]
        colores = ["#00c853" if p > 0 else "#ff1744" for p in pnls]

        fig, ax = plt.subplots(figsize=(12, 4))
        ax.bar(range(len(pnls)), pnls, color=colores, alpha=0.75, width=0.8)
        ax.axhline(0, color="#8b949e", linewidth=0.8)
        ax.axhline(np.mean(pnls), color="#58a6ff", linestyle="--",
                   alpha=0.7, label=f"Media ${np.mean(pnls):.2f}")
        ax.set_title("PnL por Operación", color="#e6edf3", pad=10)
        ax.set_ylabel("PnL (USD)", color="#8b949e")
        ax.set_xlabel("Operación #", color="#8b949e")
        ax.legend(fontsize=9)
        fig.patch.set_facecolor("#0d1117")
        ax.set_facecolor("#161b22")
        plt.tight_layout()
        return fig

    def _guardar_grafico(self, figura: plt.Figure, sufijo: str) -> str:
        """Guarda la figura como PNG y retorna su ruta absoluta."""
        ts   = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        ruta = os.path.join(self._directorio, f"grafico_{sufijo}_{ts}.png")
        figura.savefig(ruta, dpi=100, bbox_inches="tight", facecolor="#0d1117")
        plt.close(figura)
        return ruta
