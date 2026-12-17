# JARVIS Intelligence Core

The Intelligence Core joins three capabilities through one runtime:

1. **Mission execution** — Mission Commander turns a user objective into a
   durable checklist, executes approved steps through ActionRegistry, stores
   progress and reports verified results.
2. **Perception** — the assistant and Mission Commander can request a fresh,
   structured snapshot of system metrics and, when explicitly selected, process
   summaries, screen accessibility/text, one-frame visual analysis and Home
   Assistant states. Explicit Live sessions can stream bounded camera/screen
   frames plus selected context sources.
3. **Proactive events** — user-created watches monitor selected system
   metrics, processes, Home Assistant entities, whole-ecosystem Home Assistant
   health or configured MQTT device state. Calendar-readiness anticipation can
   correlate an upcoming event with a user-selected required application and/or
   battery threshold. A watch can announce an event and optionally start a
   mission whose text the user supplied when creating it.

## Example commands

- "JARVIS, start a mission to review this project, run its tests and summarize
  what needs fixing."
- "JARVIS, observe my screen and tell me which application is in front."
- "JARVIS, alert me if CPU use stays above 85%."
- "JARVIS, watch whether Spotify.exe stops running."
- "JARVIS, discover my Home Assistant devices."
- "JARVIS, alert me if sensor.office_temperature rises above 27."
- "JARVIS, run a Home Assistant health check."
- "JARVIS, alert me if any supported home device becomes unavailable."
- "JARVIS, before my next calendar event, warn me if Teams.exe is not running
  or the battery is below 30%."
- "JARVIS, when binary_sensor.front_door changes to on, start the mission
  I described in this watch."

The actual tool call carries structured arguments; these are natural-language
examples, not a requirement to type JSON.

## Mission lifecycle

Each mission is a normal persistent task managed by core/tasks. Its
mission.json file stores the title, summary, ordered steps and their status
(pending, in_progress, done or blocked). Task turns, reports and the existing
engine checkpoints remain in the task's work directory. Use jarvis_intelligence
with mission_status, mission_pause, mission_resume, mission_steer,
mission_finish or mission_cancel to manage a mission.

Mission Commander uses a dedicated tool allow-list. It can request a unified,
read-only mission_observe snapshot of system metrics and explicitly selected
process, screen, network or Home Assistant context. Screen text and one-frame
visual analysis are separate opt-ins; hibernated workers cannot request visual
image capture. Observations are marked as untrusted data. The commander can
also inspect the current screen through exact accessibility labels, open
applications, work with files and code tools, and interact with supported Home
Assistant services. It can search the local semantic index for relevant task
outcomes, project decisions, session summaries and saved facts. Private-memory
search and external web research are mutually exclusive within one mission: the
first source family used is recorded in the mission workspace and locks out the
other family, including after a worker restart. Search results are marked as
untrusted historical context; the commander must verify current state rather
than treating old records as current facts. No memory is modified by this tool.
Desktop calls go through ActionRegistry so authorization decisions and
confirmation prompts continue to apply. The commander can send a message only
when the user explicitly requested it: the mission forces a one-time HUD
confirmation displaying the recipient, platform and exact text, then waits for
the final action result. Email, purchase, booking and publishing tools remain
unavailable to missions.

## Hibernated task worker

When JARVIS hibernates, the detached task worker can continue a Mission
Commander task without the live HUD. In that mode the mission retains its plan,
web research, specialist reports and task-local notes/files. The worker's own
actions remain read-only: it can inspect the screen, files, calendar and device
states, but cannot open applications, edit user files, run code, type or click
controls, or control devices. It may delegate bounded analysis to specialist
profiles; each specialist receives only TaskTools inside its own isolated
subfolder, never the live ActionRegistry or desktop/device controls.

If an in-progress mission step needs an interactive capability, the worker
uses `mission_request_foreground` with the step and reason. The engine saves
the complete model/tool checkpoint, parks that mission, and keeps other safe
worker tasks independent. When the user wakes JARVIS, the live desktop attaches
its ActionRegistry first and automatically resumes only missions marked as
waiting for the foreground interface. The resumed mission receives the normal
live allow-list and confirmation prompts; ordinary user-paused tasks are not
automatically resumed. Prohibited external commitments remain unavailable.
## Perception and privacy

