"""Live-gate fixtures use a fresh, isolated batch and actual CLI wall clock."""
import copy
import hashlib
import json
from pathlib import Path
from datetime import datetime
from unittest.mock import patch
import time
from ros_capture import capture_stamp, CaptureError
from tempfile import TemporaryDirectory

from acceptance import run_cli, example, ROOT


def check_live(cli):
    old, new = example("old"), example("new")
    plan = example("camera-first")
    criteria = {"schema": "ros2-qos-criteria/v1", "unit": "consumer", "endpoint": "input",
                "batch": "test-batch", "minimum": 2, "min_percent": 75, "max_age_ms": 60000}
    now = time.time_ns() // 1_000_000
    with patch("ros_capture.time.time_ns", return_value=(now - 2500) * 1_000_000):
        observed = dict(old, **capture_stamp(criteria["batch"]))
    assert round(datetime.fromisoformat(observed["captured_at"]).timestamp() * 1000) == observed["captured_ms"]
    assert "batch" not in capture_stamp(None)
    for invalid in ("", " ", " a", "b ", 1):
        try:
            capture_stamp(invalid)
        except CaptureError:
            continue
        raise AssertionError(invalid)
    sample = {"schema":"ros2-qos-window/v1", "batch":criteria["batch"], "stage":0,
              "unit":"consumer", "endpoint":"input", "sent":["0","1","2","3"],
              "start_ms":now-2000, "end_ms":now-1000, "received":["1","2","3","3","old"]}
    with TemporaryDirectory() as tmp:
        def probe(code, obs=observed, rules=criteria, **updates):
            data = dict(sample, observed_sha256=hashlib.sha256(json.dumps(obs).encode()).hexdigest())
            data.update(updates)
            return run_cli(cli, Path(tmp), old, new, plan, code, operation="live", stage=0,
                           extra={"--observed":obs, "--criteria":rules, "--window":data})
        ok = probe(0)
        assert ok["graph_status"] == "match" and ok["received_unique"] == 3
        assert probe(1, received=["0","0","0"])["received_unique"] == 1
        assert probe(1, received=["1","2"])["new_message"]
        assert not probe(1, received=[])["new_message"]
        assert not probe(1, sent=[], received=[])["new_message"]
        assert not probe(1, received=["old"])["new_message"]
        assert probe(2, received=None)["new_message"] is None
        assert probe(2, batch="obsolete")["evidence"] == "batch_mismatch"
        assert probe(2, obs=dict(observed, captured_ms=now-90000))["delivery_status"] == "unknown"
        assert probe(2, end_ms=now+90000)["delivery_status"] == "unknown"
        assert probe(2, stage=1)["evidence"] == "unbound_window"
        assert probe(2, observed_sha256="0"*64)["evidence"] == "unbound_window"
        for key in ("batch", "captured_ms"):
            partial = observed.copy()
            del partial[key]
            assert probe(2, obs=partial)["delivery_status"] == "unknown"
        changed = copy.deepcopy(observed)
        changed["units"][0]["endpoints"][0]["node"] = "/other"
        assert probe(1, obs=changed)["graph_status"] == "drift"
        assert "min_percent" in probe(64, rules=dict(criteria, min_percent=101))
        assert "one required" in probe(64, rules=dict(criteria, endpoint="typo"))
        assert "window.sent" in probe(64, sent=[1,2])
    result = {"coverage":"fresh, duplicate, insufficient, stale, unbound, future, missing, silent, drift"}
    archive = ROOT / "evidence/nav2-v0.0.19.json"
    if archive.exists():
        item = json.loads(archive.read_bytes())["live_gate"]
        tx = set(item["window"]["sent"])
        rx = set(item["window"]["received"])
        assert len(tx & rx) == item["report"]["received_unique"]
        assert item["report"]["sent_unique"] == len(tx)
        assert item["report"]["graph_status"] == "match"
        result["measured_s4"] = [len(tx & rx),len(tx)]
    print("PASS live gate", result)
    return result
