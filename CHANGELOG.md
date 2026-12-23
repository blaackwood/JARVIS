# Changelog

All notable changes to JARVIS are documented here.

## [0.4.7] - 2026-12-23

### Added
- Full portable-state synchronization between paired Windows and macOS desktops: routines, task metadata/checkpoints, conversation archive, portable preferences, the study-progress SQLite database, profile notes, news history and Markdown reports.
- A versioned app-state snapshot alongside long-term memory and project notes, with three-way merges and conflict records for independent edits.
- Consistent SQLite snapshots using SQLite's online backup API, plus guards that preserve local edits made while a cloud sync is in flight.

### Security and platform boundaries
- API keys, provider/plugin credentials, Worker tokens, pair codes, native credential-vault entries, audio devices, OS identifiers and display settings remain local to each installation.
- Reminder jobs keep using the dedicated cloud reminder endpoint; native scheduler IDs are never copied between macOS and Windows.
- Added regression coverage for empty-device seeding, concurrent changes, task checkpoint transfer, credential filtering and SQLite sync safety.

### Documentation
- Added the full-state sync scope, pairing order, conflict behavior and local-only data boundaries to docs/full-state-sync.md.

## [0.4.2] - 2026-12-22

### Added
- A Windows native desktop end-to-end test that launches an isolated WinForms application, locates controls through UI Automation, types and clicks through JARVIS screenact, and verifies the visible postcondition.
- A desktop-autonomy acceptance map documenting the four modes, permission scopes, execution cycle, security boundaries, undo coverage and platform limitations.
- Regression coverage for startup-inventory scope routing and the visible desktop-action lifecycle indicator.
- A privacy-minimal append-only action journal and read-only action_history capability.
- Restart-safe undo descriptors for supported file creation, copy, move, rename, write and desktop-organization operations, with before-image integrity checks and crash-recovery safeguards.
- Mission postcondition checks for visible text and the expected foreground application/window using the operating-system accessibility tree.

### Improved
- Live Mission Commander missions can use the desktop and browser control tools through the same authorization, permission and emergency-stop path as direct actions.
- System perception now reports optional temperature/GPU readings and an opt-in, privacy-minimal startup-program inventory.
- Startup inventory requests the central `processes` permission scope before observation is dispatched.
- Persistent automation requires HUD confirmation by default; legacy stored allows are not treated as explicit user consent.
- Windows CI now exercises native desktop perception/input and visible postconditions in addition to the unit and updater suites.
- Native desktop emergency-stop coverage, cooperative interruption, and file undo conflict protection.

## [0.4.1] - 2026-12-22

### Added
- A cumulative Windows incremental package from v0.3.4, allowing existing v0.3.4 installations to upgrade directly without downloading the full Setup.exe.
- Resumable update downloads, verified against the release SHA-256 digest before installation.
- Live update progress with transferred megabytes, percentage and transfer speed.
- A visible cyan pointer in the browser automation window and gradual cursor movement before browser clicks and typing.
- Cooperative emergency-stop checks during long desktop typing and cancellation of pending browser automation calls.

### Improved
- Manual update checks are no longer silently dropped while an automatic check is in progress.
- Desktop activity messages can identify the active app/action without logging typed content or form values.

## [0.3.9] - 2026-12-22

### Fixed
- Keep the three original starter satellites visible whenever there is no queued or running background task, even if the history contains completed tasks.
- Preserve the original galaxy, stars, colored accents and orbital task visual; no redesign of the Home hologram.

### Added
- Regression tests for the empty-state satellite cards and live-task replacement.

## [0.3.8] - 2026-12-22

### Added
- Added a visible UPDATE button directly to the embedded Settings workspace navigation, available from Initial setup and every other settings page.
- Added a UI regression check ensuring the real embedded workspace exposes and wires the updater action.

### Fixed
- Placed the update action in the settings interface that users actually see; the underlying holographic settings canvas is covered by the embedded workspace.

## [0.3.7] - 2026-12-22

### Added
- Restored the three original starter-task satellites when no background tasks exist. They are templates only and require the user to review and start them.
- Added a visible JARVIS update check to the in-app Settings screen, next to the existing tray-menu updater.
- Made macOS delta generation optional when a prior full macOS ZIP baseline does not exist; the signed/checksummed full app ZIP remains available to the updater.

### Improved
- Clicking an original starter task now prefills its task request for review instead of silently doing nothing.
- Release validation requires the Windows delta but accepts verified full macOS packages when no compatible delta baseline is published.

## [0.3.6] - 2026-12-22

### Added
- Added a persistent, one-time full desktop access grant with an explicit JARVIS HUD consent and immediate revocation.
- Enabled the grant to cover the existing screen, mouse/keyboard, application, browser, filesystem, development and process workflows.
- Expanded task-scoped live screen observation to one frame per second by default, with 15-minute default sessions and a 30-minute maximum.