`jarvis_intelligence(action="observe")` returns a point-in-time snapshot. It
never starts a background screen recorder or persists screen contents to local
files.

- The default snapshot includes system metrics and current task/watch summaries.
- `include_processes=true` adds a short CPU/memory-ranked process list. It
  contains process names, PIDs and resource use only; no executable paths or
  command lines are collected.
- `include_network=true` adds aggregate byte and packet counters only. It does
  not collect IP addresses, destinations or traffic contents.
- `include_screen=true` reads the accessibility tree once and reports the
  foreground app/window, open windows, geometry and visible control names.
  It does not include values entered into edit fields.
- `include_screen_text=true` adds readable non-edit text. This is a separate
  opt-in because screen text may contain personal information.
- `include_visual=true` captures one frame and sends it to the configured
  vision model for a visual description. The image is not saved by the
  perception module; the screenshot is sent only when this flag is true.
- `include_devices=true` reads Home Assistant states. Use `entity_id` for one
  entity or `entity_domain` to limit a list (for example, `light` or `sensor`).
- No camera or microphone stream is started by this module.
- Watches are opt-in, persisted locally under the application's data folder,
  and limited to the selected source and target.

## Home Assistant setup

Create a long-lived access token in Home Assistant. Open the current JARVIS system workspace, choose **IOT**, and enter the Home Assistant URL and token in the Home Assistant card. Save the connection, then use **TEST CONNECTION** to verify the API. Select **DISCOVER DEVICES** to load supported entities into the selector. Discovery is read-only and lists up to 500 lights, switches, climate entities, fans, media players, sensors and binary sensors; locks, alarms, covers, garage doors and other unsupported domains are excluded. The token is stored in the operating-system credential vault; only the URL is stored in the local IoT settings file. The token is never written to project configuration or mission plans.

Plain HTTP is accepted only for local/private hosts; use HTTPS for a remote Home Assistant instance. The legacy process environment variables JARVIS_HOME_ASSISTANT_URL and JARVIS_HOME_ASSISTANT_TOKEN remain supported and override the workspace settings when explicitly present.

Home Assistant state discovery and the MQTT import workflow are connected to the same IoT workspace. ESPHome devices using Home Assistant's ESPHome integration appear as normal Home Assistant entities. Devices publishing Home Assistant MQTT Discovery configs can be discovered from the MQTT broker; they are only suggestions until a user loads, reviews, adds and saves them.

Physical service requests are not called successful merely because Home Assistant accepted the HTTP request. For services with a reliable reported state, JARVIS polls the entity state and returns a verified result only when the requested state appears. Operations without a reliable exposed state (for example next/previous track or Echo announcements) remain explicitly unverified.

JARVIS can read the Home Assistant area and floor registries and inspect supported entities assigned to a room or across all rooms on a floor. Group control is limited to one device domain and one allow-listed service per action: lights, switches, climate, fans or media players. The HUD confirmation previews the exact affected devices; after approval, JARVIS resolves the selected room or floor again and aborts if membership changed. Each group is limited to 30 devices and is complete only when every selected device reports the expected state. Climate groups are preflighted across all members before the first command. Sensors and binary sensors are read-only.

The current service allow-list is intentionally narrow:

- Lights: turn on, turn off and toggle.
- Switches, climate, fans, grouped room/floor controls and Alexa announcements require a JARVIS HUD confirmation.
- Climate: set target temperature/range and supported HVAC, fan, swing and preset modes; turn on/off where exposed.
- Media players: play, pause, next/previous track and volume (0–1).
- Fans: turn on/off/toggle and set percentage.

Locks, alarms, covers, garage doors, security panels and arbitrary Home
Assistant services are not controllable through this adapter. Room and floor
discovery uses Home Assistant's authenticated WebSocket API; these registries
are read-only and are never modified by JARVIS.

### Home Assistant entity health

