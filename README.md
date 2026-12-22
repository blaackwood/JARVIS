# JARVIS

<p align="center">
  <img src="docs/media/social-preview.png" alt="JARVIS: your desktop AI assistant" width="100%">
</p>

<p align="center">
  <a href="https://github.com/blaackwood/JARVIS/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/blaackwood/JARVIS?color=8f76ff"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-8f76ff"></a>
  <img alt="Platform: Windows + macOS" src="https://img.shields.io/badge/platform-Windows%20%2B%20macOS-0078d4">
  <img alt="Voice: Gemini Live" src="https://img.shields.io/badge/voice-Gemini%20Live-4285f4">
</p>

<p align="center"><strong>A real JARVIS on your desktop: live voice, computer control and 3D lessons on any topic.</strong></p>

**Windows 10/11 · 64-bit · v0.3.1**

**[Download the JARVIS Windows installer](https://github.com/blaackwood/JARVIS/releases/latest/download/JARVIS-Setup.exe)** · [All releases](https://github.com/blaackwood/JARVIS/releases)

Created by [blaackwood](https://github.com/blaackwood).

## macOS (v0.3.1)

macOS 14.4+ is supported on Apple Silicon and Intel. Download the matching
native disk image:

- Apple Silicon (arm64): [Download JARVIS-0.3.1-macOS-arm64.dmg](https://github.com/blaackwood/JARVIS/releases/download/v0.3.1/JARVIS-0.3.1-macOS-arm64.dmg)
- Intel (x86_64): [Download JARVIS-0.3.1-macOS-x86_64.dmg](https://github.com/blaackwood/JARVIS/releases/download/v0.3.1/JARVIS-0.3.1-macOS-x86_64.dmg)

Open the DMG and drag JARVIS.app into Applications. The app is ad-hoc signed
but not notarized; macOS may show a first-open Gatekeeper warning. After this
first installation, stable updates can be applied from inside JARVIS.



The Windows installer bundles the application runtime and dependencies.
You **do not need to install Python or Git** to use this release.

> **Windows may show a SmartScreen warning.** The installer is not code-signed yet.
> Download it only from this repository's Releases page, choose
> **More info → Run anyway**, and optionally check the file with
> `Get-FileHash .\JARVIS-Setup.exe -Algorithm SHA256` against the
> `JARVIS-Setup.exe.sha256` file published on the release.

Português: [README.pt-BR.md](README.pt-BR.md)

JARVIS is a desktop assistant with a holographic interface, live voice
conversation, computer and browser control, specialized actions, coding
workflows, persistent memory, scheduled tasks, visual lessons, and optional
remote integrations.

The main conversation engine is Google Gemini Live. Every installation must
use the installing user's own Gemini API key. No developer key, personal
memory, conversation archive, or local account configuration is included.

## Language selection

A clean installation starts in **English (US)**. Open **Settings → Identity →
JARVIS language** to switch between English (US) and **Português (Brasil)**.
The preference is saved locally for that installation and controls the desktop
interface, assistant replies, startup greeting, Gemini Live speech locale and
visual-lesson narration. It is independent of the Windows display language.
Only these two locales are currently bundled; the language catalogue is
designed to accept additional translations.

## Lightweight background operation

JARVIS is designed to keep its background footprint low when the full desktop interface is idle or hibernated. On Windows, wake-word waiting is isolated in an optional background worker, allowing the full desktop interface to hibernate instead of remaining resident. The source tree also includes a native C++ listener for locally built setups. In one Task Manager observation, that development binary, JarvisWakeNative.exe, used **0.8% CPU and 21.4 MB of RAM**. The published installer ships the separate JARVIS-Wake.exe Python listener instead; the snapshot is not a benchmark of that packaged listener or of the whole application. Actual resource use varies with hardware, drivers, audio activity, enabled modules and running tasks. The goal is to let JARVIS coexist comfortably with gaming, streaming and other demanding foreground work.

## See it in action

<p align="center">
  <img src="docs/media/screenshot-main.png" alt="Updated JARVIS desktop interface with its live holographic galaxy core" width="80%">
</p>

<p align="center">
  <img src="docs/media/screenshot-controls.png" alt="JARVIS quick controls" width="49%">
  <img src="docs/media/screenshot-settings.png" alt="JARVIS system settings" width="49%">
</p>

<p align="center"><em>The updated desktop interface, quick controls and system configuration.</em></p>

<p align="center">
  <img src="docs/media/demo-solar-system.gif" alt="JARVIS 3D solar system lesson" width="49%">
  <img src="docs/media/demo-atom.gif" alt="JARVIS 3D atom lesson" width="49%">
</p>

<p align="center"><em>The 3D lessons above were captured from JARVIS's own visual renderer
(solar system and atom scenes), without audio. Drag to rotate, press ESC to clear.
A demo video with live voice narration will be added.</em></p>

## Requirements

- Windows 10 or 11, 64-bit.
- Internet access and your own Gemini API key for live voice conversation.
- A microphone and speakers/headphones for voice features.
- The basic holographic avatar is software-rendered and does not require a
  dedicated GPU. Advanced 3D experiences depend on graphics hardware and
  drivers.
- The Chromium Headless Shell used by browser QA is included in the installer.
  Interactive browsing control requires Chrome, Edge, or Firefox installed on
  Windows.
- A validated minimum RAM requirement has not yet been established, so we do
  not publish an unsupported number.

The Windows installer remains available for Windows 10/11 x64. macOS 14.4+ users can use the native DMGs linked above. Linux users can install from source using INSTALLATION.md.

## Install on Windows

1. Download JARVIS-Setup.exe using the link at the top of this page.
2. Run the installer. It installs JARVIS under your user profile and does not
   require administrator privileges.
3. Launch JARVIS from the shortcut.
4. On first launch, enter and validate your own Gemini API key.

### Automatic updates

Starting with **v0.3.1**, installed Windows and macOS apps check for stable
releases in the background and offer updates from the JARVIS tray/menu-bar
menu. The app downloads the official platform package, verifies its SHA-256
digest and asks for your approval before installing and restarting.

On Windows, Inno Setup updates the existing per-user installation. On macOS,
JARVIS replaces its own app bundle after it closes; when the app is in
**/Applications**, macOS may request administrator approval. Memory,
credentials and local settings are preserved on both platforms.

Windows users on v0.3.0 can update directly from JARVIS. Users on v0.2.1 or
older must install the new package manually once. macOS users on v0.2.1 must
install v0.3.1 manually once; subsequent stable updates can be applied in-app.

Create or manage your key in
[Google AI Studio](https://aistudio.google.com/apikey). JARVIS unlocks the main
interface only after Google accepts the key.

The installer does not enable wake-word listening or configure JARVIS to start
with Windows. Those options remain under the user's control in app settings.

## What JARVIS can do

- **Talk and listen:** live voice conversations, spoken responses, configurable
  voice and audio devices, global push-to-talk, microphone controls, and optional
  local wake-word activation. macOS global keyboard access requires Input Monitoring permission.
  If Control+Space is assigned to switching input sources on your Mac, reassign
  that system shortcut under Keyboard → Keyboard Shortcuts → Input Sources.
- **Draw to ask:** hold Control+Shift, circle any desktop area, speak, and release to send that exact region to JARVIS; supported on Windows and macOS (macOS also requires Input Monitoring and Screen Recording permissions).
- **Control the desktop:** inspect visible applications, interact with
  accessible controls, use mouse/keyboard automation, capture the screen,
  manage windows, and annotate the desktop with visual pointers.
- **Work with files:** open, inspect, search, create, move, copy, rename and
  delete files; process a file explicitly selected or dropped into JARVIS.
- **Browse the web:** navigate websites, search, click, type, scroll, read pages,
  manage tabs, play YouTube media, and look up weather and flight options.
- **Build software:** edit and explain code, create new projects, work on
  existing projects through coding agents, run checks, and use the separate
  JARVIS Agent workbench.
- **Remember and organize work:** local conversation history, semantic memory,
  project context, reminders, recurring routines, focus sessions, and
  background tasks. Memory writes are atomic and include backup/quarantine
  recovery; see [memory integrity and recovery](docs/memory-integrity.md).
- **Work toward goals:** the Mission Commander turns an outcome into a
  checklist, carries out approved multi-step work, checkpoints progress and
  reports what was verified or blocked.
- **Perception and proactivity:** on-demand system, process, window and screen
  snapshots; optional one-shot visual descriptions (no continuous recording);
  and opt-in watches for CPU, memory, disk, processes, Home Assistant entities and unified MQTT/Home Assistant ecosystem health.
  Watches can start a user-defined mission when a condition is met.
- **Smart home:** optional Home Assistant and MQTT integrations for device discovery,
  proactive alerts, read-only cross-layer MQTT broker/device, LWT availability, heartbeat freshness and Home Assistant health diagnostics, room- and
  floor-aware grouped controls, climate control (temperature, HVAC/fan/swing
  modes and presets), lights, switches, media
  players and fans. Compatible Echo devices can receive JARVIS voice
  announcements; Home Assistant can also expose selected devices to Alexa.
  Group controls preview the exact devices and require explicit HUD approval.
  See
  [climate and Alexa setup](docs/smart-home-climate-alexa.md).
- **Teach visually:** holographic 3D scenes, annotated diagrams, guided visual
  lessons, and dedicated chess assistant, coach, and teacher tools.
- **Extend the assistant:** 39 third-party Skills are redistributed with their
  original licences; optional provider, GitHub, Cloudflare, dashboard, and
  desktop-agent integrations are documented separately.

The complete action catalogue is in FEATURES.md. Skill origins and licence
status are in SKILLS.md.

### macOS input permissions

For global push-to-talk, enable **JARVIS** under **System Settings → Privacy & Security → Input Monitoring**, then restart JARVIS. The desktop drawing gesture also needs **Screen Recording** permission so JARVIS can attach the circled screen area. The keyboard monitor is listen-only and does not block macOS shortcuts. If Control+Space is assigned to switching input sources, change that shortcut under **Keyboard → Keyboard Shortcuts → Input Sources**.

## Home Assistant and environmental watches

Home Assistant is optional. Create a long-lived access token in your own Home
Assistant profile, then configure these process environment variables before
starting JARVIS:

- JARVIS_HOME_ASSISTANT_URL — your local Home Assistant URL (for example
  http://homeassistant.local:8123) or an HTTPS URL.
- JARVIS_HOME_ASSISTANT_TOKEN — the long-lived access token. Never commit it,
  paste it into a mission, or include it in a bug report.

The adapter exposes a narrow allow-list of light, switch, climate,
media-player and fan services. Climate controls include target temperature,
HVAC/fan/swing modes and presets when the entity supports them; JARVIS validates
each option against the device and verifies the reported state after commands.
Compatible Echo devices can receive confirmed JARVIS announcements through
Home Assistant's Alexa Devices integration. Selected Home Assistant entities
can also be exposed to Alexa as a separate voice interface. Locks, alarms,
covers, garage doors and arbitrary services are not controllable. Environmental
watches are off until the user creates them.

See [docs/smart-home-climate-alexa.md](docs/smart-home-climate-alexa.md) for
setup and limitations, and docs/intelligence-core.md for the broader system.
## Security and privacy — quick summary

- JARVIS can interact with files, applications, the mouse, keyboard and browser.
- Sensitive operations use authorization controls and confirmation prompts;
  review an operation before approving it.
- Do not run JARVIS as administrator unless a specific feature genuinely
  requires it.
- Wake-word listening and Windows auto-start are optional and are not enabled
  by the installer.
- JARVIS is not offline-only: voice audio is sent to Gemini; files and screen
  or camera content may be sent to the active provider when you request those
  features.

The Gemini API key is stored in the operating system's native credential
vault (Windows Credential Locker, macOS Keychain, or Linux Secret Service /
KWallet). It is not written to config/api_keys.json. Existing plaintext keys
are migrated on first access and removed from the JSON file only after the
vault confirms the new copy. If no supported vault is available, JARVIS fails
closed and preserves the legacy file instead of saving a plaintext key.
See SECURITY.md for details.

## Optional components

- **Stockfish:** chess features require a separately downloaded Stockfish UCI
  engine. The executable is not bundled in this repository.
- **OpenCode / Codex:** coding-agent workflows require their respective CLI
  installations and user sign-in.
- **Cloudflare reminders:** deploy the optional Worker and D1 database using
  your own Cloudflare account and secrets.
- **Remote dashboard:** pair a phone with the local dashboard from JARVIS
  settings; keep the pairing code private.
- **Local wake word and local speech:** optional model/runtime downloads.
- **Other providers and services:** configure each provider's own key or
  account in JARVIS settings.

## Source installation and development

To install from source, use macOS/Linux, or contribute to the project, see
INSTALLATION.md. This route requires Python 3.11–3.13, Git and dependency setup.

## Licensing and attribution

- Original JARVIS source code is licensed under the MIT License (LICENSE),
  copyright blaackwood.
- Third-party Skills, assets, engines, libraries, and dependencies retain
  their original licences. See THIRD_PARTY_NOTICES.md and SKILLS.md.
- Three Skill entries without an explicit redistribution licence at
  their pinned commit are reference-only and are not copied here.

The JARVIS MIT licence does not relicense any third-party component.

Version history: [CHANGELOG.md](CHANGELOG.md).
