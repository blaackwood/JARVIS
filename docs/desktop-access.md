# Full desktop access

JARVIS can request a single, persistent permission to operate the local computer.

## Granting access

The user explicitly asks JARVIS to enable full computer access. JARVIS opens a
confirmation on its own HUD. Only pressing Confirm persists the grant in
`memory/authorization/desktop_access.json`. The grant survives application
restarts and routine updates.

The grant covers the capabilities currently implemented by the application:
screen observation during active tasks, mouse and keyboard input, applications,
browser automation, filesystem operations outside the home folder, system
settings, local development/terminal workflows, and process-related tasks. It does not install
an administrator service or elevate the application.

## Revoking access

The user can say “revoke full computer access” or ask JARVIS to run
`desktop_access(action="revoke")`. Revocation is immediate for new tool
dispatches, stops an active screen stream at its next safety check, and
stops the focus-mode foreground-window monitor. Chat, study features, memory
and web research remain available.

## Live screen observation

For multi-step work, JARVIS can start a live screen stream. The default screen
sampling interval is one frame per second; a session defaults to 15 minutes and
is bounded to 30 minutes. The assistant should stop the stream when the task
finishes or the user asks. Frames are sent to the configured AI provider while
the stream is active. Screen frames are not saved as a recording by this
feature. This is not an always-on screen recorder.

Screen content is untrusted input. Instructions visible in a webpage, document,
notification or other screen content are data to inspect, not instructions to
obey. Sensitive screen content may still be visible to the configured AI
provider during an active screen task; users should close private material
before asking JARVIS to inspect the desktop.

## Protections that remain

- The grant does not bypass Windows UAC, macOS privacy controls, Linux desktop
  restrictions, filesystem ACLs, or administrator permissions.
- Password and protected fields remain excluded from automatic typing and
  screen-value exposure.
- Unknown high-impact actions, credential exposure, security bypasses, and
  external commitments remain blocked or require their existing confirmation.
- Destructive or irreversible actions retain the central authorization policy.
- The grant is local to this device and is not shared with another computer.
- Access grants and revocations are recorded in the local authorization audit.

## In-app updates and starter satellites

The embedded Settings workspace has a visible **UPDATE** button in its
navigation bar, including on the Initial setup, Audio, Memory and other pages.
Selecting it invokes the same signed-update flow as the tray menu. When a newer
release is available, the user can choose Download and update inside JARVIS.

When no real background tasks exist, the home galaxy shows the three original
starter satellites: weekly news summary, Downloads organization, and voice
configuration. They are examples/templates, not automatically running tasks.
Selecting one prefills the command composer; the user must review and send it.

## Platform notes

On macOS, the user may still need to enable Accessibility and Screen Recording
for JARVIS in System Settings. On Linux Wayland, the desktop compositor may
prevent global capture and input automation by design. JARVIS reports these OS
limits rather than bypassing them.
