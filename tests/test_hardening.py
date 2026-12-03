import json
import shutil

from conftest import NOW, git
from test_commands import fail, launched, touch
from test_sweep import due


def commit(wt):
    touch(wt)
    git(wt, "add", ".")
    git(wt, "commit", "-qm", "w")


def test_unpushed_branch_survives_a_missing_worktree_folder(env):
    run = launched(env)
    commit(run["worktree_path"])
    shutil.rmtree(run["worktree_path"])
    assert fail(env, status="done")["status"] == "needs_attention"
    assert git(env.repo, "branch", "--list", run["worktree_branch"])
    r = env.run("dismiss", "1")
    assert r.returncode == 1 and "--force" in r.stderr


def test_unreachable_origin_counts_as_unsaved(env):
    run = launched(env)
    commit(run["worktree_path"])
    git(run["worktree_path"], "push", "-q", "origin", "HEAD")
    git(env.repo, "remote", "set-url", "origin", str(env.tmp / "nowhere.git"))
    assert fail(env, status="done")["status"] == "needs_attention"


def test_run_is_recorded_before_worktree_add(env):
    hook = env.repo / ".git" / "hooks" / "post-checkout"
    hook.write_text('#!/bin/sh\ncp "$OMAROUTINES_STATE_DIR/runs.json" "$STUB_DIR/runs-at-add.json"\n')
    hook.chmod(0o755)
    run = launched(env)
    (seen,) = json.loads((env.stub / "runs-at-add.json").read_text())["runs"]
    assert seen["worktree_path"] == run["worktree_path"] and seen["worktree_branch"] == run["worktree_branch"]
    assert seen["base_commit"] == run["base_commit"]


def test_crash_before_worktree_add_leaves_a_dismissable_run(env):
    env.tasks(env.task())
    env.set_runs({"id": 1, "task": "demo", "trigger": "manual", "start": NOW, "end": None, "status": "running",
                  "reason": None, "cwd": str(env.repo), "worktree_path": str(env.repo / ".worktrees" / "x"),
                  "worktree_branch": "omaroutines/x", "base_commit": git(env.repo, "rev-parse", "HEAD"),
                  "terminal": "omr-1", "deadline": NOW + 3600})
    env.run("settle", "1")  # no get.json: the terminal never existed
    assert env.runs()[-1]["reason"] == "terminal gone"
    assert env.run("dismiss", "1").returncode == 0
    d = env.runs()[-1]
    assert d["dismissed"] and d["worktree_path"] is None and d["terminal"] is None


def test_success_is_recorded_before_cleanup(env):
    launched(env)
    (env.stub / "read.txt").write_text("x\n")
    fail(env, status="done")
    seen = json.loads((env.stub / "runs-at-kill.json").read_text())["runs"][0]
    assert seen["status"] == "success" and "pr_url" in seen and seen["terminal"] == "omr-1"
    assert env.runs()[0]["terminal"] is None


def test_crashed_success_run_can_be_dismissed(env):
    run = launched(env)
    runs = json.loads((env.state / "runs.json").read_text())
    runs["runs"][0].update(status="success", end=NOW)  # as left by a kill between the two writes
    (env.state / "runs.json").write_text(json.dumps(runs))
    assert env.run("dismiss", "1", "--force").returncode == 0
    assert not git(env.repo, "branch", "--list", run["worktree_branch"])


def test_answered_block_restarts_the_clock(env):
    launched(env, timeout=5)
    fail(env, status="blocked")
    env.hc_get(status="working")
    env.run("settle", "1", now="2026-12-02T12:07:00")  # answered after the original deadline
    r = env.runs()[-1]
    assert r["status"] == "running" and r["deadline"] == NOW + 7 * 60 + 300
    env.run("settle", "1", now="2026-12-02T12:10:00")
    assert env.runs()[-1]["status"] == "running"
    env.run("settle", "1", now="2026-12-02T12:13:00")
    assert env.runs()[-1]["reason"] == "timeout"


