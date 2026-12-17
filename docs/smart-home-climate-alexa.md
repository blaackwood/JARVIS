# JARVIS smart-home climate and Alexa integration

JARVIS uses Home Assistant as its main smart-home adapter. Devices are connected to Home Assistant through their native integrations, ESPHome, MQTT, or another supported bridge. JARVIS then reads and controls the resulting Home Assistant entities through a narrow REST API allow-list.

## Air conditioners and climate devices

A compatible air conditioner appears in Home Assistant as a `climate.*` entity. There are two common connection paths:

1. **Native Wi-Fi / cloud / LAN integration.** Add the manufacturer or device integration to Home Assistant first. The exact compatibility depends on the AC model and its integration.
2. **Infrared remote.** For an AC that uses an IR handheld remote, add an IR adapter such as a Broadlink RM Mini/RM4, ESPHome IR proxy, Zigbee IR adapter, Shelly IR Controller, or a supported MQTT IR emitter. Place the emitter with an unobstructed line of sight to the AC. IR does not pass through walls or furniture.

After the device appears in Home Assistant, configure the Home Assistant URL and long-lived token in **JARVIS > System Workspace > IoT**, save, test the connection, and run **DISCOVER DEVICES**.

JARVIS supports these allow-listed climate services when the specific entity exposes the capability:

- Set a target temperature, or a high/low target-temperature range.
- Set HVAC mode (for example cool, heat, auto, dry, fan-only, or off).
- Set fan mode, swing mode, and preset mode.
- Turn the climate entity on or off.

Before changing a climate device, JARVIS reads that entity's reported capabilities. A requested HVAC/fan/swing/preset mode must be one of the modes reported by the device. Temperature requests must satisfy both JARVIS' safety bounds and the entity's reported min/max limits. Every physical-device action goes through the existing HUD confirmation flow. JARVIS reports success only after Home Assistant reports the requested state or attribute; otherwise it reports an accepted-but-unverified result.

The JARVIS client does not speak every manufacturer's cloud protocol directly. Compatibility is provided by Home Assistant's device integrations and IR/MQTT adapters.

## Alexa and Echo

There are two complementary workflows.

### Let Alexa control the same devices as JARVIS

1. Add your AC, lights, fans and other devices to Home Assistant.
2. Connect Alexa to Home Assistant using Home Assistant Link, or configure the official manual Alexa Smart Home Skill path.
3. Under **Settings > Voice assistants**, enable Alexa and explicitly expose the devices you want Alexa to control.
4. In the Alexa app, enable the Home Assistant skill and discover devices.

The exposure settings are separate for Assist, Alexa and Google Home. New entities are not automatically exposed to Alexa by default, so choose what Alexa is allowed to control. Do not expose locks, garage doors, gates or other sensitive entities unless you have deliberately configured the relevant safety controls.

### Let JARVIS speak through an Echo

1. In Home Assistant, add the **Alexa Devices** integration and complete Amazon account sign-in, including the required authenticator-based multi-factor authentication.
2. The integration creates Speak and Announce notification entities for supported Echo devices.
3. Ask JARVIS to list its Alexa targets, then request an announcement on a chosen Echo.

JARVIS only accepts discovered notification entities ending in `_speak` or `_announce`. It removes markup and sends plain text with a 500-character limit. This does not enable arbitrary Alexa text commands, which could bypass JARVIS' device allow-list. The Home Assistant API can accept a notification request, but it does not prove that the Echo played the audio or that anyone heard it; JARVIS therefore reports announcements as accepted but unverified.

## Example requests

Once the relevant entities are connected and discovered, you can ask JARVIS:

- "Coloque o ar do quarto em 22 graus e modo cool."
- "Mude a ventilação do ar para silenciosa."
- "Desligue o ar-condicionado."
- "Quais aparelhos de climatização estão disponíveis?"
- "Fale pela Alexa do escritório: estou chegando."

JARVIS resolves the device name to the discovered entity ID, checks the device's supported options, presents the required confirmation for physical control or speech, and then checks the available feedback.

## Current boundary

This integration adds JARVIS-side support; it does not install Home Assistant, pair an Echo, discover a user's Wi-Fi devices, or guarantee compatibility with an unknown AC model. Real device verification still requires a configured Home Assistant instance and an actual connected device. For IR, the adapter must be in range and have line of sight. Alexa target discovery and speech require the Home Assistant Alexa Devices integration and a supported Echo entity.


