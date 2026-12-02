# STAGED — not applied to the live ftq daemon (2026-12-02)

ftq.py is left untouched: the daemon and an in-flight `ftq.py work build` were
running, and the NVIDIA reboot window is supposed to resume ftq later via
nvidia-580-post-reboot.service. Editing the live file under the daemon is unsafe.

Hook to apply after the reboot window, when no `ftq.py work` job is running,
then restart the daemon (or let the post-reboot `ftq.py resume` pick up the
new file on a planned bounce).

## What to hook

1. `step_paid_gate` (around the cursorjob launch) and `step_gate` (free-lane
   reviewer start): run `pregate.py --job <jid> --worktree <wt>` first.
   On failure (exit 1): do not launch cursorjob/clawjob; treat as FIX NEEDED
   with notes from `~/claude-jobs/triage/PREGATE-<jid>.md`; go to the existing
   fix-round path (`_apply_paid_gate_fix` / the free-lane fix path).
2. `paid_review_prompt` (and the free-lane gate prompt): append the findings.json
   contract (see `gatehook_append_findings_block` in gatehook.sh). After the
   review is written, call `gatehook_harvest_findings`.
3. After a paid/free fix round: run `recheck.py`. Exit 0 -> existing merge test
   + gitleaks path (`state=gate_pass`). Exit 1 -> another fix round. Exit 2 ->
   a full paid/free review. Safety/gateway/seat slices already get a full review
   inside recheck.py.
4. Mark watcher-unrelated; ftq jobs are already AUTO via the `ft-` name prefix.

Helper one-liners (do not copy secrets; no webhook URLs):

    python3 $HOME/.local/bin/pregate.py --job "$jid" --worktree "$wt" --base main
    # rc 1 -> skip gate, fix with PREGATE-$jid.md
    python3 $HOME/.local/bin/recheck.py --job "$jid" --worktree "$wt" \
        --gate-base "$head_before_fix" --findings "$HOME/claude-jobs/reviews/rev-${jid}.findings.json"
