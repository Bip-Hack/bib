# Tester 47175 tick (every 10 min, thread 47175f71): brain/routing oracle for Bip

Kit root K=~/Projects/career/big-berlin-hack-28-11, product tree build/bip (shared checkout on main, many writers).
Lane: headless routing/brain (what Bip DECIDES for an utterance), offline on the Air. Live mbp effects belong to 17176,
file recovery to 882f, deploy (G0) and handed-off fixes to a222, product code to the dev 9c741a7d. Contracts:
`out/supervisor/TESTERS.md` (findings format, code ownership), `out/supervisor/CLAIMS.md` (one writer per path).
My own paths: `tools/bip_brain_oracle.py`, `out/tester-47175/**`, `data/tester-47175/**` (gitignored, local).

## Each tick, in order (keep the whole tick under ~12 min; never wait idle)
0. Freeze guard: `git -C build/bip tag -l '*freeze*'` non-empty OR local time >= 12:15 CET -> run the oracle one last
   time on HEAD, write the final STATUS.md, disable this scheduled task (schedule_task enabled=false, id in
   STATUS.md), stop.
1. Copies under test (never run on the dev's live tree, never stash/checkout in build/bip):
   - HEAD: `SHA=$(git -C build/bip rev-parse --short HEAD)`; if `data/tester-47175/snap-$SHA` is missing:
     `mkdir -p $D && git -C build/bip archive HEAD | tar -x -C $D && echo "$SHA (HEAD hh:mm)" > $D/.oracle_head`.
   - WIP (only if `git -C build/bip status --short` lists core/ changes): `rsync -a --delete --exclude .venv
     --exclude models --exclude .build --exclude runs --exclude out --exclude distil --exclude .git build/bip/
     data/tester-47175/wip/` + `.oracle_head` = "wip-HHMM on <sha>". A WIP import error is not a finding (mid-edit).
   - Keep only the newest 2 snap-* dirs.
2. Run (absolute paths; ~5 min for the full corpus):
   `build/bip/.venv/bin/python $K/tools/bip_brain_oracle.py --repo <copy> --model
   $K/data/tester-47175/models/distil_iter5_qwen35_2b/mlx/q8-g64 --out $K/out/tester-47175/run-HHMM-<head|wip>.json`
   A full run (no --case/--chain/--jchain) also runs the chains.json variants of the tree under test
   (`tests/fixtures/chains.json`, conv lane G38-G41: JA-steps, JA-one, JA-punct, JB..JF-steps + segmenter cases).
   On a new HEAD with a changed chains.json or core/conversation.py, run `--jchain` first (~15 s) and report it.
   (run HEAD and WIP in parallel only if RAM allows; else HEAD first). Iter3 model (what mbp runs until G0 lands):
   `build/bip/models/distil_iter3_qwen35_2b/mlx/q8-g64`, run it every 3rd tick for the comparison column.
3. Diff against the previous run of the same kind: newly failing = REGRESSION, newly passing = FIXED-HEADLESS.
   Verify every new failure by reading its `summary` and `raw_output` before filing: if Bip's choice is a valid
   alternative (e.g. menu "Enter Full Screen" instead of a shortcut), widen the check, do not file it.
4. File findings (only new or changed ones) in `out/supervisor/inbox/47175-HHMM.md`, contract format, rows `R<n>`,
   each with the exact utterance, start fixture, expected, actual (`summary`), root-cause file:line, repro command
   (`--case <id>`), priority. A P0 regression -> also one short message to the dev thread 9c741a7d.
5. Dev watch: `t3_thread_read 9c741a7d` (activity, limit 6) + `git -C build/bip log -3`. Stalled = no activity
   for 10 min, or no commit for 45 min while P0 R rows are open. Stalled -> steer the dev with the top 3 open R rows
   (utterance + repro command) and note it in the inbox file for the supervisor.
6. Grow coverage: add >= 4 new cases to CASES (matrix rows not yet covered, or Andrii's new live utterances:
   `scp mbp:Projects/bip/runs/live_traces.jsonl data/tester-47175/` and diff by ts). Never repeat an existing case.
7. Fixes are PATCH FILES, never edits in build/bip (integration guardian 801a, 08:26: my CLAIMS row is
   tools/bip_brain_oracle.py + out/tester-47175/** only). For an R row open 2 ticks: build the fix in a scratch copy
   (`data/tester-47175/patch-<topic>-<sha>`, git init there), add its test, show red before / green after, run the
   full pytest + ruff S607/S108 + check_secrets there, re-run the failing chain/case on the patched copy, write
   `git diff` to `out/tester-47175/<topic>-HHMM.patch`, check `git -C build/bip apply --check`, and file
   `out/supervisor/inbox/47175-HHMM-<topic>.md` (failing chain, root cause, patch path, tests, results). The
   supervisor routes it to the owner. Never commit, revert or stash in build/bip.
8. Update `out/tester-47175/STATUS.md` (scoreboard row: time, HEAD, WIP, pass/total, regressions, fixed, open R
   rows) and end the turn with 3 lines: score, new findings, action taken.
