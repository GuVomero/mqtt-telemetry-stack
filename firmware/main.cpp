#include <Arduino.h>
#include <WiFi.h>
#include <WebServer.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <Wire.h>

// --- LCD hd44780 (autodetecta PCF8574 / endereço) ---
#include <hd44780.h>
#include <hd44780ioClass/hd44780_I2Cexp.h>

// ------------------ CONFIGURAÇÕES ------------------
#define ONE_WIRE_BUS 4  // GPIO do DS18B20

// DS18B20
OneWire oneWire(ONE_WIRE_BUS);
DallasTemperature sensors(&oneWire);

// LCD (hd44780 + I2Cexp) - SDA=26, SCL=25
hd44780_I2Cexp lcd;  // auto-detecta backpack e endereço
const int LCD_COLS = 16;
const int LCD_ROWS = 2;

// Configuração persistente
Preferences prefs;

struct Config {
    String ssid;
    String pass;
    String mqttHost;
    uint16_t mqttPort = 1883;
    String mqttTopic = "esp32/temperatura";
    String mqttUser;
    String mqttPass;
    uint32_t intervalSec = 30;
} cfg;

// WiFi/MQTT/Web
WebServer server(80);
WiFiClient espClient;
PubSubClient mqttClient(espClient);

// Estado
unsigned long lastPublish = 0;
unsigned long lastLcd = 0;
bool inPortal = false;

// ---- AP auto-exit ----
unsigned long apStartTime = 0;
unsigned long lastApCheck = 0;
const uint32_t AP_MAX_DURATION_MS = 300000;   // 5 min no AP antes de tentar sair
const uint32_t AP_RETRY_INTERVAL_MS = 60000;  // checar a cada 60s se a rede voltou

// ---- MQTT failover ----
const uint8_t MQTT_MAX_FAILS = 5;
uint8_t mqttFailCount = 0;

// ------------------ PROTÓTIPOS ------------------
void loadConfig();
void saveConfig();
void startConfigPortal();
bool hasInternet();
bool connectWiFiStation(uint32_t timeoutMs = 20000);
void setupWebServer();
String htmlIndex();
String htmlConfig();
void handleSave();
void ensureMqttConnected();
void publishTemperature();
String chipId();
void lcdShowStatus();

// =====================================================
// SETUP
// =====================================================
void setup() {
    Serial.begin(115200);
    delay(100);

    // Inicializa I2C nos pinos 26 (SDA) e 25 (SCL) e define clock mais estável
    Wire.begin(26, 25);
    Wire.setClock(100000);  // 100 kHz

    // Inicializa LCD (auto-detecta endereço/mapeamento)
    int lcdStatus = lcd.begin(LCD_COLS, LCD_ROWS);
    if (lcdStatus) {
        // Em caso de erro, imprime no serial (ex.: -1 se não achou I2C)
        Serial.printf("LCD init error = %d\n", lcdStatus);
    }

    lcd.setBacklight(255);
    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print("Inicializando...");
    delay(800);

    sensors.begin();
    prefs.begin("app", false);
    loadConfig();

    WiFi.mode(WIFI_STA);

    if (!cfg.ssid.length() || !connectWiFiStation() || !hasInternet()) {
        startConfigPortal();
    } else {
        setupWebServer();
    }

    mqttClient.setServer(cfg.mqttHost.c_str(), cfg.mqttPort);

    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print("WiFi: ");
    if (WiFi.status() == WL_CONNECTED) {
        lcd.print("OK");
    } else {
        lcd.print("Falhou");
    }
    lcd.setCursor(0, 1);
    lcd.print("MQTT: aguardando");
}

