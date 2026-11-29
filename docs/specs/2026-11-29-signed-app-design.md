# A signed, prebuilt CallCoach.app

## Problem

Every Mac builds CallCoach.app itself in `setup.sh`, signed ad hoc. macOS keeps the Microphone and System Audio
Recording permissions per signature, so after an update it can ask for them again. CallRec solved this by shipping one
app signed with a stable self-signed certificate ("shacharPash Code Signing"). CallCoach does the same, for the app
only: the engine keeps updating from git as today.

The permissions belong to the app. The engine (Python, which captures system audio) and the mic helper both run from
it, so signing the app is enough.

## One update channel

`main` decides which app version is installed. `setup.sh` pins it:

```
APP_VERSION      the app version (CFBundleShortVersionString)
APP_SOURCE       which app sources it was built from (tools/app-source.sh)
APP_CERT_SHA256  the certificate every release is signed with
APP_ZIP_SHA256   the released CallCoach.zip
```

The menu's update stays `git pull` then `setup.sh`, so the app and the engine never drift apart, and the rollback in
`tools/update.sh` (reset, then `setup.sh` again) also brings back the old app.

## setup.sh

- Writes the clone's path to `~/.callcoach/root` (or `$CALLCOACH_TOOLS/root`). The app reads it from there instead of
  a `root.txt` baked into the bundle, so one prebuilt app works wherever the clone is.
- When `~/Applications/CallCoach.app` is already version `APP_VERSION` signed with `APP_CERT_SHA256`, it is left alone.
- Otherwise it downloads `v$APP_VERSION/CallCoach.zip` from the releases of shacharPash/callcoach
  (`CALLCOACH_RELEASE_URL` overrides it, for tests), checks the sha256, the bundle id, the version and the certificate,
  and only then swaps it in. On any failure the old app stays.
- `./setup.sh --build-app` builds the app from the clone instead, signed with the certificate from the keychain, for
  development on the owner's Mac. `SIGN_IDENTITY=-` signs ad hoc for a Mac without the certificate.
- The app is still the last step, so a failed setup changes nothing before it.

## release.sh

Like CallRec's. It refuses uncommitted app sources and an existing tag, builds with `app/build.sh`, refuses an ad hoc
signature or another certificate than the pinned one (`NEW_SIGNING_CERTIFICATE=1` when that is the intent), zips the
app, pins the four values in `setup.sh`, lays out a local release under `build/release` and prints the commands that
publish it: the release first, then `main`. It never commits, tags, uploads or pushes.

## Guard

`tools/check-release.sh` fails when the app sources at HEAD differ from `APP_SOURCE`, when `APP_VERSION` differs from
`Info.plist`, or when no zip is pinned. It runs before every publish, next to `tools/check-private.sh`, so `main` never
goes out with an app that was not released.

## Moving friends over

A normal click on "עדכן את CallCoach…" in the old app is enough: its `update.sh` pulls and runs the new `setup.sh`,
which installs the signed app and writes the root file. macOS asks for the permissions one last time.

## Tests

- `tests/test_setup_app.py` runs the app step of `setup.sh` against a local release in a fake home: install, skip when
  up to date, replace an older or ad hoc app, and keep the old app on a bad checksum, version or certificate.
- `tests/test_check_release.py` covers the guard.
- An end-to-end run updates a copy of the current install against a local stand-in for GitHub.

Version 0.3.0, tag v0.3.0.
