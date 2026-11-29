# Deploying Bip to the demo MacBook Pro (`mbp`)

One command, no click: `scripts/deploy_mbp.sh [--ref <commit|tag>]` (default `HEAD`).

- Deploys a **committed** revision only (`git archive`); uncommitted edits never reach mbp. Commit, then deploy.
- Refuses a commit without `out/supervisor/gates/<sha7>.PASS` (run `tools/gate.sh <sha>` at the kit root, ~40 s);
  `--force-ungated` overrides and is logged and stamped.
- **Same sha twice is a no-op** (exit 0, nothing restarted): when `DEPLOYED` already records this sha with the same
  flags and model and that daemon is alive as BipNative's child with `ui.sock` up. A duplicate restart kills a live
  sweep (aca5953 and c685196 were each deployed twice on 29.11). `--force` redeploys anyway; a dead or replaced
  daemon redeploys by itself.
- Rebuilds BipNative + BipOverlay on mbp, re-signs `/Applications/Bip.app` with `BipDevSign` through a one-shot
  LaunchAgent in the user's GUI session (plain SSH cannot use the login keychain: `errSecInternalComponent`).
  The signature uses the hardened runtime plus `scripts/bip_app.entitlements`: `device.audio-input`,
  `device.camera`, `automation.apple-events`, `personal-information.photos-library`, `personal-information.calendars`.
  Without them tccd denies the mic, camera, Photos and Apple Events silently, with no prompt (G53, root cause of G37).
  Entitlements are not part of the designated requirement, so existing grants survive a re-sign; the cdhash changes on
  every rebuild anyway.
- Restarts in **app mode**: `open -a Bip.app --args --app`; BipNative spawns the daemon and the overlay as its own
  children, so TCC (Accessibility, Automation, event posting) is Bip.app's. Never start the daemon from SSH: it
  is then attributed to `sshd-keygen-wrapper`, every AppleScript raises a "wants to control" modal and every
  CGEvent is dropped. Model: `BIP_MODEL_DIR` (`--model`, default iter5 q8). Daemon switches: `BIP_DAEMON_FLAGS`
  (`--daemon-flags`, whitelist `--no-mic --no-tts --offline --online`). Default is always SILENT (`--no-mic
  --no-tts`, never inherited from the running daemon); `--stage` = the live-demo config with mic and voice.
  The stamp carries `ents=` (the entitlements read back from the installed signature) and `tcc=` from the `[tcc]` line
  that `core.tcc_preflight` writes at every Bip.app launch, including `mic_status` / `camera_status`
  (AVCaptureDevice authorization, read without ever prompting). With the mic on (`--stage`): no `device.audio-input`
  entitlement stops the deploy before any restart, and a `mic_status` other than `authorized` fails it loudly with
  the fix (Allow the prompt, or System Settings > Privacy & Security > Microphone > Bip), then `--stage --force`. Log: `daemon.log`
  (`qa_daemon.log` is a link to it).
- **Real captures after the restart** (G21): a granted preflight once coexisted with "The user declined TCCs"
  captures for a whole BipNative life. So the deploy captures for real in Bip.app's context: BipNative
  `capture_window` of an on-screen window of another app (64 px, metadata only, no pixels kept) and the daemon-context
  1x1 `screencapture` that `core.tcc_preflight` reports as `screencapture_ok`. A failure restarts the stack once; the
  stamp says `capture=ok`, `capture=fail` or `capture=partial:...` (for example no on-screen window to capture).
- `BIP_REPO=<checkout>` runs a private copy of the script against the checkout (the auto-deploy loop runs
  `git show main:scripts/deploy_mbp.sh`), so editing the working-tree script never changes a running deploy.
- Waits for `~/Library/Caches/Bip/gui.lock` (live sweeps) before restarting; holds `deploy.lock` against parallel
  deploys; rolls `core/` back and restarts the previous daemon if the new one does not start.
- Proof of what runs: `~/Projects/bip/DEPLOYED` (one line: sha, time, model dir, BipNative cdhash, daemon pid, gate,
  flags, entitlements, TCC) and `DEPLOYED.json` on mbp (commit, model, PIDs, signature authority, entitlements, TCC,
  health and a text-command smoke) and one line per deploy in `~/Library/Caches/Bip/deploy.log`.
- `--dry-run` shows what would change on mbp. Checks: `tests/test_deploy_mbp.py`.
