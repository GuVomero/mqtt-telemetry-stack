# web_app/dash_pages/grafico.py
import os
from datetime import datetime
from typing import Tuple, Optional, List

import mysql.connector

import dash
from dash import dcc, html, Input, Output, State
import plotly.graph_objects as go

import pytz
from dotenv import load_dotenv

TZ_LOCAL = pytz.timezone("America/Sao_Paulo")

# Carrega variáveis do arquivo .env na raiz do projeto
load_dotenv()

# ========================
# Config Banco
# ========================
DB_USER = os.getenv("DB_USER")
DB_PASS = os.getenv("DB_PASS")
DB_HOST = os.getenv("DB_HOST")
DB_PORT = int(os.getenv("DB_PORT", 3306))
DB_NAME = os.getenv("DB_NAME")

TABLE = "leituras_telemetria"

# Verificação obrigatória
if not DB_USER or not DB_PASS:
    raise RuntimeError("Variáveis DB_USER e DB_PASS não definidas no .env. Abortando.")


def get_conn():
    return mysql.connector.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME,
    )


# ============================
# Busca de dados flexível
# ============================

def _query_with_where(cur, where: str, bucket: Optional[int]) -> list:
    """Executa a query com/sem agregação e retorna rows."""
    if bucket is None:
        # Dados brutos
        sql = f"""
            SELECT ts_utc, temp_c, rssi
            FROM {TABLE}
            {where}
            ORDER BY ts_utc ASC
        """
    else:
        # Dados agregados por "bucket" em segundos
        sql = f"""
            SELECT
                FROM_UNIXTIME(FLOOR(UNIX_TIMESTAMP(ts_utc)/{bucket})*{bucket}) AS ts_bin,
                AVG(temp_c) AS temp_avg,
                AVG(rssi)   AS rssi_avg
            FROM {TABLE}
            {where}
            GROUP BY ts_bin
            ORDER BY ts_bin ASC
        """
    cur.execute(sql)
    return cur.fetchall()


def fetch_data(
    range_key: str,
    agg: str,
) -> Tuple[List[datetime], List[Optional[float]], List[Optional[int]]]:
    """
    Busca dados conforme a janela de tempo e agregação.

    range_key: '1h' | '6h' | '24h' | '7d'
    agg: 'raw' | '5min' | '15min' | '1h'

    Estratégia:
      1) Tenta com a janela escolhida (WHERE ...).
      2) Se não vier nada, faz fallback: busca TODOS os dados da tabela.
    """
    # --- Mapeia janela de tempo para cláusula WHERE ---
    if range_key == "1h":
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 1 HOUR)"
    elif range_key == "6h":
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 6 HOUR)"
    elif range_key == "24h":
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 24 HOUR)"
    elif range_key == "7d":
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 7 DAY)"
    else:
        range_key = "6h"
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 6 HOUR)"

    # --- Mapeia agregação para bucket em segundos ---
    bucket_map = {
        "raw": None,
        "5min": 5 * 60,
        "15min": 15 * 60,
        "1h": 60 * 60,
    }
    bucket = bucket_map.get(agg, None)

    conn = get_conn()
    cur = conn.cursor()

    try:
        # 1) tentativa com a janela selecionada
        rows = _query_with_where(cur, where, bucket)

        # 2) fallback: se não retornou nada, busca tudo (sem WHERE)
        if not rows:
            rows = _query_with_where(cur, "", bucket)
    finally:
        cur.close()
        conn.close()

    ts_list: List[datetime] = []
    temp_list: List[Optional[float]] = []
    rssi_list: List[Optional[int]] = []

    for row in rows:
        ts_utc = row[0]
        ts_local = ts_utc.replace(tzinfo=pytz.utc).astimezone(TZ_LOCAL) if ts_utc else None
        ts_list.append(ts_local)
        temp_list.append(row[1])
        rssi_list.append(row[2])

    return ts_list, temp_list, rssi_list


def fetch_latest() -> Tuple[Optional[datetime], Optional[float], Optional[int]]:
    """Busca a leitura mais recente e converte o timestamp para horário local."""
    sql = f"""
        SELECT ts_utc, temp_c, rssi
        FROM {TABLE}
        ORDER BY id DESC
        LIMIT 1
    """
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(sql)
    row = cur.fetchone()
    cur.close()
    conn.close()

    if not row:
        return None, None, None

    ts_utc = row[0]
    ts_local = ts_utc.replace(tzinfo=pytz.utc).astimezone(TZ_LOCAL) if ts_utc else None
    return ts_local, row[1], row[2]


