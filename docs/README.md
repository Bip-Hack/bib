# Bib documentation

## Product docs

| Doc | What it covers |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Every component in depth: processes and ports, the request lifecycle with sequence diagrams, the decision contract, the three-layer safety guard, voice, Teach Mode, telemetry, configuration, tests and privacy guarantees. |
| [`VOICE.md`](VOICE.md) | Bib's voice: persona rules, rotating spoken lines, the text normalizer, streaming chunker and the Gradium Realtime / Phonon chain. |
| [`partners.md`](partners.md) | What each partner technology does in Bib, how it behaves offline, its endpoints and tests, and a proof table with one demo moment per partner. |
| [`QA.md`](QA.md) | End-to-end experience QA on a real Mac: 47 scenarios, before and after, with latencies and an offline rerun. |
| [`BROWSER_MODE.md`](BROWSER_MODE.md) | Safari and Chrome browser mode: how it reads and acts on pages, what works offline, and a demo script. |
| [`COVERAGE.md`](COVERAGE.md) | Coverage of the Distil training seed rows by app and use case. |
| [`aikido.md`](aikido.md) | Repository security policy, CI scanning and how to attach an Aikido workspace. |
| [`BUILD_PLAN.md`](BUILD_PLAN.md) | The build plan: scope, the frozen model contract, owners and checkpoints. |

Component READMEs live next to the code: [`app/`](../app/README.md), [`engine/`](../engine/README.md), [`buddy-ui/`](../buddy-ui/README.md), [`distil/`](../distil/README.md), [`web/`](../web/README.md) and [`engine/skills/`](../engine/skills/README.md).

## Hackathon working notes

[`notes/`](notes/) keeps the research, plans and audits written during Big Berlin Hack 2026.
They record how decisions were made and use the earlier code name "Plov" in places.
Where a note and the code disagree, the code and [`ARCHITECTURE.md`](ARCHITECTURE.md) win.

| Note | Topic |
|---|---|
| [`DEVELOPMENT_PLAN.md`](notes/DEVELOPMENT_PLAN.md) | Early development and distillation plan |
| [`TEAM_WORKFLOW.md`](notes/TEAM_WORKFLOW.md) | Team workflow, plugin architecture and local preview |
| [`FEASIBILITY.md`](notes/FEASIBILITY.md) | Apple Silicon benchmarks and pitfalls measured on day one |
| [`VERIFIER_AUDIT.md`](notes/VERIFIER_AUDIT.md) | Audited build choice and build-trap fixes |
| [`CLICKY_ARCHITECTURE.md`](notes/CLICKY_ARCHITECTURE.md) | UI shell architecture study |
| [`BIB_PERSONA_TRANSCRIPTS.md`](notes/BIB_PERSONA_TRANSCRIPTS.md) | Router and persona transcripts from a local run |
| [`USE_CASES.md`](notes/USE_CASES.md), [`USE_CASES_EVERYDAY.md`](notes/USE_CASES_EVERYDAY.md) | Demo and everyday use cases |
| [`CREATIVE_TASKS.md`](notes/CREATIVE_TASKS.md), [`CHESS_COACH.md`](notes/CHESS_COACH.md), [`IDEAS_50.md`](notes/IDEAS_50.md) | Idea research and skill concepts |
| [`JUDGING.md`](notes/JUDGING.md) | Event rules, tracks and deadlines |
| [`DEMO_VIDEO.md`](notes/DEMO_VIDEO.md) | Two-minute demo video shot list |
| [`PITCH.md`](notes/PITCH.md) | Five-minute finalist pitch script |
| [`BUILT_WITH_GEMINI.md`](notes/BUILT_WITH_GEMINI.md) | How the team built Bib with coding agents |
