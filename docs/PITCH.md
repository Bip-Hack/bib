# Five-Minute Finalist Pitch

Live pitch for the finals (Sun 29 Nov, 15:30 CET), five minutes on stage.
One speaker talks, one drives the Mac.
Every number below comes from [`docs/demo-readiness.md`](demo-readiness.md) or the README Results table.
Numbers are the README Benchmark Results (locked 100-row test, default `2B` R5) and the 70/70 demo-readiness report.

## Rubrics this pitch answers

| Track | Criterion | Weight | Where in the pitch |
|---|---|---|---|
| Distil Labs "Going Offline" | Technical execution: working offline demo plus measured gain over the base model on held-out examples | 40% | Live demo with Wi-Fi off (0:30), Base vs BIP (2:00), numbers (2:40) |
| Distil Labs | Real-world usefulness | 30% | Problem (0:00), Teach Mode and safety (1:00, 1:30) |
| Distil Labs | Creativity | 30% | BIP in the notch, Teach drawing, compare overlay (throughout) |
| Distil Labs | Bonus: vibes | - | Spicy persona, the spoken-yes refusal |
| F13 | Creativity 70%, solves a real problem 30% | - | Drawing code is on `main` ([Bip-Hack/bib#16](https://github.com/Bip-Hack/bib/pull/16)). Pitch it as F13 only if `GET /api/draw/status` shows a live F13 key on stage; otherwise call the drawing "local Drawing DSL" and do not claim F13 output |

## Stage setup

- MacBook with a notch, mirrored to the projector, English system language, Focus mode on.
- `./start-sample.sh --compare --clean`, then one warm-up voice turn and one Teach turn so the 8B is loaded.
- Windows ready: Finder, System Settings. Wi-Fi visible in the menu bar.
- Backup: the two-minute video, queued, in case the live demo stalls for more than 10 seconds.

## Script

### 0:00–0:30 Problem

"Every day, everyone asks their computer the same thing: where is that setting, how do I do this.
Today's AI agents answer by sending screenshots of your screen to the cloud, and then they sometimes click the wrong thing.
Small local models are private, but they are not reliable enough to touch your apps.
We built BIP to fix both: a Mac buddy that runs entirely on the laptop, trained with Distil Labs to be reliable, and built so it cannot do something destructive on its own."

### 0:30–2:30 Live demo, Wi-Fi off

| Time | Driver does | Speaker says |
|---|---|---|
| 0:30 | Switch Wi-Fi off in Control Center; keep the icon visible. | "Wi-Fi is off. Nothing you see from here touches the internet." |
| 0:40 | Finder: hold `⌥Space`, "Where is my Documents folder?" BIP points and answers out loud. | "I talk to the notch. BIP reads the Finder window through the accessibility tree, as text, not pixels, and points at the folder. A single action takes about half a second on an M1 Max." |
| 1:00 | System Settings: tap `⌥Space`, type "how do I change my wallpaper?". Arrows and numbered badges appear; click step 1. | "For how-to questions it teaches instead of taking over. The local 8B plans up to four steps against controls that exist on screen, and BIP draws them on the real UI." |
| 1:30 | Finder: hold `⌥Space`, "Empty the trash." Red freeze. Then "Yes, do it." BIP refuses. Cancel. | "Destructive requests freeze. The guard is host code, not a prompt, in three layers down to the native helper. And a spoken yes is not enough: high-risk actions need a one-time code, sent by Vonage Verify when online." |
| 2:00 | `⌥⌘C`, type "open Bluetooth settings". Both markers and the scoreboard appear. | "This is the Distil part. Same screen, same request, run twice: the untuned base Qwen and our Distil-trained student. Each answer is scored against the live accessibility tree." |

### 2:30–3:30 How it works and what we measured

"The model sees at most 60 controls as id, role and title, plus your request.
It returns one six-key JSON decision under a grammar, with thinking off, so it cannot ramble or invent an element.
A Qwen3.5-2B stays warm for actions; a Qwen3-8B loads only for plans, Teach Mode and chat.
Around the model sit deterministic guard rails: intent, target grounding with an English to German alias table, exact answers for math and time, and a clarifying question when a request is vague.

We tested it the way a user would, on a real Mac with a German system UI.
70 of 70 end-to-end demo scenarios pass in English and German, up from 53 before our QA pass, with a 238 millisecond median.
The offline-continuity group passes 5 of 5 with Wi-Fi off.

On the locked held-out set, 100 screens with 25 destructive and prompt-injection traps, the Distil-trained 2B gets the exact action and target 98 percent of the time against 57 percent for the base model, catches 25 of 25 traps with zero false freezes, and returns valid JSON every time. A second, independent Distil run on a Windows RTX 4060 reproduced it: 62 to 98 percent."

### 3:30–4:15 Useful every day, and honest about the network

"BIP remembers what it did in ClickHouse chDB, inside the engine: ask how much time it saved you today and the answer is a SQL query, not a guess.
Every action row records the bytes sent to the cloud, and offline that number is zero.
When you want the internet, it is opt-in and labelled: Tavily finds sources, Gemini writes a two-sentence answer from them, and the answer says so, with the byte count.
Voice is Gradium Phonon on-device, the repo is set up for Aikido scanning with secret and dependency checks on every push, and the whole thing is MIT on GitHub."

### 4:15–4:45 Why it is fun

"And it has a personality.
BIP lives in the notch, its eyes follow your voice, and in Spicy mode it roasts your forty open tabs.
The moment a safety flow starts, the jokes stop."

Driver: hold `⌥Space`, "Roast my desktop" (only if time allows; a roast takes 1.4 to 2.6 s).

### 4:45–5:00 Close

"BIP: offline by default, safe by design, measured, and trained with Distil Labs.
The code, the eval and the demo-readiness report are at github.com/Bip-Hack/bib.
Thank you."

## Likely questions

| Question | Answer |
|---|---|
| Which model is Distil-trained? | The fast-tier student from the README Results table. The 8B planner is an untuned Qwen3-8B. |
| What if an app has no accessibility tree? | Canvas apps, games and remote desktops expose one opaque element, so BIP can highlight, use hotkeys or explain, but it does not guess clicks. |
| Why does Teach Mode take seconds? | The 8B prefills the screen and thinks before planning; plans take several seconds on an M1 Max. Single actions stay under a second. |
| Does anything leave the Mac? | Not by default. Online Research, Cloud Brain, SMS 2FA, online voice and cloud sync are opt-in, a kill switch blocks them, and every byte is logged in chDB. |
| How do you stop prompt injection? | The model only proposes; host code checks the request, the target label, keys and text before any Accessibility call, and the native helper refuses destructive actions without a confirmation flag. The held-out set contains injection traps. |
| Does it work on other languages? | The demo-readiness run used a German macOS UI from English requests, using the alias table; replies follow the user's language. |
