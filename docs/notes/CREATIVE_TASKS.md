# Plov — 15 Creative Offline macOS Desktop Buddy Tasks & Skills (Big Berlin Hack)

> **Scope & Verified M1 Max Stack (macOS Desktop-First, Phase 1; iPhone Multipeer deferred to Phase 2 stretch):**
> - **End-to-end offline loop (`~220–350 ms`):** Batched `AXUIElement` (`33–108 ms`, exact `AXFrame` bounds) or structured app/canvas state → local `llama-server` on Metal GPU (`Qwen3.5-0.8B` `239 ms` warm / `116 tok/s`, parallel `Qwen3-1.7B` safety net, strict `--json-schema`, instant Base-vs-Distil toggle) → persistent `chDB` (`2.7 ms`).
> - **Upgraded Clicky-Offline Desktop UI:** Translucent Apple Liquid Glass floating Buddy Orb, `BorderBeamKit` state glow, click-through `OverlayWindow` (`AXFrame` highlight rings + curved vector arrows), `StageHUDPanel` (`NWPathMonitor` Offline Shield, `⌥⌘M` Base-vs-Distil pill, `tabularNums` ms badge), on-device push-to-talk (`AppleSpeech`), **Gradium Hybrid Voice** (Realtime WebSocket API online + Phonon `55.1 MB` Q4 offline at `<20 ms` TTFB), **Vonage Verify v2**, **Aikido**, optional **F13 Interactive Graphics** & **Tavily**.
> - **Distil Labs Contract Rule:** Every task below uses `base.task: question-answering`, `base.visual_task: false`, and `synthgen.output_is_json: true` (structured text/AX/state JSON → strict JSON action/coaching output) so Distil synthetic data generation runs at full speed and fine-tuned `0.8B`/`1.7B` cleanly beats the base model on an objective held-out metric.

---

## Top 4 Creative Picks (Best Fit for macOS Desktop-First Big Berlin Hack)

| Rank | Skill Name | Creative Domain | Why It Wins (Distil + Desktop Stage + Joy) | Dual-Track Bonus | Feas. | Wow |
|---:|---|---|---|---|:-:|:-:|
| **1** | **Grandmaster Cursor** | Live Chess Tactics & Blunder Buddy | Universal instant clarity; Stockfish gives cold `+3.4`, Distil delivers grounded human coaching JSON + glowing tactical arrows with zero hallucinated squares; ties directly into Big Berlin Hack's **16:00 Chess Tournament**! | Distil (€2.5k) + F13 (€2.5k*) | **5/5** | **5/5** |
| **2** | **ChromaSprite** | Live Figma / Canvas Design & Color-Theory Mentor | Purest creative heir to Clicky: floats beside your macOS cursor on live UI/posters, draws golden-ratio & WCAG contrast overlays in 220 ms, and fixes clashing palettes with deterministic math-verified hex tweaks. | Distil (€2.5k) + F13 (€2.5k*) | **4/5** | **5/5** |
| **3** | **ShaderSprite** | Live Interactive Graphics & Shader Director | Judge shouts any vibe with Wi-Fi OFF → buddy zips across Desktop sliders in 230 ms, morphs a 60fps interactive Metal/WebGL visual stage live, and narrates the craft move via Phonon. *(Verify F13 brief before banking on dual-track.)* | Distil (€2.5k) + **F13 (€2.5k*)** | **5/5** | **5/5** |
| **4** | **BeatSprite** | Offline Live Beat, Chord & Synth Jam Buddy | Pure Berlin joy: jam live on Mac keyboard/trackpad XY pad (GarageBand or built-in CoreAudio synth); buddy rescues harmonic clashes *before the next downbeat* (`<250 ms`), proving why 3-second cloud LLMs physically break real-time art. *(Higher live-audio stage risk.)* | Distil (€2.5k) + F13 (€2.5k*) | **4/5** | **5/5** |

*\*Confirm F13's exact track brief in the hackathon portal/Discord before banking on F13 €2.5k.*

