#!/usr/bin/env python3
"""
watchdog.py (Watchdog module for MQTT Telemetry Stack)

Monitora a tabela leituras_telemetria e:
- Alerta perda de comunicação (possível queda de energia OU internet)
- Alerta temperatura alta (acima do setpoint)
- Alerta temperatura baixa/extrema (abaixo do mínimo)

Proteções anti-spam:
- Histerese (limiar de disparo e de normalização)
- Debounce por N leituras consecutivas
- Estado em memória (não repete alerta toda varredura)
"""

import os
import time
from datetime import datetime, timezone, timedelta
from typing import Dict, Optional, Tuple

import mysql.connector
import requests
from dotenv import load_dotenv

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

# ========================
# Config Watchdog
# ========================

# Cooldown de notificação por evento (segundos)
COOLDOWN_SECS = 10 * 60  # 10 min
last_notify: Dict[str, float] = {}  # key -> epoch seconds

def can_notify(key: str) -> bool:
    now = time.time()
    last = last_notify.get(key, 0.0)
    return (now - last) >= COOLDOWN_SECS

def mark_notify(key: str) -> None:
    last_notify[key] = time.time()


MAX_SEM_DADOS = 900   # 15 min sem dado = alerta comunicação
POLL_INTERVAL = 30    # checar a cada 30s

TZ_UTC   = timezone.utc
TZ_LOCAL = timezone(timedelta(hours=-3))

# ---- Setpoints (ajuste depois) ----
# Exemplo: limites de temperatura de acordo com o cenário monitorado
TEMP_HIGH_ALARM = 8.0   # dispara acima/igual
TEMP_HIGH_CLEAR = 7.0   # normaliza abaixo/igual (histerese)

TEMP_LOW_ALARM  = -2.0  # dispara abaixo/igual
TEMP_LOW_CLEAR  = -1.0  # normaliza acima/igual (histerese)

# Debounce: condição precisa ocorrer por N leituras consecutivas
DEBOUNCE_N = 10

# ========================
# Config Telegram (via .env)
# ========================
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID")

TELEGRAM_ENABLED = bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)

if TELEGRAM_ENABLED:
    print("[Watchdog] Telegram habilitado — notificações ativas.")
else:
    print("[Watchdog] Telegram DESATIVADO — token ou chat_id ausente.")

def send_telegram(msg: str) -> None:
    """Envia mensagem via Telegram Bot (se TELEGRAM_ENABLED=True)."""
    if not TELEGRAM_ENABLED:
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": msg,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }

    # retry simples
    for attempt in range(3):
        try:
            r = requests.post(url, json=payload, timeout=10)
            r.raise_for_status()
            return
        except Exception as e:
            print(f"[Watchdog] ERRO Telegram ({attempt+1}/3): {e}")
            time.sleep(1 + attempt * 2)

# ========================
# Estado interno (anti-spam)
# ========================
comm_alarm: Dict[str, bool] = {}   # device -> está em alarme de comunicação?
high_alarm: Dict[str, bool] = {}   # device -> está em alarme temp alta?
low_alarm:  Dict[str, bool] = {}   # device -> está em alarme temp baixa?

high_cnt: Dict[str, int] = {}      # debounce contador
low_cnt:  Dict[str, int] = {}      # debounce contador

# ========================
# Query: última linha por device (ts_utc, temp_c, rssi)
# ========================
def fetch_latest_by_device() -> Dict[str, Tuple[datetime, Optional[float], Optional[int]]]:
    """
    Retorna dict:
      device -> (ts_utc com tz=UTC, temp_c, rssi)

    Usa a mesma estrutura do grafico.py (colunas: ts_utc, temp_c, rssi).
    """
    sql = f"""
        SELECT t.device, t.ts_utc, t.temp_c, t.rssi
        FROM {TABLE} t
        JOIN (
            SELECT device, MAX(ts_utc) AS max_ts
            FROM {TABLE}
            WHERE device IS NOT NULL
            GROUP BY device
        ) m
          ON t.device = m.device AND t.ts_utc = m.max_ts
        WHERE t.device IS NOT NULL
    """

    conn = get_conn()
    cur = conn.cursor()
    cur.execute(sql)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    out: Dict[str, Tuple[datetime, Optional[float], Optional[int]]] = {}

    for device, ts, temp_c, rssi in rows:
        if not device or not ts:
            continue
        ts_utc = ts.replace(tzinfo=TZ_UTC)  # vem naive do MySQL -> marcar como UTC

        # temp pode vir None ou decimal; rssi pode vir None/int
        try:
            temp_val = float(temp_c) if temp_c is not None else None
        except Exception:
            temp_val = None

        try:
            rssi_val = int(rssi) if rssi is not None else None
        except Exception:
            rssi_val = None

        out[str(device)] = (ts_utc, temp_val, rssi_val)

    return out

