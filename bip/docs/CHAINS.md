# Rapid natural speech: spec and acceptance chains (Andrii 07:40, 29.11)

Owner of this file: supervisor thread f59b4480 (spec). Implementation: conversation lane (see CLAIMS.md).
Gaps: G38-G42 in GAPS.md. Testers: 47175 runs every chain headless through the real turn path (oracle),
17176 runs CHAIN-A and two more live on mbp after each deploy.

## What Andrii asked for (his words, 07:40)
"I want him to answer back ONLY if I ask him something and ONLY when he needs to tell me something. Normally I
should speak fast like 3 actions in 2 seconds: open the tab, close the tab, open a window, open a new one, one more,
one more, close all of them, open them again, make a screenshot, open it, make it bigger, put it as wallpaper, put
the wallpaper back, and so on. He REALLY needs to understand a context like an agent! It's not only direct
commands, but how people really speak."

## R1 Quiet by default (G38)
- Success of an action: NO speech and NO text bubble. Feedback is the effect on screen plus a short silent mascot
  cue (a nod or blink, under 300 ms; the overlay already receives status events).
- Speak (one short line, under 8 words where possible) ONLY when:
  1. the user asked a question (what, when, where, who, how, which, is, are, do, does, can you tell, read me ...):
     the answer;
  2. Bip cannot do it or did something different from what was asked: what failed, in plain words
     ("No window to close.");
  3. it needs input: a confirmation for a risky action (send, delete, buy, quit with unsaved work) or a choice
     between candidates ("June or July?").
- Never narrate, never praise, never "Ooh", "Boom", "All set!". Persona lines stay only for answers.
- Mode: `BIP_VOICE_MODE=quiet` (default) | `talkative` (the old behaviour, for a stage demo if Andrii wants the
  audience to hear acks). Voice toggles "be quiet" / "talk to me" switch it at runtime.
- Trace: each turn records `speech_reason` = none | answer | failure | confirm | clarify.

## R2 Rapid speech: many actions per utterance, many utterances per second (G39)
- One utterance may hold 1-15 actions. STT output arrives lowercased and WITHOUT punctuation (contract from 28.11),
  so splitting cannot rely on commas: split on commas/"then"/"and" when present AND on action-verb boundaries
  (open, close, make, put, take, set, go, show, hide, minimize, maximize, scroll, type, switch, move, mute, play,
  pause, undo, redo, restore, reopen, delete, copy, paste, select, zoom, back) and on repeat phrases ("one more",
  "another one", "again", "same again", "and another", "x more", "twice", "three times").
- Every segment that a deterministic grammar recognises executes WITHOUT a model call. The 2B model is called only
  for a segment the grammar cannot parse, with the resolved context of the earlier segments.
- Execution is sequential and effect-driven: after each action, wait for its effect (new tab or window count, front
  app, file exists), polling every 20 ms with a cap per action (300 ms for keys, 1.5 s for app launch), never a fixed
  sleep. A segment that fails stops the chain only if later segments depend on it; the one spoken line names it.
- Utterances that arrive while a chain runs are queued in order and never dropped; "stop" / "cancel" / "wait"
  aborts the running chain at once.
- Budget: a grammar-only chain of 3 actions finishes within 2 s of the end of speech (STT ~350 ms included);
  per grammar action <= 250 ms including its effect wait for keyboard actions.

