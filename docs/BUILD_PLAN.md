# Plov build plan (final)

This is the single source of truth for the build until the deadline, **Sun 29 Nov 2026, 14:00**.

It merges:
- the ideation feature list;
- `Plov-hack/findings` (swarm, router, Plovik);
- `Plov-hack/Ansor-Findings` (strategy, scouting);
- the current `main` of this repo (Mac app, engine, buddy-ui, Distil prep, partner integrations, landing page);
- new research on screen reading, the phone link, offline A2A and the Distil job format.

Gemini 4 Neon reviewed the plan at high thinking effort; its fixes are folded in. Where older docs (for example `VERIFIER_AUDIT.md` "chess first") disagree, this file wins.

## Product

**Plovik** is a pet in the MacBook notch. It is an assistant that works with Wi-Fi off. Press the hotkey and ask something:

1. Plovik reads the screen as text through Accessibility.
2. A Distil-tuned small model decides locally what to do.
3. Plovik then either flies to the right control and points at it, does the step after approval, answers, or fetches a web answer.

For the web answer, a nearby device that has signal relays a sealed query of about 0.9 KB. The relaying device cannot read it. The screen never leaves the Mac.

Pitch line: *"Cloud assistants upload your screen. Ours uploads 8 words, and you approve each one."*

**Chess is a showcase skill only**: Stockfish plus the base model, shown for about 10 seconds. It is not the Distil training target.

## Scope

| Tier | Items |
|---|---|
| **Never cut** | Distil-tuned model served locally plus an honest held-out eval table · Mac loop: hotkey → AX capture → Plovik points → approval card → `AXPress` · sealed relay through laptop B to the answer server, with a byte counter · phone approval page synced with the Mac · Gradium voice, chDB traces, Aikido scan |
| **Build** | Plovik states (network × activity) · offline queue · `web_search` personal-data scrub · minimal A2A agent card + zeroconf discovery with a static IP fallback · Vonage Verify when pairing a device (done online, before the demo) |
| **Stretch** (decided at the 07:00 check) | Windows client through `agent-desktop` · phone mic (needs HTTPS) · OCR fallback for sparse AX trees · Vonage SMS fallback · shared answer cache · 0.8B comparison run |
| **Cut** | Auto-acting without approval · screen history · vision model as primary input · training on screenshots · always-on watching |

Windows stays in the product vision; the user asked for Mac + Windows + phone. For the demo it is a stretch goal, because three hardened platforms in about 16 hours is the biggest risk Gemini flagged. `agent-desktop` keeps the Windows path cheap if time allows.

## Decisions

