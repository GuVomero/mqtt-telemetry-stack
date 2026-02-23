# MQTT Telemetry Stack

Português | [English](README.en.md)

Plataforma completa de telemetria IoT para monitoramento de temperatura, com ingestão MQTT, persistência em MariaDB, dashboard web em tempo real e watchdog de alertas.

## Visão de produto

Este repositório demonstra uma solução ponta a ponta para observabilidade de dispositivos embarcados:

- Coleta contínua de dados via MQTT
- Persistência estruturada em banco relacional
- Visualização operacional (tabela, gráficos e exportação CSV)
- Alertas automáticos para perda de comunicação e desvios de temperatura

## Destaque de engenharia

O firmware foi desenvolvido como **base para testes e prototipação**, servindo como ponto de partida para evolução do produto.  
Ele **não está pronto para produção**, principalmente por lacunas de segurança de conexão (ex.: endurecimento de autenticação, criptografia de tráfego e controles de acesso).

Mesmo assim, já inclui mecanismos úteis de robustez operacional, como:

- reconexão automática Wi-Fi/MQTT
- fallback para portal de configuração quando há falhas consecutivas
- parâmetros persistidos em memória não volátil
- telemetria com metadados de diagnóstico (RSSI/IP)

## Arquitetura

- `firmware/`: firmware ESP32 responsável por aquisição e publicação MQTT
- `bridge_MQTT/`: consumidor MQTT que persiste dados no MariaDB
- `web_app/`: Flask + Dash para visualização e análise
- `watchdog/`: monitor com lógica de alarme e notificação Telegram
- `tools/`: utilitários de preparação de banco

Fluxo principal:

1. ESP32 publica payload JSON no broker MQTT
2. Bridge consome tópicos e grava em `leituras_telemetria`
3. Web app expõe painel, API e exportação CSV
4. Watchdog avalia saúde e envia alertas quando necessário

## Requisitos

- Python 3.10+
- MariaDB/MySQL
- Broker MQTT

## Setup rápido

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Depois, configure as variáveis no `.env` e execute:

```bash
python3 tools/create_db.py
```

## Execução

Em terminais separados:

```bash
./run_bridge_mqtt.sh
./run_web_app.sh
./run_watchdog.sh
```

Aplicação web padrão: `http://localhost:5001`

## Payload MQTT esperado

```json
{"device":"ESP32-01","temp_c":25.62,"rssi":-54,"ip":"192.168.3.181"}
```

Campos ausentes são aceitos e persistidos como `NULL`.

## Segurança operacional (público)

- Não versionar `.env`
- Rotacionar credenciais antes de qualquer publicação
- Evitar dados sensíveis no campo `raw`

## Licença

MIT. Veja `LICENSE`.
