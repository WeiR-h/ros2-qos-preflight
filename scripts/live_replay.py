"""Check the Python ROS capture adapter independently of the CLI."""
from datetime import datetime
from unittest.mock import patch
import time

from acceptance import run_verifier
from ros_capture import CaptureError, capture_stamp


def check_capture_stamp():
    now = time.time_ns() // 1_000_000
    with patch("ros_capture.time.time_ns", return_value=(now - 2500) * 1_000_000):
        observed = capture_stamp("test-batch")
    assert round(datetime.fromisoformat(observed["captured_at"]).timestamp() * 1000) == observed["captured_ms"]
    assert "batch" not in capture_stamp(None)
    for invalid in ("", " ", " a", "b ", 1):
        try:
            capture_stamp(invalid)
        except CaptureError:
            continue
        raise AssertionError(invalid)


def check_live(cli):
    check_capture_stamp()
    return run_verifier(cli, "live_gate")
