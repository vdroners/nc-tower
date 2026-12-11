# Workboard Launcher

This directory contains the launcher scripts and systemd unit templates for the workboard runner.

## Systemd Units

The launcher installs the following systemd unit templates:

- `workboard-runner.path` - Watches for pending workboard commands
- `workboard-runner.service` - Processes one pass of the workboard command queue
- `workboard-audit-ingest.service` - Runs `runner.py --ingest-only`: copies new sidecar audit lines into the canonical log, touches no command
- `workboard-audit-ingest.timer` - Starts the ingest service every 60 s (first run 2 min after boot). It has no placeholders and `install.sh` renders only `*.service` and `*.path`, so copy it next to the rendered service by hand

The committed files are templates, not runnable units: path-like values are
`@…@` placeholders and systemd would reject them. `install.sh --apply`
substitutes the placeholders and renders the real units into
`~/.config/workboard/systemd/` (see `Environment Variables` below).

### Installation

Never `systemctl enable` the committed templates directly. Run the installer
(with `--dry-run` first); the rendered units land in
`~/.config/workboard/systemd/`:

```bash
tools/workboard/launcher/install.sh --dry-run
tools/workboard/launcher/install.sh --apply
# then, if wanted:
#   systemctl --user daemon-reload
#   systemctl --user enable workboard-runner.path
#   systemctl --user enable workboard-audit-ingest.timer
```

### Environment Variables

The installer substitutes these when rendering the units (no overrides are
baked into the committed templates):

- `INSTALL_HOME` - User home directory (default: `$HOME`)
- `INSTALL_REPO` - Repository root (default: the repo containing install.sh)
- `WORKBOARD_COMMANDS_DIR` - Workboard command queue (default: `/media/4TB/ops/workboard/commands`)

### Default Paths

When rendered without overrides, the units resolve to:

- Workboard runner: `${INSTALL_REPO}/tools/workboard/runner.py`
- Working directory: `${INSTALL_HOME}`
- Pending commands: `${WORKBOARD_COMMANDS_DIR}/pending/*.json`

On the estate this defaults to `/media/4TB/nc-tower`,
`/media/4TB/ops/workboard/commands`, and `/home/vdroners`.
