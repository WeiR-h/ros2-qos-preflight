"""Compatibility entry point for the independent MoonBit orders verifier."""
from acceptance import run_verifier


def check_matrix(cli, work, run_cli, example):
    return run_verifier(cli, "orders")
