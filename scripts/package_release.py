"""Build, test and freeze one local ros2-qos-preflight release."""
import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from acceptance import ROOT

PROJECT = "ros2-qos-preflight"
CLI = "dist/qos-preflight.js"
CHECKSUM = "dist/SHA256SUMS.txt"

def sha256(data):
    return hashlib.sha256(data).hexdigest()

def canonical_json(data):
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

def command(*argv, cwd=ROOT, env=None, capture=False):
    completed = subprocess.run(list(map(str, argv)), cwd=cwd, env=env,
                               check=True, timeout=420, capture_output=capture,
                               encoding="utf-8")
    return completed.stdout.strip() if capture else None

def tool_env(home):
    env = dict(os.environ)
    if home is not None:
        env["MOON_HOME"] = str(home.resolve())
        env["PATH"] = str(home.resolve() / "bin") + os.pathsep + env["PATH"]
    moonc = shutil.which("moonc", path=env.get("PATH"))
    moon = shutil.which("moon", path=env.get("PATH"))
    if not moon or not moonc:
        raise ValueError("put moon and moonc on PATH, or provide --moon-home")
    return env, moon, moonc

def sources():
    fixed = ("README.md", "CHANGELOG.md", "LICENSE", "THIRD_PARTY.md", "toolchain.json",
             "moon.mod", "moon.pkg", "evidence/README.md")
    globs = ("*.mbt", "cmd/**/*.mbt", "cmd/**/moon.pkg", "examples/**/*.json",
             "scripts/*.py", "examples/consumer/*.in", "examples/bridge/*.in", "licenses/*.txt", "evidence/*.json", "evidence/*.md", "docs/*.md", "docs/workflows/*.yml")
    names = sorted({*fixed, *(p.relative_to(ROOT).as_posix()
                              for pattern in globs for p in ROOT.glob(pattern) if p.is_file())})
    return {name: (ROOT / name).read_bytes() for name in names}

