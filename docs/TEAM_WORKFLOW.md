# Plov — Open Team Workflow & Plugin Architecture

Plov is built as a **wide-open, modular macOS Desktop-first playground** so all **5 team members + their coding agents** can build any creative skill, UI polish, partner integration, or demo feature in parallel without stepping on each other's toes.

> **Current Stage:** Local interactive Desktop preview (no Distil training launched yet — we are validating the live offline loop, floating buddy character, and Border Beam UX first).

---

## 1. Open Architecture (Zero Bottlenecks, Zero Rigid Limits)

Every piece talks over crisp local HTTP/WebSocket contracts on `127.0.0.1`, so anyone can work independently inside their own folder or drop a new skill plugin into `skills/`:

| Folder / Surface | Tech Stack | What You Can Freely Build / Extend |
|---|---|---|
| **`skills/*.json`** | Declarative JSON skill plugins | Drop in *any* new creative buddy skill (Chess Coach, Design Mentor, Shader Director, Beat Jam, Mac Autopilot, etc.) — auto-loaded by `engine/server.py` with zero core edits! |
| **`buddy-ui/`** | React + Vite + TypeScript (`bot-avatars` + `border-beam`) | Buddy outfits, animations, speech bubbles, command bar, demo presets, `?mode=overlay` transparent view, and full browser preview (`:5173`). |
| **`app/`** | Swift Package (`Package.swift`, macOS 14+) | HeyClicky-style menu-bar `LSUIElement` app: floating transparent `WKWebView` buddy `NSPanel`, per-screen click-through `BorderBeam` + `AXFrame` highlight `OverlayWindow`, global hotkeys. |
| **`engine/`** | Python 3.12 (`uv`) + Swift `plov-ax` helper | Batched `AXUIElement` tree capture (`33–108 ms`), `CGEvent` executor with safety guard, local `llama-server` (`:8080`), WebSocket event hub (`:8765`), `chDB`, Gradium Phonon/Realtime, Vonage 2FA. |
| **`distil/`** | Distil Labs CLI + eval scripts | Datasets, synthetic generation, training sweeps, LoRA-to-GGUF conversion, and Base-vs-Distil held-out scorecards (when ready to train). |
| **`web/` & `video/`** | Landing page & 2-min demo assets | Judge-facing React `border-beam` landing page, benchmark charts, and 2-minute demo video. |

---

## 2. Running the Local Offline Preview (`start-sample.sh`)

Once the sample components are in place, launch the entire local Desktop stack with one command from the repo root:

```bash
./start-sample.sh
```

What starts locally (100% offline capable):
1. **`llama-server` (`http://127.0.0.1:8080`)** — Local Metal-accelerated Qwen GGUF with strict JSON schema output.
2. **Plov Engine (`http://127.0.0.1:8765`, `ws://127.0.0.1:8765/ws`)** — FastAPI + batched `AXUIElement` helper + `skills/*.json` plugin loader.
3. **Buddy UI (`http://127.0.0.1:5173`)** — Full browser preview with `bot-avatars` outfit customizer + `border-beam` states (and `http://127.0.0.1:5173/?mode=overlay` for the floating macOS panel).
4. **macOS Clicky Shell (`app/`)** — `./start-sample.sh` builds and opens `app/.build/Bib.app` (via `app/make-bundle.sh`) to float the transparent buddy panel + click-through Border Beam overlay right on top of macOS.

---

## 3. Adding a New Skill Plugin (30 Seconds)

Create a JSON file under `skills/<your-skill>.json` (for example `skills/chess-coach.json` or `skills/chroma-mentor.json`) with your skill's name, description, system prompt instructions, and example triggers. Restart or reload `engine/` — your skill shows up immediately without touching Swift or React core code.

---

## 4. Simple Git & Safety Rules for Everyone

- **Pull often, push small:** Branch (`feature/<name>`) or commit cleanly to `main` — keep `app/`, `buddy-ui/`, `engine/`, `skills/`, and `docs/` decoupled to avoid merge conflicts.
- **Keep `Package.swift` clean:** Prefer Swift Package Manager (`swift build && swift run`) for fast team iteration without `.xcodeproj` merge pain.
- **Never commit secrets or weights:** `.env`, `*.key`, `*.gguf`, `.venv/`, `node_modules/`, `.build/`, and `chdb_data/` are gitignored.
- **Aikido hygiene:** Bind local services strictly to `127.0.0.1` and never print tokens/keys in logs so our Aikido security scan stays at zero findings.
- **Deadlines (CET):** Code freeze **Sun 29 Nov ~11:30** · Target submission **13:30** · Hard deadline **14:00**.
