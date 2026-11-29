# BIP's voice

This doc covers how BIP decides what to say, how the text is cleaned up for speech, how replies are cut into chunks for streaming, and which voice reads them.
Everything on this page runs offline unless the user adds a `GRADIUM_API_KEY` and chooses an online voice mode.

## The pipeline

```mermaid
flowchart LR
    A[Model reply tokens<br/>or a template line] --> B[SentenceChunker<br/>engine/voice.py]
    B -->|written sentence| UI[UI subtitles]
    B --> C[StreamingSpeechSession.enqueue]
    C --> D[normalize_for_speech<br/>engine/speech_text.py]
    D --> E{_synthesize_with_routing}
    E -->|online_gradium or auto,<br/>key set| F[Gradium Realtime TTS<br/>WebSocket]
    E -->|offline_phonon, no key,<br/>or online error| G[Gradium Phonon<br/>in-process]
    F --> H[Playback, sentence N+1<br/>synthesized while N plays]
    G --> H
```

- Model replies stream token by token.
  The chunker sends the first clause to the voice as soon as it is safe, so audio starts while the model is still generating.
- Template lines (confirmations, notices, safety holds) skip the chunker and go straight to synthesis.
- Every string is normalized right before synthesis, and only there.
  The UI shows what was written, and the voice hears the spoken form.
- Barge-in: a new utterance or `stop_playback` cancels queued synthesis and stops the current playback at once.

## What BIP says

BIP's words come from two sources: the local model's free-form replies, and templates in host code.

### Model replies (`engine/persona.py`)

BIP's personality comes from the prompt only; the model is not fine-tuned for it.

| Mode | Voice | Profanity |
|---|---|---|
| Spicy (default) | Fast, dry, a little cocky; roasts tabs and desktops only when invited | At most one mild curse and at most one nickname per reply |
| Clean (`PLOV_SPICY_MODE=0`) | Same confidence and wit | None |
| Safety (automatic) | Calm, serious, says exactly what is paused | None, and no jokes |

Spoken-reply rules shared by every mode:

- Facts first, then at most one punchline.
- One line, one or two short sentences, under 25 words.
- No markdown, lists, emoji, URLs or file paths.
- Never claim BIP clicked, typed, captured or deleted anything.

The few-shot turns in `_SPICY_EXAMPLES` and `_CLEAN_EXAMPLES` teach the timing, which a 2B model cannot infer from adjectives alone.
The prompts are static, so llama-server's prompt cache stays warm.
`generate_local_answer` also trims replies to two sentences in host code, because small models sometimes run long.
The streaming voice path relies on the prompt and `max_tokens` alone.

### Template lines (`engine/speech_lines.py`)

Speech and mood for actions come from templates, never from the model (see [`AGENTS.md`](../AGENTS.md)).
`LINES` maps each situation to spicy, clean or safety variants:

- Pointing, and press/type/hotkey/scroll lines that wait for approval.
- Fillers while the bigger model plans (each under about 1.5 s of audio).
- Teach Mode narration and completion.
- Model offline and stream errors, cancel, cleared drawings, online-research notices.
- Safety holds and two-factor start/verify/fail lines.
- Local memory answers.

`say(key, spicy=..., **fields)` renders one line.
It picks a random variant but never the one that key used last, so BIP does not repeat itself twice in a row.
Safety keys ignore the spicy flag.

Rules for writing a line:

- Lead with what BIP is doing or what happened. One sentence where possible.
- Short words, easy rhythm, contractions. No filler ("Sure!"), no robotic phrasing ("target control", "executing").
- No swearing in templates, even in spicy mode: they are spoken in live demos.
- Safety lines start with "Safety hold." (or say exactly what was blocked), carry no jokes, nicknames or exclamation marks, and name the action that is paused.
- Give every pool at least two variants with different openings.

`engine/tests/test_speech_voice.py` enforces most of these rules: placeholder names, at most 16 words, closing punctuation, no swearing, safety tone and no repeats.

Executed actions are confirmed by `render_action_done_speech` in `persona.py`, which also reports a mishit when the pressed control differs from the one BIP announced.

The pools were drafted with Gemini (`gemini-4-neon`) as an offline writing partner.
Gemini generated variants for every situation and then critiqued them against the rules above.
A person picked and edited the final lines by hand.
Nothing calls Gemini at runtime for these lines.

## Making text speakable (`engine/speech_text.py`)

`normalize_for_speech(text)` is deterministic, offline, English-only and idempotent.
It runs inside `voice._clean_text_for_tts`, the single point every spoken string passes through.

