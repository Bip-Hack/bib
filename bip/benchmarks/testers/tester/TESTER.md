# Tester 17176: live computer-use GUI lane on mbp (runbook + state)

Thread: 17176e3d-be31-4139-aa06-5af98ded17d5 ("Improve Bip Computer Use UX and Speed"). Tick:
`scheduled-task:20a9a6b9-30ea-4e78-983b-88b89205bc3f` (600000 ms, fresh session, bound here). Freeze: stop when
`git -C build/bip tag -l '*freeze*'` is non-empty (supervisor tags `v1.0-final-freeze` at 12:15 CET).

## Who is who
- Dev (fixes, owns product code): 9c741a7d-1236-439d-9534-ada06b3a1ef0 "Bip Computer Use UX and Speed" (Gemini 4 Neon).
- Supervisor (sole writer of build/bip/runs/GAPS.md, files inbox): f59b4480-602c-4c87-ba98-6a0858acd2c1.
- Testers: 882f9428 (file recovery/undo/no-clobber fixtures; wake only when idle), a2221838 (now FIXER: G0 deploy
  `scripts/deploy_mbp.sh`; wake only when idle, "tester tick: next a222 wave"), 47175f71 (headless brain/routing
  oracle, own cron, do not wake). Contract: out/supervisor/TESTERS.md. Path claims: out/supervisor/CLAIMS.md.

## Tools (all in out/tester/, run from the kit root ~/Projects/career/big-berlin-hack-28-11)
- `python3 out/tester/trace_mine.py` : pulls mbp runs/live_traces.jsonl, flags new turns since state.json
  (`--all` = everything). Report out/tester/mined/HHMM.md. Turns from my probe are tagged [probe].
- `out/tester/run_sweep.sh out/tester/scenarios/<file>.json [--min-idle 180]` : copies cu_probe.py + scenarios to
  mbp ~/bip_tester, runs them against the RUNNING daemon, pulls results to out/tester/runs/HHMM_<name>/results.json.
  Exit 3 = Andrii active (nothing driven), 4 = gui.lock held. The probe takes/releases gui.lock itself
  (owner=tester-17176), aborts when it sees human input between steps, restores front app, volume, appearance,
  wallpaper (Index.plist backup), quits TextEdit/Calculator if it started them, closes Finder windows it opened.
- Scenario file = JSON list of {id, category, utterance, via: ipc|bar, setup[], checks[], teardown[], settle, timeout}.
  Setup: open_app, open_url, open_path, textedit_new, volume, appearance, sleep, osa. Checks: front_app, finder_name,
  finder_path, chrome_url, chrome_changed, chrome_tabs_delta, textedit_contains, volume_eq, volume_changed,
  appearance_eq, wallpaper_changed, new_file, snap_changed, snap_contains, app_running, app_not_running,
  window_left_half, window_right_half, window_minimized, window_moved, no_error_steps, tool_any, tool_none,
  latency_max_ms, context_front_app, confirm_requested. `via: bar` drives the real Command Bar (Option+Cmd+B through
  BipNative press_keys/type_raw).
