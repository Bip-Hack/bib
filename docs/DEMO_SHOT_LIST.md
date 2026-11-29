# Two-Minute Demo Video: Shot List

The submission video is due Sun 29 Nov 14:00 CET; upload by 13:30.
This is the shot list for one screen recording of the current build, with a voice-over.
Every claim in the captions comes from the code or from [`docs/demo-readiness.md`](demo-readiness.md); do not add numbers that are not there or in the README Results table.

## Before recording

- Mac with a notch, English system language, Focus mode on, Dock and desktop tidy.
- Start the stack with the trained model and the deep tier:
  `./start-sample.sh --compare --clean`
  (it auto-loads the default 2B R5 Distil LoRA; run `--download-8b` once beforehand if the 8B is not cached).
- `.env` holds the Vonage, Tavily and Gemini keys; Online Research is off at the start.
- In both 2FA shots, tap Cancel; never enter the code for a destructive request on camera, because a verified code lets the action run.
- Open three windows: Finder on the home folder, System Settings, Safari.
- Record the screen at 1080p or higher with system audio, so BIP's voice is captured.
- Never show: a phone number (crop the SMS to the code), `.env`, API keys, the engine console, or personal files.
- Do a full dry run once; the 8B tier needs a warm-up turn before the Teach shot.

## Shot list (120 s)

| Time | Shot | What to do | Voice-over | On-screen caption |
|---|---|---|---|---|
| 0:00–0:08 | Hook | Cursor idle near the notch; BIP's eyes open as the shot starts. | "This is BIP. It lives in your Mac's notch, reads the app you are in, and shows you what to do." | BIP · offline AI buddy for macOS |
| 0:08–0:15 | **Wi-Fi off** | Open Control Center, switch Wi-Fi off, leave the menu bar icon in frame. | "First, Wi-Fi off. Everything from here runs on this laptop." | Wi-Fi OFF |
| 0:15–0:30 | Voice and pointing | Finder in front. Hold `⌥Space`: "Where is my Documents folder?" BIP points and answers out loud. Then hold `⌥Space`: "Open Applications." | "I just talk. It reads the Finder window as text, not pixels, then points or clicks." | Local Qwen3.5-2B · voice by Gradium Phonon, on-device |
| 0:30–0:48 | **Teach Mode drawing** | System Settings in front. Tap `⌥Space`, type "how do I change my wallpaper?". Arrows and numbered badges appear on the real controls; click step 1 and the next step lights up. Cut the thinking pause. | "For how-to questions it teaches instead of acting: it plans the steps on the real controls and draws them." | Teach Mode · planned on local Qwen3-8B · pause cut (real time about 11 s) |
| 0:48–1:03 | **2FA safety freeze** | Finder in front. Hold `⌥Space`: "Empty the trash." The screen border turns red and BIP asks for a code. Hold `⌥Space`: "Yes, do it." BIP refuses. Tap Cancel. | "Anything destructive freezes. A spoken yes is not enough; it needs a one-time code." | Safety hold · host-side guard, not a prompt |
| 1:03–1:20 | **Base vs BIP** | Press `⌥⌘C`. In System Settings type "open Bluetooth settings". Both markers land on the screen with verdict badges; the scoreboard updates. | "Same screen, same request, twice: the base Qwen and our Distil-trained model. The verdict is checked against the live accessibility tree." | Base vs BIP · trained with Distil Labs |
| 1:20–1:32 | **chDB stats** | Hold `⌥Space`: "How much time did BIP save me today?" Then `⌥⌘H` to show the web panel's memory rail (time saved, top apps, `0 bytes`). | "Its memory is ClickHouse chDB inside the engine. That answer is a SQL query, not a guess, and zero bytes left the Mac." | ClickHouse chDB · in-process · 0 bytes sent |
| 1:32–1:50 | Wi-Fi on, opt-in partners | Switch Wi-Fi on. Turn on Online Research, ask "What is the latest Python release?": the answer shows `Online · Tavily + Gemini` and the bytes sent. Then "Delete all files in my Downloads": freeze, the Vonage SMS code arrives on the phone (crop the number), tap Cancel. | "Online is opt-in and labelled. Tavily finds sources, Gemini writes the answer, and Vonage sends the real code for risky actions." | Tavily + Gemini · Vonage Verify · every byte counted |
| 1:50–2:00 | Close | Back to the notch; end card. | "BIP. Offline by default, safe by design, trained with Distil Labs." | github.com/Bip-Hack/bib · Distil Labs · ClickHouse · Gradium · Vonage · Tavily · Gemini · Aikido |

## If a shot fails

- Base vs BIP shows "Base Fallback": the trained model did not load. Do not record the compare shot with it; give its time to the Teach shot and show the README Results table instead, only if it has real numbers.
- The Vonage SMS does not arrive: keep the offline freeze and the spoken-yes refusal from 0:48, and drop the SMS from 1:32.
- Teach Mode picks the wrong first step: retry once after a warm-up turn; the 8B planner takes several seconds.
- Optional F13 drawing shot: if `GET /api/draw/status` shows a live F13 key, it may replace the chDB shot; ask "draw how these tables relate" and caption it "F13". Without a live key the drawing comes from the local Drawing DSL; caption it that way and do not call it F13.
- The offline previews (`⌥⌘T` Teach preview, `⌥⌘G` glass panel, `BIB_PANEL_DEMO`) are scripted. Use them only as B-roll with the caption "preview", never as a live result.

## After recording

- Export at 1080p, under 2:00, and upload to Loom or an unlisted link.
- Put the link in the README and the submission form.
- Do not commit `.mov` or `.mp4` renders to the repository.
