# Big Berlin Hack 2026 — Rules, Tracks, Prizes & Deadlines

> Verified from the official Big Berlin Hack event portal (The Delta Campus, Berlin, 28–29 Nov 2026).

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

| Track | Prize | Judging Criteria / Notes |
|---|---|---|
| **Distil Labs — "Going Offline"** *(Primary Target)* | **€2,500** + $200 credits (-> €10k Final) | **40%** working offline demo + **measured gain over base model** on a held-out evaluation set (base vs. distilled vs. teacher), **30%** usefulness, **30%** creativity, plus bonus vibes. Starter kit: `github.com/distil-labs/hackathon`. |
| **F13 — "Interactive Graphics"** *(Optional Dual-Track)* | **€2,500** | Real-time interactive graphics / visual craft. |
| **Reonic — "Site Visit Copilot"** | **€2,500** | Field / site-visit copilot workflows. |
| **Arbio — "From Guest Problem to Fixed"** | PS5 (max 4) / cash | Hospitality / guest operations automation. |
| **Almedia — "Run Freecash for a Night"** | Ray-Ban Meta AI | Growth / campaign operations automation. |
| **Qontext — "Brand as Software"** | 2g gold/member + art tour/dinner | Brand systems as executable software. |
| **Cortea** | Founders dinner | Fraud investigation workflows. |
| **Open Innovation** | Finalist slot (-> €10k Final) | Best overall project outside specific sponsor tracks. |

---

## Side Challenges & Partner Technologies (5 Partners)

> Remember: **minimum 4 partner technologies** are required to qualify.

| Partner | Side Challenge | Prize | Key Requirement for Judging |
|---|---|---|---|
| **Aikido Security** | **Most Secure Build** | **€1,000** | Connect public GitHub repo to Aikido (free Developer plan), resolve findings, and **submit a screenshot of the final Aikido security report** in the submission form. |
| **Gradium** | **Best Use of Voice** | **€500** + 1M credits + $2k startup fast-track | **Explicitly requires integrating Gradium's Realtime Voice API** (`wss://api.gradium.ai/api/speech/{tts,asr}`) — pair with local offline Gradium Phonon (`ptts`, 55 MB Q4) for hybrid online/offline support! |
| **ClickHouse** | **Best Build** | **€500 Amazon** + $1k credits + Fulham shirts | Embedded offline `chDB` SQL analytics + optional ClickHouse Cloud sync. |
| **Vonage** | **Lock It Down with 2FA** | $100 credits + Divoom MiniToo | Working 2FA flow (Vonage Verify v2 gating destructive/sensitive actions). |
| **Tavily** | **Best Use of Tavily** | Partner prize | Optional online search/context enrichment (`1,000` free monthly credits). |

---

## Judging Optimization Checklist for Plov

1. **Wi-Fi OFF Proof:** Visibly toggle macOS Wi-Fi OFF during both the 2-min video and live stage demo so "Going Offline" is undeniable.
2. **Base vs. Distilled Live Toggle + Eval Table:** Show both an empirical held-out benchmark (Base vs. Distil-tuned vs. Teacher) AND a live in-app pill toggling Base vs. Distilled in real time.
3. **4+ Authentic Partners:** Distil Labs (core SLM) + Gradium (Realtime API online + Phonon offline) + ClickHouse (`chDB` trace/eval ledger) + Vonage (Verify v2 2FA lock) + Aikido (clean security report screenshot).
4. **Ship Early, Freeze Early:** Connect Aikido Saturday evening, verify demo video & public links by Sunday 13:30 CET, and never break submitted links.