### Improved
- Local computer-control tools are blocked until the user grants access; the grant remains saved across restarts and routine updates.
- Full access extends file operations beyond the home directory, while respecting operating-system permissions and administrator controls.
- Multi-step desktop workflows are instructed to observe fresh frames, verify results and stop live observation when finished.

### Safety
- Kept password-field protections, default-deny for unknown high-impact actions, and existing confirmation for destructive operations and external commitments.
- Screen frames are sent to the configured AI provider only during an active screen task; no screen recording is saved.

### Tests and documentation
- Added coverage for grant/revoke persistence, HUD consent, desktop-action gating, expanded filesystem scope and screen-stream timing.
- Documented permission behavior and platform limitations in docs/desktop-access.md.

## [0.3.5] - 2026-12-22

### Fixed
- Fixed Windows startup when the holographic visual folder was missing from the packaged installer.
- Included the runtime visual_novo assets in the Windows package and added build-time checks for the required holographic files.
- Made startup diagnostics use the operating system's temporary directory instead of Unix-only /tmp paths.

### Reliability
- Added regression tests for Windows visual packaging and cross-platform startup diagnostics.
## [0.3.4] - 2026-12-21

### Added
- A dedicated study workbench with Rank Estudos question practice, guided learning paths, a saved study library and targeted remediation.
- Interactive visual lessons, visual boards and quiz-answer controls integrated into the desktop study experience.

### Improved
- Clearer on-screen answers and study-coach guidance, with refinements to the holographic workspace, HUD, avatar and live visual skin.
- Reliability and usability updates across web search, speech, cloud authorization, memory/configuration and health checks.

### Tests
- Expanded automated coverage for the study engine, workbench, learning paths, question-bank integration, study library, remediation and visual quiz interactions.

## [0.3.3] - 2026-12-17

### Added
- File-level incremental update packages for Windows x64, macOS Apple Silicon and macOS Intel. When upgrading from the immediately previous stable release, JARVIS downloads only files that changed instead of replacing the complete application package.

### Reliability and safety
- Delta packages and individual payload files are verified with SHA-256 before installation. Updates stage changes, back up replaced or removed files, and roll back if application fails.
- User data, credentials, existing custom agents, plugins, tools and configuration are preserved. The bundled Windows Chromium Headless Shell is updated when its managed version changes; unrelated browser-cache content is left untouched.
- Full installers and app archives remain available as a fallback for skipped versions and recovery.

### Platform notes
- Existing v0.3.2 installations must perform one full-package update to receive the delta-capable updater. Subsequent consecutive stable releases can use file-level deltas.
- macOS incremental packages are architecture-specific and retain the existing user-data location outside the application bundle.


## [0.3.2] - 2026-12-17

### Added
- Global F4 microphone mute on macOS using a passive, listen-only Quartz event tap; Windows global mute remains unchanged.
- Global macOS push-to-talk and Control+Shift desktop ink gesture support while JARVIS is unfocused, with explicit Input Monitoring and Screen Recording permission requirements.
- Platform-native keyboard shortcut mapping for computer control, including Command on macOS and Ctrl on Windows.

## [0.3.1] - 2026-12-17

### Added
- Unified Windows and macOS stable-release publishing: Windows x64, macOS Apple Silicon and macOS Intel packages are built and published together only after all platform validations pass.
- macOS in-app updates using a versioned ZIP of the matching JARVIS.app bundle, GitHub SHA-256 verification, safe bundle identity/version checks, rollback-aware replacement and relaunch.
- macOS updater permission handling: user-writable app locations update directly; protected locations such as /Applications request macOS administrator authorization.

### Reliability and security
- macOS update ZIP paths are checked for traversal, unexpected top-level entries, oversized expansion and mismatched bundle identity/version before installation.
- macOS user data remains in ~/Library/Application Support/JARVIS and is not part of app-bundle replacement.
- The standalone macOS validation workflow no longer publishes a stale Windows installer alongside manual builds.
- Existing Windows updater behavior remains available and now targets the unified cross-platform 0.3.1 release.

### Platform notes
- macOS 14.4 or newer is supported on Apple Silicon and Intel. The initial install from v0.2.1 must be performed manually; later stable releases can be applied in-app.
- macOS app bundles remain ad-hoc signed, not Developer ID signed or notarized; first-open Gatekeeper warnings may appear.

## [0.3.0] - 2026-12-17

### Added
- Windows in-app update checks against stable GitHub Releases, with opt-in installation after SHA-256 verification.
- A tag-driven Windows x64 packaging workflow that builds and publishes the installer and checksum from the matching application version.
- A hardware-free IoT simulation lab and expanded cross-module integration smoke coverage.

