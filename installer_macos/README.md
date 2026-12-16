# macOS installer

Requires macOS 14.4 or newer. PyQt6/Qt 6.12 sets that minimum deployment target.

The macOS release is built on native GitHub Actions runners, one build for Apple
Silicon (arm64) and one for Intel (x86_64). Each build produces a drag-to-
Applications disk image:

- JARVIS-<version>-macOS-arm64.dmg
- JARVIS-<version>-macOS-x86_64.dmg

The build uses Python 3.13, PyInstaller, PyQt6, PortAudio and Playwright's
Chromium headless shell. It does not package Windows wake-word/tray executables
or the Windows Stockfish binary.

## Local build

On a Mac with Xcode Command Line Tools and Homebrew:

    brew install portaudio
    python3.13 -m pip install --upgrade pip
    JARVIS_MAC_ARCH="$(uname -m)" JARVIS_VERSION=0.2.1 ./installer_macos/build.sh

The DMG is written to installer_macos/release/. The first launch copies the
application's runtime resources into:

    ~/Library/Application Support/JARVIS

API keys, settings, memory, plugins, tasks and reports remain in that user
directory across application upgrades. They are not written into /Applications.

## First launch permissions

JARVIS asks for microphone and camera access when those features are used.
Computer control and screen understanding also require permissions under
System Settings → Privacy & Security:

- Accessibility for keyboard and mouse control.
- Screen & System Audio Recording (or Screen Recording, depending on macOS
  version) for screenshots and screen understanding.

The application does not enable automatic startup or wake-word listening by
default. On macOS, closing JARVIS stops the desktop session; the Windows-only
background wake listener is not included.

## Gatekeeper and signing

The initial public build is ad-hoc signed for bundle integrity checks. It is
not signed with an Apple Developer ID and is not notarized. macOS may therefore
show a first-open warning. To open a downloaded build, use Finder's Open action
from the app's context menu and confirm the prompt.

A Developer ID Application certificate and notarization credentials are needed
to publish a notarized build that opens without this warning. No signing secret
is stored in the source tree.
