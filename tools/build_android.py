"""Headless Flet 0.85.3 build using an already-installed Android toolchain.

Set ANDROID_HOME and JAVA_HOME first. All compatibility changes stay under build/.
Use --cached-python only after this checkout has successfully prepared build/site-packages.
"""
from __future__ import annotations

import importlib.metadata
import os
import re
from pathlib import Path
import shutil
import sys

import yaml
from flet_cli.commands.build import Command
from flet_cli.cli import main


def installed_sdk(self):
    sdk = Path(os.environ["ANDROID_HOME"])
    java = Path(os.environ["JAVA_HOME"])
    if not (sdk / "platforms" / "android-36" / "android.jar").is_file():
        raise RuntimeError("Install Android platform 36 in ANDROID_HOME.")
    if not (java / "bin" / "javac.exe").is_file() and not (java / "bin" / "javac").is_file():
        raise RuntimeError("Set JAVA_HOME to an installed JDK 17.")
    return True


original_run = Command.run
original_build = Command.run_flutter
cached = "--cached-python" in sys.argv
if cached:
    sys.argv.remove("--cached-python")


def run(self, args, *rest, **kwargs):
    if cached and "serious_python:main" in args and "package" in args:
        for abi in ("arm64-v8a", "armeabi-v7a", "x86_64"):
            if not (self.build_dir / "site-packages" / abi / "certifi").is_dir():
                raise RuntimeError(f"Cached Python dependencies are incomplete for {abi}.")
        args = [*args, "--skip-site-packages"]
    return original_run(self, args, *rest, **kwargs)


def build(self):
    config = yaml.safe_load((self.flutter_dir / ".dart_tool/package_config.json").read_text())
    package = next(item for item in config["packages"] if item["name"] == "serious_python_android")
    from urllib.parse import urlparse, unquote
    from urllib.request import url2pathname
    location = urlparse(package["rootUri"])
    source = Path(url2pathname(unquote(location.path))) if location.scheme == "file" else (
        self.flutter_dir / ".dart_tool" / package["rootUri"]).resolve()
    target = self.build_dir / "android-runtime-compat"
    if source.resolve() != target.resolve():
        shutil.copytree(source, target, dirs_exist_ok=True)
    ndks = [p.name for p in (Path(os.environ["ANDROID_HOME"]) / "ndk").iterdir() if p.is_dir()]
    ndk = os.environ.get("TASKSAPP_ANDROID_NDK") or max(
        ndks, key=lambda value: tuple(int(part) for part in value.split(".")))
    gradle = target / "android/build.gradle"
    text = gradle.read_text()
    text = text.replace("compileSdkVersion 31", f"compileSdkVersion 36\n    ndkVersion '{ndk}'")
    text = re.sub(r"ndkVersion '[^']+'", f"ndkVersion '{ndk}'", text)
    if "overwrite false" not in text:
        text = text.replace("onlyIfModified true", "onlyIfModified true\n        overwrite false")
    gradle.write_text(text)
    overrides = self.flutter_dir / "pubspec_overrides.yaml"
    data = yaml.safe_load(overrides.read_text()) if overrides.exists() else {}
    data.setdefault("dependency_overrides", {})["serious_python_android"] = {"path": str(target)}
    overrides.write_text(yaml.safe_dump(data))
    pubspec = self.flutter_dir / "pubspec.yaml"
    data = yaml.safe_load(pubspec.read_text())
    splash = data.get("dev_dependencies", {}).pop("flutter_native_splash", None)
    if splash:
        data["dependencies"]["flutter_native_splash"] = splash
    pubspec.write_text(yaml.safe_dump(data, sort_keys=False))
    return original_build(self)


if __name__ == "__main__":
    if importlib.metadata.version("flet") != "0.85.3":
        raise RuntimeError("Review this compatibility helper before using another Flet version.")
    Command._confirm_android_sdk_installation = installed_sdk
    Command.install_jdk = lambda self: None
    Command.install_android_sdk = lambda self: None
    Command.run = run
    Command.run_flutter = build
    sys.argv = [sys.argv[0], "build", "apk", "--skip-flutter-doctor", *sys.argv[1:]]
    main()
