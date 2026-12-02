# omaroutines

Runs scheduled, unattended Claude Code routines on herdr-core (`hc`). See `README.md`
for commands, state files and how settling works.

- `bin/omaroutines` — the whole CLI: one Python file, standard library only, run with `uv`.
- `systemd/` — `omaroutines-sweep.{timer,service}`, the every-minute `sweep`.
- `install.sh` / `manifest.json` — links the CLI and timer; the plugin declares no UI.
- `tests/` — pytest drives the CLI as a subprocess (stub `hc`, `gh`, notifier; temp state
  dir and git repos; `OMAROUTINES_NOW` clock). Run: `uv run pytest`.

Conventions: keep it one small flat file (no classes unless they remove code). State is
`~/.local/state/omaroutines/{tasks,runs}.json`; `tasks.json` is hand-edited. Runs carrying no
`terminal` key are old-runner records and must never be settled, notified or cleaned up.
Always set `OMAROUTINES_STATE_DIR` to a temp dir when running the CLI by hand.
