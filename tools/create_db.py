#!/usr/bin/env python3
import mysql.connector
import os
import re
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


# Verificação obrigatória
if not DB_USER or not DB_PASS or not DB_NAME:
    raise RuntimeError("Variáveis DB_USER, DB_PASS e DB_NAME são obrigatórias no .env. Abortando.")


def _validate_ident(name: str, label: str) -> str:
    """
    Valida identificadores de banco/tabela para evitar SQL inválido/injeção.
    Aceita letras, números e underscore.
    """
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise RuntimeError(
            f"{label} inválido: '{name}'. Use apenas letras, números e underscore."
        )
    return name


# =======================
# Tabela usada pela bridge MQTT
# =======================
TABLE_NAME = _validate_ident("leituras_telemetria", "Nome da tabela")
DB_NAME_SAFE = _validate_ident(DB_NAME, "DB_NAME")

TABLE_LEITURAS_TELEMETRIA = f"""
CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
    id       BIGINT AUTO_INCREMENT PRIMARY KEY,
    ts_utc   DATETIME       NOT NULL,     -- timestamp UTC inserido pela bridge
    device   VARCHAR(64)    NULL,
    temp_c   DOUBLE         NULL,
    rssi     INT            NULL,
    ip       VARCHAR(45)    NULL,
    raw      TEXT           NOT NULL,     -- payload JSON original
    INDEX idx_telemetria_ts (ts_utc),
    INDEX idx_telemetria_device (device)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

# =======================
# Script principal
# =======================
def main():
    # 1) Conecta no servidor MariaDB (sem selecionar DB)
    try:
        conn_server = mysql.connector.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASS,
        )
        cursor_server = conn_server.cursor()
        print(f"[OK] Conectado ao MariaDB em {DB_HOST}:{DB_PORT} como '{DB_USER}'.")
    except mysql.connector.Error as err:
        print(f"[ERRO] Não foi possível conectar ao MariaDB: {err}")
        return

    # 2) Cria o database se não existir
    try:
        cursor_server.execute(
            f"CREATE DATABASE IF NOT EXISTS `{DB_NAME_SAFE}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        print(f"[OK] Database `{DB_NAME_SAFE}` verificado/criado.")
    except mysql.connector.Error as err:
        print(f"[ERRO] Falha ao criar database `{DB_NAME_SAFE}`: {err}")
        cursor_server.close()
        conn_server.close()
        return

    cursor_server.close()
    conn_server.close()

    # 3) Conecta no database alvo
    try:
        conn_db = mysql.connector.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASS,
            database=DB_NAME_SAFE,
        )
        cursor_db = conn_db.cursor()
        print(f"[OK] Conectado ao database `{DB_NAME_SAFE}`.")
    except mysql.connector.Error as err:
        print(f"[ERRO] Não foi possível conectar ao database `{DB_NAME_SAFE}`: {err}")
        return

    # 4) Cria tabela leituras_telemetria
    try:
        cursor_db.execute(TABLE_LEITURAS_TELEMETRIA)
        print("[OK] Tabela `leituras_telemetria` verificada/criada.")
    except mysql.connector.Error as err:
        print(f"[ERRO] Falha ao criar tabela leituras_telemetria: {err}")

    conn_db.commit()
    cursor_db.close()
    conn_db.close()
    print("[FINALIZADO] Script concluído com sucesso.")

if __name__ == "__main__":
    main()
