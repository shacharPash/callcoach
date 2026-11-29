"""tools/check-release.sh in a small repository with the files it reads."""
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLIST = '<plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>{}</string></dict></plist>\n'


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def repo(tmp_path, version="0.3.0", pinned_version="0.3.0", zip_sha="abc", stale=False):
    (tmp_path / "app").mkdir()
    (tmp_path / "tools").mkdir()
    for name in ("check-release.sh", "app-source.sh", "app-icon.swift"):
        shutil.copy(ROOT / "tools" / name, tmp_path / "tools" / name)
    (tmp_path / "app" / "Info.plist").write_text(PLIST.format(version))
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "-A")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "app")
    source = subprocess.run([str(tmp_path / "tools" / "app-source.sh")], check=True, capture_output=True,
                            text=True).stdout.strip()
    if stale:
        (tmp_path / "app" / "New.swift").write_text("// new\n")
    (tmp_path / "setup.sh").write_text(
        f'APP_VERSION="{pinned_version}"\nAPP_SOURCE="{source}"\nAPP_ZIP_SHA256="{zip_sha}"\n')
    git(tmp_path, "add", "-A")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "pins")
    return subprocess.run([str(tmp_path / "tools" / "check-release.sh")], capture_output=True, text=True)


def test_passes_when_the_pins_match(tmp_path):
    run = repo(tmp_path)
    assert run.returncode == 0, run.stderr


def test_fails_when_the_app_changed_after_its_release(tmp_path):
    run = repo(tmp_path, stale=True)
    assert run.returncode != 0 and "changed since its last release" in run.stderr


def test_fails_on_another_version(tmp_path):
    assert repo(tmp_path, pinned_version="0.2.0").returncode != 0


def test_fails_without_a_zip(tmp_path):
    assert repo(tmp_path, zip_sha="").returncode != 0
