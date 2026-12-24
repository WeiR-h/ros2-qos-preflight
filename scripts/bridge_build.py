"""Build a standalone Linux observer against the unmodified public ros2-mbt 0.17.0."""
import argparse
import hashlib
import io
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
MODULE = "OJII3/ros2-mbt"
VERSION = "0.17.0"
UPSTREAM = f"https://download.mooncakes.io/user/{MODULE}/{VERSION}.zip"
DIGEST = "935cea57b8a0917a5c6f5ad4cc59fb1ff0ba82c69afa2a8d7f4d117d57fa9c92"


def build(out, archive=None):
    if archive:
        data = archive.read_bytes()
    else:
        with urlopen(UPSTREAM, timeout=60) as response:
            data = response.read(32 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("unexpected public ros2-mbt archive")
    with TemporaryDirectory(prefix="qos-bridge-") as tmp:
        work = Path(tmp)
        manifest = 'name = "demo/probe"\nversion = "0.1.0"\n'
        (work / "moon.mod").write_text(manifest + f'import {{ "{MODULE}@{VERSION}", }}\n', encoding="utf-8")
        for f in ("moon.pkg", "main.mbt"):
            shutil.copyfile(ROOT / "examples/bridge" / (f + ".in"), work / f)
        with ZipFile(io.BytesIO(data)) as package:
            package.extractall(work / ".mooncakes" / MODULE)
        subprocess.run(["moon", "build", ".", "--target", "native", "--frozen", "--deny-warn"],
                       cwd=work, check=True)
        src = work / "_build/native/debug/build/probe.exe"
        with out.open("xb") as f:
            f.write(src.read_bytes())
        out.chmod(0o755)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--archive", type=Path, help="use the same pinned public ZIP offline")
    options = parser.parse_args()
    build(options.out, options.archive)
