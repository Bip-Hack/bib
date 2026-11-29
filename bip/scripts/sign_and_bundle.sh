#!/usr/bin/env bash
set -euo pipefail

# Packages SwiftPM `BipNative` into /Applications/Bip.app with complete Info.plist
# (LSUIElement=true, dev.plovhack.bip, all 6 TCC usage descriptions) and signs with
# the stable Keychain certificate `BipDevSign` so macOS TCC grants survive rebuilds.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SWIFT_DIR="${BIP_ROOT}/swift"

APP_DEST="/Applications/Bip.app"
CERT_NAME="BipDevSign"
BUILD_CONFIG="release"
ALLOW_ADHOC=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dest)
      APP_DEST="$2"
      shift 2
      ;;
    --cert)
      CERT_NAME="$2"
      shift 2
      ;;
    --debug)
      BUILD_CONFIG="debug"
      shift
      ;;
    --allow-adhoc)
      ALLOW_ADHOC=1
      shift
      ;;
    -h|--help)
      cat <<'USAGE'
Usage: sign_and_bundle.sh [--dest /Applications/Bip.app] [--cert BipDevSign] [--debug] [--allow-adhoc]

Builds BipNative, packages Bip.app with LSUIElement=true and all 6 TCC usage description
keys, and signs with the stable Keychain code-signing certificate BipDevSign.
USAGE
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

echo "[1/4] Building BipNative (${BUILD_CONFIG})..."
(cd "${SWIFT_DIR}" && swift build -c "${BUILD_CONFIG}" --product BipNative)

BIN_PATH="${SWIFT_DIR}/.build/${BUILD_CONFIG}/BipNative"
if [[ ! -x "${BIN_PATH}" ]]; then
  # Handle architecture-qualified SwiftPM build paths (e.g. .build/arm64-apple-macosx/release/BipNative)
  BIN_PATH="$(cd "${SWIFT_DIR}" && swift build -c "${BUILD_CONFIG}" --show-bin-path)/BipNative"
fi

if [[ ! -x "${BIN_PATH}" ]]; then
  echo "ERROR: Built BipNative binary not found at ${BIN_PATH}" >&2
  exit 1
fi

echo "[2/4] Assembling bundle at ${APP_DEST}..."
CONTENTS_DIR="${APP_DEST}/Contents"
MACOS_DIR="${CONTENTS_DIR}/MacOS"
RESOURCES_DIR="${CONTENTS_DIR}/Resources"

rm -rf "${APP_DEST}"
mkdir -p "${MACOS_DIR}" "${RESOURCES_DIR}"
cp "${BIN_PATH}" "${MACOS_DIR}/BipNative"
chmod 0755 "${MACOS_DIR}/BipNative"
cp "${BIP_ROOT}/../assets/brand/AppIcon.icns" "${RESOURCES_DIR}/AppIcon.icns"

echo "[3/4] Writing Info.plist (CFBundleIdentifier=dev.plovhack.bip, LSUIElement=true, 6 TCC keys)..."
cat > "${CONTENTS_DIR}/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleDisplayName</key>
    <string>Bip</string>
    <key>CFBundleExecutable</key>
    <string>BipNative</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleIdentifier</key>
    <string>dev.plovhack.bip</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>Bip</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0.0</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSMinimumSystemVersion</key>
    <string>15.0</string>
    <key>LSUIElement</key>
    <true/>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSMicrophoneUsageDescription</key>
    <string>Bip listens locally while Push-to-Talk or wake word is active to run your macOS voice commands offline.</string>
    <key>NSSpeechRecognitionUsageDescription</key>
    <string>Bip transcribes spoken commands locally on Apple Silicon to control macOS apps and settings.</string>
    <key>NSRemindersFullAccessUsageDescription</key>
    <string>Bip creates reminders in Apple Reminders when you ask by voice.</string>
    <key>NSRemindersUsageDescription</key>
    <string>Bip creates reminders in Apple Reminders when you ask by voice.</string>
    <key>NSCalendarsFullAccessUsageDescription</key>
    <string>Bip creates events in Apple Calendar when you ask by voice.</string>
    <key>NSCalendarsUsageDescription</key>
    <string>Bip creates events in Apple Calendar when you ask by voice.</string>
    <key>NSAppleEventsUsageDescription</key>
    <string>Bip uses macOS Automation to toggle Dark Mode and create notes in Apple Notes when requested.</string>
    <key>NSScreenCaptureUsageDescription</key>
    <string>Bip captures a single target window only on explicitly approved visual escalation turns.</string>
</dict>
</plist>
PLIST

echo "[4/4] Code-signing ${APP_DEST}..."
if security find-identity -v -p codesigning | grep -Fq "\"${CERT_NAME}\""; then
  echo "Found stable Keychain certificate '${CERT_NAME}'. Signing with hardened runtime..."
  codesign --force --deep --options runtime --timestamp=none --sign "${CERT_NAME}" "${APP_DEST}"
  codesign --verify --deep --strict --verbose=2 "${APP_DEST}"
  echo "SUCCESS: Signed ${APP_DEST} with '${CERT_NAME}'."
else
  if [[ "${ALLOW_ADHOC}" -eq 1 ]]; then
    echo "WARNING: '${CERT_NAME}' not found; signing ad-hoc because --allow-adhoc was passed." >&2
    echo "         NOTE: Ad-hoc signatures invalidate TCC grants (Accessibility/Mic/Screen) on every rebuild!" >&2
    codesign --force --deep --sign - "${APP_DEST}"
    codesign --verify --deep --strict "${APP_DEST}"
    echo "SUCCESS (ad-hoc): Bundled ${APP_DEST}."
  else
    cat >&2 <<EOF
ERROR: Stable Keychain code-signing certificate '${CERT_NAME}' was not found.
Refusing to fall back to ad-hoc '-' signing because ad-hoc binaries lose macOS TCC
permissions (Accessibility, Microphone, Screen Recording, EventKit) after every rebuild.

Create '${CERT_NAME}' once (takes ~30 seconds):
  1. Open Keychain Access (/System/Applications/Utilities/Keychain Access.app).
  2. Menu bar: Keychain Access -> Certificate Assistant -> Create a Certificate...
  3. Name: ${CERT_NAME}
     Identity Type: Self Signed Root
     Certificate Type: Code Signing
     Check: "Let me override defaults" -> Validity Period: 3650 days -> Keychain: login
  4. Click Create, then double-click '${CERT_NAME}' in login keychain -> Trust -> Code Signing -> Always Trust.
  5. Re-run: ./scripts/sign_and_bundle.sh

(For a one-off CI/local smoke test without TCC persistence, re-run with --allow-adhoc.)
EOF
    exit 1
  fi
fi
