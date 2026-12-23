from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.intelligence import perception


def test_linux_startup_inventory_returns_names_without_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(perception.platform, "system", lambda: "Linux")
    monkeypatch.setattr(perception.Path, "home", lambda: tmp_path)
    config_home = tmp_path / ".config"
    startup = config_home / "autostart"
    startup.mkdir(parents=True)
    entry = startup / "study-helper.desktop"
    entry.write_text(
        "[Desktop Entry]\nName=Study Helper\nExec=/private/path/launch --token secret\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))

    result = perception._startup_summary()

    assert result["available"] is True
    assert any(item["name"] == "study-helper" for item in result["items"])
    assert all("commands" not in item and "arguments" not in item for item in result["items"])
    assert "/private/path" not in repr(result)
    assert "--token secret" not in repr(result)
    assert result["details_excluded"] == ["commands", "arguments", "full_paths"]


def test_startup_inventory_requires_process_observation_permission():
    with patch("core.desktop_access.has_scopes", return_value=False):
        with pytest.raises(PermissionError, match="processes"):
            perception.collect_snapshot(include_startup=True, include_tasks=False)


def test_startup_inventory_is_included_only_when_explicitly_requested():
    with (
        patch("core.desktop_access.has_scopes", return_value=True),
        patch.object(perception, "_system_metrics", return_value={"available": True}),
        patch.object(perception, "_startup_summary", return_value={
            "available": True, "platform": "Windows", "count": 1,
            "items": [{"name": "Example", "source": "User startup folder", "kind": "startup_file"}],
        }),
    ):
        snapshot = perception.collect_snapshot(include_tasks=False, include_startup=True)

    assert snapshot["collection"]["startup_requested"] is True
    assert snapshot["startup"]["items"][0]["name"] == "Example"


def test_system_metrics_expose_optional_temperature_and_gpu_readings():
    import psutil
    from actions import system_monitor

    memory = SimpleNamespace(percent=40.0, used=400, available=600, total=1000)
    disk = SimpleNamespace(percent=50.0, free=500, total=1000)
    with (
        patch.object(psutil, "cpu_percent", return_value=10.0),
        patch.object(psutil, "virtual_memory", return_value=memory),
        patch.object(psutil, "disk_usage", return_value=disk),
        patch.object(psutil, "sensors_battery", return_value=None),
        patch.object(psutil, "boot_time", return_value=1.0),
        patch.object(psutil, "pids", return_value=[1, 2]),
        patch.object(system_monitor, "_get_cpu_temp", return_value=65.5),
        patch.object(system_monitor, "_get_gpu_usage", return_value=72.0),
    ):
        result = perception._system_metrics()

    assert result["cpu_temp_c"] == 65.5
    assert result["gpu_percent"] == 72.0
