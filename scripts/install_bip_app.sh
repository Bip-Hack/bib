#!/usr/bin/env bash
set -euo pipefail

# Idempotent local installer & BipDevSign signer for standalone Spotlight-launchable /Applications/Bip.app.
#
# Builds & bundles:
#   1. Release BipNative   (swift/Package.swift)
#   2. Release BipOverlay  (overlay/Package.swift)
#   3. Release BipLauncher (scripts/BipLauncher.swift -> CFBundleExecutable)
#
# Preserves CFBundleIdentifier=dev.plovhack.bip, LSUIElement=true, and all 8 TCC usage description keys,
# signs inside-out with stable Keychain certificate BipDevSign (matching sign_and_bundle.sh), and
# refreshes Spotlight & LaunchServices so Cmd+Space -> "Bip" -> Enter launches Bip standalone!

export PATH="/opt/homebrew/bin:${HOME}/.local/bin:${PATH}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
SWIFT_DIR="${BIP_ROOT}/swift"
OVERLAY_DIR="${BIP_ROOT}/overlay"
LAUNCHER_SRC="${BIP_ROOT}/scripts/BipLauncher.swift"

APP_DEST="/Applications/Bip.app"
CERT_NAME="BipDevSign"
DRY_RUN=0
SKIP_SIGN=0

usage() {
  cat <<'USAGE'
Bip Standalone /Applications/Bip.app Installer

Usage:
  ./scripts/install_bip_app.sh [options]

Options:
  --dest <path>     Target .app bundle path (default: /Applications/Bip.app)
  --cert <name>     Keychain code-signing identity (default: BipDevSign)
  --dry-run         Print planned build, bundle, signing, and Spotlight steps without mutating disk
  --skip-sign       Build and assemble bundle without codesign/mdimport/lsregister (safe for SSH staging tests)
  -h, --help        Show this help message
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dest)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --dest requires a path argument" >&2
        exit 2
      fi
      APP_DEST="$2"
      shift 2
      ;;
    --dest=*)
      APP_DEST="${1#--dest=}"
      shift
      ;;
    --cert)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --cert requires a certificate name" >&2
        exit 2
      fi
      CERT_NAME="$2"
      shift 2
      ;;
    --cert=*)
      CERT_NAME="${1#--cert=}"
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --skip-sign)
      SKIP_SIGN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ ! -f "${LAUNCHER_SRC}" ]]; then
  echo "ERROR: BipLauncher source missing at ${LAUNCHER_SRC}" >&2
  exit 1
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
  echo "=== Bip Standalone App Installer (DRY RUN) ==="
  echo "  Repo root:       ${BIP_ROOT}"
  echo "  Destination:     ${APP_DEST}"
  echo "  Signing cert:    ${CERT_NAME} (skip_sign=${SKIP_SIGN})"
  echo "  [1/6] Build Release BipNative   (${SWIFT_DIR})"
  echo "  [2/6] Build Release BipOverlay  (${OVERLAY_DIR})"
  echo "  [3/6] Compile Release BipLauncher (${LAUNCHER_SRC} via swiftc -O)"
  echo "  [4/6] Assemble ${APP_DEST}:"
  echo "        - Contents/MacOS/BipLauncher (CFBundleExecutable)"
  echo "        - Contents/MacOS/BipNative"
  echo "        - Contents/MacOS/BipOverlay"
  echo "        - Contents/Resources/bip_root.txt (${BIP_ROOT})"
  echo "        - Contents/Info.plist (CFBundleIdentifier=dev.plovhack.bip, LSUIElement=true, 8 TCC keys)"
  if [[ "${SKIP_SIGN}" -eq 1 ]]; then
    echo "  [5/6] Signing skipped (--skip-sign)"
    echo "  [6/6] Spotlight & LaunchServices registration skipped (--skip-sign)"
  else
    echo "  [5/6] Code-sign inside-out (BipNative, BipOverlay, BipLauncher, ${APP_DEST}) with '${CERT_NAME}' + verify --deep --strict"
    echo "  [6/6] Refresh Spotlight (mdimport) & LaunchServices (lsregister -f)"
  fi
  echo "=== Dry run complete (no files modified) ==="
  exit 0
fi

# 1. Build Release BipNative
echo "[1/6] Building Release BipNative..."
(cd "${SWIFT_DIR}" && swift build -c release --product BipNative)
NATIVE_BIN="${SWIFT_DIR}/.build/release/BipNative"
if [[ ! -x "${NATIVE_BIN}" ]]; then
  NATIVE_BIN="$(cd "${SWIFT_DIR}" && swift build -c release --show-bin-path)/BipNative"
fi
if [[ ! -x "${NATIVE_BIN}" ]]; then
  echo "ERROR: Built BipNative binary not found at ${NATIVE_BIN}" >&2
  exit 1
