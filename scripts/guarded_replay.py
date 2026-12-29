"""Offline recovery history. The actual CLI checks run in MoonBit."""
import argparse
from pathlib import Path

from acceptance import ROOT, run_verifier


def replay(cli):
    return run_verifier(cli, "guarded_replay")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    if not __debug__:
        parser.error("run without -O")
    print(replay(parser.parse_args().cli.resolve()))
