from __future__ import annotations

import os
import platform
import subprocess
import time

import pytest


pytestmark = pytest.mark.skipif(
    platform.system() != "Windows",
    reason="this is a real Windows UI Automation integration test",
)


def _powershell_form_script() -> str:
    return r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$form = New-Object System.Windows.Forms.Form
$form.Text = 'JARVIS Desktop E2E Harness'
$form.Width = 620
$form.Height = 260
$form.StartPosition = 'CenterScreen'
$form.TopMost = $true
$form.AccessibleName = 'JARVIS Desktop E2E Harness'

$inputLabel = New-Object System.Windows.Forms.Label
$inputLabel.Text = 'Target Input'
$inputLabel.AccessibleName = 'Target Input'
$inputLabel.Location = New-Object System.Drawing.Point(20, 25)
$inputLabel.Size = New-Object System.Drawing.Size(120, 24)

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
$button.Add_Click({
    $result.Text = 'RESULT:' + $inputBox.Text
})

$form.Controls.AddRange([System.Windows.Forms.Control[]]@(
    $inputLabel, $inputBox, $button, $result
))
[System.Windows.Forms.Application]::Run($form)
"""


def test_windows_accessibility_perception_input_and_postcondition_e2e():
    import pyautogui  # noqa: F401 - verifies the native input dependency is usable
    from pywinauto import Desktop

    from core import screenact, screenview

    assert screenview.capabilities()["accessibility_available"] is True
    available, reason = screenact.available()
    assert available, reason

    process = subprocess.Popen(
        [
            os.environ.get("WINDIR", r"C:\Windows") + r"\System32\WindowsPowerShell\v1.0\powershell.exe",
            "-NoLogo", "-NoProfile", "-Sta", "-ExecutionPolicy", "Bypass",
            "-Command", _powershell_form_script(),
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
                candidate = desktop.window(title="JARVIS Desktop E2E Harness")
                if candidate.exists(timeout=0.2) and candidate.is_visible():
                    window = candidate
                    break
            except Exception:
                pass
            time.sleep(0.2)
        assert window is not None, "native WinForms test application did not become visible"
        window.set_focus()
        time.sleep(0.25)

        before = screenview.look(budget_s=4.0, allow_ocr=False)
        assert before.source == "uia", before.reason
        assert not before.degraded, before.reason
        assert any(item.role == screenview.ROLE_EDIT for item in before.elements), [
            (item.role, item.name) for item in before.elements
        ]
        input_element = next(
            item for item in before.elements
            if item.role == screenview.ROLE_EDIT
            and "Target Input" in item.name
        )
        button_element = next(
            item for item in before.elements
            if item.role == screenview.ROLE_BUTTON
            and "Apply" in item.name
        )

        typed = screenact.type_text(
            "JARVIS desktop validation 42",
            target=input_element,
            clear_first=True,
        )
        assert typed.ok, str(typed)
        clicked = screenact.click(button_element)
        assert clicked.ok, str(clicked)

        expected = "RESULT:JARVIS desktop validation 42"
        after = None
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            window.set_focus()
            after = screenview.look(budget_s=4.0, allow_ocr=False)
            if any(expected in item.name for item in after.elements):
                break
            time.sleep(0.2)
        assert after is not None and after.source == "uia", (
            after.reason if after else "no post-action observation"
        )
        assert any(expected in item.name for item in after.elements), [
            (item.role, item.name) for item in after.elements
        ]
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