# ========================
# Mensagens
# ========================
def fmt_ts_local(ts_utc: datetime) -> str:
    return ts_utc.astimezone(TZ_LOCAL).strftime("%Y-%m-%d %H:%M:%S")

def msg_comm_alert(device: str, delta_min: int, ts_local: str, last_temp: Optional[float], last_rssi: Optional[int]) -> str:
    extra = ""
    if last_temp is not None:
        extra += f"\nÚltima temperatura recebida: *{last_temp:.1f}°C*"
    if last_rssi is not None:
        extra += f"\nÚltimo RSSI: `{last_rssi} dBm`"

    return (
        f"⚠️ *MQTT Telemetry Stack — Perda de Comunicação*\n\n"
        f"Dispositivo `{device}` sem enviar dados há *{delta_min} min*.\n"
        f"Última atualização: `{ts_local}` (UTC-3)"
        f"{extra}\n\n"
        f"⚡ Possíveis causas: falta de energia no local *ou* perda de internet/Wi-Fi.\n"
        f"ℹ️ Enquanto offline, os dados de telemetria podem ficar sem atualização."
    )

def msg_comm_ok(device: str, ts_local: str, temp: Optional[float], rssi: Optional[int]) -> str:
    extra = ""
    if temp is not None:
        extra += f"\nTemperatura atual: *{temp:.1f}°C*"
    if rssi is not None:
        extra += f"\nRSSI: `{rssi} dBm`"

    return (
        f"✅ *MQTT Telemetry Stack — Comunicação Restabelecida*\n\n"
        f"Dispositivo `{device}` voltou a enviar dados.\n"
        f"Última atualização: `{ts_local}` (UTC-3)"
        f"{extra}"
    )

def msg_temp_high(device: str, ts_local: str, temp: float) -> str:
    return (
        f"🔥 *MQTT Telemetry Stack — Temperatura ALTA*\n\n"
        f"Dispositivo `{device}`\n"
        f"Temperatura: *{temp:.1f}°C* (limite: *{TEMP_HIGH_ALARM:.1f}°C*)\n"
        f"Horário: `{ts_local}` (UTC-3)\n\n"
        f"📌 Verificar refrigeração/porta/energia."
    )

def msg_temp_high_ok(device: str, ts_local: str, temp: float) -> str:
    return (
        f"✅ *MQTT Telemetry Stack — Temperatura ALTA Normalizada*\n\n"
        f"Dispositivo `{device}`\n"
        f"Temperatura: *{temp:.1f}°C*\n"
        f"Horário: `{ts_local}` (UTC-3)"
    )

def msg_temp_low(device: str, ts_local: str, temp: float) -> str:
    return (
        f"🧊 *MQTT Telemetry Stack — Temperatura BAIXA/EXTREMA*\n\n"
        f"Dispositivo `{device}`\n"
        f"Temperatura: *{temp:.1f}°C* (limite: *{TEMP_LOW_ALARM:.1f}°C*)\n"
        f"Horário: `{ts_local}` (UTC-3)\n\n"
        f"📌 Verificar controle/termostato e operação do equipamento."
    )

def msg_temp_low_ok(device: str, ts_local: str, temp: float) -> str:
    return (
        f"✅ *MQTT Telemetry Stack — Temperatura BAIXA Normalizada*\n\n"
        f"Dispositivo `{device}`\n"
        f"Temperatura: *{temp:.1f}°C*\n"
        f"Horário: `{ts_local}` (UTC-3)"
    )

