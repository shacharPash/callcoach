#!/bin/bash
# Prints which app sources a commit holds (default HEAD): the git ids of app/ and tools/app-icon.swift, the inputs of
# app/build.sh. release.sh pins it as APP_SOURCE in setup.sh and tools/check-release.sh compares against it.
# Usage: tools/app-source.sh [REV]
set -euo pipefail
cd "$(dirname "$0")/.."
rev="${1:-HEAD}"
printf '%s-%s\n' "$(git rev-parse --short=12 "$rev:app")" "$(git rev-parse --short=12 "$rev:tools/app-icon.swift")"
