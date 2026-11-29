#!/bin/bash
# Fails when main would go out with an app that was not released: the app sources at REV (default HEAD) differ from
# APP_SOURCE in setup.sh, APP_VERSION differs from app/Info.plist, or no zip is pinned. Run it before every publish,
# next to tools/check-private.sh. release.sh sets the pins.
# Usage: tools/check-release.sh [REV]
set -euo pipefail
cd "$(dirname "$0")/.."
rev="${1:-HEAD}"
fail() { echo "$1" >&2; exit 1; }
setting() { git show "$rev:setup.sh" | sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}\$/\1/p"; }
version="$(git show "$rev:app/Info.plist" | plutil -extract CFBundleShortVersionString raw -o - -)"
[ "$(setting APP_SOURCE)" = "$(tools/app-source.sh "$rev")" ] \
  || fail "The app changed since its last release: run ./release.sh and publish the release before main."
[ "$(setting APP_VERSION)" = "$version" ] || fail "setup.sh pins app $(setting APP_VERSION), app/Info.plist is $version."
[ -n "$(setting APP_ZIP_SHA256)" ] || fail "setup.sh pins no app zip."
echo "Release check passed: app $version"
