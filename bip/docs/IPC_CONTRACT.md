# Bip — Frozen Core <-> UI IPC Contract (v1)

**Transport:** Newline-delimited JSON (NDJSON) over Unix domain socket:
`~/Library/Caches/Bip/ui.sock` (directory `0o700`, socket `0o600`, `<0.2 ms`, zero TCP ports).

## Non-Negotiable UI Window Requirement
The HUD overlay MUST use `NSPanel` with `styleMask: [.borderless, .nonactivatingPanel]`, `becomesKeyOnlyIfNeeded = true`, `canBecomeMain = false`, `LSUIElement = YES`, and `orderFrontRegardless()` — never `NSApp.activate()`. Otherwise the HUD steals focus and breaks front-window Accessibility capture.

## Core → UI Events

```json
{"type":"status","state":"idle|wake_armed|listening|prefilling|thinking|acting|speaking|confirm|error","offline":true,"wake_word_enabled":true,"audio_rms":0.38}
{"type":"transcript","turn_id":"t_42","text":"turn on dark mode and set volume to 25","is_final":true,"stt_ms":192}
{"type":"tool_event","turn_id":"t_42","step":1,"tool":"click","args":{"ref":"e14"},"target_rect":{"x":412,"y":188,"w":96,"h":32},"status":"running|ok|denied|error","ms":28,"detail":"Send"}
{"type":"latency","turn_id":"t_42","model":"distil-qwen35-2b-q4","offline":true,"ax_ms":22,"prefill_hidden_ms":138,"stt_ms":192,"llm_ms":178,"exec_ms":28,"tts_ttfb_ms":6,"total_post_release_ms":404}
{"type":"confirm_request","action_id":"act_9f1a","turn_id":"t_42","risk":"DESTRUCTIVE","tool":"click","target_rect":{"x":412,"y":188,"w":96,"h":32},"summary":"Click 'Send' in Slack (#hackathon)","expires_ms":15000}
{"type":"security_alert","turn_id":"t_42","rule":"ax_prompt_injection","summary":"Quarantined untrusted instruction in node e18","blocked":true}
{"type":"timer_update","timer_id":"tm_1","label":"Demo","remaining_sec":300,"state":"running|done|cancelled"}
{"type":"answer_card","turn_id":"t_42","source":"tavily|tavily_cache|gemini|local","text":"...","cached_age_sec":0,"citations":[{"title":"...","url":"https://...","favicon":"https://..."}]}
{"type":"telemetry_snapshot","summary":[],"security_events":[]}
```

## UI → Core Commands

```json
{"type":"ptt_down","front_app":"Slack","window_id":1042}
{"type":"ptt_up"}
{"type":"text_command","text":"turn on dark mode"}
{"type":"confirm_reply","action_id":"act_9f1a","approved":true}
{"type":"toggle_wake_word","enabled":false}
{"type":"network_state","offline":true}
{"type":"cancel_turn"}
{"type":"query_telemetry","query_id":"overview|security|per_app"}
```
