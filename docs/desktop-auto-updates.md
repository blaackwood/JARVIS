# Windows and macOS installers and automatic updates

The desktop release is published as one GitHub Release after all three native
builds and their validations have succeeded:

- Windows 10/11 x64: Inno Setup installer, JARVIS-Setup.exe.
- macOS Apple Silicon: DMG installer and a versioned ZIP containing JARVIS.app.
- macOS Intel: DMG installer and a versioned ZIP containing JARVIS.app.

Each release also includes version-to-version file-level delta packages for
Windows, macOS Apple Silicon and macOS Intel. The full installers and macOS app
ZIPs remain published as fallback and manual-recovery packages.

The application version lives in core/version.py. A stable tag such as v0.3.3
must match that version. The tag-driven workflow builds Windows and both native
macOS architectures, generates deltas against the latest stable release,
verifies the checksums and app bundles, and publishes all assets together. The
separate manual macOS workflow is for build validation only; it does not
publish releases.

## In-app update behavior

Installed Windows and macOS apps check the latest stable GitHub Release after
startup and approximately every twelve hours while running. Successful checks
are cached for twelve hours. The tray/menu-bar menu also contains
"Check for updates" for a manual check.

An available update is offered to the user. Nothing is installed without
confirmation. The updater prefers a delta package built from exactly the
installed version. It downloads only files that are new or whose contents or
permissions changed, plus a small manifest listing files to remove. Unchanged
files are left in place. If the exact base-version delta is unavailable, the
updater uses the matching full installer or app ZIP instead. Skipped versions
never receive an incorrectly chained delta.

The archive itself is verified against GitHub's SHA-256 digest. The manifest,
platform, architecture, source/target versions, paths and individual file
hashes are checked before changes are applied. The detached installer checks
the package digest again after the app exits, before touching the installation.
File replacements are staged, existing files are backed up, and failures
trigger rollback. User data and credentials are excluded from delta operations.

### Windows

The updater applies only the changed files inside the existing per-user
installation directory. It closes JARVIS, stages the changed files, verifies
each payload hash, backs up files being replaced or removed, applies the
delta, then starts JARVIS again. If an operation or immediate restart fails,
the previous files are restored. Application memory, conversation history,
credentials, settings, reports, workspace data and user-added Playwright browser caches are not part of the delta. The bundled Chromium Headless Shell under ms-playwright/chromium_headless_shell-* is application runtime and is updated only when its files change; other browser-cache folders are left untouched.
Existing files under custom agents, plugins, skills and tools are never
overwritten or removed. Newly introduced built-in files in those directories
are added only when the destination file does not already exist.

### macOS

The updater chooses the delta that matches both the Mac's architecture and
the installed base version:

- JARVIS-<version>-from-<base>-macOS-arm64.delta.zip for Apple Silicon.
- JARVIS-<version>-from-<base>-macOS-x86_64.delta.zip for Intel.

Only files under the existing JARVIS.app bundle are eligible. Existing custom
agents, plugins, skills, tools and config files in the app's Resources folders
are never overwritten or removed; newly introduced built-in files are added
only if the destination does not already exist. The app's signature metadata
is regenerated after patching and the resulting bundle is verified before
the update is considered complete. Symbolic links are handled as links, not
copied as regular files. Files that are unchanged are not downloaded or overwritten.

The complete architecture-specific ZIP remains available when a Mac is on an
older version for which no exact delta was built. The DMG remains the manual
installation and recovery package.

When the app is installed in a user-writable location, the replacement runs
without elevation. If it is in a protected location such as /Applications,
macOS requests administrator authorization before changing the app. JARVIS
then reopens the updated app.

macOS settings, memory, credentials and other mutable state live in
~/Library/Application Support/JARVIS. They are not inside JARVIS.app and are
never part of either update package.

## One-time migration to incremental updates

The updater already shipped in v0.3.2 only understands complete installers and
app archives. Therefore, the first release that introduces delta support must
be installed once through the existing full-package updater (or manually).
That update installs the new delta-aware updater. Starting with the following
release, users who are on the immediately previous version receive only the
changed files. Users who skip a version still get a safe full-package update.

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
