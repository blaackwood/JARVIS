#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARCH="$JARVIS_MAC_ARCH"
VERSION="$JARVIS_VERSION"
BUILD_NUMBER="$GITHUB_RUN_NUMBER"
B="$ROOT/installer_macos/build"
DIST="$B/dist"; WORK="$B/work"; STAGING="$B/dmg"; APP="$DIST/JARVIS.app"
TASK_DIST="$B/task-worker"; OUT="$ROOT/installer_macos/release"
DMG="$OUT/JARVIS-$VERSION-macOS-$ARCH.dmg"
ZIP="$OUT/JARVIS-$VERSION-macOS-$ARCH.zip"

case "$ARCH" in arm64|x86_64) ;; *) echo "Use arm64 or x86_64." >&2; exit 2;; esac
for tool in python3 brew iconutil hdiutil; do command -v "$tool" >/dev/null || { echo "$tool is required." >&2; exit 2; }; done
mkdir -p "$B" "$OUT"; rm -rf "$DIST" "$STAGING" "$TASK_DIST" "$B/JARVIS.spec" "$B/JARVIS-Tasks.spec"
rm -f "$DMG" "$DMG.sha256" "$ZIP" "$ZIP.sha256"
CODE_VERSION="$(sed -nE 's/^APP_VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"$/\1/p' "$ROOT/core/version.py")"
[[ -n "$CODE_VERSION" && "$VERSION" == "$CODE_VERSION" ]] || { echo "JARVIS_VERSION ($VERSION) does not match core/version.py ($CODE_VERSION)." >&2; exit 1; }
mkdir -p "$DIST" "$WORK" "$STAGING" "$TASK_DIST"

# Bundle PortAudio so users do not need Homebrew on the destination Mac.
brew list --versions portaudio >/dev/null 2>&1 || brew install portaudio
PORTAUDIO="$(brew --prefix portaudio)/lib/libportaudio.2.dylib"
test -f "$PORTAUDIO" || { echo "PortAudio dylib missing: $PORTAUDIO" >&2; exit 1; }

if [[ "${JARVIS_BUILD_DEPS_READY:-0}" != "1" ]]; then
  python3 -m pip install --upgrade pip
  python3 -m pip install -r "$ROOT/requirements.txt" pyinstaller
else
  echo "Using the verified Python build environment prepared by CI."
fi

# Restore timestamps for unchanged tracked inputs so PyInstaller can reuse
# its Analysis cache across ephemeral GitHub runners.
python3 - "$ROOT" "$WORK/jarvis-source-mtimes.json" <<'PYTHON'
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
manifest_path = Path(sys.argv[2])
try:
    previous = json.loads(manifest_path.read_text(encoding="utf-8"))
except (OSError, ValueError, TypeError):
    previous = {}