### Reliability and security
- Automatic update downloads are bounded, restricted to official GitHub release URLs and rejected when incomplete or checksum-mismatched.
- Inno Setup performs upgrades in place and relaunches JARVIS without bundling local credentials, memory or configuration.
- The updater checks at startup and periodically, with a per-installation check cache; manual checks remain available from the Windows tray menu.

### Platform notes
- Users on v0.2.1 or older must install v0.3.0 manually once to receive the in-app updater. Subsequent stable Windows updates can be installed from JARVIS.
- The macOS package remains v0.2.1; this Windows release does not rebuild macOS artifacts.

### Intelligence and integrations
- Unified JARVIS Intelligence Core: persistent Mission Commander plans, policy-gated desktop execution, on-demand perception, opt-in environmental watches and proactive mission triggers.
- Optional Home Assistant integration with an explicit allow-list for reversible light, switch, climate, media-player and fan services.
- Automated tests for mission planning, watch persistence/cooldowns, authorization classification and Home Assistant service boundaries.

### Security and privacy
- Background missions use the existing ActionRegistry authorization and confirmation path; messaging, purchases, bookings and publishing tools are excluded.
- Screen/camera capture is not continuous. Environmental polling starts only after the user creates a watch.
- Home Assistant credentials use the operating system's credential vault.
- Gemini API keys are migrated from legacy plaintext config into the native OS credential vault; desktop, actions and auxiliary services now read them through one secure credential API.
- Cloud settings synchronization no longer transfers the desktop Gemini API key to the remote server.
## [0.2.1] - 2026-12-16

### Added
- Native macOS disk-image installers for Apple Silicon and Intel; macOS 14.4 or newer is required.
- A per-user Application Support data directory so settings, API keys, memory, plugins, tasks and reports survive app upgrades.
- macOS permission descriptions for microphone, camera, screen capture and Apple Events.
- GitHub Actions builds and verifies the app bundle and disk image on native macOS runners.
- The Humanizer skill from blader/humanizer, including its MIT licence and provenance entry.

### Platform notes
- The macOS build does not include the Windows-only wake-word tray daemon or Windows Stockfish binary. Closing the Mac app ends the desktop session; background tasks can still be handed to the task worker.
- The existing Windows installer is retained in the release without a rebuild.
- The initial macOS build is ad-hoc signed and not notarized. Gatekeeper may show a first-open warning.

## [0.2.0] - 2026-11-23

### Added
- Persistent application language selection: English (US) by default, with Brazilian Portuguese available in Identity settings.
- Consistent localization for HUD modules, status states and keyboard shortcuts.
- Documentation for low-overhead background operation and the separate wake-word worker; the source tree also includes an optional native C++ listener for local builds.

### Performance notes
- A Windows Task Manager snapshot of the development-only native JarvisWakeNative.exe recorded 0.8% CPU and 21.4 MB RAM. The public installer ships the separate JARVIS-Wake.exe Python listener; the native snapshot is not a benchmark of the packaged listener or the whole app.

## [0.1.0] — 2026-11-23

First public Windows installer release.

### Added
- Windows 10/11 x64 per-user installer with Start Menu shortcut.
- Bundled Python 3.13 runtime and application dependencies; Python and Git are not required on the target PC.
- Dedicated JARVIS desktop executable, optional wake-word worker and background task worker.
- Playwright Chromium Headless Shell for local browser QA, with upstream licensing notices retained.
- Brazilian Portuguese and English installation and feature documentation.
- SHA-256 checksum for the Windows installer.

### Privacy and security
- The installer does not enable wake-word listening or register Windows auto-start.
- Users can opt in to those settings from the application.
- No developer API key, personal memory, conversation history, or private local configuration is shipped.
- Gemini API credentials are stored in the operating system's native credential vault; legacy plaintext config keys are migrated only after a verified vault write.
- The installer is not code-signed; Windows SmartScreen may display an unrecognized-app warning.

### Requirements and optional integrations
- Windows 10/11, 64-bit; internet access and a user-owned Gemini API key for live voice.
- Microphone and speakers/headphones for voice features.
- Interactive browser control uses Chrome, Edge or Firefox already installed by the user. The bundled Headless Shell is for browser QA.
- Stockfish, OpenCode/Codex, Cloudflare, remote pairing, alternate providers and the separate Electron JARVIS Agent shell require separate setup and/or accounts.
- macOS/Linux users should use the manual source installation documented in INSTALLATION.md.

### Licensing
- Original JARVIS source code is MIT-licensed by blaackwood.
- Third-party Skills, packages, runtimes, Chromium components and assets retain their own upstream licences and notices. See THIRD_PARTY_NOTICES.md and SKILLS.md.