**Cartridge Synergy Note (20h Scope):** All 4 run inside the **exact same macOS Desktop Clicky-Offline shell** (`OverlayWindow` + `BorderBeam` + `StageHUDPanel` + `llama-server` + Gradium Hybrid + `chDB` + Vonage + Aikido). Because each Distil LoRA adapter is tiny (~15–40 MB against our `22 GiB` disk budget), Plov should ship **1 flagship creative skill at 10/10 polish** (verified recommendation: *Grandmaster Cursor / Plov Chess*) and gate any 2nd cartridge strictly behind MVP green by Sun 02:00.

---

## The 15 Creative Offline macOS Desktop Buddy Tasks

### 1. Grandmaster Cursor — Live Offline Chess Tactics & Blunder Buddy *(Top Pick #1)*
- **(a) Creative hook & 220ms offline magic:** Play chess on Plov's crisp built-in desktop board (or Lichess/Chess.com via AX/FEN). The instant you drop a piece, the floating Liquid Glass buddy swoops over the threatened square in ~240 ms, paints glowing tactical arrows (forks, pins, skewers, hanging pieces) in `OverlayWindow`, and whispers a 12-word Socratic clue via Gradium Phonon without spoiling the move. At 240 ms it feels like a witty IM sitting across the board—not a sluggish cloud chatbot.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{fen, last_move_uci, eval_cp_before, eval_cp_after, stockfish_top_pv, legal_moves_subset, student_elo}`.
  - *Output:* `{blunder_class, tactical_motif, highlight_squares[], arrow_from, arrow_to, socratic_hint, spoken_line_15w}`.
  - *Why Distil beats base cleanly:* Deterministic evaluator verifies (1) `arrow_from`/`arrow_to` match legal board coordinates & actual piece locations, (2) `tactical_motif` matches Stockfish tactical classifier, (3) `socratic_hint` never leaks the exact destination move. Base `0.8B` routinely hallucinates illegal squares/pieces (`~35–45%`); Distil hits `>90%`.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Turn Wi-Fi OFF (`NWPathMonitor` Offline Shield lights up). Invite a judge to play a blunder on the Mac trackpad. Buddy darts onto the board, draws glowing threat arrows, calls out *"Your f7 pawn is pinned—check the diagonal before castling!"* via Phonon. Hit `⌥⌘M` (**Base vs. Distil** toggle): Base draws an arrow from an empty square; Distil nails the exact fork.
- **(d) Authentic partner roles (6):** **Distil** (tactical-coach SLM), **F13** (60fps interactive board, threat heatmap, animated tactic arrows), **Gradium** (Phonon offline whispers + Realtime Voice online post-game Q&A), **ClickHouse `chDB`** (local blunder-motif analytics & Elo weakness radar), **Vonage Verify v2** (Anti-Cheat Tournament Lock—2FA required to toggle coaching during ranked matches), **Aikido** (repo SAST/SCA clean scan).
- **(e) Scores:** 20h Feasibility **5/5** · Wow **5/5**

