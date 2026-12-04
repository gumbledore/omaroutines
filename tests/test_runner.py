import json
import subprocess

from conftest import git


def launched(env, **task):
    env.tasks(env.task(**task))
    r = env.run("trigger", "demo")
    assert r.returncode == 0, r.stderr
    return env.runs()[-1]


def test_trigger_creates_worktree_and_starts_claude(env):
    run = launched(env, settings="/s.json")
    wt = env.repo / ".worktrees" / "demo-20261202-120000-1"
    assert run["worktree_path"] == str(wt) and wt.is_dir()
    assert run["worktree_branch"] == "omaroutines/demo-20261202-120000-1"
    assert run["base_commit"] == git(env.repo, "rev-parse", "HEAD")
    assert git(env.repo, "branch", "--list", run["worktree_branch"])
    (call,) = env.calls("run")
    assert call == ["run", "--json", "--bg", "--keep", "--no-parent", "--name", "omr-1", "--cwd", str(wt),
                    "--label", "herdr.space=routines", "--label", "herdr.tab=1", "--label", "routine=demo",
                    "--label", "run=1", "--", "claude", "--permission-mode", "auto", "--model", "opus",
                    "--settings", "/s.json", "do it"]
    assert run["status"] == "running"


def test_no_worktree_runs_in_task_folder(env):
    run = launched(env, worktree=False)
    assert run["worktree_path"] is None and not (env.repo / ".worktrees").exists()
    assert env.calls("run")[0][env.calls("run")[0].index("--cwd") + 1] == str(env.repo)


def test_hc_run_failure_marks_failure_and_keeps_worktree(env):
    (env.stub / "run.fail").write_text("")
    env.tasks(env.task())
    assert env.run("trigger", "demo").returncode == 1
    run = env.runs()[-1]
    assert run["status"] == "failure" and "boom" in run["reason"]
    assert (env.repo / ".worktrees").is_dir()


def finish_clean(env, **task):
    """Launch, then report done and settle."""
    run = launched(env, **task)
    env.hc_get(status="done")
    (env.stub / "read.txt").write_text("hello   \nworld\n\n\n")
    env.run("settle", str(run["id"]))
    return run, env.runs()[-1]


def assert_cleaned(env, run, final):
    assert final["status"] == "success" and final["terminal"] is None
    assert (env.state / "logs" / "1.out").read_text() == "hello\nworld\n"
    assert [c[0] for c in env.calls() if c[0] in ("kill", "rm")] == ["kill", "rm"]
    assert not (env.repo / ".worktrees" / "demo-20261202-120000-1").exists()
    assert not git(env.repo, "branch", "--list", run["worktree_branch"])


def test_success_with_no_changes_cleans_up(env):
    assert_cleaned(env, *finish_clean(env))


def test_success_with_pushed_work_cleans_up(env):
    run = launched(env)
    wt = run["worktree_path"]
    (env.stub / "read.txt").write_text("hello   \nworld\n\n\n")
    (subprocess.run(["touch", f"{wt}/new.txt"], check=True))
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "work")
    git(wt, "push", "-q", "origin", "HEAD")
    env.hc_get(status="idle")
    env.run("settle", "1")
    assert_cleaned(env, run, env.runs()[-1])


def test_success_with_unpushed_commit_needs_attention(env):
    run = launched(env)
    wt = run["worktree_path"]
    subprocess.run(["touch", f"{wt}/new.txt"], check=True)
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "work")
    env.hc_get(status="done")
    env.run("settle", "1")
    final = env.runs()[-1]
    assert final["status"] == "needs_attention" and final["terminal"] == "omr-1"
    assert (env.repo / ".worktrees" / "demo-20261202-120000-1").is_dir()
    assert not env.calls("kill")


def test_success_with_uncommitted_work_needs_attention(env):
    run = launched(env)
    subprocess.run(["touch", f"{run['worktree_path']}/new.txt"], check=True)
    env.hc_get(status="done")
    env.run("settle", "1")
    assert env.runs()[-1]["status"] == "needs_attention"
    assert git(env.repo, "branch", "--list", run["worktree_branch"])


def test_no_worktree_success_cleans_terminal(env):
    run, final = finish_clean(env, worktree=False)
    assert final["status"] == "success" and [c[0] for c in env.calls() if c[0] in ("kill", "rm")] == ["kill", "rm"]


