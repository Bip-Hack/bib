# Tester 47175 status (brain/routing oracle). Newest row last.

Scheduled task (10 min, fresh session, bound to thread 47175f71): `scheduled-task:a070d315-d13c-442c-87ab-475f0695e802`
(pass it with the prefix). DISABLED (enabled=false, nextRunAt null, checked 08:44); lane STOPPED at the freeze.
Runbook: `out/tester-47175/TICK.md`. Oracle: `tools/bip_brain_oracle.py` (101 cases: L = Andrii's live utterances,
M = scenario matrix, N = added per tick; plus 14 chain variants since 07:52: CHAIN A-F of build/bip/runs/CHAINS.md, each
in STT and punctuated form, CHAIN-A also as 13 utterances; `--chain [ids]` runs only chains, scored per segment:
actions, refs, speech, speech_reason, model calls). Model under test: iter5 q8 copy in `data/tester-47175/models/`.
Rescore stored chain runs after a check change: `tools/bip_brain_oracle.py --rescore out/tester-47175/run-*.json`.

## Scoreboard
| time | tree | pass/total | notes |
|---|---|---|---|
| 07:22 | HEAD b423306 | 41/62 | first run (checks later widened for valid alternatives, harness artifacts fixed) |
| 07:28 | HEAD b423306 | 45/62 | after harness fixes (realistic menus, ctypes structs, ok-only "acted") |
| 07:27 | WIP on b423306 | 48/62 | dev's dirty tree: +screenshot, close tab, go back, recents, YouTube pause, type_raw; regressions R2, R3 |
| 07:31 | HEAD 3f44a24 (dev Wave 1) | 55/72 | +10 N cases; R2 not in the commit (L13 passed by luck of prompt), R3 shows only with a shared ledger |
| 07:45 | b20090d (my EntityResolver fix) | 8/8 targeted | L13 linekdin, N03 whatsapp, typo cases all pass |
| 07:36 | HEAD d6bba09 (deployed on mbp 07:36:59) | 58/72 iter5, 58/72 iter3 | 0 regressions; FIXED-HEADLESS L07 (R7), N03 (R9), N09; iter3 also fails L23 M21, passes M17 N01 |
| 07:38 | HEAD d6bba09 + N11-N18, L06 check widened | 66/80 | new R10 (N11 "write a new line saying ..." -> invented menu File>Add New Line) |
| 07:38 | WIP-0738 on d6bba09 (dev's dirty daemon.py, desktop_control.py) | 66/80 | identical to HEAD: no WIP regression, no WIP-only fix |
| 07:48 | HEAD 5bbc98f + WIP-0743 | 66/80, 66/80 | same 14 fails, 0 regressions, 0 fixed |
| 07:48 | HEAD 5bbc98f chains (baseline) | chains 0/14, segments 44/120, refs 13/78, speech 4/88, speech_reason 2/88 | red baseline as expected (rescored 07:55) |
| 07:52 | HEAD c685196 (dev Wave 2, gate PASS) | 66/80 cases, chains 0/14, segments 44/120, speech 4/88 | 0 regressions, 0 fixed; N19-N24 added: 3/6 (N20 N22 N23 fail); N19 = live 06:44 stage opener FIXED-HEADLESS |
| 07:54 | HEAD 9a7e45f (a222 G28/G25) = WIP-0754 (core/ byte-identical) | 69/86 raw, 70/86 after the screencapture harness fix; +N25-N32 4/8 -> 74/94 | 0 regressions; FIXED-HEADLESS CB "close it", CF "close both" (G25); R13 wallpaper half was a harness artifact (closed); new R17-R21 |
| 07:54 | HEAD c685196, iter3 (comparison column) | 71/86, chains segments 34/120, refs 5/78 | iter3 passes M17 N01 N11 N20, fails L23 M21; mbp stays on iter5 |
| 08:03 | HEAD 9a7e45f chains, checks tightened (CG scroll direction, SHOT path with spaces) | chains 0/14, segments 46/120, refs 15/78, speech 4/88, speech_reason 2/88 | CA13-stt 7/13 (12, 13 pass); CD 5/8 and 4/8 under the stricter scroll-up check |
| 08:04 | HEAD b870664 (Wave 3; conv lane committed, not wired) + WIP-0806 | 81/94, 81/94 | WIP = HEAD; chains 0/14, segments 51/120, speech 2/88 |
| 08:14 | HEAD 5945b42 (5079caf conv lane wired + my R1 voice.py fix), harness probes fixed | 90/101 cases, chains 7/14, segments 109/120, refs 70/78, speech 78/88, reason 82/88 | FIXED-HEADLESS M20 N23 N24 N25, CA1 13/13, CA13 13/13, CD-punct, CE; REGRESSION M04 N05 (R25); N33-N39 +7 (5 pass); new R22-R28 |
| 08:28 | HEAD 1a71cbc, chains.json (`--jchain`, live effects, G49 probes from the world) | JCHAINS 3/8, steps 34/44, state 53/56, reason 41/44, Apple Events 0, segmenter 14/14 | CHAIN-A 3/3 forms; new R29-R34; with both patches (voice + layout): CHAIN-C state 2/2, CHAIN-F bigger ok |
| 08:41 | FINAL tag v1.0-final-freeze = 58fe291 | cases 93/101, CHAINS 8/14 (segments 116/120), chains.json 3/8 (steps 37/44), Apple Events 0, segmenter 14/14 | R29 committed e08b68f (gate PASS); final report out/supervisor/inbox/47175-final.md; lane stopped |
| 08:44 | freeze guard: HEAD 58fe291 = tag, no core/ WIP | final = 08:41 run (same tree, not re-run) | schedule confirmed disabled (all 6 Bip schedules off); CLAIMS row released; no new cases or R rows after the freeze |
## Open R rows (08:31 rows R29-R34: inbox/47175-0831*.md; earlier details: out/supervisor/inbox/done/47175-0735.md ... -0754.md, inbox/47175-0815.md)
- R29 P1 EntityResolver generic words -> apps ("close both" -> Photo Booth, "report" -> AirPort Utility = b1efb80
  CHAIN-C regression). PATCH out/tester-47175/voice-entityresolver-0827.patch (inbox 47175-0831-voice-entityresolver.md)
- R30 P1 arrange_window "bigger"/"smaller" blocked by the firewall enum. PATCH out/tester-47175/security-layout-enum-0830.patch
- R31 P1 quiet gate suppresses 4/8 persona confirm prompts (conv lane). `--jchain JF-steps` (with R29 patch)
- R32 P1 CHAIN-F "close both" quits one app behind a confirm; G50 vs CHAINS spec conflict (conv lane)
- R33 P2 CHAIN-C "send it to mom" -> unknown tool send_email -> "safety shield" line instead of the confirm
- R34 P2 single grammar commands declined by the lane cost a 2B call (~540 ms)
Status at 5945b42 (08:14). CLOSED headless this tick: R11 (CHAIN-A one utterance 13/13), R13 (N23), R14 (CA13 7-8),
R17 (N25), R19 punct form (CD-punct 8/8), R12 mostly (speech 78/88). Open rows below; HEAD is now 0e3b7e6 (08:13, conv
lane G49/G50, not yet run).
- R24 P1 REGRESSION (G43) "type github.com and press enter" types the literal tail, submit=False:
  desktop_control.py:3721 `_DIRECT_TYPE_RE`, :4247. Dev (told 08:10). `--case M38`
- R25 P1 REGRESSION (5079caf) "zoom in" in Chrome -> arrange_window maximize; "make it full screen" -> maximize
  (conversation.py:661-666 window_bigger). Conv lane; 0e3b7e6's chord table (:456) may fix zoom. `--case N05 M04`
- R26 P1 CF "close both" after side by side -> model quit_app "Photo Booth". Conv lane. `--chain CF-stt`
- R27 P1 CB "what did i just type" not answered from memory; "how many notes" -> "Couldn't finish invoke menu." `--chain CB-stt`
- R28 P1 CC in Finder: "close the tab" silent Cmd+W into Finder; "open my report" no clarify; "july" opens nothing. `--chain CC-stt`
- R19 STT form: "go back to slack" (no punctuation) leaves Slack in back (1 model call). `--chain CD-stt`
- R22 P2 "open an incognito window" -> Cmd+I (no browser_nav row, desktop_control.py:3471/3496). `--case N36`
- R23 P2 "find paris on this page" -> new Google search from the address bar. `--case N39`
- (closed headless 08:14) R17 P1 (G40, new 07:54) "more" / "a lot more" / "do the same there" after "scroll up" scroll DOWN (live 06:51:00Z).
  Conv lane (repeat last action + args). `--case N25`, `--chain CD-stt`
- R18 P1 (G25 x G40, new) "close all of them" / "close all finder windows" now quit the app with no confirm (9a7e45f
  `quit_needs_confirm`, security.py:127). Stage risk: Chrome with the demo tabs. a222 + conv lane. `--case N32`
- R19 P1 (G40, new) "Go back to Slack." with recent turns -> click e1 in Telegram (= live 06:51:05Z); no route for
  "go back to <app>". `--chain CD-punct`
- R20 P2 (new) "switch to the next tab" -> Cmd+T: desktop_control.py:3401 lacks `(?:the\s+)?`. `--case N29`
- R21 P2 (new) "make the text bigger" in Notes -> invented Font > Size menu, no text-size route. `--case N30`
- (closed headless 08:14) R11 P0 (G39, new 07:52) CHAIN-A as one utterance: 0/13 actions, the wallpaper-restore regex swallows the whole turn
  (daemon.py:2527 -> camera_and_wallpaper.py:282). Conv lane. `--chain CA1-stt`
- R12 P1 (G38, new) 76/76 action turns speak a persona ack; no speech_reason in any trace. Conv lane
- R13 P1 (G40) "open it" after a screenshot: Cmd+N (N23), open_file invoice (CA13), open_app TextEdit (live 06:50:38Z).
  The wallpaper half CLOSED 07:54: harness artifact (fake screencapture wrote no file); N22 passes. `--case N23`
- R14 P1 (G40, new) "one more" -> Cmd+T after windows; "close all of them" -> confirm; "open them again" -> Cmd+N/T
- R15 P1 (G41, new) relative volume stays 30; Finder Cmd+W "Done."; invented report.md; firewall blocks side by side
- R16 P2 (new) web_answer failure spoken as "Local." (daemon.py:4712); "what's the date today" needs the net. `--case N20`
- R1 P0 (press enter slice fixed by me 5945b42; rest open) key table: select all, press enter, lock screen, next window, minimize, hide app (dev, desktop_control.py)
- R3 P1 "undo that" replays an old ledger action across apps (dev, desktop_control.py)
- R4 P0 Chrome execute-JS routes (click/play result N, scroll to top) cannot work on mbp (dev)
- (closed 07:38) R5 daemon TCC identity: verified on mbp, daemon.log `[tcc]` ax/post_event/screen_capture all true,
  daemon 21930 child of BipNative 21924 (Bip.app app mode, d6bba09). Scroll proof stays with 17176
- R6 P1 messaging drafts into the open chat instead of the named contact (L16, N04) (dev)
- R7 P1 "open the latest photo": FIXED-HEADLESS at d6bba09 (L07 opens IMG_0420.jpg); live replay: 17176
- R8 P1 "change the wallpaper": FIXED-HEADLESS (wallpaper module, System Events `set picture of`; the old fail was my
  check's wording, widened); live: 17176 reads the desktop picture path back
- R10 P1 (new 07:41) "write a new line saying second line works" in TextEdit -> invoke_menu File>Add New Line (HEAD
  and WIP; live 06:29:16Z and 06:34:31Z acked "clicked it", G34). No deterministic typing route (agent_loop.py:524
  only hints). Dev-owned paths. Case N11
- R2/R9 (b20090d) deployed with d6bba09: live replay of "open linekdin" / "open whatsapp" pending (17176)
- Next tick (08:15 note): snap 0e3b7e6 and rerun all (conv lane rewrote its probes: zero Apple Events, so the
  oracle's AppleScript answers may go unused; check `lsappinfo`/CG paths); recheck R25 R26 R19 on it; iter3 run due
  (skipped 08:03 tick for time); harness: per-app window frames (CF "make the left one bigger"), CF "swap them" order-free.
- (old) Next tick: snap the dev's Wave 3 WIP (daemon.py, desktop_control.py dirty since 07:55) and the next HEAD; iter3
  due again ~08:14 (last 07:54); keep the 2 newest snaps (now 9a7e45f, c685196).
- Dev watch 07:57: active (Wave 3, 4 workers started 07:53-07:55; briefs now cover R1/G30, R4/G9, R3/G35, R10/G43),
  not steered. R17-R21 are in no brief; their paths are claimed (dev, conv lane, a222), so nothing for me to fix.
- (closed 07:54) Harness: fake screencapture writes its file in the sandbox; chain atoms carry the CG scroll
  direction; SHOT capture handles spaces; segment regexes use re.S. `--rescore` of runs before 08:00 undercounts CG
  scroll segments: compare only re-runs.
- Dev watch 07:52: active (activity 07:49, c685196 07:47 gate PASS), not steered. Nothing unclaimed to fix myself.
- Dev watch 07:38: active (3 workers), not steered; its running briefs miss G30 (R1), G9 (R4), G35 (R3): told
  the supervisor in 47175-0741.md. R1 is dev-claimed (desktop_control.py), so not mine to fix
- (closed) N09 was a harness artifact: start_timer is daemon-internal; the oracle now reads trace steps (passes)

## Fixed by me
- Since 08:26 fixes are patch files routed by the supervisor (guardian 801a), see TICK.md step 7.
- 5945b42 core/voice.py `_STOP_SLOTS` key names: "press enter" was rewritten to "press Print Center" (Cmd+P) and
  "type github.com and press enter" typed the app name. Tests: tests/test_entity_resolver_typos.py +10 (28). Gate on
  5079caf+fix: pytest 1118 passed 2 skipped, ruff, secrets PASS (out/tester-47175/gate-voice-keys.txt). Pushed; claim removed.
- 08:14 harness: conversation-lane probes answered like mbp (Chrome state, window frame, volume|muted, lsappinfo
  visibleProcessList, real_front_app_fn + list_running_apps_fn); pbcopy stdin + `pasted()`; L07/N33 checks widened;
  N33-N39 added. Raw run-0810-head5945b42 predates this: do not diff against it.
- b20090d core/voice.py EntityResolver: "open whatsapp" no longer -> app "App"; "open linekdin" -> LinkedIn; typo'd web
  services resolve to canonical names. Tests: tests/test_entity_resolver_typos.py (17). Full suite 877 passed.
  Gate b20090d: pytest, ruff, secrets, overlay, swift all PASS (out/tester-47175/gate-b20090d.txt).
