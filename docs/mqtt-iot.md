# JARVIS MQTT and IoT setup

This guide connects JARVIS to devices through an existing MQTT broker. JARVIS is an MQTT client; it does not install, host or expose a broker. A common home setup is a Mosquitto broker on the same private network or a Home Assistant installation with an MQTT broker add-on.

## Configure it in the JARVIS interface

Open the existing holographic system workspace and select **IOT** (also available as the **IOT ECOSYSTEM** card on the overview screen). The page contains both the MQTT broker form and the Home Assistant connection form. Enter the broker host, port, TLS option and optional username/password; add each device with an alias, type, state topic and, for a supported actuator, its fixed command topic and ON/OFF payloads. Select **SAVE CONFIGURATION**, then **TEST BROKER CONNECTION**. The test opens and closes a broker session without publishing a device command. Home Assistant has separate URL/token fields and a separate API connection test which does not invoke any device service.

After the Home Assistant API test succeeds, select **DISCOVER DEVICES**. JARVIS reads the Home Assistant states endpoint and lists up to 500 supported entities with their friendly name, entity ID, domain and current state. Discovery is read-only and includes lights, switches, climate, fans, media players, sensors and binary sensors. Locks, alarms, covers, garage doors and other unsupported domains are excluded. Selecting an entry shows its details and lets you create a persistent proactive alert: state equals/differs for supported entities, or above/below numeric thresholds for sensor entities. The same panel lists and removes existing alerts. Alerts only notify JARVIS; they never call a Home Assistant service. The MQTT device registry also has a matching proactive-alert panel: imported aliases can be watched for state equals/differs, while numeric above/below conditions are restricted to read-only sensor aliases. The assistant can also use the read-only `home_assistant` action `discover` to identify entities, then `get` or an allow-listed `call` with the returned entity ID. This native Home Assistant list is separate from the MQTT topic registry: Home Assistant entity IDs are not MQTT topics and are not silently converted into MQTT devices.

Passwords and Home Assistant tokens are saved in the operating-system credential vault (Windows Credential Manager, macOS Keychain or Linux Secret Service). They are not written to the local config/iot_settings.json file or repository. Leave a password/token field blank to keep the previously saved secret. Environment variables remain supported as an override for existing installations.

## 1. Prepare a broker account

Create a dedicated MQTT user for JARVIS and, separately, a device user for each device group where practical. Limit broker ACLs to the exact topics used by that device. Do not give a demonstration ESP32 or Raspberry Pi the broker administrator account. Keep the broker password out of source control.

For a broker outside the local network, enable TLS with a valid server certificate. JARVIS enables TLS by default and validates the certificate. Plaintext MQTT is accepted only for localhost, .local names or private/local IP addresses.

## 2. Configure JARVIS

Set the broker host and fixed device registry in the environment of the JARVIS process. On Windows PowerShell, an example is:

~~~~powershell
[Environment]::SetEnvironmentVariable("JARVIS_MQTT_HOST", "192.168.1.20", "User")
[Environment]::SetEnvironmentVariable("JARVIS_MQTT_PORT", "1883", "User")
[Environment]::SetEnvironmentVariable("JARVIS_MQTT_TLS", "false", "User")
[Environment]::SetEnvironmentVariable("JARVIS_MQTT_USERNAME", "jarvis-client", "User")
[Environment]::SetEnvironmentVariable("JARVIS_MQTT_PASSWORD", "USE_A_UNIQUE_LONG_PASSWORD", "User")
[Environment]::SetEnvironmentVariable(
  "JARVIS_MQTT_DEVICES_JSON",
  '{"desk_lamp":{"name":"Desk lamp","kind":"light","state_topic":"jarvis/desk/lamp/state","command_topic":"jarvis/desk/lamp/set","payload_on":"ON","payload_off":"OFF"},"office_temperature":{"name":"Office temperature","kind":"sensor","state_topic":"jarvis/office/temperature"}}',
  "User"
)
~~~~

Use JARVIS_MQTT_TLS=true and port 8883 (or the port provided by your broker) for a TLS-enabled broker. If the broker uses a private CA, set JARVIS_MQTT_TLS_CA to the CA certificate file path. Restart JARVIS after changing environment variables.

The MQTT dependency is installed by the normal JARVIS setup (paho-mqtt in requirements.txt). No extra Python package is needed when the standard setup has already completed.

