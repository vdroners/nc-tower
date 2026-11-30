# wb-disk-mounts progress

Branch: feat/wb-disk-mounts

- [x] Sidecar disk stats: mount-aware paths, flag unmounted /media/6TB (`sidecar/app.py`, `sidecar/test_parity.py`) — done — 69ecaf7

STATUS: DONE

`69ecaf7` is a commit object. `python3 -m unittest sidecar.test_parity` — 24 tests, OK.

Host and sidecar-namespace checks: `/media/6TB` is `mounted: false`, `missing_drive: true`, `real_mount: /`, `used_pct: null` (no `total_b`). `/` is the host root NVMe (~25.6%), not the container overlay on `/media/4TB`. `/media/4TB` and `/media/raid5` keep their own usage.

UI (Alfred, after the sidecar reloads `app.py`; no Vue change): Ops disk table and the attention list. `/media/6TB` must not read as full. `used_pct` null renders as a 0% bar because the row has no `error`. `/` shows host-root usage. SITL is not involved.
