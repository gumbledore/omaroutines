"""Drive bin/omaroutines as a subprocess: temp state dir, temp git repos, stub hc/gh on PATH."""
import json
import os
import subprocess
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parent.parent / "bin" / "omaroutines"

# Logs argv as a JSON line; behavior comes from files in $STUB_DIR: get.json (hc get output,
# absent = terminal gone), read.txt (hc read output), run.fail (hc run fails).
HC_STUB = """#!/usr/bin/env python3
import json, os, sys
d = os.environ["STUB_DIR"]
open(d + "/log", "a").write(json.dumps(sys.argv[1:]) + "\\n")
c = sys.argv[1]
def f(n): return d + "/" + n
if c == "run" and os.path.exists(f("run.fail")):
    sys.exit("boom")
if c == "get":
    if not os.path.exists(f("get.json")):
        sys.exit(3)
    print(open(f("get.json")).read())
if c == "read" and os.path.exists(f("read.txt")):
    print(open(f("read.txt")).read(), end="")
"""


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True).stdout.strip()


class Env:
    def __init__(self, tmp):
        self.tmp, self.state, self.stub = tmp, tmp / "state", tmp / "stub"
        self.stub.mkdir()
        for n, body in (("hc", HC_STUB), ("gh", "#!/bin/sh\nexit 0\n")):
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

    def run(self, *args, now="2026-12-02T12:00:00"):
        env = dict(os.environ, OMAROUTINES_STATE_DIR=str(self.state), STUB_DIR=str(self.stub), TZ="UTC",
                   PATH=f"{self.stub}:{os.environ['PATH']}", OMAROUTINES_NOW=now)
        return subprocess.run([str(CLI), *args], capture_output=True, text=True, env=env)

    def hc_get(self, state="live", status=None, turn=1, exit_code=None):
        s = {"app": "claude-code", "state": status} if status else None
        (self.stub / "get.json").write_text(json.dumps({"state": state, "status": s, "turn": turn, "exit_code": exit_code}))

    def calls(self, cmd=None):
        p = self.stub / "log"
        calls = [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []
        return [c for c in calls if cmd is None or c[0] == cmd]

    def runs(self):
        return json.loads((self.state / "runs.json").read_text())["runs"]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)