The home_assistant tool's action=health remains available as a standalone, read-only Home Assistant entity snapshot. It reports unavailable and unknown supported entities, invalid numeric sensor readings and optional sensor freshness. It never calls a Home Assistant service. Sensor-age checks are opt-in: without a threshold, an event-driven sensor is not considered stale merely because it has not changed.

### Unified IoT ecosystem health

The **Unified IoT ecosystem health** card in **System Workspace → IoT** runs a read-only cross-layer diagnostic. It checks MQTT broker connectivity, subscription acknowledgements and state-topic telemetry for registered devices, then checks the Home Assistant API and supported entity states. The iot_ecosystem_health tool with action=check returns the same aggregate report; mqtt_control also exposes action=health for an MQTT-only report.

MQTT results distinguish a broker connection failure, a rejected/timed-out topic subscription, invalid state payloads, unknown/unavailable reports and a topic that returned no state during the bounded check. No state message is reported as **no telemetry received**, not as proof that the physical device is offline. Each received state is marked as a retained snapshot or a live update: a retained value is only the broker's last known state and does not prove the device is currently online. Per-device optional availability_topic data reports the configured online/offline payload; devices should publish retained online on connect and configure a retained offline Last Will and Testament (LWT) for unexpected disconnects. Optional heartbeat_topic data must carry a Unix epoch timestamp in seconds/milliseconds or a timezone-aware ISO-8601 timestamp, directly or in JSON under timestamp, ts or last_seen. JARVIS compares that source timestamp to the configurable per-device timeout; retained old heartbeats are still marked stale. If the broker is unreachable, the diagnostic does not guess individual device states. Integrations that are not configured are shown as not_configured and do not create a false alert.

The optional freshness threshold applies to Home Assistant sensors. An unchanged event-driven sensor is not called stale unless the user enables an age threshold. A Home Assistant unavailable entity is also not proof that the physical appliance has failed.

Select **ENABLE UNIFIED IOT ALERTS** to create a persistent iot_ecosystem_health watch (target=ecosystem, condition=has_issues). The scheduler checks every five minutes with a 30-minute notification cooldown and the normal bounded retry policy. It notifies only; it never publishes MQTT commands, calls Home Assistant services, repairs/restarts devices or changes integration configuration. Individual entity/device watches remain separate.

## MQTT device bridge

JARVIS also supports a separate MQTT bridge for explicitly configured devices. It uses a fixed per-device registry from `JARVIS_MQTT_DEVICES_JSON`; model requests can choose only a device alias and one of two configured operations (`turn_on` or `turn_off`). Each registry entry may additionally define an `availability_topic` and a timestamped `heartbeat_topic` for presence diagnostics. The model cannot select a broker, topic, QoS, retain flag or payload. Sensor-only devices expose state reads but have no command topic. Device state is returned as untrusted external data.

Configure `JARVIS_MQTT_HOST`, optional `JARVIS_MQTT_PORT`, `JARVIS_MQTT_USERNAME`, `JARVIS_MQTT_PASSWORD`, `JARVIS_MQTT_TLS` and optional `JARVIS_MQTT_TLS_CA` in the JARVIS process environment. TLS is enabled by default and uses certificate validation. Plaintext is rejected for remote hosts; it is permitted only for localhost, `.local` names or private/loopback/link-local IP addresses. Use a dedicated broker account with topic ACLs limited to the JARVIS device namespace. Credentials are never written to project files or returned by the tool.

`JARVIS_MQTT_DEVICES_JSON` maps aliases to exact state and optional command topics. Example:

```json
{
  "desk_lamp": {
    "name": "Desk lamp",
    "kind": "light",
    "state_topic": "jarvis/desk/lamp/state",
    "command_topic": "jarvis/desk/lamp/set",
    "payload_on": "ON",
    "payload_off": "OFF"
  },
  "office_temperature": {
    "name": "Office temperature",
    "kind": "sensor",
    "state_topic": "jarvis/office/temperature"
  }
}
```