// =====================================================
// LOOP
// =====================================================
void loop() {
    server.handleClient();
    unsigned long now = millis();

    // Atualização do LCD a cada 1s
    if (now - lastLcd >= 1000) {
        lastLcd = now;
        lcdShowStatus();
    }

    // Se está em AP, periodicamente tenta voltar ao modo STA (WiFi normal)
    if (inPortal) {
        unsigned long nowMs = millis();
        bool timeoutAtingido = (nowMs - apStartTime >= AP_MAX_DURATION_MS);
        bool horaDeTentar = (nowMs - lastApCheck >= AP_RETRY_INTERVAL_MS);

        if (timeoutAtingido || horaDeTentar) {
            lastApCheck = nowMs;
            Serial.println("AP ativo: testando retorno ao WiFi STA...");

            // Feedback no LCD
            lcd.clear();
            lcd.setCursor(0, 0);
            lcd.print("Testando WiFi...");
            lcd.setCursor(0, 1);
            lcd.print("Saindo do AP");

            // Tenta STA
            inPortal = false;  // libera o caminho do fluxo normal
            WiFi.mode(WIFI_STA);

            if (connectWiFiStation(10000)) {  // tenta por 10s
                Serial.println("WiFi reconectado. Voltando ao modo normal.");
                lcd.clear();
                lcd.setCursor(0, 0);
                lcd.print("WiFi reconectado");
                lcd.setCursor(0, 1);
                lcd.print("Voltando...");

                setupWebServer();  // volta ao servidor normal
                mqttFailCount = 0; // zera contagem de falhas MQTT
                // (o ensureMqttConnected() no loop retoma o MQTT)
            } else {
                Serial.println("Falha ao reconectar. Mantendo AP.");
                // Volta para AP e segue aguardando
                startConfigPortal();
            }
        }
    }

    if (!inPortal && WiFi.status() == WL_CONNECTED) {
        ensureMqttConnected();
        mqttClient.loop();

        if (now - lastPublish >= cfg.intervalSec * 1000UL) {
            lastPublish = now;
            publishTemperature();
        }
    }
}

// =====================================================
// FUNÇÕES DE SUPORTE
// =====================================================

void loadConfig() {
    cfg.ssid       = prefs.getString("ssid", "");
    cfg.pass       = prefs.getString("pass", "");
    cfg.mqttHost   = prefs.getString("mhost", "");
    cfg.mqttPort   = prefs.getUShort("mport", 1883);
    cfg.mqttTopic  = prefs.getString("mtopic", "esp32/temperatura");
    cfg.mqttUser   = prefs.getString("muser", "");
    cfg.mqttPass   = prefs.getString("mpass", "");
    cfg.intervalSec = prefs.getUInt("interval", 30);
}

void saveConfig() {
    prefs.putString("ssid",   cfg.ssid);
    prefs.putString("pass",   cfg.pass);
    prefs.putString("mhost",  cfg.mqttHost);
    prefs.putUShort("mport",  cfg.mqttPort);
    prefs.putString("mtopic", cfg.mqttTopic);
    prefs.putString("muser",  cfg.mqttUser);
    prefs.putString("mpass",  cfg.mqttPass);
    prefs.putUInt("interval", cfg.intervalSec);
}

bool hasInternet() {
    WiFiClient client;
    return client.connect("8.8.8.8", 53);  // Tenta conexão ao DNS do Google
}

bool connectWiFiStation(uint32_t timeoutMs) {
    if (!cfg.ssid.length()) return false;

    Serial.printf("Conectando em SSID: %s\n", cfg.ssid.c_str());
    WiFi.begin(cfg.ssid.c_str(), cfg.pass.c_str());

    uint32_t start = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - start) < timeoutMs) {
        delay(200);
        Serial.print(".");
    }
    Serial.println();

    if (WiFi.status() == WL_CONNECTED) {
        Serial.print("WiFi OK. IP: ");
        Serial.println(WiFi.localIP());
        return true;
    }

    Serial.println("Falha ao conectar WiFi.");
    return false;
}

void startConfigPortal() {
    inPortal = true;
    apStartTime = millis();
    lastApCheck = millis();

    String apSsid = "ESP32-Setup-" + chipId();
    WiFi.mode(WIFI_AP);
    WiFi.softAP(apSsid.c_str());

    Serial.printf(
        "Portal de configuração em AP: %s | IP: %s\n",
        apSsid.c_str(),
        WiFi.softAPIP().toString().c_str()
    );

    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print("Modo Config (AP)");
    lcd.setCursor(0, 1);
    lcd.print(WiFi.softAPIP());

    setupWebServer();
}

void setupWebServer() {
    server.on("/", HTTP_GET, []() {
        server.send(200, "text/html; charset=utf-8", htmlIndex());
    });

    server.on("/status", HTTP_GET, []() {
        sensors.requestTemperatures();
        float t = sensors.getTempCByIndex(0);

        String json = "{";

        // WiFi
        json += "\"wifi\":{";
        json += "\"connected\":" + String(WiFi.status() == WL_CONNECTED ? "true" : "false");
        json += ",\"ip\":\"" +
                (WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString()
                                               : WiFi.softAPIP().toString()) +
                "\"";
        json += "},";

        // MQTT
        json += "\"mqtt\":{";
        json += "\"connected\":" + String(mqttClient.connected() ? "true" : "false");
        json += "},";

        // Temperatura
        json += "\"temperature_c\":";
        if (t == DEVICE_DISCONNECTED_C) {
            json += "null";
        } else {
            json += String(t, 2);
        }

        json += "}";

        server.send(200, "application/json; charset=utf-8", json);
    });

    server.on("/config", HTTP_GET, []() {
        server.send(200, "text/html; charset=utf-8", htmlConfig());
    });

    server.on("/save", HTTP_POST, handleSave);

    server.on("/scan", HTTP_GET, []() {
        int n = WiFi.scanNetworks();
        String out = "[";

        for (int i = 0; i < n; i++) {
            if (i) out += ",";
            out += "{";
            out += "\"ssid\":\"" + WiFi.SSID(i) + "\"";
            out += ",\"rssi\":" + String(WiFi.RSSI(i));
            out += ",\"enc\":" + String(WiFi.encryptionType(i));
            out += "}";
        }

        out += "]";
        server.send(200, "application/json; charset=utf-8", out);
    });

    server.on("/reboot", HTTP_POST, []() {
        server.send(200, "text/plain; charset=utf-8", "Reiniciando...");
        delay(300);
        ESP.restart();
    });

    server.begin();
}