## Automatic MQTT discovery and ESPHome

When the broker is configured, select **DISCOVER MQTT DEVICES** in the MQTT card. JARVIS subscribes read-only to the two standard Home Assistant MQTT Discovery config topic shapes under `homeassistant/...` and reads retained config messages. It currently proposes only `light`, `switch`, `fan`, `sensor` and `binary_sensor` components. Locks, alarms, covers, gates, buttons and arbitrary components are ignored. Invalid, wildcard or malformed state/command topics are discarded.

Discovery produces **suggestions only**. Select a candidate and click **LOAD SELECTED** to review its alias, name, topics, command payloads and expected state values. Then explicitly click **ADD DEVICE TO REGISTRY** and **SAVE CONFIGURATION**. No discovered config is imported or controlled automatically. State topics are required; sensor and binary-sensor suggestions are read-only.

This supports ESP32, Raspberry Pi and ESPHome devices that publish Home Assistant MQTT Discovery config messages. ESPHome devices using the native Home Assistant ESPHome integration are discovered through the separate **DISCOVER DEVICES** button in the Home Assistant card; they do not need a second native ESPHome protocol client in JARVIS. Devices configured for MQTT must publish a retained discovery config in addition to their state messages if you want them to appear in the MQTT discovery list.

## 3. Use the MQTT tool

Each controllable entry must declare a kind: light, switch, fan or demo. Sensor entries are read-only. Safety-sensitive kinds such as locks, alarms, covers, garage doors and security panels are rejected.

The JARVIS tool is named mqtt_control:

- status: show whether the broker and registry are configured.
- health: perform a read-only broker, subscription and registered-device state diagnostic. It never publishes a command. A retained state is labeled as the broker's last known snapshot; it does not prove the device is online now.
- list: list aliases, names and whether each device is readable or controllable.
- discover: read Home Assistant MQTT Discovery config topics as untrusted import suggestions; no devices are added automatically.
- get: subscribe briefly to the selected device's state topic and return its latest retained/live value.
- command: send turn_on or turn_off to the selected alias.

A command uses the topic and payload from the local registry. The model cannot provide a topic or custom payload. MQTT commands are QoS 1 and are not retained. Before publishing, JARVIS subscribes to the registered state topic; after the broker acknowledges the command, JARVIS waits for a fresh state message matching the configured expected ON/OFF state. The **EXPECTED ON STATE** and **EXPECTED OFF STATE** values may differ from the command payloads. Only matching feedback produces `status=done`; a broker-accepted command without matching feedback produces `status=unverified` and must not be described as successful. Every command is classed as physical-device control and requires HUD confirmation. MQTT state and discovery config returned by the broker are treated as untrusted external data.

A state topic should publish a retained state value so that a short-lived JARVIS read can retrieve it immediately. Sensor-only entries omit command_topic and cannot be controlled.

## 4. ESP32 example: low-voltage LED only

Install the Arduino libraries PubSubClient and the ESP32 board package. This example controls the ESP32 built-in LED only. It is not a mains relay, lock, heater, garage door or alarm controller.

Set the Wi-Fi and MQTT host/user/password for your own network. The example assumes the local broker above uses plaintext on the private LAN; use a TLS-capable MQTT client/configuration for remote or untrusted networks.

~~~~cpp
#include <WiFi.h>
#include <PubSubClient.h>

const char* WIFI_SSID = "YOUR_WIFI";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char* MQTT_HOST = "192.168.1.20";
const int MQTT_PORT = 1883;
const char* MQTT_USER = "esp32-desk-lamp";
const char* MQTT_PASSWORD = "A_SEPARATE_DEVICE_PASSWORD";

const char* COMMAND_TOPIC = "jarvis/desk/lamp/set";
const char* STATE_TOPIC = "jarvis/desk/lamp/state";

WiFiClient network;
PubSubClient mqtt(network);
const int LED_PIN = LED_BUILTIN;

void publishState(const char* value) {
  mqtt.publish(STATE_TOPIC, value, true); // retained state for JARVIS reads
}

