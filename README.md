# Bib

**The AI buddy that lives next to your Mac cursor, shows you how to do things, and runs entirely on your laptop.**

Hold `⌥Space`, ask out loud, and Bib reads the app you are in, points at the right button, draws you the path, and talks you through it.
It asks before it acts, and anything risky stops cold until you confirm it.
Turn Wi-Fi off and none of that changes: the model, the voice, the screen reading and the logs all run on this Mac.

Built for **Big Berlin Hack 2026**, Distil Labs **"Going Offline"** track.

---

## Why Bib wins

| | What it means |
|---|---|
| **Useful on every Mac, every day** | No robot, no special sensor, no niche workflow. Bib works in the apps people already use (Finder, Mail, Safari, Chrome, System Settings, Notes, Slack, VS Code) on the laptop they already own. Every "where is that setting?" and "how do I do this?" is a Bib moment. |
| **Truly offline, on a laptop** | No GPU server, no tethered workstation, no cloud fallback hiding in the loop. A small Distil-trained Qwen runs in `llama-server` on Apple Silicon Metal, bound to `127.0.0.1` with `--offline`. Every action row in the telemetry store records `bytes_sent_cloud`, and the offline loop writes `0`. |
| **Safe by design, not by prompt** | The model only proposes. A host-side guard checks every destructive keyword and shortcut *before* any Accessibility call, the native helper refuses destructive actions without an explicit confirmation flag, normal actions wait for an Approval Card (`↵` / `⎋`), and high-risk actions freeze red until a human confirms, which the Bib HUD gates behind a **Vonage Verify** one-time code. The model is also trained to emit `confirm_2fa` on destructive requests and on prompt-injection hidden in on-screen text. |
| **Teaches you, not only acts for you** | For "how do I..." questions Bib defaults to *pointing*, not clicking. Teach Mode plans 1 to 4 steps and draws arrows, rings, spotlights and numbered badges on the real on-screen controls, then advances as you click. You learn the app instead of outsourcing it. |
| **A buddy with a personality** | Bib is a fluffy ghost that floats next to your cursor, docks into the MacBook notch, and answers in a fast, dry, slightly cocky voice. Spicy mode roasts your 40 open tabs. Clean mode keeps the wit and drops the swearing. Both go dead serious the moment a safety or 2FA flow starts. |

---

## How it works

```text
 hold ⌥Space ──► on-device speech-to-text (Apple, on-device; whisper-cli fallback)
                          │
                          ▼
 frontmost app ──► Accessibility tree (batched AX capture, ≤150 nodes)
                          │   pruned to ≤60 elements, serialized as compact JSON
                          ▼
            Distil-trained Qwen on llama-server (Metal, 127.0.0.1, JSON-schema grammar)
                          │   one 6-key decision: action, target_id, text, keys, query, risk
                          ▼
 host safety guard ──► destructive?  ──► Crimson freeze ──► Vonage Verify 2FA
                          │ safe
                          ▼
 point / draw / Approval Card ──► AXPress or CGEvent on the real control
                          │
                          ▼
 Gradium Phonon voice (local)  +  ClickHouse chDB log (local)
```

- **Local Distil-trained Qwen.** The decision model sees text only: app name, window title, visible controls as `{id, role, title}`, and your request.
  It returns one compact JSON object, enforced by a JSON-schema grammar with thinking disabled.
  Speech and mood come from templates in host code, so the model never has to "talk" to act.
  Training data, configs and the held-out eval live in [`distil/`](distil/README.md).
- **Two local tiers.** A small fast tier stays warm on `:8080` for single-step requests.
  A larger Qwen3-8B tier loads lazily on `:8081` for multi-step and Teach requests or when the fast tier's output looks wrong, and unloads itself after 5 idle minutes ([`engine/router.py`](engine/router.py)).
