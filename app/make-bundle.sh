#!/usr/bin/env bash
# Packages the SwiftPM `PlovApp` executable as a code-signed `Bib.app`.
#
# Why a bundle: macOS privacy (TCC) attributes microphone and speech recognition
# requests from a bare executable to whatever launched it (Terminal, iTerm, sshd).
# The terminal either silently answers for Bib or is not allowed to prompt at all,
# so Bib never gets its own "Bib would like to access the microphone" dialog.
# A bundle launched through LaunchServices (`open`) is its own responsible process.
#
# Usage: app/make-bundle.sh            -> builds and prints the bundle path on the last line
# Env:   PLOV_APP_CONFIGURATION        debug (default) | release
#        PLOV_APP_BUNDLE_PATH          output path (default: app/.build/Bib.app)
#        PLOV_CODESIGN_IDENTITY        signing identity (default: "-" = ad-hoc)
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIGURATION="${PLOV_APP_CONFIGURATION:-debug}"
BUNDLE_PATH="${PLOV_APP_BUNDLE_PATH:-$APP_DIR/.build/Bib.app}"
SIGN_IDENTITY="${PLOV_CODESIGN_IDENTITY:--}"
BUNDLE_ID="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$APP_DIR/Info.plist")"
EXECUTABLE_NAME="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP_DIR/Info.plist")"
# Built from one SVG source by assets/brand/build_brand.py.
APP_ICON="$APP_DIR/../assets/brand/AppIcon.icns"

(cd "$APP_DIR" && swift build -c "$CONFIGURATION" --product PlovApp)
BIN_DIR="$(cd "$APP_DIR" && swift build -c "$CONFIGURATION" --show-bin-path)"
SOURCE_BINARY="$BIN_DIR/PlovApp"

CONTENTS_DIR="$BUNDLE_PATH/Contents"
mkdir -p "$CONTENTS_DIR/MacOS" "$CONTENTS_DIR/Resources"

# Re-sign only when the inputs change: an ad-hoc signature's identity is its code hash,
# so keeping the signed bytes stable lets the user's Microphone grant survive restarts.
# codesign rewrites the copied binary, so compare a stamp of the unsigned inputs instead.
STAMP_PATH="$BUNDLE_PATH.inputs.sha256"
INPUTS_SHA="$(cat "$SOURCE_BINARY" "$APP_DIR/Info.plist" "$APP_ICON" | shasum -a 256 | awk '{print $1}') $SIGN_IDENTITY"
CHANGED=0
if [[ ! -f "$STAMP_PATH" || "$(cat "$STAMP_PATH")" != "$INPUTS_SHA" ]]; then
    cp "$SOURCE_BINARY" "$CONTENTS_DIR/MacOS/$EXECUTABLE_NAME"
    cp "$APP_DIR/Info.plist" "$CONTENTS_DIR/Info.plist"
    cp "$APP_ICON" "$CONTENTS_DIR/Resources/AppIcon.icns"
    CHANGED=1
fi
printf 'APPL????' > "$CONTENTS_DIR/PkgInfo"

if [[ "$CHANGED" == "1" ]] || ! codesign --verify --strict "$BUNDLE_PATH" >/dev/null 2>&1; then
    codesign --force --sign "$SIGN_IDENTITY" --identifier "$BUNDLE_ID" --timestamp=none "$BUNDLE_PATH"
    echo "$INPUTS_SHA" > "$STAMP_PATH"
    echo "[bib] Signed $BUNDLE_PATH (identity: $SIGN_IDENTITY)"
    if [[ "$SIGN_IDENTITY" == "-" ]]; then
        echo "[bib] Note: ad-hoc signed; a code change makes macOS ask for Microphone access again."
    fi
else
    echo "[bib] $BUNDLE_PATH is up to date"
fi

echo "$BUNDLE_PATH"
