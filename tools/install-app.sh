#!/bin/bash
# The last step of setup.sh: puts the signed CallCoach.app of the release that setup.sh pins into ~/Applications.
# An app that is already that version, signed with that certificate, is left alone. Anything else is replaced, and only
# after the download passed its checksum and the app inside is CallCoach, that version and signed with that
# certificate; on any failure the old app stays. With --build-app it builds the app from this clone instead
# (app/build.sh), for development on a Mac with the certificate (or SIGN_IDENTITY=- for ad hoc).
# Reads APP_VERSION, APP_CERT_SHA256 and APP_ZIP_SHA256 from the environment (setup.sh exports them).
# Usage: tools/install-app.sh [--build-app]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOOLS="${CALLCOACH_TOOLS:-$HOME/.callcoach}"
APPS="${CALLCOACH_APPS:-$HOME/Applications}"
RELEASE_URL="${CALLCOACH_RELEASE_URL:-https://github.com/shacharPash/callcoach/releases/download}"
BUNDLE_ID="app.callcoach"
TARGET="$APPS/CallCoach.app"

die() { printf 'Error: %s\n' "$1" >&2; exit 1; }
sha256_of() { shasum -a 256 "$1" | awk '{print $1}'; }
version_of() { /usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$1/Contents/Info.plist" 2>/dev/null || true; }
cert_of() {  # the sha256 of the certificate APP is signed with; nothing when it is ad hoc
  local dir
  dir="$(mktemp -d)"
  codesign -d --extract-certificates="$dir/cert" "$1" >/dev/null 2>&1 || true
  [ ! -f "$dir/cert0" ] || sha256_of "$dir/cert0"
  rm -rf "$dir"
}
is_release() {  # is_release APP: CallCoach, version APP_VERSION, signed with APP_CERT_SHA256 and intact
  [ -d "$1" ] || return 1
  [ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$1/Contents/Info.plist" 2>/dev/null)" = "$BUNDLE_ID" ] || return 1
  [ "$(version_of "$1")" = "$APP_VERSION" ] || return 1
  [ "$(cert_of "$1")" = "$APP_CERT_SHA256" ] || return 1
  codesign --verify --strict "$1" >/dev/null 2>&1
}
swap_in() {  # swap_in APP: replaces TARGET with APP; the old one stays when the copy fails
  local staged="$APPS/.CallCoach.app.new" old="$APPS/.CallCoach.app.old"
  mkdir -p "$APPS"
  rm -rf "$staged" "$old"
  ditto "$1" "$staged" || { rm -rf "$staged"; die "Could not copy CallCoach.app into $APPS."; }
  if [ -e "$TARGET" ]; then mv "$TARGET" "$old"; fi
  if ! mv "$staged" "$TARGET"; then
    [ ! -e "$old" ] || mv "$old" "$TARGET"
    die "Could not put CallCoach.app into $APPS."
  fi
  rm -rf "$old"
}

mkdir -p "$TOOLS"
printf '%s\n' "$ROOT" > "$TOOLS/root.tmp" && mv -f "$TOOLS/root.tmp" "$TOOLS/root"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [ "${1:-}" = "--build-app" ]; then
  CALLCOACH_BUILD="$TOOLS/build" "$ROOT/app/build.sh"
  swap_in "$TOOLS/build/CallCoach.app"
  exit 0
fi

: "${APP_VERSION:?}" "${APP_CERT_SHA256:?}" "${APP_ZIP_SHA256:?}"
if is_release "$TARGET"; then
  echo "Up to date: CallCoach $APP_VERSION"
  exit 0
fi
zip="$WORK/CallCoach.zip"
curl -fL --retry 3 --progress-bar -o "$zip" "$RELEASE_URL/v$APP_VERSION/CallCoach.zip" \
  || die "Could not download CallCoach $APP_VERSION."
[ "$(sha256_of "$zip")" = "$APP_ZIP_SHA256" ] || die "The downloaded CallCoach.app failed its checksum."
ditto -x -k "$zip" "$WORK/unzipped" || die "Could not unpack CallCoach.app."
is_release "$WORK/unzipped/CallCoach.app" \
  || die "The downloaded app is not CallCoach $APP_VERSION signed with the CallCoach certificate."
swap_in "$WORK/unzipped/CallCoach.app"
echo "Installed CallCoach $APP_VERSION"
