"""Install the release SDK from a verified cache or the official distribution."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import urllib.request
import zipfile


def install():
    pins = json.loads(Path("toolchain.json").read_text(encoding="utf-8"))
    system = platform.system().lower()
    if system not in ("linux", "windows") or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("The release pins cover Linux and Windows x86-64.")
    latest = "--latest" in sys.argv
    suffix = "zip" if system == "windows" else "tar.gz"
    root = Path(os.environ["RUNNER_TEMP"])
    cache = root / ("moon-current" if latest else "moon-archives")
    cache.mkdir(exist_ok=True)
    home = root / "verified-moon"
    home.mkdir()
    base = "https://cli.moonbitlang.com"
    for key, url, target in (
        ("sdk", f"{base}/binaries/latest/moonbit-{system}-x86_64.{suffix}", home),
        ("core", f"{base}/cores/core-latest.{suffix}", home / "lib"),
    ):
        path = cache / (key + "." + suffix)
        if not path.exists() or latest:
            urllib.request.urlretrieve(url, path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        print(key, digest)
        if not latest and digest != pins[system + "_" + key + "_sha256"]:
            raise SystemExit("Archive differs from release pin. Restore matching SDK cache or review a new pin.")
        if system == "windows":
            with zipfile.ZipFile(path) as z:
                z.extractall(target)
        else:
            with tarfile.open(path) as z:
                z.extractall(target, filter="data")
    bin_dir = home / "bin"
    compiler = bin_dir / ("moonc.exe" if system == "windows" else "moonc")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    if not latest and digest != pins[system + "_moonc_sha256"]:
        raise SystemExit("Compiler differs from release pin")
    if system == "linux":
        for executable in bin_dir.iterdir():
            if executable.is_file():
                executable.chmod(0o755)
    env = dict(os.environ, MOON_HOME=str(home), MOON_TOOLCHAIN_ROOT=str(home),
               PATH=str(bin_dir) + os.pathsep + os.environ["PATH"])
    # Windows resolves executables in the parent process before applying env.
    os.environ.update(env)
    subprocess.run(["moon", "version", "--all"], env=env, check=True)
    subprocess.run(["moon", "-C", str(home / "lib/core"), "bundle", "--warn-list", "-a", "--all"],
                   env=env, check=True)
    for dest, entry in (("GITHUB_PATH", bin_dir), ("GITHUB_ENV", f"MOON_HOME={home}"),
                        ("GITHUB_ENV", f"MOON_TOOLCHAIN_ROOT={home}")):
        with open(os.environ[dest], "a", encoding="utf-8") as out:
            print(entry, file=out)


if __name__ == "__main__":
    install()