| Input | Spoken |
|---|---|
| `First audio in 320 ms, p50 is 1.5s.` | First audio in three hundred twenty milliseconds, median is one point five seconds. |
| `⌘⇧N`, `cmd+shift+n`, `Ctrl + C` | Command Shift N, Command Shift N, Control C |
| `2FA`, `AX`, `chDB`, `macOS`, `JSON`, `PDF` | two F A, A X, C H D B, Mac O S, Jason, P D F |
| `https://docs.python.org/3/library/re.html` | docs dot python dot org (host only, never the raw URL) |
| `~/Downloads/report.pdf`, `C:\Users\me\notes.txt` | report dot P D F, notes dot text (file name only) |
| `20%`, `$5`, `~45s`, `3.5x`, `10k` | twenty percent, five dollars, about forty-five seconds, three point five times, ten thousand |
| `in 2026`, `10:30`, `21st`, `1,250` | twenty twenty-six, ten thirty, twenty-first, one thousand two hundred fifty |
| `**Done!** 🎉 Open \`Settings\` → Privacy.` | Done! Open Settings, then Privacy. |

`spoken_shortcut(keys)` produces the same shortcut wording for display text.
`trim_to_sentences(text, 2)` is the host-side length guard for local answers.

### Why normalize before Gradium

- **Phonon** (`gradium/phonon-31m-en`) is a 31M-parameter voice, so it guesses badly at digits, symbols, units and acronyms.
- **Gradium Realtime** applies its own server-side rewrite rules (`json_config.rewrite_rules`).
  They are on by default for voices with a language, and expand numbers, currencies, emails, URLs and alphanumeric codes ([Gradium text rewriting docs](https://docs.gradium.ai/guides/text-rewriting.md)).
  Gradium warns that running two normalizers can expand the same text twice.
  BIP's normalized text contains no digits, URLs or symbols, so the server rules find nothing left to expand, and both voices hear the same words.
  Sending `rewrite_rules: "none"` in the setup message would make that explicit; that is a backend change in `engine/voice.py`.
  Names and brand terms belong in a Gradium pronunciation dictionary (`pronunciation_id`), which rewrite rules cannot cover.
- A live check against Gradium Realtime on one tricky line: the raw text produced 16.96 s of audio and the normalized text 14.40 s.
  The extra time came from symbols and the URL being read out.
  The WAVs were not listened to yet, see [Testing](#testing).

## Streaming and pacing (`SentenceChunker`)

- **First chunk.** It is sent at the first sentence end (`.`, `!`, `?`, newline), or at the first clause break (`,` `;` `:` dash) once the clause has 3 words and 16 characters.
  A run-on first sentence with no punctuation is split before a conjunction (`and`, `but`, `so`, `because`, `which`, `then`, `while`, `or`) once it reaches 10 words.
- **Never mid-word or mid-number.** Every boundary needs whitespace after it, so `1,250`, `3.5`, `Dr.` and `e.g.` are never cut.
- **No lone fragments.** After the first chunk, a sentence under 3 words is held and merged into the next one.
  A short tail at the end of the stream joins the held sentence, so the voice never speaks "Ok." on its own.
- **Overlap.** Each chunk starts synthesizing as soon as it is queued, while the previous one plays.

## Voice providers (`engine/voice.py`)

| Mode (`PLOV_VOICE_MODE`) | Behavior |
|---|---|
| `offline_phonon` (default) | Gradium Phonon in-process, zero network. |
| `auto` | Gradium Realtime when `GRADIUM_API_KEY` is set and reachable, otherwise Phonon. |
| `online_gradium` | Gradium Realtime first; any error falls back to Phonon. Without a key it starts as `offline_phonon`. |

Gradium Realtime opens `wss://api.gradium.ai/api/speech/tts` with the `x-api-key` header and sends a `setup` message with the model, voice and `wav` output.
It then sends one `text` message and `end_of_stream`.
`GRADIUM_VOICE_ID` and `GRADIUM_TTS_MODEL` select the voice and model.
If every provider fails, BIP returns a short silent clip, and on macOS only then falls back to `say`.

## Testing

```bash
python -m pytest engine/tests/test_speech_voice.py -q
```

The tests cover the normalizer cases, idempotency, shortcut wording, the two-sentence trim, chunker edge cases, no-repeat rotation for every line key, template rules, Teach narration and memory answers.

Not yet verified by ear: the new lines and the normalizer still need a listen test with Phonon and Gradium Realtime on a Mac.
