# alf51-p2-tools (P2-TWR-TOOLS, Tower F19)

Builder: cc, model sonnet (claude-sonnet-5-5), effort medium, family Claude. Cost: not reported by the harness (small job).

| item | status | commit |
|---|---|---|
| 1 Tools chips: failed probe / failed tools load no longer shown as 0 reachable / 0 down | done | see git log |

Fail-first (base, before fix), 3 new tests red:
- does not show 0 reachable / 0 down chips when the probe fetch failed: expected '0 reachable|0 down|9 superseded by To…' not to match /0 reachable/
- labels stale counts as last known...: expected '1 reachable0 down9 superseded by Tower' to contain 'probes unavailable'
- shows no up/down chips when the tools list itself failed: expected <div class="nc-tower-chips"> to be null
After fix: src/__tests__/tools.spec.js 7/7 pass; `vitest related src/views/Tools.vue` 5 files, 51 tests pass. Existing expectations unchanged (counts.up/down stay numeric).

Lint: `npx eslint` exits 2 — the repo has no ESLint config file ("couldn't find a configuration file"); not fixable in this slice. 

Known traps: 15 (chip must reflect the probe, not lie with 0) and 16 (missing data fails closed with a visible reason) — chips show "probes unavailable" (+ "last known" for stale counts) and are hidden when the tools load errored; 19 — real mount() tests, no source grep; 21 — red output pasted above; 23 — no existing expectation edited.

Found, not fixed:
- src/views/Tools.vue metaFor: per-row text for stale probes during an outage still reads "up · HTTP 200" with no stale marker (the chip is labelled).
- repo has no ESLint config (package.json/root).