def test_keep_holds_a_successful_run_open_until_dismissed(env):
    env.tasks(env.task(worktree=False, keep=True))
    env.hc_get(status="done")
    (env.stub / "read.txt").write_text("report\n")
    assert env.run("trigger", "demo", "--wait").returncode == 0
    run = env.runs()[-1]
    assert run["status"] == "success" and run["terminal"] == "omr-1" and not env.calls("kill")
    assert (env.state / "logs" / "1.out").read_text() == "report\n"
    assert [n[2] for n in env.notifications()] == ["Omaroutines: demo ready for review"]
    env.run("sweep")
    assert len(env.notifications()) == 1  # notified once
    assert env.run("dismiss", "1").returncode == 0
    assert env.runs()[-1]["terminal"] is None and env.calls("kill")


def settled(env, now="2026-12-02T12:00:00", **get):
    env.hc_get(**get)
    env.run("settle", "1", now=now)
    return env.runs()[-1]


def test_status_mapping(env):
    launched(env)
    assert settled(env, status=None, turn=0)["status"] == "running"  # launch race
    assert settled(env, status="idle", turn=0)["status"] == "running"
    assert settled(env, status="working")["status"] == "running"
    assert settled(env, status="blocked", age=5)["status"] == "running"  # a prompt that may clear by itself
    r = settled(env, status="blocked")
    assert r["status"] == "needs_input" and r["end"] is None
    assert settled(env, status="working")["status"] == "running"
    assert settled(env, status="error")["status"] == "failure"


def test_exit_and_missing_terminal_are_failures(env):
    launched(env)
    r = settled(env, state="finished", exit_code=1)
    assert r["status"] == "failure" and "exited" in r["reason"]
    assert r["terminal"] == "omr-1" and r["worktree_path"]  # kept until dismissed


def test_missing_terminal_fails(env):
    launched(env)
    env.run("settle", "1")
    assert env.runs()[-1]["reason"] == "terminal gone"


def test_timeout_default_60_minutes_and_task_override(env):
    launched(env)
    assert settled(env, status="working", now="2026-12-02T12:59:00")["status"] == "running"
    assert settled(env, status="working", now="2026-12-02T13:01:00")["reason"] == "timeout"


def test_task_timeout_override(env):
    launched(env, timeout=5)
    assert settled(env, status="working", now="2026-12-02T12:06:00")["reason"] == "timeout"


def test_trigger_wait_settles(env):
    env.tasks(env.task(worktree=False))
    env.hc_get(status="done")
    r = env.run("trigger", "demo", "--wait")
    assert r.returncode == 0 and r.stdout.split()[:2] == ["1", "success"]
    assert env.calls("wait") == [["wait", "omr-1", "--timeout", "60"]]


def test_migrates_old_tasks_once(env):
    old = {"name": "demo", "prompt": "p", "cwd": str(env.repo), "schedule": "manual", "permission_mode": "dontAsk",
           "worktree": False, "enabled": True, "next_due": 5, "backlog_since": 3, "created": 1, "agent": "claude",
           "execution": "herdr", "herdr_timeout": 30, "model": "sonnet", "settings": "/s.json"}
    env.tasks(old, version=1)
    env.run("trigger", "nope")  # any command loads tasks
    d = json.loads((env.state / "tasks.json").read_text())
    assert d["version"] == 2
    assert d["tasks"][0] == {"name": "demo", "prompt": "p", "cwd": str(env.repo), "schedule": "manual",
                             "model": "sonnet", "worktree": False, "enabled": True, "settings": "/s.json",
                             "next_due": 5, "timeout": 30}
    assert json.loads((env.state / "tasks.json.pre-hc").read_text())["version"] == 1


def test_runs_keep_newest_20_per_task_plus_held(env):
    env.tasks(env.task(worktree=False))
    env.state.joinpath("runs.json").write_text(json.dumps({"version": 1, "nextRunId": 26, "runs": [
        {"id": i, "task": "demo", "status": "success", "end": 1, "terminal": "t" if i == 1 else None}
        for i in range(1, 26)]}))
    env.hc_get(status="done")
    assert env.run("trigger", "demo", "--wait").returncode == 0
    assert [r["id"] for r in env.runs()] == [1] + list(range(7, 27))
