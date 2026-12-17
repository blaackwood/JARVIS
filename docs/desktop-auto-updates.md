# Windows and macOS installers and automatic updates

The desktop release is published as one GitHub Release after all three native
builds and their validations have succeeded:

- Windows 10/11 x64: Inno Setup installer, JARVIS-Setup.exe.
- macOS Apple Silicon: DMG installer and a versioned ZIP containing JARVIS.app.
- macOS Intel: DMG installer and a versioned ZIP containing JARVIS.app.

The application version lives in core/version.py. A stable tag such as v0.3.1
must match that version. The tag-driven workflow builds Windows and both native
macOS architectures, verifies the installer checksums and app bundles, and then
publishes every platform asset in a single release step. The separate manual
macOS workflow is for build validation only; it does not publish releases.

## In-app update behavior

Installed Windows and macOS apps check the latest stable GitHub Release after
startup and approximately every twelve hours while running. Successful checks
are cached for twelve hours. The tray/menu-bar menu also contains
"Check for updates" for a manual check.

An available update is offered to the user. Nothing is installed without
confirmation. The update package is downloaded from the official JARVIS
GitHub Release, verified against the SHA-256 digest returned by GitHub, and
rejected when incomplete, oversized, redirected to an untrusted host or
checksum-mismatched.

### Windows

The updater downloads JARVIS-Setup.exe and lets Inno Setup perform the in-place
upgrade in the existing per-user installation directory. JARVIS is relaunched
after the installer finishes. User memory, conversation history, credentials
and configuration stay outside the installer payload.

### macOS

The updater chooses the ZIP that matches the Mac's architecture:

- JARVIS-<version>-macOS-arm64.zip for Apple Silicon.
- JARVIS-<version>-macOS-x86_64.zip for Intel.

Before launching the updater, JARVIS checks the ZIP for path traversal,
unexpected top-level entries, excessive expanded size, the expected bundle
identifier and the release version recorded in Info.plist. After the current
JARVIS process exits, the helper extracts the app, stages a replacement beside
the installed app bundle, verifies its ad-hoc signature, and swaps it into
place with a rollback path if the replacement fails.

When the app is installed in a user-writable location, the replacement runs
without elevation. If it is in a protected location such as /Applications,
macOS requests administrator authorization before replacing the app. JARVIS
then reopens the updated app.

macOS settings, memory, credentials and other mutable state live in
~/Library/Application Support/JARVIS. They are not inside JARVIS.app and are
not part of the update ZIP, so replacing the app bundle does not remove them.

## One-time migration

The macOS release before 0.3.1 did not contain the in-app updater. Users on
v0.2.1 must install v0.3.1 manually once. Future stable macOS releases can then
be downloaded, verified and installed from JARVIS.

Windows v0.3.0 already includes the Windows updater and can update directly to
v0.3.1. Users on v0.2.1 or older must install a Windows package containing the
updater once.

## Signing and platform notes

The Windows installer is not currently code-signed. SHA-256 verification
protects the downloaded package against transport or asset corruption, but it
does not replace a publisher code-signing certificate or remove SmartScreen
warnings.

The macOS app bundles are ad-hoc signed so their internal code integrity can
be verified, but they are not Developer ID signed or notarized. First-open
Gatekeeper warnings may therefore appear. A future Developer ID signing and
notarization setup requires Apple Developer credentials.

The source installation path is unchanged.