### 2. ShaderSprite — Live F13 Interactive Graphics & Creative-Coding Director
- **(a) Creative hook & 220ms offline magic:** Sculpt a live 60fps interactive visual artwork (fluid ribbons, particle nebula, kinetic typography, GLSL/Metal shader) right on macOS via HUD sliders, trackpad orbit, or on-device push-to-talk. Speak a creative vibe (*"Berlin subway rain at 3am"*, *"slower, more Bauhaus"*). In 230 ms offline, the buddy darts to the exact uniform sliders, draws live bezier motion vectors on the canvas, smoothly interpolates the shader parameters, and explains the visual-design move aloud. *(Phase 2 stretch: iPhone gyro 3D camera orbit.)*
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{scene_id, uniforms: {name: {val, min, max}}, fps, user_mood_prompt, aesthetic_history}`.
  - *Output:* `{mood_archetype, uniform_deltas: [{name, target_val}], focus_slider_id, camera_preset, craft_principle, spoken_note_15w}`.
  - *Why Distil beats base cleanly:* Scored on (1) 100% valid uniform keys, (2) strict `[min, max]` range clamping (no blown-out bloom/NaN), (3) multi-parameter aesthetic coherence judged by fixed `zai.glm-5.3-low-thinking` against curated art-direction gold targets.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Full-screen 60fps interactive nebula running offline. Ask the audience to shout *any* two-word mood (*"Volcanic Cathedral!"*). Hold PTT, speak it; buddy sprints across the HUD sliders in 230 ms, morphs the entire projected scene seamlessly, and narrates the craft trick via Phonon. Hit `⌥⌘M` (Base vs. Distil): Base explodes the canvas white with `bloom: 42.0`; Distil renders cinema-grade mood lighting.
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **5/5** · Wow **5/5**

### 3. BeatSprite — Offline Live Beat, Chord & Synth Jam Buddy
- **(a) Creative hook & 220ms offline magic:** Jam live on your Mac using keyboard chord pads + trackpad XY filter sweeps (driving GarageBand or Plov's built-in CoreAudio/WebAudio beat & chord synth). Music waits for no one: at 120 BPM one beat is 500 ms—a 3-second cloud LLM misses the drop by 6 beats. At 230 ms offline, BeatSprite reads your live musical state + harmonic clash, zips onto the next chord pad *before the downbeat*, draws a pulsing beat-arc in `OverlayWindow`, and calls the transition in rhythm via `<20 ms` Gradium Phonon. *(Phase 2 stretch: iPhone-gyro air-conductor baton.)*
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{bpm, key, scale, bar_beat, last_4_chords, active_stems, pad_gesture: "build"|"drop"|"break", energy_0_10}`.
  - *Output:* `{transition_type, next_chord_symbol, midi_notes[], target_pad_id, filter_sweep, cue_on_beat, spoken_call_10w}`.
  - *Why Distil beats base cleanly:* Deterministic music-theory validator checks (1) 100% in-scale / legal borrowed-chord MIDI notes, (2) valid pad ID, (3) cadence resolution rules + beat-aligned `cue_on_beat`.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Invite a judge to mash chord pads on the Mac keyboard and sweep the trackpad filter. Judge deliberately hits a clashing pad; buddy shoots across the glowing beat-ring in 230 ms, calls *"Resolve to A-minor seven on beat one!"* via Phonon, and triggers the harmonic rescue right on the downbeat.
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **5/5**

