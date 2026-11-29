# Deploying Bip to the demo MacBook Pro (`mbp`)

One command, no click: `scripts/deploy_mbp.sh [--ref <commit|tag>]` (default `HEAD`).

- Deploys a **committed** revision only (`git archive`); uncommitted edits never reach mbp. Commit, then deploy.
- Refuses a commit without `out/supervisor/gates/<sha7>.PASS` (run `tools/gate.sh <sha>` at the kit root, ~40 s);
  `--force-ungated` overrides and is logged and stamped.
- Rebuilds BipNative + BipOverlay on mbp, re-signs `/Applications/Bip.app` with `BipDevSign` through a one-shot
  LaunchAgent in the user's GUI session (plain SSH cannot use the login keychain: `errSecInternalComponent`).
- Restarts in **app mode**: `open -a Bip.app --args --app`; BipNative spawns the daemon and the overlay as its own
  children, so TCC (Accessibility, Automation, event posting) is Bip.app's. Never start the daemon from SSH: it
  is then attributed to `sshd-keygen-wrapper`, every AppleScript raises a "wants to control" modal and every
  CGEvent is dropped. Model: `BIP_MODEL_DIR` (`--model`, default iter5 q8). Daemon switches: `BIP_DAEMON_FLAGS`
  (`--daemon-flags`, whitelist `--no-mic --no-tts --offline --online`). Default is always SILENT (`--no-mic
  --no-tts`, never inherited from the running daemon); `--stage` = the live-demo config with mic and voice.
  The stamp carries `tcc=` from the `[tcc]` line that `core.tcc_preflight` writes at every Bip.app launch. Log: `daemon.log`
  (`qa_daemon.log` is a link to it).
- Waits for `~/Library/Caches/Bip/gui.lock` (live sweeps) before restarting; holds `deploy.lock` against parallel
  deploys; rolls `core/` back and restarts the previous daemon if the new one does not start.
- Proof of what runs: `~/Projects/bip/DEPLOYED` (one line: sha, time, model dir, BipNative cdhash, daemon pid) and `DEPLOYED.json` on mbp (commit, model, PIDs, signature authority, health and a
  text-command smoke) and one line per deploy in `~/Library/Caches/Bip/deploy.log`.
- `--dry-run` shows what would change on mbp. Checks: `tests/test_deploy_mbp.py`.
