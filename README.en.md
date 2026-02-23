# MQTT Telemetry Stack

[Português](README.md) | English

Complete IoT telemetry platform for temperature monitoring, featuring MQTT ingestion, MariaDB persistence, a real-time web dashboard, and an alert watchdog.

## Product overview

This repository demonstrates an end-to-end observability solution for embedded devices:

- Continuous data collection over MQTT
- Structured persistence in a relational database
- Operational visualization (table, charts, and CSV export)
- Automatic alerts for communication loss and temperature deviations

## Problem it solves

In distributed industrial environments, the lack of a structured telemetry architecture may lead to:

- Lack of historical data traceability
- Difficulty with remote diagnostics
- No proactive alerting
- Dependence on manual monitoring
- Low scalability for onboarding new devices

This project presents a modular and decoupled architecture designed to address these gaps through a complete ingestion, persistence, visualization, and active monitoring pipeline.

## Technology stack

- ESP32 (C++ / Arduino Framework)
- MQTT (publish/subscribe model)
- Python 3.10+
- Flask (API and web backend)
- Dash / Plotly (interactive dashboard)
- MariaDB (relational persistence)
- Telegram Bot API (notifications)

## Potential use cases

This architecture can be applied to:

- Utilities monitoring (water, energy, temperature)
- Building or school telemetry
- Remote equipment supervision
- Industrial environmental monitoring
- IIoT projects with multiple distributed devices

The structure is designed to support easy adaptation to different sensors and industrial scenarios.

## Architecture decisions

- Separation between ingestion (bridge), visualization (web_app), and monitoring (watchdog)
- Relational persistence to simplify auditing and historical analysis
- Environment variables to decouple credentials
- Modular structure to scale by adding new publishers/consumers

The goal was to keep low coupling between layers and allow incremental system evolution.

## Data flow

```text
ESP32 -> MQTT Broker -> Python Bridge -> MariaDB
                                       |
                                       v
                                   Flask/Dash
                                       |
                                       v
                                    Watchdog
                                       |
                                       v
                                    Telegram
```

## Engineering highlight

The firmware is designed as a **testing and prototyping baseline**, serving as a starting point for product evolution.  
It is **not production-ready**, mainly due to connection security gaps (for example: stronger authentication, traffic encryption, and access controls).

Even so, it already includes useful operational robustness mechanisms, such as:

- automatic Wi-Fi/MQTT reconnection
- fallback to configuration portal after consecutive failures
- non-volatile parameter persistence
- telemetry metadata for diagnostics (RSSI/IP)

## Architecture

- `firmware/`: ESP32 firmware for acquisition and MQTT publishing
- `bridge_MQTT/`: MQTT consumer that persists data into MariaDB
- `web_app/`: Flask + Dash for visualization and analysis
- `watchdog/`: monitor with alarm logic and Telegram notifications
- `tools/`: database setup utilities

Main flow:

1. ESP32 publishes JSON payloads to the MQTT broker
2. Bridge consumes topics and writes into `leituras_telemetria`
3. Web app exposes dashboard, API, and CSV export
4. Watchdog evaluates health and sends alerts when needed

## Requirements

- Python 3.10+
- MariaDB/MySQL
- MQTT broker

## Quick setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Then configure `.env` and run:

```bash
python3 tools/create_db.py
```

## Run

In separate terminals:

```bash
./run_bridge_mqtt.sh
./run_web_app.sh
./run_watchdog.sh
```

Default web app URL: `http://localhost:5001`

## Expected MQTT payload

```json
{"device":"ESP32-01","temp_c":25.62,"rssi":-54,"ip":"192.168.3.181"}
```

Missing fields are accepted and stored as `NULL`.

## Public repo security notes

- Do not commit `.env`
- Rotate credentials before publishing
- Avoid sensitive data in the `raw` field

## License

MIT. See `LICENSE`.