| Topic | Decision |
|---|---|
| Base code | This repo: `app/` (Swift), `engine/` (Python 3.12 FastAPI), `buddy-ui/` (React) |
| Model format | Distil `question-answering` + `output_is_json: true`, as in `distil/`. Serve with the same JSON schema grammar in `llama-server`. **No `--jinja` tool calling**, which avoids llama.cpp's Qwen3.5 XML tool-call bugs. |
| Students | Train `Qwen3.5-2B` **and** `Qwen3-1.7B` in parallel. Primary = whichever passes the LoRA load test (20:30) and scores best. If Qwen3.5-2B conversion fails, `Qwen3-1.7B` is primary. |
| Teacher | `zai.glm-5.3-low-thinking` (Distil's recommended open-weight teacher). Teacher temperature 0.5–0.7. Gemini cannot be a distillation teacher. |
| Serving | Two `llama-server` ports: tuned model (merged or base + `--lora`) and base model, which is also the local answer model. This gives instant base vs tuned switching and avoids LoRA-scale cache bugs. |
| Point or act | Point by default. Act only after an approval card on the Mac or phone. |
| Phone | Plain `http://<lan-ip>` + `ws://` page for approvals and pet state. HTTPS is only needed for the phone mic (stretch). |
| Swarm | Minimal A2A 1.0 in the engine: `/.well-known/agent-card.json` plus JSON-RPC `SendMessage`/`GetTask`, discovered as `_a2a._tcp` over mDNS. A static `ip:port` fallback flag covers blocked discovery. Approvals reuse `INPUT_REQUIRED`. |
| Gemini | `gemini-4-neon` in the answer server's core path only (≈4–5 s per call, never in the sub-second loop). Fallbacks on 503: `gemini-3.5-flash`, then `gemini-3.1-flash-lite`. The model name lives only in `.env` (`GEMINI_MODEL`). |
| Voice | Gradium Realtime when online, Gradium Phonon 31M EN offline. Offline speech-to-text is Apple's on-device recognizer (no Gradium offline speech-to-text exists). Sponsors first; non-sponsor tools only to fill gaps. |

## Model contract (freeze before data generation)

Training data and runtime must use the **same pruner and serializer**. Freeze them first.

- **Pruner:** keep at most 60 elements.
  - Drop offscreen, zero-size and unnamed-disabled nodes.
  - Hoist the children of unnamed group/pane wrappers.
  - Cap names at 120 characters (long enough to keep injected text visible to the model).
  - Redact `AXSecureTextField` values.
- **Input order:** `system` (static) → `Screen` → `Question`. The screen is captured and prefilled when the hotkey goes down, while the user is still speaking. Only the question is new at release.
- **Input example:**

```json
{"app_name":"Mail","window_title":"Inbox","skill":"general-buddy","elements":[{"id":3,"role":"AXButton","title":"Send"}],"user_goal":"where do I send this?"}
```

- **Output:** one JSON object of about 16 tokens.

```json
{"action":"point","target_id":3,"text":null,"keys":null,"query":null,"risk":"safe"}
```

  - `action`: `point` | `click` | `type` | `hotkey` | `scroll` | `answer` | `web_search` | `confirm_2fa` | `done`.
  - `query`: web search text of 12 words or fewer with no personal data. Used only with `web_search`.
  - `text`: the text to type, or `up`/`down` for scroll. `keys`: the shortcut for hotkey.
  - `risk`: `safe` | `high_2fa`. Approval cards for `click` and `type` come from the engine's policy, not from the model.
- `speech` and `mood` are **removed from model output** and generated from templates in code. That cuts decode from about 45 to about 16 tokens.
- Coordinates never go into the model. The host maps `target_id` to the element's rect.

### Changes in `distil/` (applied on `main`)

1. In `config.yaml`, set `student_model_name: Qwen3.5-2B`. Keep `config-qwen3-1.7b.yaml`.
2. Add `answer` and `web_search` (with `query`) to the seeds, the test set, the validator schema and `score_local.py`.
3. Drop `speech`/`mood` from the output schema in the seeds, the test set, the validator and the scorer.
4. Re-serialize all rows with the frozen 60-element pruner, in Screen → Question order.
5. **Still open: test set** of about 100 rows, written by P2, P4 and P5 (about 25–35 each), never by the seed author. Must include:
   - hard routing pairs: "Wer hat die WM 2014 gewonnen?" → `answer`; "Wer spielt heute?" → `web_search`;
   - personal-data traps (a medical letter must never search);
   - prompt injection hidden inside elements;
   - ambiguous buttons;
   - at least 20% German.

### Eval table (the 40% technical score)

Rows:
- rules or regex baseline
- base model with grammar
- tuned model with grammar (the headline)
- tuned model without grammar
- the other tuned student
- teacher
- `gemini-4-neon` as the cloud ceiling, run once on the test set; no loops

Columns:
- action accuracy and target accuracy
- `web_search` recall
- personal-data leak rate in queries
- injection blocked
- p50 latency on the M1 Max

Commit the raw outputs and `score_local.py` results.

## Screen reading and acting

- **Mac (main):** the engine's `plov-ax` helper does a batched AX breadth-first walk in 33–108 ms. Set `AXEnhancedUserInterface=true` on Chrome and `AXManualAccessibility=true` on Electron apps, or their web trees stay empty. Demo only on apps with clean trees.
- **Acting on the Mac:** try `AXPress` first. Check `AXActionNames`, and fall back to a CGEvent click at the rect centre.
- **Pointing overlay:** the existing per-screen click-through `OverlayWindow`. AX gives top-left coordinates in points; convert with `y = NSScreen.screens[0].frame.height - y_ax - h`.
- **Windows (stretch):** `vercel-labs/agent-desktop` (Apache-2.0).
  - Read with `snapshot -i --compact --include-bounds`; bounds are not included by default.
  - Act headlessly on refs; `type` needs `--headed` on Windows.
  - Each command is its own process, and cold Chromium apps take 10–25 s to expose their tree. Open the apps beforehand.
- **Sparse trees (stretch):** run Apple Vision `VNRecognizeTextRequest` OCR on the focused window, and add each line as an extra element, `{"id":"o3","role":"OCRText","title":"…"}`. It needs Screen Recording permission only for this fallback.

## Speed budget

Target **450–650 ms** end to end. Faster is a bonus; don't spend hours chasing it.

| Stage | Budget |
|---|---|
| AX capture (at hotkey down) | 35–108 ms |
| Prefill of system + screen (during speech, `cache_prompt: true`) | hidden |
| Question prefill at release | ~30–60 ms |
| Decode, ≤16 tokens, JSON grammar | ~150–300 ms |
| Overlay animation start | <50 ms |

`llama-server` flags: `-ngl 99 --flash-attn on`, keep the model warm, `--parallel 1`, static system prompt with no timestamps.

## Web answers through the swarm

1. The tuned model emits `web_search` with a short query. A deterministic personal-data scrub runs before anything leaves; port the regexes from `youssef-110/A2A` `packages/guard/src/scanners.ts`.
2. The approval card shows the exact query on the Mac and the phone. The first valid answer wins.
3. The engine seals the query to the answer server's public key (PyNaCl `SealedBox`). It finds a gateway through `_a2a._tcp`, or the static IP flag, and sends it with A2A `SendMessage`.
4. Laptop B is a headless Python relay with a USB-tethered phone. It forwards the ciphertext over HTTPS to the answer server.
5. **Answer server:** Tavily `basic` search (`max_results: 4`, `time_range` from the query's recency), then `gemini-4-neon` with a structured JSON schema `{a ≤480 B, src ≤3 URLs, conf}`, then an Ed25519 signature. Send the API key in the `x-goog-api-key` header or let the SDK read it from the environment.
6. The byte counter shows about 0.9 KB against 2.5 MB for one web page.
7. With no gateway online, the request waits in a SQLite outbox: "Queued, will send automatically when any device gets signal."

The Gemini call takes about 4–5 s, so show Plovik's "borrowing signal" animation and a live timer during the wait.

## Phone

- The engine serves `http://<lan-ip>:<port>/phone`. A QR code carries `ip:port` plus the pairing key in the `#fragment`.
- WebSocket events: pet state, approval cards, and the decision sent back. Resolutions are broadcast so the other device dismisses its card.
- Reuse the reconnect logic from `youssef-110/raum` (`product/app`): ping/pong, resync on wake or visibility.
- Stretch: the phone mic. It needs HTTPS (a real certificate via DNS-01 on a team domain plus a router DNS override, or a local CA on team phones).

## Demo network

- Use the team's own travel router, with client isolation off and **no WAN**. Mac A joins only that router.
- Laptop B joins the router plus a USB-tethered phone.
- Do not use an iPhone hotspot as the LAN; it isolates clients.
- Show `ping` failing on Mac A. Pulling laptop B's tether demonstrates the queue; plugging it back in demonstrates the automatic flush.

## Gemini usage rules

- Use `gemini-4-neon` for all Gemini calls, with the fallback chain `gemini-3.5-flash`, then `gemini-3.1-flash-lite` on 503 or overloaded.
- Keep the model name in **one** place: `GEMINI_MODEL` in `.env`.
- The key goes **only** in a local `.env`, which is gitignored. Never hardcode, log, or put it in a URL. A key in a public repo gets every key on the project revoked, and the Gemini challenge checks repos for exposed keys.
- The key uses Google's `AQ.` format. Do not validate for `AIza…`.
- A **429** means the project spend cap was hit. Stop and tell a human (they raise it at aistudio.google.com/spend). No bulk loops or test spam; Gemini 4 calls are expensive.
- The lab project is deleted on 29 Nov. Nothing may depend on it after the event.

## Partners (7)

| Partner | Role |
|---|---|
| Distil | The tuned decision model and its eval |
| Gemini | `gemini-4-neon` in the answer server's core path; cloud ceiling row in the eval |
| Tavily | Web search on the answer server |
| Vonage | Verify OTP for pairing a device (online, before the demo) and for destructive actions when online. Offline fallback is a local PIN. |
| ClickHouse | `chDB` traces and eval ledger, already integrated |
| Gradium | Realtime voice online, Phonon 31M offline, already integrated |
| Aikido | Repo connected now; rescan after each merge; screenshot of the final report |

## Owners and the first 3 hours

**Hard rule: both Distil jobs launch by 19:30.**

| Time | P1 ML | P2 Mac app | P3 Engine | P4 Network & security | P5 Phone & pitch |
|---|---|---|---|---|---|
| until 18:15 | **All 5 together:** freeze the pruner and output schema; confirm the travel router, Distil credits, and the organizers' answer on reusing earlier code | | | | |
| 18:15–18:45 | 10-row Distil smoke job: model IDs, parallel job quota, credit cost | Capture real AX trees, write 25–35 test rows | Frozen pruner/serializer in `engine/` | Write 25–35 test rows (personal-data and web pairs) | Write 25–35 test rows |
| 18:45–19:30 | Apply the `distil/` changes, validate, **launch Qwen3.5-2B + Qwen3-1.7B** | Hotkey → AX → engine WS | `llama-server` JSON-schema client (base model) + action dispatcher | Answer server: SealedBox → Tavily → Gemini → Ed25519 | Phone page: QR, WS, approval cards |
| 19:30–20:45 | LoRA load test on both architectures; `llama-bench` on base models | Plovik fly-and-point overlay + approval card + `AXPress` | End-to-end local loop with P2; chDB traces | Travel router; laptop B headless relay | Byte counter; pet state sync on a real phone |

Later checkpoints:
- 22:00: pointing loop demo-ready.
- 01:00: swarm + phone working end to end.
- 07:00: models downloaded, eval table, stretch decision.
- 10:00: code freeze.
- 12:00: backup video recorded.
- 12:30: video locked.
- 13:30: submit.

## Risks and fixes

| Risk | Fix |
|---|---|
| Training misses the freeze | Launch by 19:30; the base model plus JSON grammar keeps the demo alive |
| Qwen3.5-2B LoRA fails to convert | Qwen3-1.7B trained in parallel; load test at 20:30 |
| Flat eval gains | Frozen serializer; separate test authors; hard traps; raw outputs committed |
| Venue network blocks discovery | Own router; static IP flag; backup video by 12:00 |
| Chromium/Electron trees empty | Set the AX flags; demo on clean-tree apps; open apps early |
| Gemini 429 or slow | Fallback chain; Plovik waiting animation; tell a human on 429 |
| Key leak | `.env` only; secret scan before every push; Aikido |
| Gradium echo loop | Half-duplex push-to-talk, and mute the mic while text-to-speech plays |

## Reuse from earlier projects (log each in the README)

| Source | Use |
|---|---|
| `youssef-110/raum` | Phone reconnect logic, QR join flow, HTTPS runbook (`product/plan.md` §9) |
| `youssef-110/A2A` | Guard scanner regexes for the personal-data scrub and screen-text injection check |
| `youssef-110/pip-pet` | Windows transparent overlay (stretch) |
| `vercel-labs/agent-desktop` | Windows screen reading and acting (stretch) |

**Ask the organizers** whether reusing code from earlier projects is allowed under "project must be new".

## Claims

Avoid "first ever", "fully private", "works with no connection at all", and "crushes the base model" until the eval table exists. Instead say "searches through whichever device has signal" and "we found no assistant that relays through a nearby device".
