import json
import subprocess

from conftest import NOW, git


def launched(env, **task):
    env.tasks(env.task(**task))
    assert env.run("trigger", "demo").returncode == 0
    return env.runs()[-1]


def touch(wt, name="new.txt"):
    subprocess.run(["touch", f"{wt}/{name}"], check=True)


def fail(env, rid="1", **get):
    env.hc_get(**get)
    env.run("settle", rid)
    return env.runs()[-1]


def test_failure_and_blocked_keep_everything_and_notify_once(env):
    for i, get in enumerate((dict(state="finished", exit_code=2), dict(status="blocked")), 1):
        env.stub.joinpath("log").unlink(missing_ok=True)
        launched(env)
        r = fail(env, str(i), **get)
        assert r["terminal"] and r["worktree_path"] and r["worktree_branch"]
        assert not env.calls("kill") and not env.calls("rm")
        assert git(env.repo, "branch", "--list", r["worktree_branch"])
        env.run("sweep")
        env.run("sweep")
        env.run("dismiss", str(i), "--force")
    assert [n[2] for n in env.notifications()] == ["Omaroutines: demo failed", "Omaroutines: demo needs input"]


def test_timeout_keeps_terminal_and_worktree(env):
    launched(env, timeout=5)
    env.hc_get(status="working")
    env.run("settle", "1", now="2026-12-02T12:06:00")
    r = env.runs()[-1]
    assert r["reason"] == "timeout" and r["terminal"] and r["worktree_path"]


def test_notification_click_focuses_terminal(env):
    launched(env)
    fail(env, state="finished")
    env.run("sweep")
    (n,) = env.notifications()
    assert n[n.index("--exec") + 1:] == ["herdr-app", "do", "agent.focus", "--terminal", "omr-1"]
    assert "failed" in n[2]


def test_needs_attention_notifies_but_success_does_not(env):
    launched(env)
    touch(env.runs()[-1]["worktree_path"])
    env.hc_get(status="done")
    env.run("sweep")
    assert env.runs()[-1]["status"] == "needs_attention" and len(env.notifications()) == 1
    env.run("dismiss", "1", "--force")
    env.stub.joinpath("notify").unlink()
    env.run("trigger", "demo")
    env.hc_get(status="done")
    env.run("sweep")
    assert env.runs()[-1]["status"] == "success" and not env.notifications()


def test_dismiss_saves_transcript_and_removes_everything(env):
    run = launched(env)
    fail(env, state="finished")
    (env.stub / "read.txt").write_text("the transcript\n")
    r = env.run("dismiss", "1")
    assert r.returncode == 0, r.stderr
    d = env.runs()[-1]
    assert d["status"] == "failure" and d["dismissed"] is True
    assert d["terminal"] is None and d["worktree_path"] is None and d["worktree_branch"] is None
    assert (env.state / "logs" / "1.out").read_text() == "the transcript\n"
    assert [c[0] for c in env.calls() if c[0] in ("kill", "rm")] == ["kill", "rm"]
    assert not (env.repo / ".worktrees" / "demo-20261202-120000-1").exists()
    assert not git(env.repo, "branch", "--list", run["worktree_branch"])
    assert env.run("log", "1").stdout == "the transcript\n"


def test_dismiss_refuses_unpushed_or_uncommitted_without_force(env):
    run = launched(env)
    wt = run["worktree_path"]
    touch(wt)
    fail(env, state="finished")
    r = env.run("dismiss", "1")
    assert r.returncode == 1 and "--force" in r.stderr and not env.calls("kill")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "w")
    assert env.run("dismiss", "1").returncode == 1  # committed but not pushed
    git(wt, "push", "-q", "origin", "HEAD")
    assert env.run("dismiss", "1").returncode == 0


def test_dismiss_force_discards_work_and_refuses_running_without_it(env):
    run = launched(env)
    touch(run["worktree_path"])
    assert env.run("dismiss", "1").returncode == 1  # running
    assert env.run("dismiss", "1", "--force").returncode == 0
    d = env.runs()[-1]
    assert d["dismissed"] and d["status"] == "failure" and d["end"] == NOW
    assert not (env.repo / ".worktrees" / "demo-20261202-120000-1").exists()
    n = len(env.calls("get"))
    env.run("sweep")  # a dismissed open run is not settled again
    assert len(env.calls("get")) == n


def test_dismiss_skipped_run(env):
    env.set_runs({"id": 3, "task": "demo", "trigger": "missed", "start": 1, "end": 1, "status": "skipped",
                  "reason": "r", "terminal": None, "worktree_path": None})
    env.tasks(env.task())
    assert env.run("dismiss", "3").returncode == 0 and env.runs()[0]["dismissed"]


def test_enable_disable_and_list_json(env):
    env.tasks(env.task(schedule="*-*-* 15:00:00", enabled=False, next_due=5), env.task(name="man"))
    assert env.run("enable", "demo").returncode == 0
    assert env.tasks_file()["demo"]["enabled"] is True and env.tasks_file()["demo"]["next_due"] == 5
    assert env.schedule()["demo"]["next_due"] == NOW + 3 * 3600  # stale next_due recomputed
    env.set_runs({"id": 9, "task": "demo", "status": "success", "end": 77, "start": 70})
    out = {t["name"]: t for t in json.loads(env.run("list", "--json").stdout)}
    assert out["demo"] == {"name": "demo", "schedule": "*-*-* 15:00:00", "next_due": NOW + 3 * 3600, "enabled": True,
                           "model": "opus", "cwd": str(env.repo), "last": {"id": 9, "status": "success", "end": 77}}
    assert out["man"]["next_due"] is None and out["man"]["last"] is None
    env.run("disable", "demo")
    assert env.tasks_file()["demo"]["enabled"] is False
    assert env.run("enable", "nope").returncode == 1


def test_runs_json_shape_limit_and_log(env):
    launched(env, worktree=False)
    env.hc_get(status="done")
    (env.stub / "read.txt").write_text("hi\n")
    env.run("settle", "1", now="2026-12-02T12:05:00")
    (r,) = json.loads(env.run("runs", "--json").stdout)
    assert r == {"id": 1, "task": "demo", "trigger": "manual", "status": "success", "reason": None, "start": NOW,
                 "end": NOW + 300, "duration_s": 300, "terminal": None, "worktree_path": None, "pr_url": None,
                 "log": str(env.state / "logs" / "1.out"), "dismissed": False}
    env.set_runs(*[{"id": i, "task": "demo", "status": "success", "start": 1, "end": 2} for i in range(1, 6)])
    ids = [r["id"] for r in json.loads(env.run("runs", "--json", "--limit", "2").stdout)]
    assert ids == [5, 4]


def test_success_records_pr_url(env):
    run = launched(env)
    wt = run["worktree_path"]
    touch(wt)
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "w")
    git(wt, "push", "-q", "origin", "HEAD")
    (env.stub / "gh.out").write_text("https://github.com/o/r/pull/7\n")
    (env.stub / "read.txt").write_text("x\n")
    env.hc_get(status="done")
    env.run("settle", "1")
    assert env.runs()[-1]["pr_url"] == "https://github.com/o/r/pull/7"


def test_log_reads_live_terminal_when_not_saved(env):
    launched(env)
    (env.stub / "read.txt").write_text("live out\n")
    assert env.run("log", "1").stdout == "live out\n"


def test_removed_commands_are_gone(env):
    for c in ("add", "edit", "backlog", "attach", "resume", "prune", "show-overlay"):
        assert env.run(c).returncode == 2
