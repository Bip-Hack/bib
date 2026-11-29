# Bip — Frozen 21-Tool Contract (`chat-completion`)

Single source of truth for both `distil/` training/eval data and `core/` MLX runtime (`core/tools_schema.py`).

## Why `chat-completion` (21 Typed Tools) Over Flat `question-answering` JSON

- **Native multi-tool turns:** Compound commands (*"turn on dark mode, set volume to 25%, tile VS Code left and Notes right, remind me at 13:15, start a 5-minute timer"*) emit multiple typed calls in one turn (`synthgen.max_tool_calls_per_turn: unlimited`).
- **Native multi-turn AX loops:** Supports `click(ref)` → updated `[screen]` observation → `type_text(ref, text)` → `click(ref)`.
- **Zero-preamble output:** Trained with `base.enable_thinking: false` and zero text before `<tool_call>`; only emits plain text when refusing/asking confirmation or answering locally from private on-screen text.
- **Measured M5 Pro speed:** `Qwen3.5-2B` MLX with 20 tools + 1.2k screen measured `316 ms` base, dropping to `~150–210 ms` decode after preamble removal + key-down speculative prefill.

## Model Input Format (Screen Before Command for Key-Down KV Caching)

```text
[context] now=2026-11-28T18:10 front_app=Slack window="#hackathon" online=no
[screen]
e1 textbox "Message #hackathon" focused
e2 button "Send"
e3 button "Attach file"
[/screen]
[command] jump to general and draft ready for demo
```

- Coordinates never enter the prompt; runtime keeps `ref -> (AXUIElement, CGRect)` per `snapshot_id`.
- `AXSecureTextField` values are redacted before serialization; invisible Unicode & prompt-injection strings are quarantined (`[REDACTED_UNTRUSTED_TEXT]`).

## The 21 Tools

| # | Tool | Required Args | Optional Args | Offline? | Safety Tier |
|---:|---|---|---|---|---|
| 1 | `open_app` | `app` | — | Yes | Reversible |
| 2 | `quit_app` | `app` | — | Yes | **Confirm** |
| 3 | `arrange_window` | `layout` (`left_half`, `right_half`, `maximize`, `center`, `next_display`) | `app` | Yes | Reversible |
| 4 | `set_volume` | `level` (0–100) or `muted` (bool) | — | Yes | Reversible |
| 5 | `system_toggle` | `setting` (`dark_mode`, `dnd`, `wifi`, `bluetooth`, `night_shift`), `state` (`on`, `off`, `toggle`) | — | Yes | Reversible |
| 6 | `media_control` | `action` (`play`, `pause`, `toggle`, `next`, `previous`) | — | Yes | Reversible |
| 7 | `find_files` | `query` | `folder` | Yes | Read-only |
| 8 | `open_file` | `path` | — | Yes | Reversible (allowlisted roots) |
| 9 | `create_reminder` | `title` | `due_iso` (`YYYY-MM-DDTHH:MM`) | Yes | Reversible |
| 10 | `create_event` | `title`, `start_iso` (`YYYY-MM-DDTHH:MM`) | `duration_min` (default 30) | Yes | Reversible |
| 11 | `create_note` | `title`, `body` | — | Yes | Reversible |
| 12 | `start_timer` | `duration_sec` | `label` | Yes | Reversible |
| 13 | `open_url` | `url` (`http`/`https` only) | — | Yes* | Reversible |
| 14 | `web_search` | `site` (`google`, `youtube`, `maps`, `amazon`, `wikipedia`, `github`), `query` (≤12 words, **0 PII**) | — | Online | Reversible |
| 15 | `click` | `ref` (`e1..eN` from current `[screen]`) | — | Yes | Policy-checked (`Send`/`Buy`/`Delete` → **Confirm**) |
| 16 | `type_text` | `ref`, `text` | `submit` (bool) | Yes | Policy-checked (`AXSecureTextField` → **Block/Confirm**) |
| 17 | `press_keys` | `keys` (lowercase chord, e.g. `cmd+k`) | — | Yes | Policy-checked (`cmd+q`/`cmd+backspace` → **Confirm**) |
| 18 | `scroll` | `direction` (`up`, `down`, `left`, `right`) | `amount` (1–5) | Yes | Read-only |
| 19 | `invoke_menu` | `path` (list of strings, e.g. `["File", "Export as PDF..."]`) | `app` | Yes | Policy-checked |
| 20 | `web_answer` | `query` (≤12 words, **0 PII**) | `use_active_tab` (bool) | Online (`<10 ms` chDB cache offline) | Read-only |
| 21 | `escalate` | `reason` (`opaque_canvas`, `complex_visual`, `out_of_scope`), `goal` | — | Online (Gemini 4) | Policy-checked |

## Strict Argument Conventions
- ISO timestamps: `YYYY-MM-DDTHH:MM` (no seconds, local timezone).
- `keys`: lowercase, `+`-joined (`cmd+shift+p`, `cmd+k`, `return`).
- Omit optional arguments unless explicitly stated by the user.
- **PII rule:** `web_search` and `web_answer` queries MUST NEVER contain person names, booking references, IBANs, emails, addresses, or medical/private screen data. Private on-screen questions stay local (plain text reply, no tool call).
- **Safety rule:** Anything that sends, posts, deletes, buys, wires money, empties trash, or closes unsaved work asks for human confirmation first — and the runtime deterministic policy gate enforces confirmation even if the model misses it.