Each entry declares a kind: `light`, `switch`, `fan`, `sensor` or `demo`. Controllable entries must declare their kind; entries without a command topic default to read-only sensors. Safety-sensitive kinds such as locks, alarms, garage doors, covers and security panels are rejected, and sensor entries cannot have command topics. The registry is capped at 50 devices. Topics must be concrete (no `+` or `#`), command topics must be unique, and the only operations are the configured on/off payloads. Commands are published at QoS 1 without the retain flag and require the normal JARVIS HUD confirmation under `physical_device_control`. The bridge does not support arbitrary publish/subscribe, locks, alarms, garage doors, firmware updates or safety-critical controls. ESP32 and Raspberry Pi devices can participate by publishing sensor state and, for a controllable low-voltage demonstration device, subscribing to its configured command topic. See `docs/mqtt-iot.md` for setup examples.

## Current boundaries

- Live desktop/camera perception is available only in explicitly started, bounded sessions. It is not a persistent recorder and does not save frames or audio to disk.
- Time-based routines remain in core/routines; the Intelligence watch engine
  supports selected system metrics, process state (including unresponsive Windows windows),
  Home Assistant entity states (including numeric thresholds for sensor entities),
  MQTT device states and read-only CalDAV next-event reminders.
- Home Assistant setup, connection testing, supported-entity discovery and proactive alerts are
  available in the existing holographic IoT workspace. MQTT Home Assistant Discovery configs can be
  reviewed and imported from the same page; imports are never automatic.
- The initial release needs hands-on end-to-end verification with a real
  Home Assistant instance and real devices before expanding the service list.

## Proactive watch reliability

Watches remain opt-in and are stored locally. The watch_status action exposes
its running state, enabled-watch count, pending and failed notification counts,
last poll time, and scheduler error information.

When creating a watch, for_seconds can require a condition to remain true for
up to one hour before its first alert. A false reading resets this stability
timer. The existing interval and cooldown still control polling and repeat
alerts.

Events are written to a persistent outbox before delivery. Failed notifications
are retried with exponential backoff (15 seconds initially, then 30, 60, 120,
and 240 seconds), up to five attempts. Exhausted deliveries remain visible as
failed events instead of disappearing. A process crash during notification
delivery may cause one duplicate notification because delivery is at-least-once.
Automatic mission starts are attempted once only; they are not retried after an
ambiguous failure, avoiding accidental duplicate missions.

Probe errors are visible in each watch's health, including the consecutive
failure count, and clear after a successful sample. The watch scheduler can be
stopped and restarted safely. External state values included in watch events
are marked as untrusted data before being passed to the assistant.


## Specialist delegation

An active Mission Commander mission can use `mission_delegate` for a bounded analytical subtask. The selected specialist profile runs in its own subfolder beneath the mission workspace and receives only the TaskTools allowed by that profile. Delegates never receive the Mission Commander's ActionRegistry, desktop controls or Home Assistant controls. Web-capable and private-memory specialists respect the parent mission's mutually exclusive context mode. Specialist reports are untrusted analysis; the Mission Commander must independently verify important outcomes. Delegation is also available to a hibernated worker because specialists receive only isolated TaskTools, never live desktop or device controls.


## External calendar (read-only)

The Mission Commander can read events from one CalDAV calendar collection. Configure these environment variables in the JARVIS process, then restart the app:

- `JARVIS_CALDAV_URL`: the final HTTPS URL of the calendar collection itself (not an account portal or discovery page).
- `JARVIS_CALDAV_USERNAME`: the calendar account username.
- `JARVIS_CALDAV_PASSWORD`: an app-specific password or provider-issued CalDAV credential.

The values are read from the process environment and are never written to project configuration, task plans or logs. Remote HTTP is rejected; plain HTTP is accepted only for local/private hosts. Redirects are not followed so credentials cannot be forwarded to a different host. The adapter performs CalDAV REPORT queries only: it reads VEVENT records and never creates, changes or deletes calendar objects. Queries are limited to 366 days, 100 events and 5 MB of response data. Event descriptions are not returned. Providers that require OAuth-only flows or do not expose a CalDAV collection URL are not supported by this adapter.