void handleSave() {
    if (server.hasArg("ssid"))   cfg.ssid       = server.arg("ssid");
    if (server.hasArg("pass"))   cfg.pass       = server.arg("pass");
    if (server.hasArg("mhost"))  cfg.mqttHost   = server.arg("mhost");
    if (server.hasArg("mport"))  cfg.mqttPort   = (uint16_t)server.arg("mport").toInt();
    if (server.hasArg("mtopic")) cfg.mqttTopic  = server.arg("mtopic");
    if (server.hasArg("muser"))  cfg.mqttUser   = server.arg("muser");
    if (server.hasArg("mpass"))  cfg.mqttPass   = server.arg("mpass");

    if (server.hasArg("interval")) {
        uint32_t v = (uint32_t)server.arg("interval").toInt();
        cfg.intervalSec = (v == 0) ? 30 : v;
    }

    saveConfig();

    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print("Config salva!");
    lcd.setCursor(0, 1);
    lcd.print("Reiniciando...");

    String resp = "<html><body><h3>Configurações salvas.</h3>";
    if (inPortal) {
        resp += "<p>Reiniciando em 1s...</p>";
    } else {
        resp += "<p>Tentando reconectar WiFi/MQTT...</p>";
    }
    resp += "<script>setTimeout(()=>{fetch('/reboot',{method:'POST'});},800);</script>";
    resp += "</body></html>";

    server.send(200, "text/html; charset=utf-8", resp);
}

void ensureMqttConnected() {
    if (mqttClient.connected()) return;

    mqttClient.setServer(cfg.mqttHost.c_str(), cfg.mqttPort);

    String clientId = "ESP32-" + chipId();
    static unsigned long lastTry = 0;

    if (millis() - lastTry < 3000) return;  // tenta a cada ~3s
    lastTry = millis();

    Serial.printf(
        "Conectando ao MQTT %s:%u ...\n",
        cfg.mqttHost.c_str(),
        cfg.mqttPort
    );

    bool ok;
    if (cfg.mqttUser.length()) {
        ok = mqttClient.connect(
            clientId.c_str(),
            cfg.mqttUser.c_str(),
            cfg.mqttPass.c_str()
        );
    } else {
        ok = mqttClient.connect(clientId.c_str());
    }

    if (ok) {
        Serial.println("MQTT conectado.");
        mqttFailCount = 0;  // zera na primeira conexão bem-sucedida
    } else {
        mqttFailCount++;
        Serial.printf(
            "Falha no MQTT. Tentativas consecutivas: %u/%u\n",
            mqttFailCount,
            MQTT_MAX_FAILS
        );

        if (mqttFailCount > MQTT_MAX_FAILS) {
            Serial.println("Excedeu o limite de falhas MQTT. Entrando em modo AP para reconfiguração...");

            // Feedback no LCD
            lcd.clear();
            lcd.setCursor(0, 0);
            lcd.print("MQTT falhou >5x");
            lcd.setCursor(0, 1);
            lcd.print("Abrindo AP...");

            startConfigPortal();  // troca para WiFi AP e sobe o webserver
            // Nota: startConfigPortal() define inPortal = true; o loop não chamará mais MQTT.
            return;
        }
    }
}