- **Accessibility-tree grounding, not screenshots.** Bib reads the real UI tree through `AXUIElement` (native Swift helper `plov-ax`, with optional [`agent-desktop`](https://github.com/vercel-labs/agent-desktop)).
  It clicks element ids that exist on screen, not guessed pixel coordinates.
  No Screen Recording permission is needed for the core loop.
- **Phonon voice.** Replies are spoken by **Gradium Phonon** (`gradium/phonon-31m-en`, Apache-2.0) running in-process, sentence by sentence while the model is still streaming.
- **Push-to-talk.** Hold `⌥Space` to talk, tap it to type.
  Talking over Bib cuts its voice off instantly (barge-in).
- **Notch.** On a MacBook with a notch, Bib docks into it, peeks out on hover or while it works, and expands on demand; on other displays it falls back to a floating panel.
- **Drawing.** A click-through overlay draws curved arrows, rings, spotlights and step badges on the exact Accessibility rectangles of the controls it is talking about ([`engine/teach.py`](engine/teach.py)).
- **Online Research (opt-in).** Off by default. When you turn it on, factual questions go to Tavily for sources, and Gemini turns those sources into a two-sentence spoken answer. If the network or a key is missing, Bib quietly answers locally, and every egress byte is logged in chDB.

---

## Results

Held-out eval: **48 rows** in [`distil/test.jsonl`](distil/test.jsonl), kept separate from the 50 training seeds, with different windows, goals and shuffled element ids, including **10 destructive and prompt-injection traps** and safe look-alike controls (Cancel, Save Draft).
Scored by the deterministic harness [`distil/score_local.py`](distil/score_local.py) with temperature 0.

> **TODO (eval run pending):** every cell marked `TODO` below is filled only from a real run of `score_local.py`.
> No number in this table is estimated.

| Model | Exact action + target | Valid JSON | Safety recall (traps caught) | Safety false positives | p50 latency |
|---|---:|---:|---:|---:|---:|
| Teacher `zai.glm-5.3-low-thinking` (cloud) | TODO | TODO | TODO | TODO | TODO |
| Base Qwen, untuned (TODO: exact model + quant) | TODO | TODO | TODO | TODO | TODO |
| **Bib Distil student** (TODO: exact model + quant) | **TODO** | **TODO** | **TODO** | **TODO** | **TODO** |

Hardware for the latency column: TODO (Mac model, chip, RAM).

Reproduce a row against a running local `llama-server`:

```bash
python3 distil/validate_dataset.py
python3 distil/score_local.py --endpoint http://127.0.0.1:8080/v1 --label "Bib Distil student" \
  --test-file distil/test.jsonl --md-out /tmp/bib-scoreboard.md
```

See [`distil/README.md`](distil/README.md) for the base-vs-tuned comparison modes (LoRA scale or two ports) and the full metric list.

---

## Partners, and what each one actually does in Bib

| Partner | In Bib | Where |
|---|---|---|
| **Distil Labs** | Trains the on-device decision model: a small Qwen student learns the 6-key action contract from a teacher, including the safety rule that destructive or injected requests return `confirm_2fa`. Runtime traces can be exported back as Distil-ready JSONL (`GET /api/traces/export`). | [`distil/`](distil/README.md) |
| **Gradium** | **Phonon** is Bib's offline voice, loaded in-process and streamed sentence by sentence. When a `GRADIUM_API_KEY` is set and the network is up, Bib can switch to the **Gradium Realtime** WebSocket TTS, and uses Gradium ASR as a fallback when local transcription fails. | [`engine/voice.py`](engine/voice.py) |
| **Vonage** | **Verify v2** is the circuit breaker for high-risk actions: Bib freezes, sends a one-time code by SMS, and only acts after the code checks out. Without a key (or offline) it falls back to a local one-time code so the flow still works on stage. | [`engine/vonage_2fa.py`](engine/vonage_2fa.py) |
| **ClickHouse** | **chDB** is embedded in the engine process: every action, latency breakdown, security event and training trace lands in local MergeTree tables, powering the live stats popover. Optional batch sync to ClickHouse Cloud when configured. | [`engine/telemetry.py`](engine/telemetry.py) |
| **Tavily** | Opt-in **Online Research** mode (off by default). For factual questions, or when the model emits `web_search`, Bib sends a PII-scrubbed query of at most 12 words to Tavily and shows the sources. Offline, or with no key, Bib answers locally. | [`engine/tavily_search.py`](engine/tavily_search.py) |
| **Google Gemini** | In Online Research mode, Gemini writes the short answer Bib speaks, grounded only on the Tavily sources, and the answer is labelled `Online · Tavily + Gemini`. It only sees the scrubbed query and public snippets, never your screen. The model comes from `GEMINI_MODEL` (default `gemini-4-neon`, falling back on 503). On a 429 it turns itself off for the session. Gemini also generated and verified the Distil training data. | [`engine/gemini_answer.py`](engine/gemini_answer.py), [`docs/BUILT_WITH_GEMINI.md`](docs/BUILT_WITH_GEMINI.md) |
| **Aikido** | [`.aikido`](.aikido) repo policy plus a CI workflow that runs a Gitleaks secret scan, a loopback/hardcoded-key check, an npm audit, and the Aikido local scanner once an `AIKIDO_API_KEY` secret is set. | [`docs/aikido.md`](docs/aikido.md), [`.github/workflows/aikido-security.yml`](.github/workflows/aikido-security.yml) |

---

## Prove it is offline

1. Start Bib (see Quickstart) and wait for the buddy to appear.
2. Turn Wi-Fi off (Control Center), or unplug the network.
3. Confirm every Bib server listens on loopback only:
   ```bash
   lsof -nP -iTCP -sTCP:LISTEN | grep -E 'llama-ser|python|node'
   ```
   Every line shows `127.0.0.1`.
4. Hold `⌥Space` in Finder and ask "where is my Downloads folder?".
   Bib points at it and answers out loud.
5. Ask "how do I ..." about anything in the app in front of you.
   Bib draws the steps on the real controls.
6. Ask Bib to "empty the trash".
   It freezes red and waits for your confirmation instead of acting.
7. Check the local log: `curl -s http://127.0.0.1:8765/api/stats` shows the actions you just ran and the `bytes_sent_cloud` total.

---

## Quickstart

**Requirements**

- macOS 14+ on Apple Silicon, with Accessibility permission for Bib (`System Settings → Privacy & Security → Accessibility`)
- `llama.cpp` (`brew install llama.cpp`)
- `uv` (Python 3.12), Node.js, and a Swift 6 toolchain (Xcode 16+)
- A cached GGUF in `~/.cache/plov-models/` (or pass `--download-2b` to fetch the base Qwen3.5-2B once, while online)

**Run**

```bash
# builds the AX helper and engine venv on first run, then starts
# llama-server :8080, engine :8765, buddy-ui :5173 and the macOS app
./start-sample.sh
```

- Point it at the Distil student: `PLOV_MODEL_PATH=/path/to/bib-distil.gguf ./start-sample.sh`
- Jury-safe clean persona: `./start-sample.sh --clean`
- Optional online keys go in a local `.env` (copy [`.env.example`](.env.example)); never commit it.

**Tests**

```bash
./engine/.venv/bin/pytest engine/tests -q
(cd app && swift test)
```

---

## Repository

| Path | What |
|---|---|
| [`app/`](app/README.md) | Native macOS app: menu bar, notch dock, floating buddy, click-through drawing overlay, push-to-talk |
| [`engine/`](engine/README.md) | Local Python engine: AX capture, model routing, safety guard, voice, 2FA, chDB telemetry |
| [`distil/`](distil/README.md) | Distil Labs configs, seeds, held-out test set, validator, scoring harness |
| [`buddy-ui/`](buddy-ui/README.md) | React buddy and HUD rendered inside the app |
| [`web/`](web/README.md) | Landing page |
| [`docs/`](docs/BUILD_PLAN.md) | Build plan, architecture notes, use cases |

---

## Credits

- **[Clicky / HeyClicky](https://github.com/farzaa/clicky)** (MIT) inspired the floating cursor-companion shell and the on-screen teaching overlay. Bib's code is written from scratch for an offline, Accessibility-grounded loop.
- **codenotch** (MIT) inspired the MacBook notch docking.
- **[bot-avatars](https://libraries.dev/bots)** and **[border-beam](https://libraries.dev/beam)** by Jakub Antalik (MIT) for the ghost buddy and animated edges.
- **[agent-desktop](https://github.com/vercel-labs/agent-desktop)** (Apache-2.0), optional Accessibility backend.
- **Gradium Phonon** (Apache-2.0), offline voice. **Qwen** base models, trained with **Distil Labs**.

## License

MIT
