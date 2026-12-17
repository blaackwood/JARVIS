from __future__ import annotations

from tools.iot_simulation_lab import (
    SimulatedHomeAssistant,
    run_simulation_lab,
)


def test_iot_simulation_lab_exercises_production_clients_without_hardware():
    report = run_simulation_lab()

    assert report["ok"] is True
    assert report["mode"] == "in_memory_only"
    assert report["network_access"] is False
    assert report["physical_hardware_required"] is False
    assert report["failed"] == 0
    assert report["passed"] >= 10

    names = {check["name"] for check in report["checks"]}
    assert {
        "home_assistant_light_control",
        "home_assistant_climate_control",
        "home_assistant_unverified_result",
        "alexa_announcement_boundary",
        "home_assistant_safety_block",
        "mqtt_device_control",
        "mqtt_sensor_read",
        "mqtt_missing_feedback",
        "mqtt_sensor_safety_block",
    }.issubset(names)


def test_simulated_home_assistant_rejects_invalid_credentials():
    from core.intelligence.home_assistant import HomeAssistantClient

    simulated = SimulatedHomeAssistant()
    client = HomeAssistantClient(
        base_url="http://127.0.0.1:8123",
        token="not-the-simulation-token",
        timeout=1,
        opener=simulated.opener,
    )

    status = client.status()

    assert status["configured"] is True
    assert status["connected"] is False
    assert "HTTP 401" in status["error"]
    assert simulated.service_calls == []
