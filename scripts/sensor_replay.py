"""Replay the recorded two-source temperature experiment through MoonBit."""
import argparse
from pathlib import Path

from acceptance import ROOT, run_verifier


def check_temperature(cli, work=None):
    result = run_verifier(cli, "temperature")
    print("PASS temperature sources", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    check_temperature(parser.parse_args().cli)
