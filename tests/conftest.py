"""Drive bin/omaroutines as a subprocess: temp state dir, temp git repos, stub hc/gh on PATH."""
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parent.parent / "bin" / "omaroutines"
NOW = int(datetime(2026, 12, 2, 12, tzinfo=timezone.utc).timestamp())  # the default test clock

# Logs argv as a JSON line; behavior comes from files in $STUB_DIR: get.json (hc get output,
# absent = terminal gone), read.txt (hc read output), run.fail (hc run fails).
HC_STUB = """#!/usr/bin/env python3
import json, os, shutil, sys, time
d = os.environ["STUB_DIR"]
open(d + "/log", "a").write(json.dumps(sys.argv[1:]) + "\\n")
open(d + "/env", "w").write(os.environ.get("GIT_TERMINAL_PROMPT", "") + "|" + os.environ.get("GIT_SSH_COMMAND", ""))
c = sys.argv[1]
def f(n): return d + "/" + n
if c == "run" and os.path.exists(f("run.fail")):
    sys.exit("boom")
if c == "kill":
    open(f("killed-" + sys.argv[2]), "w").close()
    shutil.copy(os.environ["OMAROUTINES_STATE_DIR"] + "/runs.json", f("runs-at-kill.json"))
if c == "rm" and os.path.exists(f("rm.fail")):
    sys.exit(1)
if c == "get":
    if os.path.exists(f("get.hang")):
        time.sleep(5)
    if os.path.exists(f("get.fail")):
        sys.exit(1)
    if not os.path.exists(f("get.json")):
        sys.exit(3)
    j = json.load(open(f("get.json")))
    if os.path.exists(f("killed-" + sys.argv[2])):
        j["state"] = "finished"
    print(json.dumps(j))
if c == "read" and os.path.exists(f("read.fail")):
    sys.exit(1)
if c == "read" and os.path.exists(f("read.txt")):
    print(open(f("read.txt")).read(), end="")
"""


# gh prints $STUB_DIR/gh.out (the PR url) if present; the notifier logs argv to $STUB_DIR/notify
GH_STUB = "#!/bin/sh\ncat \"$STUB_DIR/gh.out\" 2>/dev/null\nexit 0\n"
NOTIFY_STUB = """#!/usr/bin/env python3
import json, os, sys
open(os.environ["STUB_DIR"] + "/notify", "a").write(json.dumps(sys.argv[1:]) + "\\n")
"""


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True).stdout.strip()


class Env:
    def __init__(self, tmp):
        self.tmp, self.state, self.stub = tmp, tmp / "state", tmp / "stub"
        self.stub.mkdir()
        for n, body in (("hc", HC_STUB), ("gh", GH_STUB), ("omarchy-notification-send", NOTIFY_STUB)):
            (self.stub / n).write_text(body)
            (self.stub / n).chmod(0o755)
        origin = tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        self.repo = tmp / "repo"
        subprocess.run(["git", "clone", "-q", str(origin), str(self.repo)], check=True, capture_output=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "T")
        (self.repo / "README.md").write_text("hi\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "init")
        git(self.repo, "push", "-q", "-u", "origin", "main")

    def tasks(self, *tasks, version=2):
        self.state.mkdir(exist_ok=True)
        (self.state / "tasks.json").write_text(json.dumps({"version": version, "tasks": list(tasks)}))

    def task(self, **kw):
        return {"name": "demo", "prompt": "do it", "cwd": str(self.repo), "schedule": "manual", "model": "opus",
                "worktree": True, "enabled": True, **kw}

    def run(self, *args, now="2026-12-02T12:00:00", **extra):
        env = dict(os.environ, OMAROUTINES_STATE_DIR=str(self.state), STUB_DIR=str(self.stub), TZ="UTC",
                   PATH=f"{self.stub}:{os.environ['PATH']}", OMAROUTINES_NOW=now, **extra)
        return subprocess.run([str(CLI), *args], capture_output=True, text=True, env=env)

    def hc_get(self, state="live", status=None, turn=1, exit_code=None, age=120):
        """age: seconds the status has held (status_ms); None omits the field like an old hc."""
        s = {"app": "claude-code", "state": status} if status else None
        d = {"state": state, "status": s, "turn": turn, "exit_code": exit_code}
        if age is not None:
            d["status_ms"] = (NOW - age) * 1000
        (self.stub / "get.json").write_text(json.dumps(d))

    def set_runs(self, *runs):
        self.state.mkdir(exist_ok=True)
        (self.state / "runs.json").write_text(json.dumps({"version": 1, "nextRunId": 1000, "runs": list(runs)}))

    def notifications(self):
        p = self.stub / "notify"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def schedule(self):
        return json.loads((self.state / "schedule.json").read_text())

    def tasks_file(self):
        return {t["name"]: t for t in json.loads((self.state / "tasks.json").read_text())["tasks"]}

    def calls(self, cmd=None):
        p = self.stub / "log"
        calls = [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []
        return [c for c in calls if cmd is None or c[0] == cmd]

    def runs(self):
        return json.loads((self.state / "runs.json").read_text())["runs"]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)