# ========================
# Loop principal
# ========================
def main_loop():
    print(
        f"[Watchdog] Monitorando {TABLE} | "
        f"Comunicação > {MAX_SEM_DADOS}s | "
        f"Temp alta >= {TEMP_HIGH_ALARM}°C | Temp baixa <= {TEMP_LOW_ALARM}°C"
    )

    while True:
        agora = datetime.now(TZ_UTC)

        try:
            latest = fetch_latest_by_device()

            if not latest:
                print("[Watchdog] Ainda não há devices na tabela...")
            else:
                for device, (ts_utc, temp_c, rssi) in latest.items():
                    ts_local_str = fmt_ts_local(ts_utc)
                    delta_sec = (agora - ts_utc).total_seconds()
                    delta_min = int(delta_sec // 60)

                    # ========================
                    # 1) Comunicação
                    # ========================
                    is_comm_alarm = comm_alarm.get(device, False)

                    if delta_sec > MAX_SEM_DADOS and not is_comm_alarm:
                        print(f"⚠ ALERTA COM: {device} sem dados há {delta_min} min | último {ts_local_str} (UTC-3)")
                        key = f"comm_on:{device}"
                        if can_notify(key):
                            send_telegram(msg_comm_alert(device, delta_min, ts_local_str, temp_c, rssi))
                            mark_notify(key)
                        comm_alarm[device] = True

                    elif delta_sec <= MAX_SEM_DADOS and is_comm_alarm:
                        print(f"✅ NORMALIZOU COM: {device} | último {ts_local_str} (UTC-3)")
                        key = f"comm_off:{device}"
                        if can_notify(key):
                            send_telegram(msg_comm_ok(device, ts_local_str, temp_c, rssi))
                            mark_notify(key)
                        comm_alarm[device] = False

                    # Se não tem temperatura válida, pula alarmes de setpoint
                    if temp_c is None:
                        continue

                    # ========================
                    # 2) Temperatura alta (com debounce + histerese)
                    # ========================
                    is_high_alarm = high_alarm.get(device, False)

                    if temp_c >= TEMP_HIGH_ALARM:
                        high_cnt[device] = high_cnt.get(device, 0) + 1
                    else:
                        high_cnt[device] = 0

                    if (not is_high_alarm) and (high_cnt.get(device, 0) >= DEBOUNCE_N):
                        print(f"🔥 ALARME TEMP ALTA: {device} {temp_c:.1f}°C | {ts_local_str}")
                        key = f"high_on:{device}"
                        if can_notify(key):
                            send_telegram(msg_temp_high(device, ts_local_str, temp_c))
                            mark_notify(key)
                        high_alarm[device] = True

                    elif is_high_alarm and (temp_c <= TEMP_HIGH_CLEAR):
                        print(f"✅ TEMP ALTA OK: {device} {temp_c:.1f}°C | {ts_local_str}")
                        key = f"high_off:{device}"
                        if can_notify(key):
                            send_telegram(msg_temp_high_ok(device, ts_local_str, temp_c))
                            mark_notify(key)
                        high_alarm[device] = False
                        high_cnt[device] = 0

                    # ========================
                    # 3) Temperatura baixa (com debounce + histerese)
                    # ========================
                    is_low_alarm = low_alarm.get(device, False)

                    if temp_c <= TEMP_LOW_ALARM:
                        low_cnt[device] = low_cnt.get(device, 0) + 1
                    else:
                        low_cnt[device] = 0

                    if (not is_low_alarm) and (low_cnt.get(device, 0) >= DEBOUNCE_N):
                        print(f"🧊 ALARME TEMP BAIXA: {device} {temp_c:.1f}°C | {ts_local_str}")
                        key = f"low_on:{device}"
                        if can_notify(key):
                            send_telegram(msg_temp_low(device, ts_local_str, temp_c))
                            mark_notify(key)
                        low_alarm[device] = True


                    elif is_low_alarm and (temp_c >= TEMP_LOW_CLEAR):
                        print(f"✅ TEMP BAIXA OK: {device} {temp_c:.1f}°C | {ts_local_str}")
                        key = f"low_off:{device}"
                        if can_notify(key):
                            send_telegram(msg_temp_low_ok(device, ts_local_str, temp_c))
                            mark_notify(key)
                        low_alarm[device] = False
                        low_cnt[device] = 0

        except Exception as e:
            print(f"[Watchdog ERRO] {e}")

        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main_loop()
