#!/bin/bash
#
# Prepares a CallCoach app release:
#   1. checks that the app sources are committed and that the tag v<version> is new
#   2. builds the app (app/build.sh) signed with the certificate, and refuses an ad hoc signed app or another
#      certificate than the pinned one: with a new certificate every Mac asks for the permissions again (set
#      NEW_SIGNING_CERTIFICATE=1 when that is the intent)
#   3. zips it and pins its version, sources, certificate and sha256 in setup.sh
#   4. lays the zip out as a local release, so setup.sh can be tested against it before anything is published,
#      and prints the commands that publish it.
# It never commits, tags, uploads or pushes anything itself.
#
# Usage: ./release.sh

set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
REPO="shacharPash/callcoach"

sha256_of() { shasum -a 256 "$1" | awk '{print $1}'; }
setting()   { sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}\$/\1/p" "$2"; }
die()       { printf '\nError: %s\n' "$1" >&2; exit 1; }
pin()       {  # pin NAME VALUE: sets NAME="VALUE" in setup.sh
  sed -i '' "s/^$1=\".*\"\$/$1=\"$2\"/" setup.sh
  [ "$(setting "$1" setup.sh)" = "$2" ] || die "Could not pin $1 in setup.sh."
}
cert_sha256() {
  local dir
  dir="$(mktemp -d)"
  codesign -d --extract-certificates="$dir/cert" "$1" >/dev/null 2>&1 || true
  [ ! -f "$dir/cert0" ] || sha256_of "$dir/cert0"
  rm -rf "$dir"
}

VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' app/Info.plist)"
[ -z "$(git status --porcelain -- app tools/app-icon.swift)" ] \
  || die "Commit the app sources first: the release pins the committed ones."
if git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null; then
  die "The tag v$VERSION already exists. Raise CFBundleShortVersionString in app/Info.plist."
fi
SOURCE="$(tools/app-source.sh)"

CALLCOACH_BUILD="$ROOT/build" app/build.sh
APP="build/CallCoach.app"
CERT_SHA256="$(cert_sha256 "$APP")"
[ -n "$CERT_SHA256" ] || die "$APP is signed ad hoc. A release is signed with the certificate (see app/build.sh)."
PINNED_CERT="$(setting APP_CERT_SHA256 setup.sh)"
if [ -n "$PINNED_CERT" ] && [ "$PINNED_CERT" != "$CERT_SHA256" ] && [ "${NEW_SIGNING_CERTIFICATE:-}" != "1" ]; then
  die "$APP is signed with another certificate (sha256 $CERT_SHA256) than the one setup.sh pins ($PINNED_CERT).
With a new certificate macOS asks every Mac for the permissions again. Sign with the pinned one, or set NEW_SIGNING_CERTIFICATE=1."
fi
REQUIREMENT="$(codesign -d -r- "$APP" 2>&1 | sed -n 's/^designated => //p')"
rm -f build/CallCoach.zip
ditto -c -k --keepParent "$APP" build/CallCoach.zip
ZIP_SHA256="$(sha256_of build/CallCoach.zip)"

pin APP_VERSION "$VERSION"
pin APP_SOURCE "$SOURCE"
pin APP_CERT_SHA256 "$CERT_SHA256"
pin APP_ZIP_SHA256 "$ZIP_SHA256"

LOCAL="$ROOT/build/release"
rm -rf "$LOCAL"
mkdir -p "$LOCAL/v$VERSION"
cp build/CallCoach.zip "$LOCAL/v$VERSION/"

cat <<EOT

CallCoach $VERSION is ready to release.
  app zip   build/CallCoach.zip  sha256 $ZIP_SHA256
  sources   $SOURCE
  signed    certificate sha256 $CERT_SHA256
            designated requirement: $REQUIREMENT

Test setup.sh against these files before publishing:
  CALLCOACH_RELEASE_URL="file://$LOCAL" ./setup.sh

Publish, in this order (setup.sh on main downloads the release, so it must exist first):
  git add -A && git commit -m "Release CallCoach $VERSION"
  tools/check-release.sh
  git tag v$VERSION, push the tag to $REPO
  gh release create v$VERSION build/CallCoach.zip -R $REPO --verify-tag --title "CallCoach $VERSION"
  then publish main
EOT
