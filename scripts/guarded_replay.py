"""Offline check of archived decisions. Never authorize a deployment from this script."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from acceptance import ROOT, example, run_cli


def replay(cli):
    data = json.loads((ROOT / "evidence/guarded-v0.0.23.json").read_bytes())
    old, new, plan = [example("four-unit/" + name) for name in ("old", "new", "recommended-plan")]
    total = 0
    with TemporaryDirectory() as tmp:
        for name, count in (("normal", 5), ("recover", 5), ("gap", 2), ("missing", 2)):
            stages = data["cases"][name]
            assert len(stages) == count
            if name == "recover":
                assert [d["action"] for d in stages[1]["decisions"]] == ["recheck", "recheck", "continue"]
            if count == 2:
                assert len(stages[1]["decisions"]) == 4
            for i, stage in enumerate(stages):
                snapshot, history = stage["snapshot"], stage["history"]
                original = (json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode()
                windows = history["windows"]
                assert i == stage["stage"] and len(windows) == len(stage["decisions"])
                assert all(w["observed_sha256"] == hashlib.sha256(original).hexdigest() for w in windows)
                # Rebase an isolated copy, preserving the original intervals and sequence labels.
                shift = time.time_ns() // 1_000_000 - windows[-1]["end_ms"] - 1000
                obs = dict(snapshot, captured_ms=snapshot["captured_ms"] + shift)
                rebased = copy.deepcopy(history)
                for window in rebased["windows"]:
                    window["observed_sha256"] = hashlib.sha256(json.dumps(obs).encode()).hexdigest()
                    for key in ("start_ms", "end_ms"):
                        window[key] += shift
                # Verify each prefix as seen by the deployment driver, not just the last verdict.
                for end, decision in enumerate(stage["decisions"][:-1], 1):
                    partial = dict(rebased, windows=rebased["windows"][:end])
                    step = run_cli(cli, Path(tmp), old, new, plan, decision["code"], operation="recover",
                                   stage=i, extra={"--observed": obs, "--criteria": stage["criteria"],
                                                   "--window": partial})
                    assert step["action"] == decision["action"] == "recheck"
                    assert step["retries"] == end - 1
                last = stage["decisions"][-1]
                result = run_cli(cli, Path(tmp), old, new, plan, last["code"], operation="recover",
                                 stage=i, extra={"--observed": obs, "--criteria": stage["criteria"],
                                                 "--window": rebased})
                expected = "review" if count == 2 and i == 1 else "continue"
                assert result["action"] == last["action"] == expected
                for j, (attempt, decision) in enumerate(zip(result["attempts"], stage["decisions"], strict=True)):
                    assert decision["action"] == (expected if j == len(windows)-1 else "recheck")
                    rows = [[r["unit"], r["received_unique"], r["sent_unique"]] for r in attempt["routes"]]
                    assert rows == decision["counts"]
                    total += 1
            print("OFFLINE", name, len(stages), "stages; S1", [d["action"] for d in stages[1]["decisions"]])
    return {"cases": 4, "stages": 14, "windows": total}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "dist/qos-preflight.js")
    if not __debug__:
        parser.error("run without -O")
    print(replay(parser.parse_args().cli.resolve()))
