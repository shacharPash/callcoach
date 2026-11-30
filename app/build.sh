#!/usr/bin/env bash
# Builds CallCoach.app. Signs it with the self-signed certificate SIGN_IDENTITY from the login keychain, the one CallRec
# uses: every build signed with it is the same app to macOS, so updates keep the Microphone and System Audio Recording
# permissions. Friends get this build prebuilt from the release (release.sh, setup.sh), not from here.
# SIGN_IDENTITY=- signs ad hoc instead, for a Mac without the certificate (release.sh refuses it).
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd .. && pwd)"
OUT="${CALLCOACH_BUILD:-$ROOT/build}"
APP="$OUT/CallCoach.app"
SIGN_IDENTITY="${SIGN_IDENTITY:-shacharPash Code Signing}"
die() { printf 'Error: %s\n' "$1" >&2; exit 1; }
if [ "$SIGN_IDENTITY" != "-" ]; then
  security find-certificate -c "$SIGN_IDENTITY" >/dev/null 2>&1 \
    || die "The signing certificate '$SIGN_IDENTITY' is not in the keychain. Set SIGN_IDENTITY=- for an ad hoc signed app."
fi
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -O -swift-version 5 -parse-as-library -target arm64-apple-macos14.2 ./*.swift -o "$APP/Contents/MacOS/CallCoach"
cp Info.plist "$APP/Contents/Info.plist"
cp -R Resources/ProviderLogos "$APP/Contents/Resources/ProviderLogos"
ICONSET="$OUT/AppIcon.iconset"
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
swift "$ROOT/tools/app-icon.swift" "$OUT/icon.png" >/dev/null
for s in 16 32 128 256 512; do
  sips -z $s $s "$OUT/icon.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$OUT/icon.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"
rm -rf "$ICONSET" "$OUT/icon.png"
if [ "$SIGN_IDENTITY" = "-" ]; then
  # Ad hoc signing gives each build a new code hash. Requiring only the identifier keeps the permissions longer.
  codesign --force --sign - --identifier app.callcoach --requirements '=designated => identifier "app.callcoach"' "$APP"
else
  codesign --force --timestamp=none --sign "$SIGN_IDENTITY" --identifier app.callcoach "$APP"
fi
codesign --verify --strict "$APP" || die "The signature check failed."
CALLCOACH_ROOT="$ROOT" "$APP/Contents/MacOS/CallCoach" --self-check
echo "built $APP"
