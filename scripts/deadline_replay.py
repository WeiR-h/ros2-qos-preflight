"""Replay captured deadline experiments with the independent MoonBit verifier."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from acceptance import ROOT, run_verifier


def replay_deadlines(cli, report=None):
    if report is None:
        result = run_verifier(cli, "deadline")
    else:
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / "deadlines.json"
            archive.write_text(json.dumps(report), encoding="utf-8")
            result = run_verifier(cli, "deadline", archive)
    print("PASS deadline", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    replay_deadlines(parser.parse_args().cli.resolve())
