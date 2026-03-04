# MQTT Telemetry Stack

Português | [English](README.en.md)

Plataforma completa de telemetria IoT para monitoramento de temperatura, com ingestão MQTT, persistência em MariaDB, dashboard web em tempo real e watchdog de alertas.

## Visão de produto

Este repositório demonstra uma solução ponta a ponta para observabilidade de dispositivos embarcados:

- Coleta contínua de dados via MQTT
- Persistência estruturada em banco relacional
- Visualização operacional (tabela, gráficos e exportação CSV)
- Alertas automáticos para perda de comunicação e desvios de temperatura

## Problema que resolve

Em ambientes industriais distribuídos, a ausência de uma arquitetura estruturada de telemetria pode resultar em:

- Falta de rastreabilidade histórica dos dados
- Dificuldade de diagnóstico remoto
- Ausência de alertas proativos
- Dependência de monitoramento manual
- Baixa escalabilidade para novos dispositivos

Este projeto demonstra uma arquitetura modular e desacoplada capaz de resolver essas lacunas por meio de uma pipeline completa de ingestão, persistência, visualização e monitoramento ativo.

## Stack tecnológica

- ESP32 (C++ / Arduino Framework)
- MQTT (modelo publish/subscribe)
- Python 3.10+
- Flask (API e backend web)
- Dash / Plotly (dashboard interativo)
- MariaDB (persistência relacional)
- Telegram Bot API (notificações)

## Casos de uso potenciais

A arquitetura pode ser aplicada em:

- Monitoramento de utilidades (água, energia, temperatura)
- Telemetria predial ou escolar
- Supervisão de equipamentos remotos
- Monitoramento ambiental industrial
- Projetos de IIoT com múltiplos dispositivos distribuídos

A estrutura foi pensada para permitir fácil adaptação a diferentes tipos de sensores e cenários industriais.

## Decisões de arquitetura

- Separação entre ingestão (bridge), visualização (web_app) e monitoramento (watchdog)
- Persistência relacional para facilitar auditoria e análise histórica
- Uso de variáveis de ambiente para desacoplamento de credenciais
- Estrutura modular para permitir escalabilidade por adição de novos publishers/consumidores

O objetivo foi manter baixo acoplamento entre camadas e permitir evolução incremental do sistema.

## Diagrama de arquitetura

![Diagrama de arquitetura](arch_diagram.png)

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
