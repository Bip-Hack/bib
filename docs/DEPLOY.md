# Deploying Bip to the demo MacBook Pro (`mbp`)

One command, no click: `scripts/deploy_mbp.sh [--ref <commit|tag>]` (default `HEAD`).

- Deploys a **committed** revision only (`git archive`); uncommitted edits never reach mbp. Commit, then deploy.
- Rebuilds BipNative + BipOverlay on mbp, re-signs `/Applications/Bip.app` with `BipDevSign` through a one-shot
  LaunchAgent in the user's GUI session (plain SSH cannot use the login keychain: `errSecInternalComponent`),
  restarts BipNative, the daemon (default model `models/distil_iter5_qwen35_2b/mlx/q8-g64`, mic/TTS/offline flags
  kept from the daemon it replaces) and the overlay.
- Waits for `~/Library/Caches/Bip/gui.lock` (live sweeps) before restarting; holds `deploy.lock` against parallel
  deploys; rolls `core/` back and restarts the previous daemon if the new one does not start.
- Proof of what runs: `~/Projects/bip/DEPLOYED` (one line: sha, time, model dir, BipNative cdhash, daemon pid) and `DEPLOYED.json` on mbp (commit, model, PIDs, signature authority, health and a
  text-command smoke) and one line per deploy in `~/Library/Caches/Bip/deploy.log`.
- `--dry-run` shows what would change on mbp. Checks: `tests/test_deploy_mbp.py`.