void publishTemperature() {
    sensors.requestTemperatures();
    float t = sensors.getTempCByIndex(0);

    if (t == DEVICE_DISCONNECTED_C) {
        Serial.println("DS18B20 desconectado.");
        return;
    }

    String payload = "{";
    payload += "\"device\":\"ESP32-" + chipId() + "\"";
    payload += ",\"temp_c\":" + String(t, 2);

    if (WiFi.status() == WL_CONNECTED) {
        payload += ",\"rssi\":" + String(WiFi.RSSI());
        payload += ",\"ip\":\"" + WiFi.localIP().toString() + "\"";
    }

    payload += "}";

    if (mqttClient.connected()) {
        bool sent = mqttClient.publish(
            cfg.mqttTopic.c_str(),
            payload.c_str(),
            true
        );
        Serial.printf(
            "Publicando em %s: %s (%s)\n",
            cfg.mqttTopic.c_str(),
            payload.c_str(),
            sent ? "OK" : "ERRO"
        );
    } else {
        Serial.println("MQTT não conectado. Pulando publish.");
    }
}

String chipId() {
    uint64_t mac = ESP.getEfuseMac();
    char buf[13];
    snprintf(
        buf,
        sizeof(buf),
        "%04X%08X",
        (uint16_t)(mac >> 32),
        (uint32_t)mac
    );
    return String(buf);
}

String htmlIndex() {
    String s;

    s += "<!doctype html><html><head>";
    s += "<meta charset='utf-8'>";
    s += "<meta name='viewport' content='width=device-width,initial-scale=1'>";
    s += "<title>ESP32 DS18B20</title>";
    s += "<style>";
    s += "body{font-family:Arial;margin:20px;}";
    s += "input,button{padding:8px;margin:4px 0}";
    s += "</style>";
    s += "</head><body>";

    s += "<h2>ESP32 DS18B20</h2>";
    s += "<p><a href='/config'>Configurar WiFi/MQTT</a></p>";
    s += "<pre id='st'>Carregando status...</pre>";

    s += "<script>";
    s += "async function r(){";
    s += "let x=await fetch('/status');";
    s += "let j=await x.json();";
    s += "document.getElementById('st').textContent=";
    s += "JSON.stringify(j,null,2);";
    s += "}";
    s += "r();";
    s += "setInterval(r,3000);";
    s += "</script>";

    s += "</body></html>";
    return s;
}

String htmlConfig() {
    String s;

    s += "<!doctype html><html><head>";
    s += "<meta charset='utf-8'>";
    s += "<meta name='viewport' content='width=device-width,initial-scale=1'>";
    s += "<title>Config ESP32</title>";
    s += "<style>";
    s += "body{font-family:Arial;margin:20px;max-width:600px}";
    s += "label{display:block;margin-top:10px}";
    s += "</style>";
    s += "</head><body>";

    s += "<h2>Configuração WiFi e MQTT</h2>";
    s += "<form method='POST' action='/save'>";

    s += "<label>SSID WiFi ";
    s += "<input name='ssid' value='" + cfg.ssid + "'>";
    s += "</label>";

    s += "<label>Senha WiFi ";
    s += "<input name='pass' type='password' value='" + cfg.pass + "'>";
    s += "</label>";

    s += "<hr>";

    s += "<label>MQTT Host ";
    s += "<input name='mhost' value='" + cfg.mqttHost + "'>";
    s += "</label>";

    s += "<label>MQTT Porta ";
    s += "<input name='mport' type='number' value='" + String(cfg.mqttPort) + "'>";
    s += "</label>";

    s += "<label>MQTT Tópico ";
    s += "<input name='mtopic' value='" + cfg.mqttTopic + "'>";
    s += "</label>";

    s += "<label>MQTT Usuário ";
    s += "<input name='muser' value='" + cfg.mqttUser + "'>";
    s += "</label>";

    s += "<label>MQTT Senha ";
    s += "<input name='mpass' type='password' value='" + cfg.mqttPass + "'>";
    s += "</label>";

    s += "<label>Intervalo de publicação (s) ";
    s += "<input name='interval' type='number' min='5' value='" + String(cfg.intervalSec) + "'>";
    s += "</label>";

    s += "<button type='submit'>Salvar e Reiniciar</button>";
    s += "</form>";

    s += "<p><a href='/'>Voltar</a> | <a href='/scan'>Scan WiFi</a></p>";

    s += "</body></html>";
    return s;
}

void lcdShowStatus() {
    String line1, line2;

    if (WiFi.status() == WL_CONNECTED) {
        line1 = "WiFi:OK " + String(WiFi.RSSI()) + "dBm";
    } else {
        line1 = "WiFi:--";
    }

    line2 = "MQTT:";
    line2 += mqttClient.connected() ? "OK " : "-- ";

    sensors.requestTemperatures();
    float t = sensors.getTempCByIndex(0);

    if (t != DEVICE_DISCONNECTED_C) {
        line2 += "T=" + String(t, 1);
    } else {
        line2 += "T=--";
    }

    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print(line1);
    lcd.setCursor(0, 1);
    lcd.print(line2);
}
