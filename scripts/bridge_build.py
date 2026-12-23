"""Build a local-only observer against ros2-mbt 0.15.2 on Linux with MoonBit RC3."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def build(out):
    with TemporaryDirectory(prefix="qos-bridge-") as tmp:
        work = Path(tmp)
        (work / "moon.mod").write_text('name = "demo/probe"\nversion = "0.1.0"\n', encoding="utf-8")
        for f in ("moon.pkg", "main.mbt"):
            shutil.copyfile(ROOT / "examples/bridge" / (f + ".in"), work / f)
        subprocess.run(["moon", "add", "OJII3/ros2-mbt@0.15.2"], cwd=work, check=True)
        p = work / ".mooncakes/OJII3/ros2-mbt/transport/wire/udp.mbt"
        if not p.resolve().is_relative_to(work.resolve()):
            raise ValueError("adapt only an isolated dependency")
        raw = p.read_bytes()
        if hashlib.sha256(raw).hexdigest() != "0ccfb3c5d7c144a7fa3d81cc23d7527d7e05368612e66adf0b7a4273e383bfea":
            raise ValueError("unexpected ros2-mbt source")
        s = raw.decode().replace("self.server.addr", "self.server.local_addr()").replace(
            "self.server.join_multicast_group(group)", "self.server.join_multicast_group(group.ip)").replace(
            "self.receive_buffer,\n    max_len=MAX_DATAGRAM_SIZE,", "self.receive_buffer.mut_view(),")
        edited = work / "adapted.mbt.tmp"
        edited.write_text(s, encoding="utf-8")
        edited.replace(p)
        subprocess.run(["moon", "build", ".", "--target", "native", "--frozen"], cwd=work, check=True)
        src = work / "_build/native/debug/build/probe.exe"
        with out.open("xb") as f:
            f.write(src.read_bytes())
        out.chmod(0o755)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    build(parser.parse_args().out)
