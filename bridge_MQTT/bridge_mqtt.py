# Bridge MQTT -> MariaDB
# Cria a tabela automaticamente e insere mensagens JSON com timestamp.

import json
import signal
import sys
from datetime import datetime, timezone
from typing import Optional, Tuple
from dotenv import load_dotenv
import os

load_dotenv() 

import paho.mqtt.client as mqtt
import mysql.connector
from mysql.connector import Error

# ========================
# Configurações
# ========================
# MQTT
MQTT_HOST = os.getenv("MQTT_HOST", "test.mosquitto.org")
MQTT_PORT = int(os.getenv("MQTT_PORT", 1883))
MQTT_TOPIC = os.getenv("MQTT_TOPIC", "telemetry/#")
MQTT_QOS = int(os.getenv("MQTT_QOS", 1))
MQTT_USERNAME = os.getenv("MQTT_USERNAME")
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD")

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


# ========================
# Conexão MariaDB
# ========================
_conn = None

def get_conn():
    global _conn
    if _conn is None or not _conn.is_connected():
        _conn = mysql.connector.connect(
            host=DB_HOST, port=DB_PORT,
            user=DB_USER, password=DB_PASS,
            database=DB_NAME,
            autocommit=True,
            connection_timeout=10
        )
    else:
        try:
            _conn.ping(reconnect=True, attempts=2, delay=2)
        except Error:
            _conn = mysql.connector.connect(
                host=DB_HOST, port=DB_PORT,
                user=DB_USER, password=DB_PASS,
                database=DB_NAME,
                autocommit=True,
                connection_timeout=10
            )
    return _conn

def ensure_schema():
    """
    Cria a tabela se não existir. Índices úteis para ts_utc e device.
    """
    ddl = f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            id       BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
            ts_utc   DATETIME       NOT NULL,     -- timestamp em UTC
            device   VARCHAR(64)    NULL,
            temp_c   DOUBLE         NULL,
            rssi     INT            NULL,
            ip       VARCHAR(45)    NULL,
            raw      TEXT           NOT NULL,     -- payload original
            PRIMARY KEY (id),
            INDEX idx_ts_utc (ts_utc),
            INDEX idx_device (device)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(ddl)
    cur.close()

def insert_row(ts_utc: str, device: Optional[str], temp_c: Optional[float],
               rssi: Optional[int], ip: Optional[str], raw: str):
    sql = f"""
        INSERT INTO {TABLE} (ts_utc, device, temp_c, rssi, ip, raw)
        VALUES (%s, %s, %s, %s, %s, %s)
    """
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(sql, (ts_utc, device, temp_c, rssi, ip, raw))
    cur.close()

# ========================
# Parse do payload
# ========================
def parse_payload(payload: bytes) -> Tuple[Optional[str], Optional[float], Optional[int], Optional[str], str]:
    """
    Espera JSON no formato:
    {"device":"ESP32-...","temp_c":25.62,"rssi":-54,"ip":"192.168.3.181"}
    Campos ausentes viram None. Sempre guarda o raw.
    """
    raw = payload.decode("utf-8", errors="replace").strip()
    try:
        data = json.loads(raw)

        device = data.get("device")
        device = str(device) if device is not None else None

        temp_c_val = data.get("temp_c")
        try:
            temp_c = float(temp_c_val) if temp_c_val is not None else None
        except (TypeError, ValueError):
            temp_c = None

        rssi_val = data.get("rssi")
        try:
            rssi = int(rssi_val) if rssi_val is not None else None
        except (TypeError, ValueError):
            rssi = None

        ip = data.get("ip")
        ip = str(ip) if ip is not None else None

        return device, temp_c, rssi, ip, raw
    except json.JSONDecodeError:
        # Não é JSON válido — armazena apenas raw
        return None, None, None, None, raw

# ========================
# MQTT Bridge
# ========================
class Bridge:
    def __init__(self):
        ensure_schema()
        self.client = mqtt.Client(clean_session=True)
        if MQTT_USERNAME:
            self.client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.client.on_disconnect = self.on_disconnect
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)

    def start(self):
        self.client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
        try:
            self.client.loop_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

    def on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            print(f"[MQTT] Conectado a {MQTT_HOST}:{MQTT_PORT} (rc={rc}). Assinando {MQTT_TOPIC}...")
            client.subscribe(MQTT_TOPIC, qos=MQTT_QOS)
        else:
            print(f"[MQTT] Falha na conexão (rc={rc}).")

    def on_disconnect(self, client, userdata, rc):
        if rc != 0:
            print("[MQTT] Desconectado inesperadamente. Reconnect...")

    def on_message(self, client, userdata, msg: mqtt.MQTTMessage):
        # Timestamp em UTC (DATETIME compatível com MariaDB)
        ts_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        device, temp_c, rssi, ip, raw = parse_payload(msg.payload)
        try:
            insert_row(ts_iso, device, temp_c, rssi, ip, raw)
            print(f"[OK] {ts_iso} | dev={device} temp={temp_c} rssi={rssi} ip={ip}")
        except Exception as e:
            print(f"[DB] Erro ao inserir: {e}")

    def shutdown(self):
        global _conn
        try:
            self.client.disconnect()
        except Exception:
            pass
        if _conn:
            try:
                _conn.close()
            except Exception:
                pass
        print("[Bridge] Encerrada.")

# ========================
# Sinal (Ctrl+C)
# ========================
def _handle_sigint(sig, frame):
    raise KeyboardInterrupt

signal.signal(signal.SIGINT, _handle_sigint)

if __name__ == "__main__":
    print(f"[Bridge] Iniciando | Broker={MQTT_HOST} Topic={MQTT_TOPIC} DB={DB_USER}@{DB_HOST}/{DB_NAME} Tabela={TABLE}")
    Bridge().start()
