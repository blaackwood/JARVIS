# Desktop autonomy acceptance

This document is the acceptance map for the four autonomy tiers and the desktop execution engine. It describes capabilities that are implemented in source and the checks used to validate them; it is not a promise that every third-party application exposes a controllable interface.

## Four autonomy modes

| Mode | Permission scopes | Expected behavior |
|---|---|---|
| Observer | `screen_observation`, `processes` | Read the foreground window, accessibility controls and system/process state. No input, app launch or edits. |
| Assisted | Observer + `keyboard_mouse`, `applications`, `browser` | Perform direct, supervised input and app/browser operations. The user can interrupt. No unattended mission start. |
| Autonomous | Assisted + `filesystem_workspace` | Accept a bounded multi-step mission, operate in the user's workspace, checkpoint progress, verify outcomes and recover from failures. No unrestricted filesystem or terminal grant. |
| Full Access | Every scope in `FULL_DESKTOP_SCOPES` | Access the available filesystem, terminal, settings, processes, devices, applications, browser and input capabilities within OS policy. |

Every mode is explicitly confirmed in the HUD and has a configurable 1-168 hour lifetime. Scope checks intersect the stored grant with the active mode, so switching to a lower tier removes effective higher permissions. Revocation empties the grant and stops active focus monitoring. Full Access does not bypass UAC, macOS privacy prompts, credentials protection, or administrator policy.

## Execution engine

A live mission follows the same durable sequence:

1. Interpret the requested outcome and create an ordered mission plan.
2. Select the required scopes and use approved tools.
3. Execute through native APIs, browser DOM automation, filesystem tools, terminal tools or accessibility-driven desktop input.
4. Verify the postcondition using a deterministic file/process/window/screen check.
5. Recover from a failed or unverified action, or leave the step blocked with the exact obstacle.

The live Mission Commander receives `computer_control` and `browser_control`. Hibernated workers do not receive interactive desktop tools. Browser automation is separate from desktop automation because browser pages expose a DOM while native windows expose the OS accessibility tree.

## Perception and system state

- Windows uses UI Automation; macOS uses Accessibility (AX); Linux uses AT-SPI when the desktop/session exposes it.
- Accessible controls are preferred to fixed coordinates. If a surface exposes no usable accessibility tree, screen capture/vision can provide a fallback; a degraded/OCR-only view is not treated as deterministic evidence for a completed mission step.
- System snapshots can include CPU, memory, disk, uptime, battery, process summaries and aggregate network counters. Temperature/GPU readings are included only when a supported driver/sensor is available.
- Startup inventory is opt-in and returns names/source categories only. It does not return startup commands, arguments or full paths.
- Screen captures are not persisted as recordings. Sending a screenshot to the configured AI provider is an explicit, task-scoped operation.

## Human control and recovery

- Every non-read-only desktop operation is tracked from dispatch through completion and emits a visible JARVIS activity message in the HUD log.
- Global `Esc` latches the emergency stop while a desktop action or mission is active. Browser futures and mission workers are cancelled/paused where possible. Native input paths cooperate with the stop latch and release held mouse buttons on interruption.
- The stop remains latched across restarts until the user explicitly resumes. Permission expiry, mode downgrade and revocation block subsequent actions.
- The privacy-minimal action journal records tool, result category and duration without credentials, message bodies, form values, file contents or full paths.
- Restart-safe undo exists for supported file creation, copy, move, rename, text-write and desktop-organization operations. It verifies fingerprints and refuses to overwrite newer user data. Trash actions, external actions and unsupported/ambiguous operations are not claimed to be reversible.
- Destructive actions, external commitments, code execution and physical-device controls retain their own confirmation rules; Full Access is not a blanket approval.

## Automated acceptance evidence

The CI workflow runs:
- `tests/test_desktop_autonomy.py`: the four mode scopes, assisted/autonomous boundaries, full-access gate, expiry, downgrade, revocation and emergency-stop persistence.
- `tests/test_startup_scope_routing.py` and `tests/test_perception_startup.py`: startup inventory scope routing, privacy boundaries and sensor availability.
- `tests/test_mission_action_allowlist.py`: live mission desktop/browser tool availability and hibernated-worker exclusion.
- `tests/test_action_registry_desktop_lifecycle.py`: operation tracking and HUD activity message.
- `tests/test_windows_desktop_e2e.py`: real Windows UI Automation, native text input, click and visible postcondition in an isolated WinForms test application.
- `tests/test_windows_mission_e2e.py`: a live MissionTools + ActionRegistry workflow in the real WinForms app, with the Assisted permission gate, typed text, click, fresh screen verification and completion check.
- `tests/test_core_control_interface_wiring.py`: the Core composition root attaches the live ActionRegistry before the intelligence runtime and forwards startup/system observations through the same path.
- `tests/test_file_controller_undo_integration.py`: create, copy, move, rename and overwrite actions are reversed through the actual file controller after reloading the durable undo stack.
- Existing screen interruption, mission verification, persistent undo, action journal, browser-default, and native macOS input suites.

## Platform and application limits

"Full Access" means all capabilities the running OS session exposes to JARVIS, not invisible or privileged control. Applications that hide controls, custom-render their entire interface, require an unlocked interactive session, use DRM/anti-cheat, run in a protected desktop, or deny accessibility/input permissions may require a visual fallback or user intervention. Wayland, UAC, macOS Accessibility/Screen Recording prompts and locked sessions can legitimately reject input. JARVIS must report that limitation rather than simulate success.
