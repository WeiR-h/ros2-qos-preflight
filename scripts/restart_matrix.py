"""Compatibility entry point for the independent MoonBit restarts verifier."""
from acceptance import run_verifier


def check_restarts(cli, work, run_cli, example):
    return run_verifier(cli, "restarts")