fi

# 2. Build Release BipOverlay
echo "[2/6] Building Release BipOverlay..."
(cd "${OVERLAY_DIR}" && swift build -c release --product BipOverlay)
OVERLAY_BIN="${OVERLAY_DIR}/.build/release/BipOverlay"
if [[ ! -x "${OVERLAY_BIN}" ]]; then
  OVERLAY_BIN="$(cd "${OVERLAY_DIR}" && swift build -c release --show-bin-path)/BipOverlay"
fi
if [[ ! -x "${OVERLAY_BIN}" ]]; then
  echo "ERROR: Built BipOverlay binary not found at ${OVERLAY_BIN}" >&2
  exit 1
fi

# 3. Compile Release BipLauncher
echo "[3/6] Compiling Release BipLauncher (${LAUNCHER_SRC})..."
STAGE_TMP="$(mktemp -d /tmp/bip_launcher_build.XXXXXX)"
trap 'rm -rf "${STAGE_TMP}"' EXIT
LAUNCHER_BIN="${STAGE_TMP}/BipLauncher"
swiftc -O "${LAUNCHER_SRC}" -o "${LAUNCHER_BIN}"
if [[ ! -x "${LAUNCHER_BIN}" ]]; then
  echo "ERROR: Compiled BipLauncher binary missing at ${LAUNCHER_BIN}" >&2
  exit 1
fi

# 4. Assemble Bip.app bundle cleanly
echo "[4/6] Assembling ${APP_DEST}..."
CONTENTS_DIR="${APP_DEST}/Contents"
MACOS_DIR="${CONTENTS_DIR}/MacOS"
RESOURCES_DIR="${CONTENTS_DIR}/Resources"

rm -rf "${APP_DEST}"
mkdir -p "${MACOS_DIR}" "${RESOURCES_DIR}"

cp "${LAUNCHER_BIN}" "${MACOS_DIR}/BipLauncher"
cp "${NATIVE_BIN}" "${MACOS_DIR}/BipNative"
cp "${OVERLAY_BIN}" "${MACOS_DIR}/BipOverlay"
chmod 0755 "${MACOS_DIR}/BipLauncher" "${MACOS_DIR}/BipNative" "${MACOS_DIR}/BipOverlay"

printf '%s\n' "${BIP_ROOT}" > "${RESOURCES_DIR}/bip_root.txt"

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
    <string>BipLauncher</string>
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

# 5. Inside-out Code Signing with stable BipDevSign identity
if [[ "${SKIP_SIGN}" -eq 1 ]]; then
  echo "[5/6] Skipping code signing (--skip-sign)."
  echo "[6/6] Skipping Spotlight / LaunchServices registration (--skip-sign)."
  echo ""
  echo "Staged unsigned test bundle at ${APP_DEST} (CFBundleExecutable=BipLauncher, CFBundleIdentifier=dev.plovhack.bip)."
  exit 0
fi

echo "[5/6] Signing ${APP_DEST} inside-out with '${CERT_NAME}'..."
if ! security find-identity -v -p codesigning | grep -Fq "\"${CERT_NAME}\""; then
  cat >&2 <<EOF
ERROR: Stable Keychain code-signing certificate '${CERT_NAME}' was not found.
Refusing to sign ad-hoc because ad-hoc signatures invalidate macOS TCC grants.
Ensure '${CERT_NAME}' exists in login keychain and run this script locally on the Mac (not over SSH).
EOF
  exit 1
fi

codesign --force --options runtime --timestamp=none --sign "${CERT_NAME}" "${MACOS_DIR}/BipNative"
codesign --force --options runtime --timestamp=none --sign "${CERT_NAME}" "${MACOS_DIR}/BipOverlay"
codesign --force --options runtime --timestamp=none --sign "${CERT_NAME}" "${MACOS_DIR}/BipLauncher"
codesign --force --deep --options runtime --timestamp=none --sign "${CERT_NAME}" "${APP_DEST}"
codesign --verify --deep --strict --verbose=2 "${APP_DEST}"

# 6. Refresh Spotlight & LaunchServices registration
echo "[6/6] Refreshing Spotlight and LaunchServices for ${APP_DEST}..."
mdimport "${APP_DEST}" >/dev/null 2>&1 || true
LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
if [[ -x "${LSREGISTER}" ]]; then
  "${LSREGISTER}" -f "${APP_DEST}" >/dev/null 2>&1 || true
fi

echo ""
echo "============================================================================"
echo "SUCCESS: Installed & signed ${APP_DEST} (${CERT_NAME}, dev.plovhack.bip)"
echo "  Logs: ~/Library/Logs/Bip/{launcher,native,daemon,overlay}.log"
echo "  Press Cmd+Space -> type \"Bip\" -> Enter!"
echo "============================================================================"
