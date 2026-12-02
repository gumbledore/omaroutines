import fcntl
import json
from datetime import datetime, timedelta, timezone

from conftest import NOW

DUE = "*-*-* 12:00:00"  # fires daily at the default test clock


def AT(**kw):
    return (datetime(2026, 12, 2, 12, tzinfo=timezone.utc) + timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%S")


def due(env, name="demo", delta=0, **kw):
    return env.task(name=name, schedule=DUE, next_due=NOW + delta, worktree=False, **kw)


def test_due_enabled_starts_and_next_due_advances_to_future(env):
    env.tasks(due(env))
    assert env.run("sweep").returncode == 0
    assert env.runs()[-1]["trigger"] == "scheduled" and len(env.calls("run")) == 1
    assert env.tasks_file()["demo"]["next_due"] == NOW + 86400
    env.run("sweep")  # same minute again: nothing new
    assert len(env.calls("run")) == 1


def test_not_due_disabled_and_manual_do_not_start(env):
    env.tasks(due(env, "later", delta=3600), due(env, "off", enabled=False), env.task(name="man", worktree=False))
    env.run("sweep")
    assert not env.calls("run")


def test_task_without_next_due_is_scheduled_not_fired(env):
    env.tasks(env.task(schedule=DUE, worktree=False))
    env.run("sweep")
    assert not env.calls("run") and env.tasks_file()["demo"]["next_due"] == NOW + 86400


def test_several_due_tasks_start_in_one_sweep(env):
    env.tasks(due(env, "a"), due(env, "b"), due(env, "c"))
    env.run("sweep")
    assert sorted(c[c.index("--name") + 1] for c in env.calls("run")) == ["omr-1", "omr-2", "omr-3"]


def test_missed_run_waits_60s_then_fires_once(env):
    env.tasks(due(env, delta=-3 * 3600))  # slept through three hours of fires
    env.run("sweep")  # first sight: only recorded
    assert not env.calls("run") and env.tasks_file()["demo"]["missed_seen"] == NOW
    env.run("sweep", now=AT(seconds=30))
    assert not env.calls("run")
    env.run("sweep", now=AT(seconds=60))
    assert [r["trigger"] for r in env.runs()] == ["missed"] and len(env.calls("run")) == 1
    t = env.tasks_file()["demo"]
    assert t["next_due"] == NOW + 86400 and t["missed_seen"] is None
    env.run("sweep", now=AT(seconds=120))
    assert len(env.calls("run")) == 1


def test_miss_over_24h_is_skipped_recorded_and_notified(env):
    env.tasks(due(env, delta=-90000))
    env.run("sweep")
    assert not env.calls("run")
    (run,) = env.runs()
    assert run["status"] == "skipped" and "24 h" in run["reason"] and run["end"] == NOW
    assert env.tasks_file()["demo"]["next_due"] == NOW + 86400
    (n,) = env.notifications()
    assert "skipped" in n[2] and "--exec" not in n  # no terminal to focus
    env.run("sweep")
    assert len(env.notifications()) == 1


def test_sweep_reconciles_gone_terminal_and_settles_finished_blocked(env):
    env.tasks(env.task(name="a", worktree=False), env.task(name="b", worktree=False))
    env.run("trigger", "a")
    env.run("trigger", "b")
    env.hc_get(status="blocked")
    env.run("sweep")
    assert [r["status"] for r in env.runs()] == ["needs_input", "needs_input"]
    env.hc_get(status="done")  # both finished since being blocked
    (env.stub / "read.txt").write_text("out\n")
    env.run("sweep")
    assert [r["status"] for r in env.runs()] == ["success", "success"]
    env.run("trigger", "a")
    (env.stub / "get.json").unlink()
    env.run("sweep")
    r = env.runs()[-1]
    assert r["status"] == "failure" and r["reason"] == "terminal gone" and r["terminal"] == "omr-3"


def test_momentary_idle_does_not_finalize(env):
    env.tasks(env.task())
    env.run("trigger", "demo")
    env.hc_get(status="idle", age=5)  # idle for 5 s: the agent may be between turns
    env.run("sweep")
    assert env.runs()[-1]["status"] == "running" and not env.calls("kill")
    assert (env.repo / ".worktrees").is_dir()
    env.hc_get(status="idle", age=31)
    env.run("sweep")
    assert env.runs()[-1]["status"] == "success" and env.calls("kill")


def test_idle_without_status_ms_needs_two_sightings(env):
    env.tasks(env.task(worktree=False))
    env.run("trigger", "demo")
    env.hc_get(status="done", age=None)
    env.run("sweep")
    assert env.runs()[-1]["status"] == "running" and not env.calls("kill")
    env.run("sweep")
    assert env.runs()[-1]["status"] == "success"


def test_sweep_exits_quietly_when_locked(env):
    env.tasks(due(env))
    env.state.mkdir(exist_ok=True)
    with open(env.state / ".sweep.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        r = env.run("sweep")
    assert r.returncode == 0 and not env.calls("run")


def test_old_shape_runs_are_never_touched(env):
    old_running = {"id": 5, "task": "demo", "trigger": "manual", "start": 1, "end": None, "status": "running",
                   "pane_id": "t1", "worktree_path": "/gone", "worktree_branch": "b", "backend": "herdr"}
    old_failed = {"id": 6, "task": "demo", "trigger": "manual", "start": 1, "end": 9, "status": "failure",
                  "reason": "x", "pane_id": None}
    env.tasks(env.task(worktree=False))
    env.set_runs(old_running, old_failed)
    assert env.run("sweep").returncode == 0
    assert not env.calls() and not env.notifications()
    assert env.runs() == [old_running, old_failed]
    assert env.run("dismiss", "5").returncode == 1
    assert env.run("list", "--json").returncode == 0
    assert json.loads(env.run("runs", "--json").stdout)[0]["id"] == 6
    assert not env.calls()
