"""Build MeetFlow.app and a drag-to-install .dmg for macOS (Apple silicon).

    python packaging/macos/build_app.py --repo your-name/meetflow             # quick local build
    python packaging/macos/build_app.py --repo your-name/meetflow --verify    # + clean test install of the AI engine

Output: dist/MeetFlow.app and dist/MeetFlow-macOS-arm64.dmg

The app is a light native shell (~40 MB). On first launch its setup assistant installs the AI engine (pinned in
requirements.lock, resolved here) and downloads the models. Signing: ad-hoc by default (users confirm once in
Privacy & Security). Set MEETFLOW_SIGN_IDENTITY="Developer ID Application: …" to sign, and MEETFLOW_NOTARY_PROFILE
(an `xcrun notarytool store-credentials` profile) to notarize as well.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
BUILD = ROOT / "build" / "macos"
DIST = ROOT / "dist"
UV_VERSION = "0.13.10"
UV_URL = f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/uv-aarch64-apple-darwin.tar.gz"
APP_PARTS = ["ai", "backend", "configs", "database", "desktop", "web"]
DMG_NAME = "MeetFlow-macOS-arm64.dmg"


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    print("$", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def fetch_uv() -> Path:
    target = BUILD / "cache" / f"uv-{UV_VERSION}"
    exe = target / "uv"
    if exe.exists():
        return exe
    target.mkdir(parents=True, exist_ok=True)
    tgz = target / "uv.tar.gz"
    urllib.request.urlretrieve(UV_URL, tgz)
    expected = urllib.request.urlopen(UV_URL + ".sha256").read().decode().split()[0]
    actual = hashlib.sha256(tgz.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit(f"uv checksum mismatch: {actual} != {expected}")
    with tarfile.open(tgz) as tf:
        member = next(m for m in tf.getmembers() if m.name.endswith("/uv"))
        member.name = "uv"
        tf.extract(member, target)
    tgz.unlink()
    exe.chmod(0o755)
    return exe


def compile_lock(uv: Path) -> Path:
    lock = BUILD / "requirements.lock"
    run([str(uv), "pip", "compile", str(ROOT / "requirements.txt"), str(ROOT / "requirements-desktop.txt"),
         "--python-version", "3.12", "--python-platform", "aarch64-apple-darwin", "--quiet", "-o", str(lock)])
    return lock


def verify_install(uv: Path, lock: Path) -> int:
    """Install the engine from scratch like a user's first launch, run the tests with it, measure the download."""
    with tempfile.TemporaryDirectory() as tmp:
        cache, venv = Path(tmp) / "cache", Path(tmp) / "venv"
        env = {**os.environ, "UV_CACHE_DIR": str(cache), "UV_PYTHON_PREFERENCE": "only-managed"}
        run([str(uv), "venv", "--python", "3.12", str(venv)], env=env)
        run([str(uv), "pip", "sync", "--python", str(venv / "bin" / "python"), str(lock)], env=env)
        run([str(venv / "bin" / "python"), "-m", "pytest", "-q", "-x"], cwd=ROOT, env=env)
        size = int(subprocess.run(["du", "-sk", str(cache)], capture_output=True, text=True).stdout.split()[0]) * 1024
    print(f"Engine download (unpacked cache): {size / 1e9:.2f} GB")
    return size


def make_app(uv: Path, lock: Path, repo: str, site_url: str, version: str, cache_bytes: int | None) -> Path:
    app = DIST / "MeetFlow.app"
    if app.exists():
        shutil.rmtree(app)
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    res = contents / "Resources"
    (res / "bin").mkdir(parents=True)
    src = res / "app"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
    for part in APP_PARTS:
        shutil.copytree(ROOT / part, src / part, ignore=ignore)
    shutil.copy(lock, src / "requirements.lock")
    (src / "build_info.json").write_text(json.dumps({
        "version": version, "repo": repo, "site_url": site_url,
        "expected_cache_bytes": cache_bytes or 1_150_000_000}, indent=2))
    shutil.copy(uv, res / "bin" / "uv")
    shutil.copy(HERE / "MeetFlow.icns", res / "MeetFlow.icns")
    launcher = contents / "MacOS" / "MeetFlow"
    shutil.copy(HERE / "launcher.sh", launcher)
    launcher.chmod(0o755)
    owner = re.sub(r"[^a-z0-9]+", "-", repo.split("/")[0].lower()).strip("-") or "local"
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump({
            "CFBundleName": "MeetFlow", "CFBundleDisplayName": "MeetFlow", "CFBundleExecutable": "MeetFlow",
            "CFBundleIdentifier": f"io.github.{owner}.meetflow", "CFBundleIconFile": "MeetFlow",
            "CFBundlePackageType": "APPL", "CFBundleShortVersionString": version, "CFBundleVersion": version,
            "LSMinimumSystemVersion": "13.0", "LSArchitecturePriority": ["arm64"],
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHighResolutionCapable": True, "NSHumanReadableCopyright": "MeetFlow: local-first meeting intelligence",
        }, f)
    identity = os.environ.get("MEETFLOW_SIGN_IDENTITY", "-")
    sign = ["codesign", "--force", "--deep", "--sign", identity]
    if identity != "-":
        sign += ["--options", "runtime", "--timestamp"]
    run(sign + [str(app)])
    return app


def make_dmg(app: Path) -> Path:
    dmg = DIST / DMG_NAME
    dmg.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "MeetFlow"
        stage.mkdir()
        run(["ditto", str(app), str(stage / "MeetFlow.app")])
        (stage / "Applications").symlink_to("/Applications")
        run(["hdiutil", "create", "-volname", "MeetFlow", "-srcfolder", str(stage), "-ov", "-format", "UDZO",
             "-fs", "HFS+", str(dmg)])
    identity = os.environ.get("MEETFLOW_SIGN_IDENTITY")
    if identity:
        run(["codesign", "--sign", identity, "--timestamp", str(dmg)])
    profile = os.environ.get("MEETFLOW_NOTARY_PROFILE")
    if identity and profile:
        run(["xcrun", "notarytool", "submit", str(dmg), "--keychain-profile", profile, "--wait"])
        run(["xcrun", "stapler", "staple", str(dmg)])
    return dmg


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("Build the macOS app on a Mac (or the macos runner in GitHub Actions).")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=os.getenv("GITHUB_REPOSITORY", ""), help="owner/name on GitHub (update checks)")
    ap.add_argument("--site-url", default=os.getenv("SITE_URL", ""))
    ap.add_argument("--verify", action="store_true", help="clean test install of the engine + test suite")
    ap.add_argument("--lock", type=Path, help="use this lock file instead of resolving a fresh one")
    a = ap.parse_args()
    version = re.search(r'VERSION = "(.+?)"', (ROOT / "backend" / "version.py").read_text())[1]
    owner, _, name = a.repo.partition("/")
    site_url = a.site_url or (f"https://{owner.lower()}.github.io/{name}/" if owner and name else "")
    BUILD.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(exist_ok=True)
    uv = fetch_uv()
    lock = a.lock or compile_lock(uv)
    cache_bytes = verify_install(uv, lock) if a.verify else None
    app = make_app(uv, lock, a.repo, site_url, version, cache_bytes)
    dmg = make_dmg(app)
    shutil.copy(lock, DIST / "requirements.lock")
    print(f"\nBuilt {app}\n      {dmg} ({dmg.stat().st_size / 1e6:.0f} MB)  version {version}")


if __name__ == "__main__":
    main()
