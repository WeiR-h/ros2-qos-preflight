"""Compatibility entry point for the independent MoonBit scaling verifier."""
from acceptance import run_verifier


def check_groups(cli):
    return run_verifier(cli, "scaling")
