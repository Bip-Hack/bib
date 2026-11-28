# Big Berlin Hack 2026 — Rules, Tracks, Prizes & Deadlines

> Verified from the official Big Berlin Hack event portal and partner channels (The Delta Campus, Berlin, 28–29 Nov 2026).

---

## Core Competition Rules

- **Team size:** Max **5 members** per team.
- **Fresh build:** Project must be **newly built at the hackathon** (open-source boilerplates and MIT references like HeyClicky are allowed as inspiration/scaffolding, but the hackathon project itself must be freshly built).
- **Minimum partner requirement:** Must integrate **at least 4 partner technologies**.
- **Required submission deliverables:**
  1. **2-minute demo video** (Loom or equivalent public link)
  2. **Public GitHub repository** with a clear setup `README.md` and API/tool documentation
  3. **Partner-specific proof** where applicable (e.g., screenshot of the final Aikido security report in the submission form)
- **Finals structure:** **8 finalists** (7 track winners + 1 Open Innovation winner) pitch **5 minutes live on stage** for the **€10,000 Grand Prize**.

---

## Schedule & Hard Deadlines (CET)

| Time | Milestone |
|---|---|
| **Sat 28 Nov, 10:00** | Hackathon kickoff at The Delta Campus |
| **Sat 28 Nov, 13:00** | Lunch |
| **Sat 28 Nov, 16:00** | Live Chess Tournament |
| **Sat 28 Nov, 18:00** | Drinks |
| **Sat 28 Nov, 19:00** | Pizza |
| **Sun 29 Nov, ~11:30** | **Internal Team Code Freeze** (polish, Aikido final scan, record 2-min demo video) |
| **Sun 29 Nov, 13:30** | **Target Submission Time** (30-min buffer for upload/form issues) |
| **Sun 29 Nov, 14:00** | **HARD DEADLINE** — Competition opt-in & final submission |
| **Sun 29 Nov, 15:30** | Live Demos (5-min finalist pitches on stage) |
| **Sun 29 Nov, 16:30** | Award Ceremony |

---

## Tracks (8 Tracks -> 8 Finalist Slots)

| Track | Prize | Verified Judging Criteria / Notes |
|---|---|---|
| **Distil Labs — "Going Offline"** *(Primary Target)* | **€2,500** + $200 credits (top-ups available) (-> €10k Final) | **Technical execution 40%** (working offline demo + measured gain over base on held-out examples), **Real-world usefulness 30%**, **Creativity 30%**, **Bonus: Vibes**. Starter kit: `github.com/distil-labs/hackathon`. |
| **F13** *(Dual-Track Target)* | **€2,500** + infinite hackathon credits (`#f13` Discord) (-> €10k Final) | *"Build the most fun experience on top of F13's unreleased model."* Native fast vector graphics (SVG) output. **Creativity 70%**, **Solves a real problem 30%**. |
| **Reonic — "Site Visit Copilot"** | **€2,500** | Field / site-visit copilot workflows. |
| **Arbio — "From Guest Problem to Fixed"** | PS5 (max 4) / cash | Hospitality / guest operations automation. |
| **Almedia — "Run Freecash for a Night"** | Ray-Ban Meta AI | Growth / campaign operations automation. |
| **Qontext — "Brand as Software"** | 2g gold/member + art tour/dinner | Brand systems as executable software. |
| **Cortea** | Founders dinner | Fraud investigation workflows. |
| **Open Innovation** | Finalist slot (-> €10k Final) | Best overall project outside specific sponsor tracks. |

---

## Verified Primary & Dual-Track Breakdown

### 1. Distil Labs — "Going Offline" (€2,500)
- **Credits:** **$200** Distil Labs credits included (with **top-ups available** during the hackathon).
- **Exact Judging Rubric:**
  - **Technical execution — 40%:** Working offline demo on-device **plus** empirical, measured gain over the base model on held-out evaluation examples (Base `Qwen3.5-0.8B` vs. Distil-tuned `0.8B` vs. Teacher).
  - **Real-world usefulness — 30%:** Solves high-frequency macOS desktop navigation and hands-free guidance with zero cloud latency or screen-recording privacy leaks.
  - **Creativity — 30%:** Embodied plush desktop companion with live Base-vs-Distil visual `BorderBeam` comparison and instant local AX tree grounding.
  - **Bonus: Vibes:** Tactile Apple-grade polish, playful physical animations, and crisp stage presence.

