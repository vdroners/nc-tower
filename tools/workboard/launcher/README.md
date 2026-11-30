# Workboard Launcher

This directory contains the launcher scripts and systemd unit templates for the workboard runner.

## Systemd Units

The launcher installs the following systemd units:

- `workboard-runner.path` - Watches for pending workboard commands
- `workboard-runner.service` - Processes one pass of the workboard command queue

### Installation

To install the systemd units, copy them to `/etc/systemd/system/` and enable the path unit:

```bash
sudo cp systemd/workboard-runner.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now workboard-runner.path
```

### Environment Variables

The units use environment variables for paths:

- `INSTALL_HOME` - User home directory (default: `/home/vdroners`)
- `INSTALL_REPO` - Repository root directory (default: `/media/4TB/nc-tower`)

These can be overridden by setting them before installing:

```bash
INSTALL_HOME=/custom/home INSTALL_REPO=/custom/repo sudo cp systemd/workboard-runner.* /etc/systemd/system/
```

### Default Paths

When installed without overrides, the units resolve to:

- Workboard runner: `${INSTALL_HOME}/tools/workboard/runner.py`
- Working directory: `${INSTALL_HOME}`
- Pending commands: `${INSTALL_HOME}/claude-jobs/runs/pending/*.json`

On the estate this defaults to `/home/vdroners` and `/media/4TB/nc-tower`.
