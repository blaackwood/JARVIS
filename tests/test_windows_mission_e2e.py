from __future__ import annotations

import os
import platform
import subprocess
import time

import pytest


pytestmark = pytest.mark.skipif(
    platform.system() != "Windows",
    reason="this is a real Windows Mission Commander desktop integration test",
)


def _mission_form_script() -> str:
    return r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$form = New-Object System.Windows.Forms.Form
$form.Text = 'JARVIS Mission E2E Harness'
$form.Width = 620
$form.Height = 260
$form.StartPosition = 'CenterScreen'
$form.TopMost = $true
$form.AccessibleName = 'JARVIS Mission E2E Harness'

$label = New-Object System.Windows.Forms.Label
$label.Text = 'Target Input'
$label.AccessibleName = 'Target Input'
$label.Location = New-Object System.Drawing.Point(20, 25)
$label.Size = New-Object System.Drawing.Size(120, 24)

$inputBox = New-Object System.Windows.Forms.TextBox
$inputBox.Name = 'JARVISInput'
$inputBox.AccessibleName = 'Target Input'
$inputBox.Location = New-Object System.Drawing.Point(150, 22)
$inputBox.Size = New-Object System.Drawing.Size(420, 28)

$result = New-Object System.Windows.Forms.Label
$result.Name = 'JARVISResult'
$result.Text = 'Ready'
$result.Location = New-Object System.Drawing.Point(20, 110)
$result.Size = New-Object System.Drawing.Size(550, 45)
$result.Font = New-Object System.Drawing.Font('Segoe UI', 12)

$button = New-Object System.Windows.Forms.Button
$button.Name = 'JARVISApply'
$button.AccessibleName = 'Apply'
$button.Text = 'Apply'
$button.Location = New-Object System.Drawing.Point(150, 65)
$button.Size = New-Object System.Drawing.Size(120, 32)
$button.Add_Click({ $result.Text = 'RESULT:' + $inputBox.Text })

$form.Controls.AddRange([System.Windows.Forms.Control[]]@(
    $label, $inputBox, $button, $result
))
[System.Windows.Forms.Application]::Run($form)
"""


def test_live_mission_uses_registry_desktop_permissions_and_fresh_postcondition(
    tmp_path, monkeypatch
):
    from pywinauto import Desktop

    from actions.screen_perception import TOOL as SCREEN_TOOL
    from core import authorization, desktop_access, desktop_control
    from core.action_loader import ActionRecord, ActionRegistry
    from core.intelligence.mission_tools import MissionTools

    monkeypatch.setattr(authorization, "_POLICY_PATH", tmp_path / "authorization.json")
    monkeypatch.setattr(authorization, "_AUDIT_PATH", tmp_path / "authorization-audit.jsonl")
    monkeypatch.setattr(desktop_access, "_POLICY_PATH", tmp_path / "desktop-access.json")
    monkeypatch.setattr(desktop_control, "_STOP_PATH", tmp_path / "desktop-control.json")
    desktop_control.clear_emergency_stop("mission_e2e_setup")

    desktop_access.grant_scopes(
        desktop_access.scopes_for_mode("assisted"),
        reference="windows-mission-e2e",
        ttl_seconds=3600,
    )
    authorization.set_mode("assisted")

    record = ActionRecord(
        name=SCREEN_TOOL["name"],
        description=SCREEN_TOOL["description"],
        parameters=SCREEN_TOOL["parameters"],
        handler=SCREEN_TOOL["handler"],
        valid=True,
    )
    activity = []
    registry = ActionRegistry(
        {SCREEN_TOOL["name"]: record},
        logger=activity.append,
    )
    workdir = tmp_path / "mission"
    tools = MissionTools(
        workdir,
        ["screen_perception"],
        registry=registry,
        task_id="windows-mission-e2e",
        log=lambda *_: None,
    )
    declared = {item["name"] for item in tools.declarations()}
    assert {"screen_perception", "mission_plan", "mission_verify"} <= declared

    process = subprocess.Popen(
        [
            os.environ.get("WINDIR", r"C:\Windows")
            + r"\System32\WindowsPowerShell\v1.0\powershell.exe",
            "-NoLogo", "-NoProfile", "-Sta", "-ExecutionPolicy", "Bypass",
            "-Command", _mission_form_script(),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    window = None
    try:
        desktop = Desktop(backend="uia")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                candidate = desktop.window(title="JARVIS Mission E2E Harness")
                if candidate.exists(timeout=0.2) and candidate.is_visible():
                    window = candidate
                    break
            except Exception:
                pass
            time.sleep(0.2)
        assert window is not None, "native mission test application did not become visible"
        window.set_focus()
        time.sleep(0.25)

        assert tools.execute("mission_plan", {
            "action": "set",
            "title": "Complete a native desktop task",
            "summary": "Type into an accessible field, activate the test button and verify the result.",
            "steps": ["Enter the requested text and activate Apply"],
        }).startswith("status=done ")
        assert tools.execute("mission_plan", {
            "action": "update", "step_id": "s01", "status": "in_progress",
        }).startswith("status=done ")

        typed = tools.execute("screen_perception", {
            "action": "type",
            "target": "Target Input",
            "text": "JARVIS mission validation 42",
            "clear_first": True,
        })
        assert "ACTION_DELIVERED_NOT_VERIFIED" in typed, typed

        expected = "RESULT:JARVIS mission validation 42"
        clicked = tools.execute("screen_perception", {
            "action": "click",
            "target": "Apply",
            "expect_text": expected,
        })
        assert "ACTION_DELIVERED_AND_VERIFIED" in clicked, clicked

        verified = tools.execute("mission_verify", {
            "action": "screen_contains",
            "step_id": "s01",
            "text": expected,
        })
        assert verified.startswith("status=done "), verified

        finished = tools.execute("mission_plan", {
            "action": "update",
            "step_id": "s01",
            "status": "done",
            "result": "The native form accepted the text and displayed the expected result.",
        })
        assert finished.startswith("status=done "), finished
        assert tools.completion_check()["ready"] is True
        assert desktop_control.has_active_operation() is False
        assert any("JARVIS computer control active" in item for item in activity)
        assert any("computer control action finished" in item for item in activity)
    finally:
        try:
            if window is not None:
                window.close()
        except Exception:
            pass
        try:
            process.terminate()
            process.wait(timeout=3)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass
        desktop_control.clear_emergency_stop("mission_e2e_teardown")