### 2. F13 — Unreleased Fast Native SVG Model (€2,500)
- **Prompt:** *"Build the most fun experience on top of F13's unreleased model."*
- **Model Capability & Credits:** Native fast **vector graphics (SVG)** generation with **infinite credits during the hackathon** (coordinated via `#f13` Discord).
- **Exact Judging Rubric:**
  - **Creativity — 70%**
  - **Solves a real problem — 30%**
- **How Plov Integrates F13 (`buddy-ui/src/f13/`):**
  1. **Native SVG -> 3D Plush `<BotAvatar path={...} />` Pipeline:** Users type any character idea in **"Summon Your Buddy"** (`OutfitPopover.tsx`). `f13Client.ts` calls F13's vector endpoint (`VITE_F13_API_URL` + `VITE_F13_API_KEY`), `svgNormalize.ts` extracts the primary `<path d="...">` and normalizes arbitrary SVG geometry into `bot-avatars`'s `100×100` body box centered on `(50, 50)`, and feeds it directly into `<BotAvatar path={activeCustomPath} shading="fabric" />` — instantly inflating flat 2D vector output into a breathing, pointer-tracking, hopping 3D plush companion.
  2. **Local Airplane-Mode Vector Cache (`plov.f13.buddies`):** Every summoned F13 SVG silhouette (alongside 5 built-in crisp vector presets: *Berlin Bear*, *Chess Knight*, *Cyber Fox*, *Lightning Bolt*, and *Rocket*) is cached in `localStorage` so custom 3D buddies render at 60 fps with **Wi-Fi OFF**.
  3. **Interactive Vector Overlays:** Crisp vector target highlights and SVG preview cards give users transparent visual proof of where Plov points before acting, solving blind agent trust on the desktop.

---

## Side Challenges & Partner Technologies (5 Partners)

> Remember: **minimum 4 partner technologies** are required to qualify.

| Partner | Side Challenge | Prize | Key Requirement for Judging |
|---|---|---|---|
| **Aikido Security** | **Most Secure Build** | **€1,000** | Connect public GitHub repo to Aikido (free Developer plan), resolve findings, and **submit a screenshot of the final Aikido security report** in the submission form. |
| **Gradium** | **Best Use of Voice** | **€500** + 1M credits + $2k startup fast-track | **Explicitly requires integrating Gradium's Realtime Voice API** (`wss://api.gradium.ai/api/speech/{tts,asr}`) — paired in Plov's HUD with local offline **Gradium Phonon** (`ptts`, 55 MB Q4) via `/api/voice/mode`! |
| **ClickHouse** | **Best Build** | **€500 Amazon** + $1k credits + Fulham shirts | Embedded offline `chDB` SQL analytics (`/api/stats`: live `p50 ms` vs. `3,000 ms` cloud baseline, `speedup_x`, `0 bytes cloud`, blocked high-risk count). |
| **Vonage** | **Lock It Down with 2FA** | $100 credits + Divoom MiniToo | Working 2FA flow: Crimson `BorderBeam` safety freeze + Apple-glass **Vonage Verify** modal (`/api/2fa/start` + 6-digit `/api/2fa/verify`) gating high-risk actions. |
| **Tavily** | **Best Use of Tavily** | Partner prize | Optional online search/context enrichment (`1,000` free monthly credits). |

---

## Judging Optimization Checklist for Plov

1. **Wi-Fi OFF Proof:** Visibly toggle macOS Wi-Fi OFF during both the 2-min video and live stage demo so "Going Offline" — including cached F13 3D custom buddies — is undeniable.
2. **Base vs. Distilled Live Toggle + Eval Table:** Show both an empirical held-out benchmark (Base vs. Distil-tuned vs. Teacher) AND the live HUD pill toggling **Distil** (Ocean `BorderBeam`) vs. **Base 0.8B** (Amber `BorderBeam`).
3. **F13 Live Summon -> 3D Plush Swap:** Summon a custom SVG silhouette (e.g., *Berlin Bear* or a live prompt), show the normalized `100×100` SVG vector preview + *Cached for Offline* badge, and click the 3D plush buddy to make it hop and spin.
4. **4+ Authentic Partners in Zero-Clutter HUD:** Distil Labs (core SLM) + F13 (SVG -> 3D `BotAvatar`) + ClickHouse (`chDB` live stats pill) + Gradium (`Offline Phonon` / `Online Realtime` voice pill) + Vonage (6-digit 2FA safety gate) + Aikido (clean security report screenshot).
5. **Ship Early, Freeze Early:** Connect Aikido Saturday evening, verify demo video & public links by Sunday 13:30 CET, and never break submitted links.
