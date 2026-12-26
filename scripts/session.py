"""Persist a single rollout stage. The MoonBit CLI remains the decision maker."""
import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FILES = ("old", "new", "plan", "observed", "criteria")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def evaluate(cli, inputs, stage, windows):
    with tempfile.TemporaryDirectory() as tmp:
        argv = ["node", str(cli), "recover", "--json", "--stage", str(stage)]
        history = json.dumps(dict(schema="ros2-qos-recovery/v2", windows=windows)).encode()
        for name, payload in dict(inputs, window=history).items():
            path = Path(tmp) / name
            path.write_bytes(payload)
            argv += ["--" + name, str(path)]
        p = subprocess.run(argv, capture_output=True, timeout=45)
        require(p.returncode in (0, 1, 2), p.stderr.decode(errors="replace").strip())
        result = json.loads(p.stdout)
        require(result["exit_code"] == p.returncode and result["retries"] == len(windows)-1,
                "unexpected CLI response")
        return result


def submit(db, cli, inputs, stage, window=None, *, create=False, resume=False):
    """Commit the sample before evaluating. Interrupted work must be resumed first."""
    require((window is None) == resume and not (create and resume), "choose one operation")
    binding = json.dumps([stage, hashlib.sha256(cli.read_bytes()).hexdigest(),
                          {k: hashlib.sha256(inputs[k]).hexdigest() for k in FILES}], sort_keys=True)
    if create:
        db.open("xb").close()
    with contextlib.closing(sqlite3.connect(db.resolve().as_uri() + "?mode=rw", uri=True)) as conn:
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("BEGIN IMMEDIATE")
        if create:
            conn.execute("CREATE TABLE stage (binding TEXT, samples TEXT, action TEXT, receipt TEXT)")
            conn.execute("INSERT INTO stage VALUES (?, '[]', 'recheck', NULL)", (binding,))
        (saved, samples, action, _), = conn.execute("SELECT * FROM stage").fetchall()
        require(saved == binding, "task configuration, snapshot or CLI changed")
        windows = json.loads(samples)
        require(create or windows, "history missing")
        if resume:
            require(action == "pending", "no interrupted observation to resume")
        else:
            require(action == "recheck" and len(windows) < 4, "stage closed or observation pending")
            require(isinstance(window, dict), "expected a window object")
            windows.append(window)
            samples = json.dumps(windows, separators=(",", ":"))
            conn.execute("UPDATE stage SET samples=?, action='pending'", (samples,))
            conn.commit()
            conn.execute("BEGIN IMMEDIATE")
            require(conn.execute("SELECT action, samples FROM stage").fetchone() == ("pending", samples),
                    "another worker already processed this sample")
        report = evaluate(cli, inputs, stage, windows)
        conn.execute("UPDATE stage SET action=?, receipt=?", (report["action"], json.dumps(report)))
        conn.commit()
        return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["begin", "append", "resume"])
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    p.add_argument("--stage", type=int, required=True)
    for name in FILES:
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--window", type=Path)
    a = p.parse_args()
    try:
        data = {name: getattr(a, name).read_bytes() for name in FILES}
        window = json.loads(a.window.read_bytes()) if a.window else None
        result = submit(a.db, a.cli, data, a.stage, window, create=a.action == "begin",
                        resume=a.action == "resume")
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError, KeyError) as exc:
        p.exit(64, f"hold: {exc}\n")
    print(json.dumps(result, ensure_ascii=True))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