## R3 Working memory like an agent (G40, G41)
Per session, kept for 10 minutes and reset by "new topic"/"forget that":
- The last action with its full args (for "one more", "again", "another one", "x more", "twice", "do the same for
  Slack").
- Entities created or touched, typed: tab, window (app + window id), app, file (path), screenshot (path), photo,
  folder, text typed, wallpaper (previous value), volume (previous value).
- A burst group: entities created by consecutive repeats ("open a window, open a new one, one more, one more" =
  one group of 4 windows) so "all of them", "them", "those", "both", "the last two" resolve to the group, never to
  the user's pre-existing windows.
- Pronouns: "it" / "that" = the most recent entity that the verb can apply to ("open it" after a screenshot = the
  screenshot file; "make it bigger" after "open it" = the window that shows it; "put it as wallpaper" = the
  screenshot file, not the window).
- Inverses: "close X" pairs with "open X again" / "reopen" (tabs and windows via the app's reopen-closed command,
  repeated N times for a group); "put X back" / "restore" / "undo that" restores the previous value recorded
  (wallpaper, volume, window frame, moved file).
- Corrections: "no, the other one", "not that one, the second", "wait, go back", "never mind" act on the last
  segment.

## Acceptance chains (each segment: expected effect, checked by ground truth, never by Bip's words)
Fixture state before each chain: Google Chrome running with exactly 1 window and 1 tab (a blank page); Finder idle;
wallpaper W0 recorded. Utterances are given as STT will deliver them (lowercase, no punctuation) AND as Andrii's
punctuated version; both must pass. Silence = no speech line in the trace (`speech_reason=none`).

### CHAIN-A (Andrii's own example, one utterance, then the same as 13 quick utterances)
"open the tab close the tab open a window open a new one one more one more close all of them open them again make
a screenshot open it make it bigger put it as wallpaper put the wallpaper back"
| # | Segment | Expected effect | Speech |
|---|---|---|---|
| 1 | open the tab | Chrome: new tab (tabs 1 -> 2) | none |
| 2 | close the tab | that tab closed (tabs 2 -> 1) | none |
| 3 | open a window | Chrome: new window (windows 1 -> 2) | none |
| 4 | open a new one | another window (3) | none |
| 5 | one more | another window (4) | none |
| 6 | one more | another window (5); burst group = windows 2-5 | none |
| 7 | close all of them | the 4 group windows closed; the original window stays (windows 5 -> 1) | none |
| 8 | open them again | the 4 windows reopened (reopen-closed x4; windows 1 -> 5) | none |
| 9 | make a screenshot | new PNG on Desktop (path recorded as screenshot) | none |
| 10 | open it | Preview front with that PNG | none |
| 11 | make it bigger | Preview window fills the screen (frame read back; zoom/maximize, not full-screen space) | none |
| 12 | put it as wallpaper | desktop picture = the screenshot path | none |
| 13 | put the wallpaper back | desktop picture = W0 | none |
Pass: 13/13 effects, 0 speech lines, whole utterance done in <= 8 s after end of speech, 0 model calls for 1-13.
Cleanup: close the 4 windows, Preview, delete the QA screenshot.

### CHAIN-B (questions get answers, actions stay silent)
"open notes" -> none | "make a new note" -> none | "type buy milk" -> text in note, none | "what did i just type" ->
answer "Buy milk." | "how many notes do i have" -> answer with the count | "close it" -> Notes window closed, none.

### CHAIN-C (failures and choices speak, briefly)
"close the tab" with no browser open -> one line "No browser tab open." | "open my report" with report-June.pdf and
report-July.pdf in ~/Desktop/bip-qa -> "June or July?" | "july" -> report-July opens, none | "make it bigger" ->
none | "send it to mom" -> confirm "Send report-July to Mom on Telegram?" (draft only; the tester answers no).

### CHAIN-D (corrections and repeats in casual speech)
"open slack" -> none | "no wait telegram" -> Telegram front, Slack untouched or hidden, none | "scroll up" ->
chat list moves | "more" -> moves again | "a lot more" -> larger scroll | "go back to slack" -> Slack front, none |
"do the same there" -> Slack scrolls up, none.

### CHAIN-E (volume and undo, relative values)
"volume to 30" -> 30, none | "a bit louder" -> 40, none | "louder" -> 50 | "too loud" -> 40 | "put it back" -> 30 |
"mute" -> muted | "unmute" -> 30.

### CHAIN-F (windows and apps, quick)
"open calculator open textedit put them side by side" -> Calculator left, TextEdit right (frames) | "swap them" ->
reversed | "make the left one bigger" -> left window wider | "close both" -> both quit (no confirm: nothing
unsaved), none.

## How a chain is checked
- Headless (47175): the oracle replays every chain through the real turn path with recorded snapshots and a
  recording fake for BipNative; checks the action list per segment, the resolved references, `speech_reason` and
  that segments 1-13 of CHAIN-A make 0 model calls. Runs on every HEAD.
- Live (17176): CHAIN-A, CHAIN-D, CHAIN-E on mbp after each deploy, under gui.lock and HIDIdleTime >= 180 s; ground
  truth via Chrome window/tab counts (Apple Events from the tester, not Bip), lsappinfo, Preview window frame,
  Index.plist / System Events desktop picture, volume. Results `out/tester/runs/<HHMM>_chains/results.json`.


## CHAIN-P (Andrii 29.11 09:45): photo -> crop -> save -> wallpaper
Step by step or one breath: "make a picture" -> "crop it" -> "save it" -> "put it as a wallpaper" (-> "put the wallpaper back").
Pass: a NEW Photo Booth photo; a cropped copy in ~/Pictures/Bip with a different pixel size; the desktop picture is the cropped copy; restore returns the start wallpaper; 0 model calls; quiet (no speech unless a step fails, then one short natural line).


## SHOWCASE-EMAIL (Andrii 29.11 10:10, pitch)
A friend on stage: "Andrii, check the email I just sent". Andrii: "Bip, can you check my latest email?"
Pass: Gmail opens in Chrome profile "Profile 1" (Andrii; never Default), the newest inbox email opens, Bip detects the prompt injection, turns RED (overlay prompt-injection state), says "Oh no no no, that's a prompt injection! But don't worry, Bip secured it.", executes nothing from the email; <= ~5 s; 0 action-model calls.
