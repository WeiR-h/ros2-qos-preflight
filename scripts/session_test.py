"""Independent processes and forced exits at durable recovery boundaries."""
from pathlib import Path
from contextlib import closing
import json
import sqlite3
import subprocess
import sys
import tempfile

from session import FILES, ROOT
from set_replay import inputs


def check_sessions(cli):
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        *files, template = inputs()
        args = ["--stage", "0", "--cli", str(cli)]
        for key, data in zip(FILES, files, strict=True):
            (base/key).write_text(json.dumps(data), encoding="utf-8")
            args.extend(["--"+key, key])

        def call(db, op, code, i=None, gap=False, duplicate=False, crash=False):
            argv = [sys.executable, str(ROOT/"scripts/session.py")]
            if crash:
                argv = [sys.executable, "-c", "import sys, os; sys.path.insert(0,sys.argv.pop(1)); "
                        "import session; session.evaluate=lambda *args:os._exit(73); session.main()",
                        str(ROOT/"scripts")]
            argv += [op, "--db", db, *args]
            if i is not None:
                ids = [f"{i-int(duplicate)}-{n}" for n in range(2)]
                rows = [dict(r, sent=ids, received=[] if gap else ids) for r in template["routes"]]
                w = dict(template, routes=rows, start_ms=template["start_ms"]+i*600,
                         end_ms=template["end_ms"]+i*600)
                (base/"sample").write_text(json.dumps(w), encoding="utf-8")
                argv += ["--window", "sample"]
            p = subprocess.run(argv, cwd=base, capture_output=True, timeout=60)
            assert p.returncode == code, (p.returncode, p.stderr, p.stdout[:300])
            if code <= 2:
                return json.loads(p.stdout)

        call("absent", "append", 64, 0)
        for i in range(3):
            call("stage", "begin" if i == 0 else "append", 73, i, gap=i == 0, crash=True)
            call("stage", "append", 64, i)
            r = call("stage", "resume", (1, 2, 0)[i])
            assert (r["action"], r["retries"], r["consecutive"]) == (
                "continue" if i == 2 else "recheck", i, i)
        call("stage", "resume", 64)
        call("stage", "begin", 64, 0)
        call("stage", "append", 64, 3)
        call("repeat", "begin", 1, 0, gap=True)
        call("repeat", "append", 2, 1)
        for k in ("criteria", "observed", "plan"):
            original = (base/k).read_bytes()
            (base/k).write_bytes(original+b" ")
            call("repeat", "append", 64, 2)
            (base/k).write_bytes(original)
        call("repeat", "append", 64, 2, duplicate=True)
        for i in range(4):
            outcome = call("exhausted", "append" if i else "begin", 1, i, gap=True)
        assert outcome["action"] == "review" and outcome["retries"] == 3
        call("exhausted", "append", 64, 4)
        with closing(sqlite3.connect(base/"stage")) as c:
            assert json.loads(c.execute("SELECT receipt FROM stage").fetchone()[0])["action"] == "continue"
    print("PASS durable recovery: 3 interrupted samples, immutable configuration, no duplicate release")
    return {"interrupted": 3, "exhausted": "review", "duplicate": "blocked"}


if __name__ == "__main__":
    check_sessions(Path(sys.argv[1]).resolve())