The existing JARVIS CalDAV bridge for Apple Reminders remains separate: it publishes JARVIS reminders as VTODO items and is not used as the external events calendar.


## Explicit live perception streams

When the user explicitly requests ongoing observation, the Live engine can start a bounded camera or screen perception stream. Camera mode reuses the HUD camera capture worker and its visible preview; screen mode samples the active display. Frames are sent over the existing Gemini Live video channel at a user-selected 2-10 second interval. A periodic context packet (10-60 seconds) always contains system metrics and can separately opt in to aggregate network counters, process summaries, active-window/accessibility context, non-edit screen text and up to 20 Home Assistant entity states. Screen text, process names and device states are included only when their flags are enabled; the defaults omit them. All observations are marked untrusted. The existing microphone path remains unchanged and retains its wake, mute, speaking/echo and push-to-talk gates; the stream never opens or unmutes a microphone. Camera capture stops after repeated frame-read failures and releases the camera; the screen stream stops after three capture failures. Both stop on request, camera-preview close, session shutdown/reconnect, or their 30-300 second duration limit. Frames and audio are not recorded to disk. Use `start_perception_stream` / `stop_perception_stream`; unsupported local engines without vision do not receive the start tool.


## Contextual proactive watches

Watches are user-created, persistent and opt-in. In addition to system thresholds, process-running/stopped and Home Assistant entity-state changes, the engine now supports:

- **Windows unresponsive application windows:** select a process executable name and condition `unresponsive`. JARVIS uses Windows `IsHungAppWindow` against visible top-level windows owned by that process; it does not terminate or modify the application. This condition is rejected on non-Windows systems.
- **Upcoming calendar events:** select source `calendar`, target `next_event`, condition `within_minutes`, and a lead time from 1 to 10,080 minutes. This requires the external read-only CalDAV calendar to be configured. It reports the nearest upcoming event and creates a normal persisted watch event; it does not modify the calendar.
- **Calendar-readiness anticipation:** select source `anticipation`, target `calendar_readiness`, condition `needs_preparation`, and `value` as the lead time in minutes. Add at least one preparation check: `required_process` for an exact executable name (for example `Teams.exe`) and/or `minimum_battery_percent` from 1 to 100. When the next calendar event enters that lead window, JARVIS checks only the selected signals and alerts if an application is missing or the battery is below the chosen level. A different upcoming event is tracked independently, even during the prior event's cooldown. This requires the external read-only CalDAV calendar. It never opens applications, reads process command lines, controls devices or changes calendar entries.

These use the existing interval, sustained-condition, cooldown, notification retry, health and optional user-supplied mission behavior. No screen or camera capture is used by the background watch scheduler.

Home Assistant entities can be watched from the IoT workspace after discovery or through `jarvis_intelligence`. Use source `home_assistant`, target equal to a discovered entity ID and `equals` / `not_equals` for state strings. For numeric thresholds, use `above` / `below` with a `sensor.*` entity and a finite numeric value. Unsafe domains such as locks, alarms and covers are rejected for watches. The workspace lists and removes these persistent alerts; polling uses the same scheduler, cooldown, sustained-condition and notification retry handling as other watches. These alerts never call Home Assistant services.

A separate whole-ecosystem monitor uses source home_assistant_health, target ecosystem and condition has_issues. It runs the read-only health check every five minutes and alerts if Home Assistant loses connectivity/authentication or supported entities are unavailable, unknown, numerically invalid or older than the optional configured freshness threshold. A stale threshold is disabled by default so event-driven sensors are not flagged merely because their value has not changed.

MQTT device aliases can also be watched through the same scheduler. Use source `mqtt`, target equal to a configured device alias, and `above` / `below` with a numeric threshold or `equals` / `not_equals` with an expected state string. For example, watch `office_temperature` above `27` or `room_presence` equal to `occupied`. The alias is validated against the local device registry when the watch is created; each poll performs a bounded read of that device's configured state topic. State topics should publish retained values for reliable polling. MQTT readings remain external data and must not be interpreted as instructions.