## Room- and floor-aware grouped control

JARVIS can read the rooms (areas) and floors already configured in Home Assistant. It uses the authenticated Home Assistant WebSocket API to list the area and floor registries and expand a selected room or floor into its referenced entities. It then reads current states through the REST API. This is read-only discovery: JARVIS does not create rooms/floors, move devices between them, change labels, or edit either Home Assistant registry.

In **JARVIS > System Workspace > IoT**, select **DISCOVER ROOMS** or **DISCOVER FLOORS** and choose a location to inspect its supported entities. A floor includes entities assigned to its rooms. The assistant can also list rooms/floors and inspect a selected location by voice.

For grouped commands, JARVIS allows one service on one device domain in one room or on one floor per action. Supported domains are lights, switches, climate devices, fans, and media players. Sensors and binary sensors can be inspected but are never controlled by group commands. Locks, alarms, covers, garage doors, gates, and arbitrary domains remain excluded.

Every grouped command is a physical-device action. Before the HUD asks for approval, JARVIS resolves the selected room or floor and displays the exact devices that would be affected. After approval, it resolves that same location again and refuses to execute if the target list has changed. A single group operation is limited to 30 matching devices. It then verifies each device separately and reports the overall action as complete only if every target reports the expected state. Partial completion is returned as unverified with per-device results; it is never described as full success. Climate groups are checked across every device before the first command, so an unsupported mode or temperature blocks the entire group rather than partially changing the equipment.

Examples:

- "Desligue as luzes do quarto."
- "Apague os interruptores da sala."
- "Coloque os aparelhos de climatização do quarto em 22 graus."
- "Desligue as luzes do térreo."
- "Pause os reprodutores de mídia do andar de cima."

One operation controls one domain only. A request such as "desligue tudo no quarto" or "desligue tudo no térreo" must be resolved into specific device classes (for example, lights, switches, climate and fans) instead of being sent as a broad Home Assistant service that might affect unsupported or safety-sensitive equipment.

Room and floor discovery use the Home Assistant WebSocket API. JARVIS includes the `websocket-client` dependency, authenticates with the same long-lived token held in the OS credential vault, verifies TLS for remote HTTPS connections, and closes the socket after each request.


## Unified IoT ecosystem health

The **Unified IoT ecosystem health** panel in **JARVIS → System Workspace → IoT** checks both integration layers without changing devices. It tests MQTT broker reachability, subscription acknowledgements and state-topic telemetry for registered devices, then checks the Home Assistant API and supported entity states. The same report is available from iot_ecosystem_health (action=check); mqtt_control (action=health) is the MQTT-only diagnostic.

The MQTT report distinguishes broker connection loss, rejected or timed-out subscriptions, invalid payloads, unknown/unavailable states and a registered topic that returned no state during the bounded check. The last case means **no telemetry received**, not that the physical device is proven offline. Each value is marked as a retained snapshot or live update; a retained value is only the broker's last known state and is not proof that the device is currently online. When the broker is unreachable, JARVIS cannot inspect individual device states and does not guess. Integrations that have not been configured are labeled **not configured** instead of being treated as failures.

The Home Assistant section reports unavailable/unknown entities, invalid numeric readings and optional sensor age. Age checks can be set to 1 hour, 6 hours, 24 hours or 7 days, or left disabled. Event-driven sensors are not considered stale when age checks are off.

Select **ENABLE UNIFIED IOT ALERTS** to create one persistent aggregate watch. JARVIS checks every five minutes and uses a 30-minute notification cooldown with bounded retries. This monitor is opt-in and read-only: it never publishes MQTT commands, calls Home Assistant services, modifies registries or repairs/restarts devices. Individual Home Assistant entity and MQTT device alerts remain separate.

For devices that support presence reporting, the MQTT registry can also store an availability topic and a heartbeat topic. Configure the availability topic as the device client's Last Will and Testament (LWT): publish retained online on connect and retained offline as the LWT (and on planned shutdown). Heartbeats must carry a source timestamp in Unix epoch seconds/milliseconds, timezone-aware ISO-8601, or JSON under timestamp/ts/last_seen. JARVIS marks a heartbeat stale when it exceeds the per-device timeout (10-86400 seconds). Retained heartbeat packets are judged by the timestamp they contain, not by the time the broker replays them. See docs/mqtt-iot.md for ESP32 and Raspberry Pi examples.