void publishDiscovery() {
  const char* config = R"json({
    "name": "Desk lamp",
    "unique_id": "jarvis_esp32_desk_lamp",
    "state_topic": "jarvis/desk/lamp/state",
    "command_topic": "jarvis/desk/lamp/set",
    "payload_on": "ON",
    "payload_off": "OFF",
    "state_on": "ON",
    "state_off": "OFF",
    "device": {
      "identifiers": ["jarvis_esp32_desk_lamp"],
      "name": "ESP32 Desk",
      "model": "Low-voltage LED demo",
      "manufacturer": "DIY"
    }
  })json";
  mqtt.publish("homeassistant/light/jarvis_esp32_desk_lamp/config",
               config, true); // retained Home Assistant MQTT discovery config
}

void onMessage(char* topic, byte* payload, unsigned int length) {
  if (String(topic) != COMMAND_TOPIC || length > 8) return;

  String command;
  for (unsigned int i = 0; i < length; ++i) command += char(payload[i]);

  if (command == "ON") {
    digitalWrite(LED_PIN, HIGH);
    publishState("ON");
  } else if (command == "OFF") {
    digitalWrite(LED_PIN, LOW);
    publishState("OFF");
  }
}

void connectMqtt() {
  while (!mqtt.connected()) {
    String clientId = "jarvis-demo-" + String((uint32_t)ESP.getEfuseMac(), HEX);
    if (mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASSWORD)) {
      mqtt.subscribe(COMMAND_TOPIC, 1);
      publishDiscovery();
      publishState(digitalRead(LED_PIN) ? "ON" : "OFF");
    } else {
      delay(3000);
    }
  }
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) delay(500);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMessage);
}

void loop() {
  if (!mqtt.connected()) connectMqtt();
  mqtt.loop();
}
~~~~

The sketch publishes a retained Home Assistant MQTT Discovery config. Use **DISCOVER MQTT DEVICES**, load the ESP32 suggestion, review the fields, add it to the registry and save. JARVIS can then request ON/OFF with HUD confirmation and waits for the ESP32's matching state feedback before reporting success.

## 5. Raspberry Pi example: publish a sensor value

For a Raspberry Pi running Python, install the Paho client in the device's own environment. The Pi can publish sensor values to a state-only JARVIS alias:

~~~~python
import json
import os
import time
import paho.mqtt.client as mqtt

host = os.environ["MQTT_HOST"]
username = os.environ["MQTT_USERNAME"]
password = os.environ["MQTT_PASSWORD"]

client = mqtt.Client(
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    client_id="jarvis-office-sensor",
)
client.username_pw_set(username, password)
client.connect(host, 1883, keepalive=30)
client.loop_start()

discovery = {
    "name": "Office temperature",
    "unique_id": "raspberry_pi_office_temperature",
    "state_topic": "jarvis/office/temperature",
    "device_class": "temperature",
    "unit_of_measurement": "°C",
    "device": {
        "identifiers": ["raspberry_pi_office"],
        "name": "Raspberry Pi office sensor",
        "model": "Raspberry Pi",
        "manufacturer": "DIY",
    },
}
client.publish(
    "homeassistant/sensor/raspberry_pi_office_temperature/config",
    json.dumps(discovery),
    qos=1,
    retain=True,
)

try:
    while True:
        # Replace this placeholder with a value from your actual sensor.
        temperature_c = 21.5
        client.publish(
            "jarvis/office/temperature",
            f"{temperature_c:.1f}",
            qos=1,
            retain=True,
        )
        time.sleep(30)
finally:
    client.loop_stop()
    client.disconnect()
~~~~

For TLS brokers, configure the client with certificate validation and use the TLS listener port. Never disable certificate verification to work around a certificate problem.

## Safety boundaries

- Use dedicated credentials and broker ACLs scoped to the JARVIS device namespace.
- Never point the example LED sketch at a mains-powered relay or safety-critical load.
- JARVIS only reads and controls aliases explicitly imported into the local registry. A device without a command topic is read-only; controllable devices must explicitly declare the allowed kind.
- Commands are limited to configured on/off payloads; arbitrary publish, topic wildcards, retained commands, toggle, firmware update and broker administration are unsupported. Discovery subscriptions are fixed, read-only Home Assistant config filters; discovered topics are validated and require explicit user import.
- Do not expose an MQTT broker directly to the public internet. Prefer a VPN or a properly secured TLS endpoint.
- A broker acknowledgement does not prove the physical device completed the action. JARVIS subscribes to the configured state topic before sending the command and reports success only when a fresh matching expected state arrives; otherwise it reports an unverified result.
