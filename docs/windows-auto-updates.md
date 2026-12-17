# Windows installer and automatic updates

The Windows x64 installer uses the same application version as the desktop
window: core/version.py. A stable Git tag such as v0.3.0 starts the Windows
release workflow. It verifies that the tag and app version match, builds the
PyInstaller package, compiles the Inno Setup installer, then publishes the
installer and its SHA-256 checksum to GitHub Releases.

## In-app update behavior

- The packaged Windows app checks the latest stable GitHub Release after
  startup and repeats the check about every twelve hours while running.
  Successful checks are cached for twelve hours per installation.
- The tray menu contains "Check for updates" for a manual check.
- An available update is offered to the user. It is never installed without
  confirmation.
- The app downloads the official JARVIS-Setup.exe release asset, verifies the
  SHA-256 digest returned by the GitHub Releases API, and rejects partial,
  oversized, redirected-to-untrusted-host or checksum-mismatched downloads.
- The verified installer performs the upgrade in the existing per-user
  installation directory and launches JARVIS again after updating.

The updater does not replace files itself. Inno Setup remains responsible for
the file replacement, preserving the existing per-user installation behavior.
User credentials, memory, conversation history and local configuration are
not bundled in release packages. The updater cache lives under the user's
local application-data directory and is separate from the installation.

## One-time migration

Versions before 0.3.0 do not contain the in-app updater. A user currently on
v0.2.1 or older must install v0.3.0 once from the official GitHub Release.
After that, future stable Windows releases can be downloaded, verified and
installed from inside JARVIS.

The Windows installer is not currently code-signed. SHA-256 verification
protects the downloaded package against transport or asset corruption, but it
does not replace a publisher code-signing certificate or remove SmartScreen
warnings.

## Platform scope

Automatic installation is Windows-only. macOS releases continue to use their
separate DMG workflow and are not updated by the Windows updater. The manual
source installation is unchanged.