tracked = subprocess.run(
    ["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE
).stdout.split(b"\0")
current = {}
restored = 0
for raw_name in tracked:
    if not raw_name:
        continue
    name = os.fsdecode(raw_name)
    path = root / name
    if not path.is_file() or path.is_symlink():
        continue
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    old = previous.get(name)
    stat = path.stat()
    if isinstance(old, dict) and old.get("sha256") == digest:
        try:
            os.utime(path, ns=(stat.st_atime_ns, int(old["mtime_ns"])))
            stat = path.stat()
            restored += 1
        except (OSError, KeyError, TypeError, ValueError):
            pass
    current[name] = {"sha256": digest, "mtime_ns": stat.st_mtime_ns}

manifest_path.parent.mkdir(parents=True, exist_ok=True)
manifest_path.write_text(json.dumps(current, sort_keys=True), encoding="utf-8")
print(f"PyInstaller cache: restored stable timestamps for {restored}/{len(current)} unchanged tracked files.")
PYTHON

# Validate the native Quartz/CoreFoundation bindings and the cross-platform
# input implementation on the actual macOS build runner (no input permission
# is requested by these mocked tests).
python3 - <<'PY'
import Quartz
import CoreFoundation
required = (
    "CGEventTapCreate", "CGEventTapEnable", "CGEventGetFlags",
    "CGEventGetLocation", "CGEventGetIntegerValueField",
    "kCGEventTapOptionListenOnly", "kCGEventKeyDown", "kCGEventKeyUp",
    "kCGEventFlagsChanged", "kCGEventFlagMaskControl", "kCGEventFlagMaskShift",
)
missing = [name for name in required if not hasattr(Quartz, name)]
if missing:
    raise SystemExit(f"Quartz input APIs missing: {', '.join(missing)}")
if not hasattr(CoreFoundation, "CFMachPortCreateRunLoopSource"):
    raise SystemExit("CoreFoundation run-loop support is missing")
print("macOS Quartz/CoreFoundation input APIs are available")
PY
PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" python3 -m unittest discover -s "$ROOT/tests" -p "test_macos_global_input.py" -v

# Bundle only Playwright's headless Chromium shell; interactive control uses the
# browser already installed by the user. CI caches it by exact Playwright version and architecture.
export PLAYWRIGHT_BROWSERS_PATH="$B/ms-playwright"
if [[ "${JARVIS_PRESERVE_PLAYWRIGHT_CACHE:-0}" != "1" ]]; then rm -rf "$PLAYWRIGHT_BROWSERS_PATH"; fi
mkdir -p "$PLAYWRIGHT_BROWSERS_PATH"
python3 -m playwright install --only-shell chromium

ICONSET="$B/JARVIS.iconset"; rm -rf "$ICONSET"; mkdir -p "$ICONSET"
python3 - "$ROOT/config/jarvis.ico" "$ICONSET" <<'PY'
import sys
from pathlib import Path
from PIL import Image

src = Image.open(sys.argv[1]).convert("RGBA")
canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
src.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
canvas.alpha_composite(src, ((1024-src.width)//2, (1024-src.height)//2))
target = Path(sys.argv[2])
for size, name in (
    (16, "icon_16x16.png"), (32, "icon_16x16@2x.png"),
    (32, "icon_32x32.png"), (64, "icon_32x32@2x.png"),
    (128, "icon_128x128.png"), (256, "icon_128x128@2x.png"),
    (256, "icon_256x256.png"), (512, "icon_256x256@2x.png"),
    (512, "icon_512x512.png"), (1024, "icon_512x512@2x.png"),
):
    canvas.resize((size, size), Image.Resampling.LANCZOS).save(target / name)
PY
iconutil -c icns "$ICONSET" -o "$B/JARVIS.icns"

DATA=(
  --add-data "$ROOT/actions:actions"
  --add-data "$ROOT/agents:agents"
  --add-data "$ROOT/config:config"
  --add-data "$ROOT/core:core"
  --add-data "$ROOT/dashboard:dashboard"
  --add-data "$ROOT/gui:gui"
  --add-data "$ROOT/main.py:."
  --add-data "$ROOT/memory:memory"
  --add-data "$ROOT/plugins:plugins"
  --add-data "$ROOT/providers:providers"
  --add-data "$ROOT/visual_novo:visual_novo"
  --add-data "$PLAYWRIGHT_BROWSERS_PATH:ms-playwright"
  --add-data "$ROOT/tools/jarvis_browser_qa.py:tools"
)
if [[ -d "$ROOT/.agents/skills" ]]; then DATA+=(--add-data "$ROOT/.agents/skills:.agents/skills"); fi
for doc in LICENSE README.md README.pt-BR.md SECURITY.md FEATURES.md SKILLS.md THIRD_PARTY_NOTICES.md; do
  [[ -f "$ROOT/$doc" ]] && DATA+=(--add-data "$ROOT/$doc:.")
done

echo "Building JARVIS.app ($ARCH)"
python3 -m PyInstaller --noconfirm --onedir --windowed \
  --name JARVIS --distpath "$DIST" --workpath "$WORK/main" --specpath "$B" \
  --icon "$B/JARVIS.icns" --osx-bundle-identifier com.blaackwood.jarvis \
  --target-architecture "$ARCH" \
  --runtime-hook "$ROOT/installer_macos/runtime_hooks/portaudio.py" \
  "${DATA[@]}" \
  --collect-all google.genai --collect-all openwakeword --collect-all cv2 \
  --collect-all sounddevice --collect-all keyring --collect-submodules keyring.backends \
  --collect-submodules core --collect-submodules actions --collect-submodules plugins --collect-submodules memory \
  --collect-submodules gui --collect-submodules visual_novo \
  --hidden-import sounddevice --hidden-import mss.darwin "$ROOT/main.py"
test -d "$APP" || { echo "PyInstaller did not create JARVIS.app." >&2; exit 1; }

echo "Building background task worker ($ARCH)"
python3 -m PyInstaller --noconfirm --onefile \
  --name JARVIS-Tasks --distpath "$TASK_DIST" --workpath "$WORK/task-worker" --specpath "$B" \
  --target-architecture "$ARCH" --collect-submodules core.tasks \
  --collect-submodules core.intelligence --collect-submodules core.routines \
  --collect-submodules actions --collect-all keyring --collect-submodules keyring.backends \
  --collect-all google.genai --hidden-import httpx \
  "$ROOT/task_worker.py"
test -f "$TASK_DIST/JARVIS-Tasks" || { echo "JARVIS-Tasks was not produced." >&2; exit 1; }
cp "$TASK_DIST/JARVIS-Tasks" "$APP/Contents/Resources/JARVIS-Tasks"
chmod 755 "$APP/Contents/Resources/JARVIS-Tasks"

# Copy the system audio library into the app.
mkdir -p "$APP/Contents/Frameworks"
cp -L "$PORTAUDIO" "$APP/Contents/Frameworks/libportaudio.2.dylib"
chmod 755 "$APP/Contents/Frameworks/libportaudio.2.dylib"
install_name_tool -id "@rpath/libportaudio.2.dylib" "$APP/Contents/Frameworks/libportaudio.2.dylib"
cp "$ROOT/installer_macos/PORTAUDIO-LICENSE.txt" "$APP/Contents/Resources/PORTAUDIO-LICENSE.txt"

INFO="$APP/Contents/Info.plist"
set_plist() {
  key="$1"; value="$2"
  if /usr/libexec/PlistBuddy -c "Print :$key" "$INFO" >/dev/null 2>&1; then
    /usr/libexec/PlistBuddy -c "Set :$key '$value'" "$INFO"
  else
    /usr/libexec/PlistBuddy -c "Add :$key string '$value'" "$INFO"
  fi
}
set_plist CFBundleShortVersionString "$VERSION"
set_plist CFBundleVersion "$VERSION"
set_plist CFBundleDisplayName JARVIS
set_plist LSMinimumSystemVersion 14.4
set_plist NSMicrophoneUsageDescription "JARVIS uses the microphone for live voice conversations and speech input."
set_plist NSCameraUsageDescription "JARVIS uses the camera when you ask it to inspect or stream camera content."
set_plist NSScreenCaptureUsageDescription "JARVIS captures the screen only when you request screen understanding or desktop assistance."
set_plist NSAppleEventsUsageDescription "JARVIS uses Apple Events only for actions you request in other apps."

# Ad-hoc signing allows integrity verification, but is not Developer ID signing
# or notarization. Those require Apple Developer credentials.
codesign --force --deep --sign - --timestamp=none "$APP"
codesign --verify --deep --strict "$APP"

mkdir -p "$STAGING"
cp -R "$APP" "$STAGING/JARVIS.app"
ln -s /Applications "$STAGING/Applications"
rm -f "$DMG"
hdiutil create -volname "JARVIS" -srcfolder "$STAGING" -ov -format UDZO "$DMG"
shasum -a 256 "$DMG" > "$DMG.sha256"

# Publish a ZIP of the signed app bundle for the in-app macOS updater.
# ditto preserves bundle metadata, resource forks and symlinks.
ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"
shasum -a 256 "$ZIP" > "$ZIP.sha256"

echo "Created $DMG"
echo "DMG SHA256: $(cut -d ' ' -f 1 "$DMG.sha256")"
echo "Created $ZIP"
echo "ZIP SHA256: $(cut -d ' ' -f 1 "$ZIP.sha256")"
