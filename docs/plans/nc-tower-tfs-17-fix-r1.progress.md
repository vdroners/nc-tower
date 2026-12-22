# nc-tower-tfs-17 fix round 1 progress

Branch feat/nc-tower-tfs-17. Gate: rev-nc-tower-tfs-17.r1.md (FIX NEEDED, 2 findings). Fix commit: 6c1d0d6. Push: none.

## Fixed
1. Saved view lost chips on reload. The URL now holds one param per selected value (`repo=a&repo=b`), so a repo named `tower,tools` stays one chip. The 20-value cap is removed from the parser; the UI never had one.
2. A saved chip showed `(0)` for missing data. When there are cards but none has a repo or lane, the group says "no reading" and a saved chip has no count. It can still be clicked off.

Old comma-list links (`repo=a,b`) are now read as one value. The format was never merged to main.

## Proof
- 3 new mount tests in `src/__tests__/dispatchFilters.spec.js` (comma name, 25 chips, no lane readings); the reload test uses repeated params.
- Focused (`dispatchFilters`, `dispatchBoard` specs): 2 files, 21 tests passed.
- Full `TMPDIR=/media/4TB/tmp npx --no-install vitest run --reporter=dot`: 46 files, 521 tests passed. A happy-dom teardown abort trace is printed in the output; no test failed.
- `git merge-base --is-ancestor main HEAD`: exit 0 (no merge needed).
- Screenshot not re-rendered: the pictured state (one repo chip) looks the same.
