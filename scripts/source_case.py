"""Compatibility entry point for the independent MoonBit sources verifier."""
from acceptance import run_verifier


def check_sources(cli):
    return run_verifier(cli, "sources")