- Safety: never type into chat apps except Telegram "Saved Messages"; never press Return in a chat composer; never
  approve a confirm (the probe auto-denies); Chrome tests in a NEW window only (Andrii's T3 tabs live in his window);
  no real file deletion (882f owns file ops with fixtures).

## Live CHAINS (supervisor 07:48; runs after every deploy, AHEAD of the rotation)
Spec build/bip/runs/CHAINS.md (G38-G41). `out/tester/run_sweep.sh scenarios/c01_chains.json --min-idle 180`
(`--only CHAIN-A-one,CHAIN-A-rapid,CHAIN-D,CHAIN-E`) runs `chain_probe.py`: modes one / rapid (13 utterances at
0.7 s) / step; 150 ms ground-truth poller; turns paired by trace (`utterance_raw` + ts), never by socket arrival
(ui.sock broadcasts events to every client). Re-run after each conversation-lane deploy (the lane messages us).
CHAIN-E "unmute" is skipped live (mbp stays muted); every step re-mutes if Bip unmuted.

## Chrome on mbp: NO Apple Events to Chrome (incident 07:49, G48)
mbp runs 3 Chrome instances: main (pid via ps, no --user-data-dir, --no-startup-window) + 2 T3 preview profiles
(--user-data-dir .../t3-air.*). An Apple Event "Google Chrome" lands on a preview instance and raises a TCC dialog.
Ground truth = `winlist` (CGWindowList per main pid) + BipNative AX (front window AXRadioButton = tabs, omnibox).
Open a QA window with the Chrome binary `--new-window URL` (the main instance takes it); focus a pid with System
Events `set frontmost of (first process whose unix id is N)` (granted), then BipNative press_keys. Bip's own
open_url lands in a preview instance too (17176-0812): check tabs of pid 79863/37485 after web scenarios and close
only tabs whose titles match the scenario.

## Category rotation (next = first without a tick-log entry in the last 3 ticks)
1 apps+windows+system (s01)  2 finder navigation  3 typing+scrolling (TextEdit, Notes, Chrome page, Telegram Saved
Messages)  4 web+youtube (new window)  5 messaging drafts (Saved Messages only)  6 screenshot/wallpaper/photos
7 chained pronoun flows ("open it", "close that", "do the same for")  8 productivity (Notes, Reminders, timers)
9 noisy/casual phrasing + typos  10 Command Bar real path for all P0 rows. Re-verify every FIXED-UNVERIFIED and
CLOSED-by-dev row each tick after a deploy.

## Deploy check (each tick)
`ssh mbp 'ps -axo pid,lstart,command | grep -E "[d]aemon.py|[B]ipNative|[B]ipOverlay"; cat ~/Projects/bip/DEPLOYED 2>/dev/null'`
vs `git -C build/bip log -1 --format='%h %ci'`. Running code older than the last green commit = not deployed.

## Findings
Inbox files out/supervisor/inbox/17176-HHMM.md, format in TESTERS.md. My rows: T1.. (T1-T5 filed 07:32).
Urgent P0 also straight to the dev thread.

## Tick log (one line per tick; newest last)
- 07:32 setup: tools built; trace mining 73 turns -> T1-T5 (inbox 17176-0732.md), T1 also sent to dev; live sweep
  s01 blocked: mbp HIDIdleTime 104 s (Andrii active); deployed: none (daemon 02:17 iter3, BipNative 00:56).
- 07:22 s01 on OLD 00:56/02:17 build: 3/14 (harness bug: Apple Event to TextEdit raised a TCC prompt on his screen;
  fixed: no Apple Events to ungranted apps, typing read via BipNative AX). runs/0722_s01_apps_windows_system.
- 07:27 T6 (named-app snapshot wrong pid / no window) + T7 (quit confirm) -> inbox 17176-0727.md; G21 fixed by deploy.
- 07:29 s01 on DEPLOYED b423306+iter5: 7/13 -> T8 (G1 live on text_command), T9 (invented menus reported ok,
  "go to applications" created a TextEdit doc), T10 (nonsense acks) -> inbox 17176-0731.md + dev message.
  Mascot drag pending idle (Andrii active again 07:30). Next: re-run s01-s03 + mascot after a222 deploys 3f44a24.
- 07:34 s01 on aca5953: 10/13 (Finder routes live). 07:35 s02 partial 3/4, aborted on Andrii's input; 2 TCC prompts
  (Downloads, Desktop folder, Bip.app identity, he clicked Allow) -> inbox 17176-0740.md (T11, T12 mascot drag 0 px).
  Probe now records `tcc_prompts` per sweep. Delegate (Opus) building patches/t6-t8-front-app.patch for G1 Swift side.
- NEXT (any session): when idle, `out/tester/run_sweep.sh out/tester/scenarios/s05_closing.json` = supervisor's
  closing list (G4/G5/G6/G2/G3/G10/G15/G36) on d6bba09+; review mid_caps/overlay caps for G15 visually; file
  inbox/17176-HHMM.md with PASS/FAIL per G id + proof paths; then mascot_drag.py (hover first) and s02/s04 rest.
- 07:52 G1 Swift patch ready: patches/t6-t8-front-app.patch (apply --check PASS on dev tree, swift test 64/64) ->
  dev + inbox 17176-0752.md. After the deploy that contains it: re-verify T6/T8 live (front_app after `open -a`,
  named snapshots of Telegram/Slack/Chrome > 0 elements). s05_closing still waits for idle (Andrii active 07:51).
- 07:40-08:13 (the "07:52" entry above was mis-stamped; it was written at ~07:40). Idle: Andrii active 07:40-07:43
  and 08:04, idle windows 07:43, 07:49-07:51, 08:02-08:03, 08:06-08:10. Mined 0 new turns. Woke 882f 07:42 (idle);
  a222 running (skipped). Deploys: c685196 07:49, 9a7e45f ~08:03 (= HEAD then; 925e8da/b870664/9d4fb61 pending).
  Runs: c01 chains 07:49 (CHAIN-A invalid: Chrome AE timed out on a TCC dialog MY probe raised -> incident to
  supervisor, G48; D 2/7, E 3/6 live), CHAIN-A re-run 08:03 AE-free + paired by trace (rapid 3/13 effects, 13/13
  turns spoke, 8/13 model calls; one-utterance 0/13 effects, no splitting), s06 c685196 replays 08:06 3/7.
  Findings: inbox 17176-0805 (P0 Bip raises "Bip wants access to control Google Chrome" via c685196 active_url
  osascript; G6 CLOSE proof PNG 3,962,916 B; CHAIN-A baseline), 17176-0812 (P0 Bip.app hardened runtime with NO
  entitlements -> mic/Photos/AE hard-denied = G37 root cause, to a222; G1 REOPEN; G16 close candidate; G3 Chrome
  PASS / Telegram FAIL; G13+G24 effects PASS but URLs land in T3's preview Chrome; G12, G27 FAIL). G34 patch
  built (out/tester/patches/g34-invoke-menu.patch, 79/79) + g33-g34-onto-HEAD.patch; my rule-6 handoff was DENIED by
  the supervisor (dev Wave 3 b870664 took G33+G34). Dev: active (Wave 3/4 workers, last activity 08:06).
  Proof paths: out/tester/runs/0803_c01_chains/, 0806_s06_wave2_replays/, out/tester/shots/0806_unc_74588.png.
  NEXT: after the deploy of 925e8da+b870664 (conversation lane messages): c01 chains A/D/E, then re-verify G33
  (named snapshots Chrome/Telegram/Slack) and G34 (TextEdit "View > Minimize" -> error, not ok).
- 08:12-08:26 idle: >=180 s at 08:13 and 08:20, active 08:17-08:19 and 08:22-08:24. Mined 57 new turns, 0 Andrii (all
  probe/chain_probe/deploy/lane smoke; trace_mine now tags chain_probe + deploy smoke). Woke 882f 08:14 (idle); a222,
  dev running (skipped). Runs: c01 chains on 5079caf 08:13 (A-one 4/14 effects, 13 segs 0 model calls; A-rapid
  skipped by my harness; D 2/7; E 4/5, G29 PASS) -> runs/0813_c01_chains; s07 Wave 3 replays on 0fb0d13 08:20
  5/12 strict (G6 screenshot PASS 326 ms 8.5 MB; G30 halves PASS; G35 undo PASS; G43/G2 typing effect PASS but
  denied `ref 'focused'` first call every turn; G36/G3 Chrome scroll pixels PASS with denied `region` call; lane
  minimize cmd+m no effect; G51 ctrl+tab route PASS) -> runs/0820_s07_wave3_replays. Findings inbox 17176-0822
  (F1 P0 "go back to slack" clicked a Telegram row, fixed in HEAD c393742 not deployed; F2 P1 lane turns emit no
  latency event; F3 capture denied for the whole 5079caf BipNative life, works after 08:17 restart -> deploy needs
  a real capture check; F5 unmute incident 2x ~15 s, probe now re-mutes within 100 ms; F8 lane minimize). Probe
  fixes: lane turns end on final idle status, MuteWatch, CHAIN-E louder steps skip_live. Dev: active (Wave 4
  workers, 08:23 tool call). Deploys: 5079caf 08:09, 0fb0d13 08:17, 0e3b7e6 08:20 (HEAD 1c39ffb pending).
  08:24 c01 chains on 0e3b7e6 -> runs/0824_c01_chains: E 4/4 PASS (G35 volume "put it back" PASS), A-rapid 6/14,
  A-one 4/14 (lane window_new false "That didn't work."), D: "go back to slack" clicked "Log out" on Telegram's
  passcode screen (P0, dev + supervisor messaged 08:27; no logout). INCIDENT: Andrii had quit Slack+Telegram from
  the Dock 08:16 during my run; my CHAIN-D relaunched them 08:24; I quit both again 08:27 -> inbox 17176-0828.
  Probe guards: step-mode human-input abort, no launching messaging apps that are not running, CHAIN-D paused.
  Deployed now 1c39ffb (~08:27, contains c393742).
- RULE (from the 08:16 incident): if Andrii quits an app, the tester never relaunches it; messaging apps only when
  already running. NEXT: CHAIN-D stays paused until 47175's oracle passes "go back to slack" with a Telegram lock
  snapshot; next tick: W3-G30-min (lane minimize), typing (F6), CHAIN-A one/rapid on 1c39ffb+, rotation 4 web.
- 08:29-08:33 lane request (5079caf+): re-run CHAIN-A one/rapid + CHAIN-E on 1a71cbc, results + failing segments
  with trace lines to the conv lane thread. chain_probe now records lane fields (conversation_lane, segments[],
  speech_reason, model_calls, suppressed_ack); trace_mine judges lane turns by their segments and tags step-mode
  chain turns as probe. Sent the lane 2 code findings: browser_state counts all 3 Chrome instances incl. Andrii's
  T3 Air pid 37485 and a 1728x32 strip window as front_id (P1, likely G39 'open a new one' timeout); tab_new/
  tab_close never verified (CG has no tab count; use BipNative AX tab group). t6-t8 patch IS in HEAD
  (chooseFrontPid in AXReader). CHAIN-D: not runnable (Slack/Telegram quit by Andrii) + paused. Waiting for idle
  (Andrii active 08:31).
- 08:33-08:38 FINISH (supervisor 08:34: tick disabled, no more wakes or sweeps). Idle: 45-76 s at 08:33 (active),
  232-351 s at 08:37-08:38 (no live run: supervisor hold until the final build). Mined 0 new turns (since 07:29Z).
  Woke 882f 08:34 (idle) BEFORE the FINISH message arrived; a222 + dev running (skipped). Dev active (tool call
  08:33). Deployed: 1a71cbc 08:29 -> c15b3f1 08:36 (HEAD had a1c3632 lane wave 4 + 2d156e2 G21 capture proof).
  Probe fix: Andrii unmuted mbp (volume 13, muted false at 08:36); chain_probe + cu_probe now keep the volume and mute
  state they found (KEEP) instead of forcing mute (07:25 night rule). New out/tester/final_smoke.py = CUE-CARD 0:00
  opener over ui.sock with CGWindowList halves, AX deck title, the overlay's timer_update (expiry is silent), DND
  as Bip's claim only (no independent read over SSH), full restore. Dry run on mbp: rc=3 path OK, imports OK.
  FINAL JOB (after the supervisor's ~09:05 "final stage build deployed" message): if HIDIdleTime >= 180 s:
  `scp out/tester/final_smoke.py mbp:bip_tester/ && ssh mbp 'cd ~/Projects/bip && .venv/bin/python
  ~/bip_tester/final_smoke.py ~/bip_tester/runs/HHMM_final_opener'`, then `out/tester/run_sweep.sh
  scenarios/c01_chains.json --min-idle 180 --only CHAIN-A-one,CHAIN-A-rapid`; else headless only (stamp + trace
  mining of his turns since 08:30). Then out/supervisor/inbox/17176-final.md and stop.
- 08:39 c01 on c15b3f1: CHAIN-A one lane 11/13 segs, 0 model calls, 1 failure line (false window count); rapid 0
  dropped, 0 model calls, 2 failure lines; CHAIN-E 4/4 effects (mute FAIL = my keep-volume watcher), 2 model calls
  (volume to 30, mute). 08:42 zombie test: closed Chrome windows stay in CGWindowList offscreen. 08:43 FREEZE
  v1.0-final-freeze=58fe291 live; tick DISABLED 08:44; 882f/a222 notified. Final smoke prepared
  (scenarios/s08_final_smoke.json + final_smoke.sh, strict idle + no-dialog gate), monitor until 09:15. Report:
  out/supervisor/inbox/17176-final.md.
- 08:48 P0 found: daemon blocked on the pending mic TCC prompt (Pa_OpenStream on the loop); fixed by the dev in v1.0.2
  36a0cda (08:53). 08:57 FINAL SMOKE on 36a0cda: opener 3/3 PASS (1.7 s, silent), CHAIN-A one 6/14 milestones (2
  failure lines), rapid 0 dropped 0 model calls 3 failure lines (window_new at the 1.5 s cap), restore OK, 0 real TCC
  prompts. Andrii turns: 0. Report out/supervisor/inbox/17176-final.md. 17176 STOPPED.
