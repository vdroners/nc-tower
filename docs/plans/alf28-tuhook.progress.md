# alf28-tuhook progress

Worktree: /media/4TB/nc-tower-wt/alf28-tuhook
Branch: feat/alf28-tuhook
Push: NO

The earlier "STATUS: DONE / c0debase" lines were not a collector hook.
This file does not claim later items are done.

Traps: 14, 15, 16, 17, 19, 23, 75, T-a, T-b, T-c, T-d

- [x] HK-1 collect.py hooks — commit 782530c9f7c4df3ceb206babc5ffa23a2dac1249
- [x] HK-2 JS parser passthrough — commit 074f9e4e2258b20f5af67991c874a31d3da0de21
- [x] HK-3 full test proof — this commit. `python3 -m unittest discover -s tools/workboard/tests -p "test_*.py"` 823 OK. `npx vitest run src/__tests__/workboard.spec.js` 75 OK. Hook tests are in the two commits above.

## Found, not fixed

- cost_cli wall_s stays 0 when the grades file is missing (the module has no unknown wall)
- unreadable cooldown stamps are skipped; routes only understands remaining seconds
- no in-repo snapshot writer; snapshot is omitted unless grok-snapshot.json, provider-snapshot.json, or route-snapshot.json exists
- view slices do not include the new top-level keys; the unsliced GET does, after the allowlist
- cost_cli lumps free providers; those stay unknown on the route strip