### 4. ChromaSprite — Live Figma / Canvas Design & Color-Theory Cursor Mentor
- **(a) Creative hook & 220ms offline magic:** While crafting a poster, slide, or mobile screen (in Figma/browser via `AXUIElement` or Plov's interactive design board), ChromaSprite floats right beside your macOS cursor. In 220 ms offline it spots low-contrast headlines, broken 8px rhythm, or muddy complementary colors, sweeps to the offending layer's `AXFrame`, draws golden-ratio alignment guides + a live WCAG contrast badge, and whispers the color-theory fix while your hand is still on the mouse.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{artboard_w, artboard_h, style_goal, nodes: [{id, role, x, y, w, h, fill_hex, text_hex, font_px, z}]}`.
  - *Output:* `{flaw_type, target_node_id, exact_fix: {prop, value}, wcag_ratio_after, design_principle, overlay_guide, spoken_tip_15w}`.
  - *Why Distil beats base cleanly:* Deterministic evaluator checks valid `target_node_id`, real hex syntax, mathematically improved WCAG contrast / 8px grid alignment, and exact principle classification.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Open an intentionally ugly poster (muddy yellow text on pale grey, off-grid CTA). Click "Coach Me": in 230 ms per step, ChromaSprite darts across 3 layers, snaps grid lines, shifts the palette into crisp Swiss contrast, narrating each rule via Phonon—transforming an amateur slide into gallery polish in 15 seconds.
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido** + optional **Tavily**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **5/5**

---

### 5. SynthWhisper — Offline Modular Synth & Sound-Design Patch Tutor
- **(a) Creative hook & 220ms offline magic:** Built for Berlin's synth culture! Instead of scrolling 4,000 presets in Vital, GarageBand, or Plov's WebAudio/AudioKit modular patcher, describe a timbre (*"warm 1984 Juno brass swell"* or *"hypnotic Tresor sub-rumble"*). In 230 ms offline, the buddy floats onto the exact synth knob, draws a glowing animated patch cable (`LFO1 → Filter Cutoff`) in `OverlayWindow`, nudges the oscillator/ADSR values, and explains the acoustics aloud.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{synth_state: {osc1_wave, osc2_detune, cutoff_hz, res, env_adsr, lfo_target, lfo_rate}, target_sound_prompt}`.
  - *Output:* `{sound_archetype, knob_moves: [{knob_id, value}], cable_from, cable_to, acoustic_why_15w}`.
  - *Gain over base:* Exact knob-ID grounding + normalized parameter range validity + accurate synthesis routing vs. base `0.8B` wiring invalid modulation pairs.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Start from a harsh raw sawtooth beep. Judge asks for *"dreamy underwater Blade Runner pad"*. In 230 ms, glowing cables animate across the synth UI, knobs glide into place, and Phonon explains *"Rolled cutoff to 620 Hz and slowed filter attack to 900 ms!"*
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **5/5**

### 6. SpriteSmith — Pixel-Art, Game-Feel & Platformer Level-Design Playtest Buddy
- **(a) Creative hook & 220ms offline magic:** Drop platforms, springs, or hazards onto a live 2D desktop platformer canvas and playtest immediately with Mac arrow keys/spacebar! The moment you place a tile, SpriteSmith reads the 2D tile grid + jump physics in 220 ms, paints glowing Mario-style jump-arc parabolas showing exact reachability, catches impossible jumps or dead corridors, and coaches Nintendo-style risk-reward pacing.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{grid_ascii_20x12, physics: {max_jump_h, max_jump_w, coyote_ms}, recent_deaths_xy[], level_vibe}`.
  - *Output:* `{flaw_type, target_xy, suggested_tile, arc_from_xy, arc_to_xy, design_principle, spoken_tip_15w}`.
  - *Gain over base:* Deterministic physics-reachability check + valid grid bounds + actionable tile placement.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Judge plays a 10-second platformer level on the Mac keyboard, dies twice at an unfair spike pit → buddy swoops in 220 ms, draws the glowing jump parabola showing why it's 1.2 tiles too wide, drops a bouncy spring pad, and the judge clears the level live!
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **5/5**

### 7. PocketDirector — Desktop 3D Virtual Cinematography & Lighting Buddy
- **(a) Creative hook & 220ms offline magic:** Frame shots inside a crisp 60fps 3D miniature diorama on macOS using smooth trackpad orbit/WASD dolly *(Phase 2 stretch: iPhone-gyro virtual cinema camera)*. As you move, the buddy floats inside the viewfinder in 230 ms offline, reads exact 3D camera pose + subject bounding boxes + light angles, overlays rule-of-thirds / golden-spiral guides, and coaches framing & rim-lighting like a film DP.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{shot_intent: "hero"|"tension"|"intimate", cam: {pitch, yaw, roll, fov}, subject_ndc_bbox, lights: [{id, azim, elev, intensity}]}`.
  - *Output:* `{framing_flaw, cam_nudge_deg, light_id, light_delta, guide_overlay, dp_note_15w}`.
  - *Gain over base:* Exact NDC framing math (rule-of-thirds intersection distance), valid light IDs, and cinematography convention accuracy.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Judge orbits a 3D Berlin TV Tower miniature on the Mac into an awkward flat angle; buddy darts into frame in 230 ms, flashes a golden-spiral overlay, whispers *"Drop 15 degrees lower for hero scale—swinging rim light 35 degrees right!"*
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **5/5**

### 8. PolyglotPal — Offline Live-Page Accent, Slang & Cultural Roleplay Buddy
- **(a) Creative hook & 220ms offline magic:** Reading a Berlin café menu, German news article, or manga script in Chrome/Notes? Hover any sentence; batched `AXUIElement` grabs the text + exact `AXFrame` in 33 ms, and in 230 ms offline the Clicky buddy pops right over the phrase, flags false friends/stiff textbook phrasing, speaks the natural street rhythm via Gradium, and launches a 10-second micro-roleplay grounded in the exact page you're reading.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{sentence, target_span, source_lang, target_lang, cefr_level, register: "street"|"polite"|"humor"}`.
  - *Output:* `{false_friend_flag, natural_equivalent, stress_pattern, cultural_note, micro_roleplay_turn, spoken_line_15w}`.
  - *Gain over base:* Register accuracy, accurate false-friend detection, and CEFR-calibrated short drills.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Open a dense Berlin rental ad or quirky German menu (`"Warmmiete"`, `"Feierabendbier"`). Hover a phrase: buddy hops onto the exact word in 230 ms, speaks natural Berlin phrasing via Phonon, then launches a playful 2-turn café-barista drill right next to the text.
- **(d) Authentic partner roles (5):** **Distil**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido** + optional **Tavily**.
- **(e) Scores:** 20h Feasibility **5/5** · Wow **4/5**

### 9. PlotSpark — Interactive Storyboard, Dialogue Subtext & Comic-Pacing Muse
- **(a) Creative hook & 220ms offline magic:** Perched beside your caret in Notes, Obsidian, or a comic script editor (via `AXUIElement`), PlotSpark refuses to generate generic AI slop. Instead it acts like a razor-sharp Pixar story-room partner: in 220 ms offline it flags "on-the-nose" dialogue, flat scene tension, or forgotten setups, draws a live emotional tension curve, and whispers a single provocative subtext spark.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{scene_goal, characters[], last_4_lines[{idx, speaker, text}], tension_history[], genre}`.
  - *Output:* `{craft_issue, target_line_idx, technique: "subtext"|"action_beat"|"reversal"|"cut", spark_prompt, tension_delta, spoken_nudge_15w}`.
  - *Gain over base:* Accurate `target_line_idx` pinpointing, craft-defect taxonomy accuracy, and strict non-rewriting Socratic restraint.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Type one blatantly cheesy line (*"I am so angry that you betrayed me, Marcus!"*). Before your fingers leave the keyboard (~240 ms), PlotSpark zips to line 3, dips the glowing tension graph red, and says *"Too on-the-nose! Have her calmly pour two coffees and slide the cold one to him."*
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **5/5** · Wow **4/5**

### 10. GeoSpark — Live Interactive Math, Geometry & Physics Proof-Sketch Tutor
- **(a) Creative hook & 220ms offline magic:** Like 3Blue1Brown made hands-on! Drag triangle vertices, mirrors, or force vectors on an interactive desktop canvas. In 220 ms offline, GeoSpark reads the symbolic constraint graph, draws the *one* glowing auxiliary line or symmetry reflection that unlocks the proof, and asks a crisp Socratic question—delivering pure visual "aha!" without ever spoiling the answer.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{points: {A:[x,y],...}, segments[], known_relations[], goal_theorem, student_step_count}`.
  - *Output:* `{hint_level_1_3, auxiliary_draw: {kind:"segment"|"circle"|"angle_arc", pts:[]}, theorem_family, highlight_pts[], socratic_q_15w}`.
  - *Gain over base:* Strictly valid existing point labels, geometrically true theorem classification, and progressive hint gating.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Drag a point on a circle theorem canvas; ask *"Why is this angle always 90 degrees?"* In 220 ms, GeoSpark zips to the center, draws one glowing radius splitting it into two isosceles triangles, and asks *"Spot the two equal radii—what do their base angles add up to?"*
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **4/5**

### 11. GradeGhost — Offline Photo & Cinema Color-Grading Look Director
- **(a) Creative hook & 220ms offline magic:** Reads 16-bin RGB histogram stats + current CoreImage/Lightroom tone-curve sliders (pure numeric JSON—no image tokens needed!). Ask for *"1990s Kodachrome Berlin sunset"* or scrub tone curves on macOS; in 230 ms offline, GradeGhost darts to the exact clipped highlights, applies a balanced multi-slider grade on Metal CoreImage, and teaches the color science live.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{luma_hist_16[], rgb_balance, clipped_pct, sliders: {exposure, contrast, temp, tint, shadows, highlights, sat}, target_look}`.
  - *Output:* `{exposure_diag, slider_deltas: [{id, delta}], split_tone_hue, primary_slider_id, craft_tip_15w}`.
  - *Gain over base:* Valid slider IDs, bounded non-clipping deltas verified against simulated histogram shift, and authentic look-recipe accuracy.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Drop a flat, grey RAW-style Berlin photo onto the canvas. Judge picks *"Dune desert dusk"*. Buddy zips across temperature, shadows, and split-tone sliders in 230 ms, transforms the photo live on Metal CoreImage, and explains *"Pulled highlights -25 to rescue sky detail, pushed teal into deep shadows!"*
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **4/5**

### 12. PocketStage — Offline Pitch, Stand-Up & Storytelling Rehearsal Coach
- **(a) Creative hook & 220ms offline magic:** Meta-magic for Big Berlin Hack itself! Rehearse your 5-minute demo pitch or stand-up set offline on macOS: `AXUIElement` reads your Keynote/Slides/Figma element word counts while on-device `AppleSpeech` measures live WPM and pause rhythm. In 220 ms offline, the buddy pulses a subtle pace bar in `StageHUDPanel`, highlights bloated slide bullets directly on screen, and whispers punchy director cues.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{slide_idx, total_slides, elements: [{id, word_count, role}], wpm, pause_ms, filler_count, elapsed_s, budget_s}`.
  - *Output:* `{alert_type, target_element_id, pace_signal: "ok"|"slow_down"|"wrap_up", cut_action, stage_note_12w}`.
  - *Gain over base:* Accurate pacing-budget math, valid slide element IDs, and punchy non-rambling stage directions.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Put up a hilariously cluttered slide and speed-talk through it. Pace ribbon flashes amber, buddy shoots onto the 42-word bullet in 220 ms, rings it in glowing coral, and says *"Cut 30 words—pause two seconds right before the €10k punchline!"*
- **(d) Authentic partner roles (5):** **Distil**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido** + optional **F13**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **4/5**

### 13. TypeCraft — Live Typography, Kerning & Swiss Poster Hierarchy Buddy
- **(a) Creative hook & 220ms offline magic:** Design a concert flyer or typographic poster on an interactive Swiss-grid desktop canvas. TypeCraft reads font axes, leading, tracking, and notorious kerning pairs (`AV`, `To`, `Wa`, `LT`). In 220 ms offline, the buddy perches *directly between* an awkward pair of letters, paints crisp red baseline/column guides in `OverlayWindow`, and whispers micro-typographic craft tweaks that make type nerds gasp.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{grid_cols, blocks: [{id, text, font, size_pt, leading, tracking, role}], flagged_pairs[]}`.
  - *Output:* `{typo_issue, block_id, kern_pair_or_prop, exact_delta, swiss_rule, spoken_critique_15w}`.
  - *Gain over base:* Accurate kerning sign/magnitude (`AV` needs negative kern, tight uppercase needs positive tracking), valid block IDs, and modular-scale ratio adherence.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Display a Berlin techno flyer with ugly default kerning (`W A V E`) and cramped body text. Tap "Polish": buddy hops letter-by-letter across the poster in 220 ms bursts, snapping baselines and pulling `A-V` together with crisp audible Phonon commentary.
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **4/5** · Wow **4/5**

### 14. LogicLoom — Multi-Game Strategy & Visual Puzzle Mentor (Sudoku / 9×9 Go / Minesweeper)
- **(a) Creative hook & 220ms offline magic:** Reads any puzzle grid as tiny structured text (`81`-char Sudoku or `9×9` Go SGF—zero vision overhead!). When you're stuck on a fiendish Sudoku or Go life-and-death problem, LogicLoom doesn't spoil the cell: in 220 ms offline it glides onto the exact intersecting row/column, lights up the glowing X-Wing / naked-pair / atari chain, and whispers the human deduction step.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{game: "sudoku"|"go9"|"minesweeper", state_str, solver_deduction_step, difficulty}`.
  - *Output:* `{technique_name, focus_cells[], eliminate_cells[], candidate_digit_or_stone, socratic_hint_15w}`.
  - *Gain over base:* 100% coordinate legality + exact match to deterministic solver's candidate elimination without ever revealing the final forced digit prematurely.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Show a brutal "Evil" Sudoku puzzle. Tap "Give Me a Spark": in 220 ms the buddy lights up 4 corner cells in glowing cyan neon, draws the intersecting X-Wing lines, and whispers *"Look at the 7s in rows 2 and 7—they lock out every other 7 in those columns!"*
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **5/5** · Wow **4/5**

### 15. CutPulse — Offline Video-Editing Rhythm & Beat-Cut Pacing Co-Pilot
- **(a) Creative hook & 220ms offline magic:** Editing a 60-second reel or hackathon demo video on a plane or venue Wi-Fi? Instead of uploading gigabytes of 4K footage to the cloud, CutPulse reads local timeline EDL JSON + extracted audio beat timestamps and silence gaps. As you scrub on macOS, the floating buddy glides along the playhead in 220 ms, snaps a glowing razor badge onto off-beat cuts or dead-air breaths, and coaches snappy rhythmic edits.
- **(b) Distil Labs measurable task (`visual_task: false`, `output_is_json: true`):**
  - *Input:* `{fps, music_beats_ms[], clips: [{id, start_ms, dur_ms, shot_type, silence_head_ms, silence_tail_ms}]}`.
  - *Output:* `{edit_op: "trim_head"|"trim_tail"|"j_cut"|"snap_to_beat", clip_id, delta_ms, target_beat_ms, pacing_why_15w}`.
  - *Gain over base:* Exact `clip_id` grounding, millisecond math landing cleanly on `music_beats_ms[]`, and zero illegal negative-duration trims.
- **(c) 60-sec Wi-Fi-OFF stage moment:** Wi-Fi OFF. Play a clunky 15-second hackathon teaser with awkward pauses and off-beat transitions. Hit "Tighten Cut": buddy sprints down the timeline in 230 ms bursts, trims dead air onto the snare hits, and replays a razor-sharp beat-synced cut immediately.
- **(d) Authentic partner roles (6):** **Distil**, **F13**, **Gradium**, **ClickHouse `chDB`**, **Vonage Verify v2**, **Aikido**.
- **(e) Scores:** 20h Feasibility **3/5** · Wow **4/5**

---

## Quick Decision Matrix (All 15 Ranked by 20h Shipability × Stage Impact)

| # | Name | Core Desktop Joy / Hook | Distil Ground-Truth Oracle | F13 €2.5k Fit | Feas. | Wow | Combined |
|---:|---|---|---|---|:-:|:-:|:-:|
| **1** | **Grandmaster Cursor** | Live Chess tactics buddy + 16:00 tourney hook | Stockfish PV + legal move/square verifier | Strong | 5 | 5 | **10/10** |
| **2** | **ChromaSprite** | Live Figma/canvas color & layout mentor | WCAG contrast math + 8px grid + node IDs | Strong | 4 | 5 | **9/10** |
| **3** | **ShaderSprite** | Live mood-to-60fps-shader visual director | Uniform key + range clamp + judge rubric | **Hero** | 5 | 5 | **9/10** |
| **4** | **BeatSprite** | Live Mac beat/chord jam rescue (<250ms) | Music-theory scale/chord + beat-sync checker | Strong | 4 | 5 | **9/10** |
| **5** | **SynthWhisper** | Berlin modular synth patch & cable tutor | Knob-ID + range + acoustic routing rules | Strong | 4 | 5 | **9/10** |
| **6** | **SpriteSmith** | Platformer level-design + live jump-arcs | Jump-arc physics reachability + grid bounds | **Hero** | 4 | 5 | **9/10** |
| **7** | **PocketDirector** | 3D virtual cinema camera & lighting DP | NDC rule-of-thirds math + light IDs | **Hero** | 4 | 5 | **9/10** |
| **8** | **PolyglotPal** | Live-page street slang & accent roleplay | Register + false-friend + CEFR rubric | Light | 5 | 4 | **9/10** |
| **9** | **PlotSpark** | Pixar-style dialogue subtext & pacing muse | Line-idx + craft taxonomy + no-rewrite gate | Med | 5 | 4 | **9/10** |
| **10** | **LogicLoom** | Visual Sudoku / 9×9 Go constraint tutor | Deterministic solver elimination chain | Strong | 5 | 4 | **9/10** |
| **11** | **GeoSpark** | Interactive 3Blue1Brown geometry tutor | Symbolic point labels + theorem verifier | **Hero** | 4 | 4 | **8/10** |
| **12** | **GradeGhost** | Offline cinema color-grading director | Histogram clipping math + slider bounds | Strong | 4 | 4 | **8/10** |
| **13** | **PocketStage** | Offline pitch & stand-up pacing coach | Slide element IDs + WPM/time-budget math | Med | 4 | 4 | **8/10** |
| **14** | **TypeCraft** | Swiss-grid typography & kerning studio | Kerning pair signs + modular scale math | Strong | 4 | 4 | **8/10** |
| **15** | **CutPulse** | Beat-synced video timeline pacing co-pilot | Exact beat-ms snap + non-negative trim math | Med | 3 | 4 | **7/10** |
