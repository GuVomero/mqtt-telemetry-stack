from flask import Flask, render_template, jsonify, Response, request
import mysql.connector
from mysql.connector import Error
import csv
import io
from datetime import datetime
import os
from dotenv import load_dotenv


# Carrega variáveis do arquivo .env na raiz do projeto
load_dotenv()

# ========================
# Config Banco
# ========================
# MariaDB (login)
DB_USER = os.getenv("DB_USER")
DB_PASS = os.getenv("DB_PASS")
DB_HOST = os.getenv("DB_HOST")
DB_PORT = int(os.getenv("DB_PORT", 3306))
DB_NAME = os.getenv("DB_NAME")

TABLE = "leituras_telemetria"

# Verificação obrigatória
if not DB_USER or not DB_PASS:
    raise RuntimeError("Variáveis DB_USER e DB_PASS não definidas no .env. Abortando.")
  

# ============================
# Inicialização Flask
# ============================
app = Flask(__name__)

def get_conn():
    """Retorna conexão ativa com o MariaDB."""
    return mysql.connector.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME,
    )

# ========== HOME (menu com botões) ==========
@app.route("/")
def home():
    """
    Página inicial: apenas dois botões para navegar para /grafico e /table.
    """
    return render_template("index.html")

# ========== TABELA ==========
@app.route("/table")
def table():
    """
    Página de tabela com as últimas 20 leituras (render server-side).
    """
    rows = []
    err = None
    try:
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        cur.execute(f"""
            SELECT id, ts_utc, device, temp_c, rssi, ip
            FROM {TABLE}
            ORDER BY id DESC
            LIMIT 20
        """)
        rows = cur.fetchall()
        cur.close()
        conn.close()
    except Error as e:
        err = str(e)
    return render_template("table.html", rows=rows, err=err)

@app.route("/csv_export")
def csv_export():
    return render_template("csv_export.html")

@app.route("/download_csv")
def download_csv():
    """
    Exporta CSV conforme parâmetros:
      - interval: 1h | 6h | 24h | 7d | all
      - tz: local (UTC-3) | (padrão: UTC)
    """
    interval = (request.args.get("interval") or "24h").lower()
    tz = (request.args.get("tz") or "").lower()  # "local" => UTC-3

    # Mapeia intervalos para cláusula WHERE
    where = ""
    if interval == "1h":
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 1 HOUR)"
    elif interval == "6h":
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 6 HOUR)"
    elif interval == "24h":
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 24 HOUR)"
    elif interval == "7d":
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 7 DAY)"
    elif interval == "all":
        where = ""
    else:
        # fallback seguro
        interval = "24h"
        where = "WHERE ts_utc >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL 24 HOUR)"

    # Define coluna de timestamp exportada (UTC ou Local)
    if tz == "local":
        ts_col = "CONVERT_TZ(ts_utc, '+00:00', '-03:00') AS ts_export"
        tz_tag = "local"
    else:
        ts_col = "ts_utc AS ts_export"
        tz_tag = "utc"

    sql = f"""
        SELECT id, {ts_col}, device, temp_c, rssi, ip
        FROM {TABLE}
        {where}
        ORDER BY id DESC
    """

    try:
        conn = get_conn()
        cur = conn.cursor()
        cur.execute(sql)
        rows = cur.fetchall()
        cur.close()
        conn.close()

        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["id", "timestamp", "device", "temp_c", "rssi", "ip"])
        writer.writerows(rows)

        csv_data = output.getvalue()
        output.close()

        ts_now = datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = f"leituras_telemetria_{interval}_{tz_tag}_{ts_now}.csv"

        return Response(
            csv_data,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={fname}"},
        )
    except Error as e:
        return f"Erro ao gerar CSV: {e}", 500


# ========== API para auto-refresh ==========
@app.route("/api/leituras")
def api_leituras():
    """Endpoint JSON com as últimas 50 leituras (para auto-refresh da tabela)."""
    try:
        conn = get_conn()
        cur = conn.cursor(dictionary=True)
        cur.execute(f"""
            SELECT id, ts_utc, device, temp_c, rssi, ip, raw
            FROM {TABLE}
            ORDER BY id DESC
            LIMIT 50
        """)
        data = cur.fetchall()
        cur.close()
        conn.close()
        return jsonify({"ok": True, "data": data})
    except Error as e:
        return jsonify({"ok": False, "error": str(e)}), 500

@app.route("/healthz")
def healthz():
    """Rota de saúde do servidor."""
    return {"status": "ok"}

# ========== Montar a página Dash em /grafico ==========
from dash_pages.grafico import create_grafico_dash
dash_app = create_grafico_dash(app)

if __name__ == "__main__":
    flask_host = os.getenv("FLASK_HOST", "0.0.0.0")
    flask_port = int(os.getenv("FLASK_PORT", 5001))
    flask_debug = os.getenv("FLASK_DEBUG", "false").lower() in ("1", "true", "yes")
    print(f"[Flask] Rodando com páginas: / (menu), /grafico (Dash), /table (tabela)")
    print(f"[Flask] DB: {DB_USER}@{DB_HOST}/{DB_NAME} | Tabela: {TABLE}")
    app.run(host=flask_host, port=flask_port, debug=flask_debug)
