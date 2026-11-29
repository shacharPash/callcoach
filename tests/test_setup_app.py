"""tools/install-app.sh, the app step of setup.sh, against a local release in a fake home."""
import os
import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "install-app.sh"
IDENTITY = "shacharPash Code Signing"
HAS_CERT = subprocess.run(["security", "find-certificate", "-c", IDENTITY], capture_output=True).returncode == 0
pytestmark = pytest.mark.skipif(not HAS_CERT, reason="needs the signing certificate in the keychain")


def make_app(where, version, sign=IDENTITY, bundle_id="app.callcoach"):
    app = where / "CallCoach.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    shutil.copy("/usr/bin/true", app / "Contents" / "MacOS" / "CallCoach")
    with open(app / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": bundle_id, "CFBundleExecutable": "CallCoach",
                       "CFBundleShortVersionString": version, "CFBundlePackageType": "APPL"}, f)
    subprocess.run(["codesign", "--force", "--timestamp=none", "--sign", sign, "--identifier", bundle_id, str(app)],
                   check=True, capture_output=True)
    return app


def cert_sha256(app, tmp):
    subprocess.run(["codesign", "-d", f"--extract-certificates={tmp}/cert", str(app)], capture_output=True)
    return subprocess.run(["shasum", "-a", "256", f"{tmp}/cert0"], check=True, capture_output=True,
                          text=True).stdout.split()[0]


def release(tmp_path, version, **kw):
    """Builds CallCoach.zip for VERSION under a local release folder; returns (release url, zip sha256)."""
    build = tmp_path / f"build-{version}-{len(kw)}"
    build.mkdir()
    app = make_app(build, version, **kw)
    folder = tmp_path / "release" / f"v{version}"
    folder.mkdir(parents=True, exist_ok=True)
    zip_path = folder / "CallCoach.zip"
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(zip_path)], check=True)
    digest = subprocess.run(["shasum", "-a", "256", str(zip_path)], check=True, capture_output=True,
                            text=True).stdout.split()[0]
    return f"file://{tmp_path / 'release'}", digest


@pytest.fixture
def cert(tmp_path):
    probe = tmp_path / "probe"
    probe.mkdir()
    return cert_sha256(make_app(probe, "0"), probe)


def install(tmp_path, url, version, cert, zip_sha):
    env = dict(os.environ, CALLCOACH_TOOLS=str(tmp_path / "tools"), CALLCOACH_APPS=str(tmp_path / "Applications"),
               CALLCOACH_RELEASE_URL=url, APP_VERSION=version, APP_CERT_SHA256=cert, APP_ZIP_SHA256=zip_sha)
    return subprocess.run([str(SCRIPT)], env=env, capture_output=True, text=True, timeout=120)


def installed_version(tmp_path):
    with open(tmp_path / "Applications" / "CallCoach.app" / "Contents" / "Info.plist", "rb") as f:
        return plistlib.load(f)["CFBundleShortVersionString"]


def test_installs_the_release_and_writes_the_root(tmp_path, cert):
    url, digest = release(tmp_path, "0.3.0")
    run = install(tmp_path, url, "0.3.0", cert, digest)
    assert run.returncode == 0, run.stderr
    assert installed_version(tmp_path) == "0.3.0"
    assert (tmp_path / "tools" / "root").read_text().strip() == str(ROOT)


def test_leaves_an_up_to_date_app_alone(tmp_path, cert):
    url, digest = release(tmp_path, "0.3.0")
    assert install(tmp_path, url, "0.3.0", cert, digest).returncode == 0
    run = install(tmp_path, "file:///nowhere", "0.3.0", cert, digest)
    assert run.returncode == 0, run.stderr
    assert "Up to date" in run.stdout


def test_replaces_an_older_ad_hoc_app(tmp_path, cert):
    apps = tmp_path / "Applications"
    apps.mkdir()
    make_app(apps, "0.2.0", sign="-")
    url, digest = release(tmp_path, "0.3.0")
    run = install(tmp_path, url, "0.3.0", cert, digest)
    assert run.returncode == 0, run.stderr
    assert installed_version(tmp_path) == "0.3.0"
    assert not list(apps.glob(".CallCoach.app.*"))


@pytest.mark.parametrize("case", ["checksum", "version", "ad hoc", "bundle id"])
def test_keeps_the_old_app_when_the_download_is_wrong(tmp_path, cert, case):
    apps = tmp_path / "Applications"
    apps.mkdir()
    make_app(apps, "0.2.0", sign="-")
    kw = {"ad hoc": {"sign": "-"}, "bundle id": {"bundle_id": "app.other"}}.get(case, {})
    url, digest = release(tmp_path, "0.4.0" if case == "version" else "0.3.0", **kw)
    if case == "version":
        (tmp_path / "release" / "v0.4.0").rename(tmp_path / "release" / "v0.3.0")
    if case == "checksum":
        digest = "0" * 64
    run = install(tmp_path, url, "0.3.0", cert, digest)
    assert run.returncode != 0
    assert installed_version(tmp_path) == "0.2.0"
