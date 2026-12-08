# omaroutines

> **Archived 2026-12-08.** The runner now lives in [gumbledore/dotfiles](https://github.com/gumbledore/dotfiles) (`stow/local/.local/bin/omaroutines`, docs in `docs/omaroutines.md`). This repo is kept for history only.

Runs scheduled, unattended Claude Code routines on [herdr-core](https://github.com/basecamp/herdr)
(`hc`). A one-minute systemd user timer calls `omaroutines sweep`; each run is a
labeled `hc` terminal in the Routines space of herdr-app, in its own git worktree.
One Python file (`bin/omaroutines`, run with `uv`, standard library only).

## Install

    git clone https://github.com/gumbledore/omaroutines ~/.config/omarchy/plugins/gumbledore.omaroutines
    cd ~/.config/omarchy/plugins/gumbledore.omaroutines && ./install.sh

Needs `uv`, `git`, `systemd-analyze`, `hc`, `claude`; `gh` (PR links) and
`omarchy-notification-send` are optional. `./install.sh --uninstall` reverses it
(state is kept).

## Tasks

`~/.local/state/omaroutines/tasks.json` is the source of truth; edit it by hand.

    {"version": 2, "tasks": [{"name": "lint-wiki", "prompt": "...", "cwd": "/home/me/wiki",
      "schedule": "Sun *-*-* 03:00:00", "model": "sonnet", "worktree": true, "enabled": true,
      "timeout": 60, "settings": "/path/or/json"}]}

`schedule` is a systemd calendar spec or `manual`. `timeout` is minutes (default 60).
`"keep": true` holds a successful run open for review (see below).
The sweep maintains `next_due` (epoch seconds) and `missed_seen` on each task. Tell the
agent in the prompt to commit on the current branch, push it and open the PR from it.

## Commands

    omaroutines sweep                  settle open runs, then start due tasks (the timer)
    omaroutines trigger <task> [--wait]   run now; --wait blocks until the run settles
    omaroutines enable|disable <task>
    omaroutines dismiss <run> [--force]   save transcript, remove terminal, worktree, branch
    omaroutines list --json            tasks: schedule, next_due, enabled, last result
    omaroutines runs --json [--limit N]   newest first: status, duration, PR link, log path
    omaroutines log <run>              print the transcript

## State and how settling works

`runs.json` keeps the newest 20 runs per task plus any that still hold a terminal or
worktree; transcripts are in `logs/<run>.out`. Nothing waits in the background: every
sweep (under a non-blocking lock) settles each open run, then starts due tasks.

- `done`/`idle` counts as finished only when the turn is >= 1 and the status has held
  30 s (`status_ms`); then, if the tree is clean and HEAD is on the remote (or nothing
  changed), the transcript is saved and the terminal, worktree and local branch are
  removed (`success`). Otherwise the run is `needs_attention` and everything is kept.
  A task with `"keep": true` skips that removal: the run is `success`, sends one
  "ready for review" notification and keeps its terminal (and worktree) until `dismiss`.
- `blocked` is `needs_input`; exit, error, a vanished terminal or the timeout is
  `failure`. These keep terminal, worktree and branch until `dismiss`.
- A task more than 90 s past `next_due` was missed: under 24 h late it fires once as
  `missed`, 60 s after the sweep that first noticed; 24 h or more it is recorded as a
  `skipped` run. Either way `next_due` moves to the next future occurrence.
- Failure, `needs_input`, `needs_attention` and `skipped` each send one desktop
  notification whose click focuses the run's terminal (`herdr-app do agent.focus`).

## Development

    uv run pytest

Tests drive the CLI as a subprocess with stub `hc`/`gh`/notifier on `PATH`, a temp state
dir and the `OMAROUTINES_NOW` clock. MIT licensed.