def test_new_status_notifies_again(env):
    launched(env)
    fail(env, status="blocked")
    env.run("sweep")
    fail(env, state="finished")  # blocked -> failure
    env.run("sweep")
    env.run("sweep")
    assert [n[2] for n in env.notifications()] == ["Omaroutines: demo needs input", "Omaroutines: demo failed"]


def test_second_block_notifies_again(env):
    launched(env)
    for status in ("blocked", "working", "blocked"):
        fail(env, status=status)
        env.run("sweep")
    assert len(env.notifications()) == 2


def test_timeout_interrupts_but_keeps_the_tab(env):
    launched(env, timeout=5)
    fail(env, status="working")
    env.run("settle", "1", now="2026-12-02T12:06:00")
    assert env.calls("interrupt") == [["interrupt", "omr-1"]] and not env.calls("kill")


def test_other_hc_errors_leave_the_run_untouched(env):
    launched(env)
    before = env.runs()
    (env.stub / "get.fail").write_text("")
    env.run("settle", "1", now="2026-12-02T20:00:00")
    assert env.runs() == before


def test_hung_command_times_out_and_commands_cannot_prompt(env):
    launched(env)
    before = env.runs()
    (env.stub / "get.hang").write_text("")
    r = env.run("settle", "1", OMAROUTINES_CMD_TIMEOUT="1")
    assert r.returncode == 0 and env.runs() == before
    assert (env.stub / "env").read_text() == "0|ssh -oBatchMode=yes"


def snapshot(env):
    return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in env.state.rglob("*") if p.is_file()}


def test_read_only_commands_write_nothing(env):
    env.tasks(env.task(), version=1)  # unmigrated: read with defaults, not migrated
    env.set_runs({"id": 1, "task": "demo", "status": "running", "start": 1, "end": None, "terminal": "omr-1"})
    before = snapshot(env)
    for cmd in (("list", "--json"), ("runs", "--json"), ("log", "1")):
        assert env.run(*cmd).returncode == 0
    assert snapshot(env) == before and not (env.state / ".lock").exists()
    assert not (env.state / ".sweep.lock").exists()


def test_tasks_json_is_not_rewritten_by_the_scheduler(env):
    env.tasks(due(env))
    raw = (env.state / "tasks.json").read_bytes()
    env.run("sweep")
    assert len(env.calls("run")) == 1 and (env.state / "tasks.json").read_bytes() == raw
    assert env.schedule()["demo"]["next_due"] == NOW + 86400
    assert json.loads(env.run("list", "--json").stdout)[0]["next_due"] == NOW + 86400


def test_cleanup_waits_for_the_terminal_to_stop_before_rm(env):
    launched(env, worktree=False)
    env.hc_get(status="done")
    (env.stub / "read.txt").write_text("x\n")
    env.run("settle", "1")
    names = [c[0] for c in env.calls()]
    k = names.index("kill")
    assert "get" in names[k:names.index("rm")]


def test_failed_rm_keeps_the_terminal_name_for_a_retry(env):
    launched(env)
    fail(env, state="finished")
    (env.stub / "rm.fail").write_text("")
    assert env.run("dismiss", "1").returncode == 0
    d = env.runs()[-1]
    assert d["terminal"] == "omr-1" and d["worktree_path"] is None
    (env.stub / "rm.fail").unlink()
    assert env.run("dismiss", "1").returncode == 0 and env.runs()[-1]["terminal"] is None


def test_dismiss_refuses_when_transcript_cannot_be_saved(env):
    launched(env)
    fail(env, state="finished")
    (env.stub / "read.fail").write_text("")
    r = env.run("dismiss", "1")
    assert r.returncode == 1 and "--force" in r.stderr and not env.calls("kill")
    assert env.run("dismiss", "1", "--force").returncode == 0