def build_figure(
    ts_list: List[datetime],
    temp_list: List[Optional[float]],
    rssi_list: List[Optional[int]],
    mode: str,
) -> go.Figure:
    """mode: 'temp' | 'rssi' | 'both'"""
    fig = go.Figure()

    if mode in ("temp", "both"):
        fig.add_trace(
            go.Scatter(
                x=ts_list,
                y=temp_list,
                name="Temperatura (°C)",
                mode="lines+markers",
                yaxis="y1",
            )
        )

    if mode in ("rssi", "both"):
        fig.add_trace(
            go.Scatter(
                x=ts_list,
                y=rssi_list,
                name="RSSI (dBm)",
                mode="lines+markers",
                yaxis="y2" if mode == "both" else "y1",
            )
        )

    if mode == "both":
        fig.update_layout(
            margin=dict(l=40, r=20, t=30, b=40),
            xaxis=dict(title="Tempo (local)"),
            yaxis=dict(title="Temperatura (°C)", side="left"),
            yaxis2=dict(title="RSSI (dBm)", overlaying="y", side="right"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
    else:
        ylabel = "Temperatura (°C)" if mode == "temp" else "RSSI (dBm)"
        fig.update_layout(
            margin=dict(l=40, r=20, t=30, b=40),
            xaxis=dict(title="Tempo (local)"),
            yaxis=dict(title=ylabel),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )

    return fig


def _fmt_num(v: Optional[float], decimals: int = 2) -> str:
    if v is None or not isinstance(v, (int, float)):
        return "—"
    return f"{v:.{decimals}f}"


def _stats_line(name: str, values: List[float], unit: str, avg_decimals: int = 2) -> str:
    if not values:
        return f"{name}: sem dados na janela selecionada"
    mn = min(values)
    mx = max(values)
    avg = sum(values) / len(values)
    return f"{name}: mín {_fmt_num(mn, 2)} {unit} | máx {_fmt_num(mx, 2)} {unit} | média {_fmt_num(avg, avg_decimals)} {unit}"


# ============================
# Criação do Dash
# ============================

def create_grafico_dash(server):
    """Monta o Dash app em /grafico/."""
    app = dash.Dash(
        __name__,
        server=server,
        url_base_pathname="/grafico/",
        suppress_callback_exceptions=True,
    )

    # Valores padrão dos filtros (inicia mais limpo: só temperatura)
    default_filters = {
        "mode": "temp",
        "range": "6h",
        "agg": "5min",
    }

    app.layout = html.Div(
        [
            # Store com os filtros APLICADOS
            dcc.Store(id="applied-filters", data=default_filters),

            html.Div(
                [
                    html.H3(
                        "Gráfico de Temperatura — MQTT Telemetry Stack",
                        style={"margin": "0"},
                    ),
                    html.P(
                        "Visualize a tendência da temperatura e qualidade de conexão Wi-Fi.",
                        style={"marginTop": "6px", "marginBottom": "0", "color": "#555", "fontSize": "0.95rem"},
                    ),

                    # Cards com última leitura
                    html.Div(
                        [
                            html.Div(
                                [
                                    html.Small("Última leitura"),
                                    html.Div(
                                        id="metric-ts",
                                        style={"fontWeight": "bold", "fontSize": "1.1rem"},
                                    ),
                                ],
                                className="card",
                            ),
                            html.Div(
                                [
                                    html.Small("Temperatura"),
                                    html.Div(
                                        id="metric-temp",
                                        style={"fontWeight": "bold", "fontSize": "1.1rem"},
                                    ),
                                ],
                                className="card",
                            ),
                            html.Div(
                                [
                                    html.Small("RSSI (diagnóstico)"),
                                    html.Div(
                                        id="metric-rssi",
                                        style={"fontWeight": "bold", "fontSize": "1.1rem"},
                                    ),
                                ],
                                className="card",
                            ),
                        ],
                        style={
                            "display": "grid",
                            "gridTemplateColumns": "repeat(3, 1fr)",
                            "gap": "12px",
                            "marginTop": "10px",
                        },
                    ),

                    # Controles de filtro
                    html.Div(
                        [
                            html.Div(
                                [
                                    html.Label("Exibir no gráfico:"),
                                    dcc.Dropdown(
                                        id="serie-mode",
                                        options=[
                                            {"label": "Temperatura", "value": "temp"},
                                            {"label": "Diagnóstico de sinal (RSSI)", "value": "rssi"},
                                            {"label": "Temperatura + Diagnóstico", "value": "both"},
                                        ],
                                        value=default_filters["mode"],
                                        clearable=False,
                                        style={"maxWidth": "260px"},
                                    ),
                                ]
                            ),
                            html.Div(
                                [
                                    html.Label("Período:"),
                                    dcc.Dropdown(
                                        id="time-range",
                                        options=[
                                            {"label": "Última 1 hora", "value": "1h"},
                                            {"label": "Últimas 6 horas", "value": "6h"},
                                            {"label": "Últimas 24 horas", "value": "24h"},
                                            {"label": "Últimos 7 dias", "value": "7d"},
                                        ],
                                        value=default_filters["range"],
                                        clearable=False,
                                        style={"maxWidth": "260px"},
                                    ),
                                ]
                            ),
                            html.Div(
                                [
                                    html.Label("Amostragem:"),
                                    dcc.Dropdown(
                                        id="agg-mode",
                                        options=[
                                            {"label": "Bruto", "value": "raw"},
                                            {"label": "Média a cada 5 min", "value": "5min"},
                                            {"label": "Média a cada 15 min", "value": "15min"},
                                            {"label": "Média a cada 1 hora", "value": "1h"},
                                        ],
                                        value=default_filters["agg"],
                                        clearable=False,
                                        style={"maxWidth": "260px"},
                                    ),
                                ]
                            ),
                        ],
                        style={
                            "display": "grid",
                            "gridTemplateColumns": "repeat(3, minmax(0, 1fr))",
                            "gap": "16px",
                            "marginTop": "16px",
                        },
                    ),

                    # Botão Aplicar filtros
                    html.Div(
                        [
                            html.Button(
                                "Atualizar visualização",
                                id="btn-aplicar",
                                n_clicks=0,
                                style={
                                    "marginTop": "10px",
                                    "padding": "8px 16px",
                                    "cursor": "pointer",
                                },
                            )
                        ]
                    ),

                    # Resumo estatístico da janela
                    html.Div(
                        [
                            html.Div(
                                id="stat-count",
                                style={"fontWeight": "600"},
                            ),
                            html.Div(id="stat-temp"),
                            html.Div(id="stat-rssi"),
                        ],
                        style={
                            "display": "grid",
                            "gridTemplateColumns": "repeat(3, minmax(0, 1fr))",
                            "gap": "12px",
                            "marginTop": "10px",
                            "fontSize": "0.92rem",
                            "color": "#555",
                        },
                    ),

                    dcc.Graph(
                        id="grafico-ultima-hora",
                        style={"height": "62vh", "marginTop": "8px"},
                    ),

                    # Atualiza tudo a cada 30s (com base NOS FILTROS APLICADOS)
                    dcc.Interval(id="refresh-interval", interval=30_000, n_intervals=0),
                ],
                style={"padding": "16px", "maxWidth": "1100px", "margin": "0 auto"},
            ),
        ]
    )

    # --------- Callback 1: ao clicar em "Atualizar visualização", salva filtros no Store ---------
    @app.callback(
        Output("applied-filters", "data"),
        Input("btn-aplicar", "n_clicks"),
        State("serie-mode", "value"),
        State("time-range", "value"),
        State("agg-mode", "value"),
        prevent_initial_call=True,
    )
    def aplicar_filtros(n_clicks, serie_mode, time_range, agg_mode):
        return {
            "mode": serie_mode,
            "range": time_range,
            "agg": agg_mode,
        }

    # --------- Callback 2: desenhar gráfico com base nos filtros APLICADOS + intervalo ---------
    @app.callback(
        Output("grafico-ultima-hora", "figure"),
        Output("metric-ts", "children"),
        Output("metric-temp", "children"),
        Output("metric-rssi", "children"),
        Output("stat-count", "children"),
        Output("stat-temp", "children"),
        Output("stat-rssi", "children"),
        Input("refresh-interval", "n_intervals"),
        Input("applied-filters", "data"),
    )
    def atualizar_grafico(_n, filtros):
        filtros = filtros or {
            "mode": "temp",
            "range": "6h",
            "agg": "5min",
        }

        mode = filtros.get("mode", "temp")
        range_key = filtros.get("range", "6h")
        agg_mode = filtros.get("agg", "5min")

        # --- Dados da janela selecionada (com fallback) ---
        ts_list, temp_list, rssi_list = fetch_data(range_key, agg_mode)
        fig = build_figure(ts_list, temp_list, rssi_list, mode)

        # --- Métricas do topo (última linha do banco) ---
        ts_latest, temp_latest, rssi_latest = fetch_latest()

        ts_txt = ts_latest.strftime("%Y-%m-%d %H:%M:%S") if ts_latest else "—"

        temp_txt = (
            f"{temp_latest:.2f} °C"
            if isinstance(temp_latest, (int, float)) and temp_latest is not None
            else "—"
        )

        rssi_txt = (
            f"{rssi_latest:d} dBm"
            if isinstance(rssi_latest, int)
            else ("—" if rssi_latest is None else f"{rssi_latest} dBm")
        )

        # --- Estatísticas da janela/fallback ---
        temp_vals = [v for v in temp_list if isinstance(v, (int, float))]
        rssi_vals = [v for v in rssi_list if isinstance(v, (int, float))]

        if ts_list:
            count_txt = f"Janela selecionada: {len(ts_list)} pontos"
        else:
            count_txt = "Janela selecionada: 0 pontos (sem dados disponíveis)"

        temp_stat_txt = _stats_line("Temperatura", temp_vals, "°C", avg_decimals=2)
        rssi_stat_txt = _stats_line("RSSI", rssi_vals, "dBm", avg_decimals=1)

        return (
            fig,
            ts_txt,
            temp_txt,
            rssi_txt,
            count_txt,
            temp_stat_txt,
            rssi_stat_txt,
        )

    return app
