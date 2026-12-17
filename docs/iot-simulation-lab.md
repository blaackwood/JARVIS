# JARVIS local IoT simulation lab

The simulation lab validates the production HomeAssistantClient and
MQTTBridge without requiring a Home Assistant installation, an MQTT broker,
smart-home devices, credentials or a network connection.

## Run it on Windows

Open PowerShell in the JARVIS repository folder and run:

    python tools\iot_simulation_lab.py

For a machine-readable report:

    python tools\iot_simulation_lab.py --json

The command runs entirely in memory. It does not read the IoT workspace,
environment credentials or stored secrets, and it does not open sockets or
contact real services.

## Scenarios covered

- Home Assistant API authentication and connection handling.
- Light ON control with state verification.
- Air-conditioner setpoint control with the supported temperature range.
- An accepted Home Assistant call whose device state does not change. JARVIS
  must report it as unverified.
- Alexa notification acceptance without claiming the speaker played or
  someone heard audio.
- Rejection of a lock-control request before it reaches the service endpoint.
- MQTT broker connection and a fixed, allow-listed lamp command.
- QoS 1, non-retained MQTT command publishing.
- Read-only MQTT sensor state retrieval.
- A command whose state changes but whose fresh feedback is missing. JARVIS
  must not report the command as verified.
- Rejection of attempts to control a read-only sensor before publishing.

The lab injects its in-memory transports into the same production client
classes used by JARVIS. This is an integration harness, not a second control
implementation.

## What the result means

A passing simulation verifies application logic, validation, command payloads,
error handling and the software's interpretation of state feedback. It does
not prove that a physical air conditioner, lamp or Alexa speaker acted.
Physical-device validation remains optional and can be performed later if
compatible hardware becomes available.

The simulator intentionally does not emulate every Home Assistant integration
or the full MQTT protocol. It models only the API and client behaviors exercised
by these JARVIS integration scenarios.