def freeze(version, home, live_summary=None):
    dist = ROOT / "dist"
    archive = dist / f"qos-preflight-{version}.zip"
    evidence = ROOT / "evidence" / "releases" / f"v{version}.json"
    if archive.exists() or evidence.exists():
        raise ValueError(f"v{version} is already frozen")
    mod_text = (ROOT / "moon.mod").read_text(encoding="utf-8")
    if not re.search(rf'^version = "{re.escape(version)}"$', mod_text, flags=re.M):
        raise ValueError("moon.mod version does not match requested release")
    pins = json.loads((ROOT / "toolchain.json").read_text(encoding="utf-8"))
    env, moon, moonc = tool_env(home)
    compiler = command(moonc, "-v", env=env, capture=True)
    if compiler.split()[0] != "v" + pins["moonc"]:
        raise ValueError(f"expected moonc {pins['moonc']}, got {compiler}")
    platform = {"win32": "windows", "linux": "linux"}[sys.platform]
    if sha256(Path(moonc).read_bytes()) != pins[platform + "_moonc_sha256"]:
        raise ValueError("moonc does not match verified official checksum")
    moon_version = command(moon, "version", env=env, capture=True)
    node_version = command("node", "--version", capture=True)
    command(moon, "check", "--target", "js", "--deny-warn", "--frozen", env=env)
    command(moon, "test", "--target", "js", "--deny-warn", "--frozen", env=env)
    command(moon, "build", "--target", "js", "--release", "--deny-warn", "--frozen", env=env)
    artifact = ROOT / "_build/js/release/build/cmd/qos-preflight/qos-preflight.js"
    verifier = ROOT / "_build/js/release/build/cmd/qos-verify/qos-verify.js"
    payload = artifact.read_bytes()
    cli_sha = sha256(payload)
    if command("node", artifact, "--version", capture=True) != f"{PROJECT} {version}":
        raise ValueError("built CLI version does not match release")
    live_record = None
    if live_summary is not None:
        path = live_summary.resolve()
        relpath = path.relative_to(ROOT).as_posix()
        if path.parent != ROOT / "evidence" or path.suffix != ".json":
            raise ValueError("live summary must be a JSON file in evidence/")
        raw = path.read_bytes()
        result = json.loads(raw)
        if (result.get("status") != "pass" or result.get("tool") != f"{PROJECT} {version}"
                or result.get("cli_sha256") != cli_sha):
            raise ValueError("live summary does not verify this exact CLI")
        live_record = {"file": relpath, "sha256": sha256(raw)}
        if result.get("schema") == "ros2-qos-guarded-case/v1":
            cases = result["cases"]
            if [len(cases[name]) for name in ("normal", "recover", "gap", "missing")] != [5, 5, 2, 2]:
                raise ValueError("incomplete Nav2 recovery evidence")
            live_record.update(nav2=result["nav2"], cases=list(cases))
        elif result.get("schema") == "ros2-qos-temperature-validation/v1":
            if result["source_stage_checks"] != 24 or result["wrong_order_gate"]["graph_status"] != "drift":
                raise ValueError("temperature observations incomplete")
            live_record.update(message_type=result["message_type"], source_stage_checks=24)
        elif result.get("schema") == "ros2-qos-deadline-validation/v1":
            if result["checks"] != {"runs": 6, "stages": 18, "mismatches": 3, "compatible": 15}:
                raise ValueError("deadline observations incomplete")
            live_record.update(result["checks"])
        elif result.get("schema") == "ros2-qos-bridge/v1":
            if result["checks"] != {"endpoints": 6, "statuses": ["pass", "fail", "pass"]}:
                raise ValueError("bridge evidence incomplete")
            live_record.update(result["checks"])
        else:
            live_record.update(map_publisher=result["new_map_publisher"], oracle_cases=result["oracle_cases"])
            if "live_gate" in result:
                sample = result["live_gate"]
                report = sample["report"]
                if report["evidence"] != "current" or report["graph_status"] != "match":
                    raise ValueError("missing live-gate evidence")
                if sha256(canonical_json(sample["observed"])) != sample["window"]["observed_sha256"]:
                    raise ValueError("window belongs to another snapshot")
                live_record.update(received=report["received_unique"], sent=report["sent_unique"],
                                   delivery=report["delivery_status"])
    dist.mkdir(exist_ok=True)
    evidence.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="release-", dir=dist) as directory:
        staging = Path(directory)
        offline = staging / "offline-current.json"
        command(sys.executable, "scripts/acceptance.py", "--cli", artifact, "--evidence", offline)
        files = sources()
        benchmark = json.loads(files["evidence/search-v0.0.20.json"])
        if version == "0.0.20":
            for file, expected in benchmark["sources"]["head"].items():
                if sha256(files[file]) != expected:
                    raise ValueError("benchmark has different source: " + file)
        if version == "0.0.25":
            comparison = json.loads(files["evidence/search-v0.0.25.json"])
            for file, expected in comparison["sources"]["head"].items():
                if sha256(files[file]) != expected:
                    raise ValueError("benchmark has different source: " + file)
        record = {
            "version": f"v{version}",
            "compiler": compiler,
            "moon": moon_version.splitlines()[0],
            "node": node_version,
            "cli_sha256": cli_sha,
            "source_sha256": {name: sha256(contents) for name, contents in files.items()
                              if name.endswith((".mbt", ".pkg", ".py")) or name == "moon.mod"},
            "review_inputs": {name: sha256(contents) for name, contents in files.items()
                              if name.startswith(("examples/", "evidence/")) and name.endswith(".json")},
            "local_checks": ["moon check --target js --deny-warn", "moon test --target js --deny-warn", "MoonBit JS release build",
                             "24 permutations / 360 subscription checks",
                             "complete five-stage history, missing withdrawal and rejected source",
                             "MoonBit CLI contract checks", "offline acceptance", "clean ZIP consumer", "separate MoonBit client",
                             "offline three-scenario demo", "licenses and notices",
                             "temperature measurements and gate replay", "deadline and native discovery replay",
                             "freshness and delivery gate", "20-unit search and exhaustive small graph", "quick review",
                             "27-window recovery replay", "standalone HTML and JSON reviewer report",
                             "persistent recovery across forced exits", "event-bound map delivery",
                             "Nav2 route geometry, obstacle and restart controls",
                             "paired replay on eight classes, full matrix input digest",
                             "ros2cli six stages, independent demo/wave consumer",
                             "per-source writer delivery and duplicate origins",
                             "independent enumeration of 32 QoS orders",
                             "bounded transition vs independent enumeration",
                             "40 randomized Jazzy runs / 160 historical stage audits",
                             "standalone host and 6 Nav2 plans in two processes",
                             "48 enumerated cases and fixed 80-row three-layer evidence"],
        }
        if live_record is not None:
            record["live_validation"] = live_record
        files[CLI] = payload
        files["dist/qos-verify.js"] = verifier.read_bytes()
        record["verifier_sha256"] = sha256(verifier.read_bytes())
        files[CHECKSUM] = f"{cli_sha}  qos-preflight.js\n".encode("ascii")
        files["evidence/offline-current.json"] = offline.read_bytes()
        files["evidence/release.json"] = canonical_json(record)
        stamp = date.fromisoformat(pins["checked_at"])
        candidate = staging / archive.name
        with ZipFile(candidate, "w", compression=ZIP_DEFLATED) as package:
            for name, data in sorted(files.items()):
                item = ZipInfo(name, date_time=(stamp.year, stamp.month, stamp.day, 0, 0, 0))
                package.writestr(item, data, compress_type=ZIP_DEFLATED)
        clean = staging / "clean"
        with ZipFile(candidate) as package:
            if package.testzip() is not None or set(package.namelist()) != set(files):
                raise ValueError("archive entries are invalid")
            package.extractall(clean)
        if sha256((clean / "dist/qos-verify.js").read_bytes()) != record["verifier_sha256"]:
            raise ValueError("verifier differs from checked build")
        if sha256((clean / CLI).read_bytes()) != cli_sha:
            raise ValueError("clean consumer artifact differs from checked CLI")
        command(sys.executable, "scripts/acceptance.py", "--cli", CLI, cwd=clean)
        command(sys.executable, "scripts/consumer.py", "--local", cwd=clean, env=env)
        command(sys.executable, "scripts/host_client.py", "--local", cwd=clean, env=env)
        command(sys.executable, "scripts/demo.py", cwd=clean)
        command(sys.executable, "scripts/quick_review.py", cwd=clean)
        review = json.loads(command(sys.executable, "scripts/review.py", "--json", "--html", "review.html",
                                    cwd=clean, capture=True))
        if not review["archive_cli_verified"] or review["version"] != version or review["nav2"]["windows"] != 27:
            raise ValueError("offline review is incomplete")
        if "S1" not in (clean / "review.html").read_text(encoding="utf-8"):
            raise ValueError("review HTML missing S1")
        html = (clean / "review.html").read_text(encoding="utf-8")
        if not all(marker in html for marker in ("<polyline", "80 组", "先订阅端", "四节点场景", "允许重排", "整套检查通过")):
            raise ValueError("missing review scenario or plot")
        if review["ros2cli"]["order"] != ["rx", "tx"] or review["comparison"]["path"]["false_continue"]:
            raise ValueError("release review differs from paired controls")
        for name in ("LICENSE", "THIRD_PARTY.md", "licenses/MoonBit-core-LICENSE.txt",
                     "licenses/MoonBit-core-NOTICE.txt", "CHANGELOG.md", "README.md"):
            if not files[name].strip():
                raise ValueError("Empty release document " + name)
        for source in ("LICENSE", "NOTICE"):
            if home is not None:
                upstream = home / "lib/core" / source
                if upstream.read_bytes() != files[f"licenses/MoonBit-core-{source}.txt"]:
                    raise ValueError("MoonBit core attribution differs from SDK " + source)
        archive_sha = sha256(candidate.read_bytes())
        # Retain the destination directory permissions on Windows.
        with archive.open("xb") as out:
            out.write(candidate.read_bytes())
    (ROOT / CLI).write_bytes(payload)
    (dist / "qos-verify.js").write_bytes(files["dist/qos-verify.js"])
    (ROOT / CHECKSUM).write_bytes(files[CHECKSUM])
    archive.with_suffix(".zip.sha256").write_text(f"{archive_sha}  {archive.name}\n", encoding="ascii")
    record["archive"] = {"file": archive.name, "sha256": archive_sha, "entries": len(files)}
    evidence.write_bytes(canonical_json(record))
    print(f"Frozen v{version} | SHA-256 {archive_sha} | {archive}", flush=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="version in the 0.0.x series, without v")
    parser.add_argument("--moon-home", type=Path)
    parser.add_argument("--live-summary", type=Path, help="include a passing live receipt for the exact CLI bytes")
    options = parser.parse_args()
    if not re.fullmatch(r"0\.0\.[1-9][0-9]*", options.version):
        parser.error("expected a version in the 0.0.x series")
    try:
        freeze(options.version, options.moon_home, options.live_summary)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"release failed: {error}\n")

if __name__ == "__main__":
    main()
