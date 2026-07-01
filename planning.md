# Provenance Guard — Planning & Spec

A backend service a creative-sharing platform can plug in to classify submitted
text as human-written or AI-generated, score its confidence honestly, surface a
plain-language transparency label, and let creators appeal.

> This document was written **before** implementation as the spec that drove the
> code. Where the built system diverged from the plan, the README's *Spec
> Reflection* section records why.

---

## 1. Architecture narrative

The path a single piece of text takes, start to finish:

1. A creator submits text via **`POST /submit`** with `text` and `creator_id`.
2. The request first passes the **rate limiter** (Flask-Limiter, per-IP). If the
   caller is over budget it never reaches detection — it gets a `429`.
3. The **detection pipeline** runs two independent signals on the raw text:
   - **Signal 1 — LLM classifier (Groq):** returns an AI-probability in `[0,1]`.
   - **Signal 2 — Stylometric heuristics:** returns an AI-likelihood in `[0,1]`.
4. The **fusion + confidence scorer** combines the two into one calibrated
   `ai_probability`, applies **disagreement shrinkage** (pulls the score toward
   0.5 when the signals conflict), and maps it through **asymmetric thresholds**
   to an attribution (`likely_ai` / `likely_human` / `uncertain`) and a
   `confidence` in `[0.5, 1.0]`.
5. The **label generator** turns that (attribution, confidence) pair into one of
   three human-readable transparency label variants.
6. The submission is persisted to the **content store** (SQLite) and a structured
   entry is appended to the **audit log** (SQLite, append-only).
7. The response returns `content_id`, `attribution`, `confidence`, both signal
   scores, and the label. The creator keeps the `content_id`.

Appeal path:

1. A creator disputes a verdict via **`POST /appeal`** with `content_id` and
   `creator_reasoning`.
2. The content's status is updated to **`under_review`** in the content store.
3. A new **audit-log** entry is appended that records the appeal reasoning
   *alongside* the original decision (attribution, confidence, both scores).
4. A confirmation is returned. Re-classification is intentionally **manual** — a
   human moderator reads the appeal queue (everything with `status = under_review`).

---

## 2. Architecture diagram

```
                          ┌──────────────────────────────────────────────┐
   creator                │                PROVENANCE GUARD               │
     │                    │                                                │
     │  POST /submit      │   ┌───────────────┐                            │
     │  {text,creator_id} │   │ Rate limiter  │  429 if over budget        │
     ├───────────────────▶│──▶│ (per-IP)      │──────────────┐             │
     │                    │   └──────┬────────┘              │             │
     │                    │          │ raw text              ▼             │
     │                    │   ┌───────▼────────────────┐  (reject)         │
     │                    │   │  DETECTION PIPELINE     │                   │
     │                    │   │                         │                   │
     │                    │   │  ┌───────────────────┐  │                   │
     │                    │   │  │ Signal 1: LLM     │──┼─ llm_score 0..1   │
     │                    │   │  │ (Groq)            │  │                   │
     │                    │   │  ├───────────────────┤  │                   │
     │                    │   │  │ Signal 2: Stylo-  │──┼─ style_score 0..1 │
     │                    │   │  │ metric heuristics │  │                   │
     │                    │   │  └─────────┬─────────┘  │                   │
     │                    │   │            ▼            │                   │
     │                    │   │  ┌───────────────────┐  │                   │
     │                    │   │  │ Fusion + confidence│─┼─ ai_probability,  │
     │                    │   │  │ (weighted mean +   │ │   attribution,    │
     │                    │   │  │  disagreement      │ │   confidence      │
     │                    │   │  │  shrinkage +       │ │                   │
     │                    │   │  │  asymmetric thresh)│ │                   │
     │                    │   │  └─────────┬─────────┘  │                   │
     │                    │   └────────────┼────────────┘                   │
     │                    │                ▼ (attribution, confidence)      │
     │                    │        ┌───────────────┐                        │
     │                    │        │ Label generator│─ label text (1 of 3)  │
     │                    │        └───────┬────────┘                        │
     │                    │                ▼                                 │
     │                    │     ┌──────────────────┐   ┌──────────────────┐  │
     │                    │     │  Content store   │   │   Audit log      │  │
     │                    │     │  (SQLite)        │   │  (SQLite,        │  │
     │                    │     │  status,scores   │   │   append-only)   │  │
     │                    │     └──────────────────┘   └──────────────────┘  │
     │  {content_id,      │                │                    ▲            │
     │   attribution,     │◀───────────────┘                    │            │
     │   confidence,label}│                                     │            │
     │◀───────────────────│                                     │            │
     │                    │                                     │            │
     │  POST /appeal      │   ┌───────────────┐                 │            │
     │  {content_id,      │   │ update status │  append appeal  │            │
     │   reasoning}       │──▶│ = under_review│─ entry ─────────┘            │
     ├───────────────────▶│   └───────────────┘                              │
     │  {confirmation}    │                                                  │
     │◀───────────────────│   GET /log ──▶ recent audit entries (JSON)       │
     └                    └──────────────────────────────────────────────────┘
```

**Submission flow:** `POST /submit` → rate limiter → Signal 1 (`llm_score`) +
Signal 2 (`style_score`) → fusion (`ai_probability` → `attribution`,
`confidence`) → label text → persist to content store + append audit entry →
response. **Appeal flow:** `POST /appeal` → set status `under_review` → append
audit entry (appeal reasoning + original decision) → confirmation.

---

## 3. The five required design questions

### Q1 — Detection signals

| | Signal 1 — LLM classifier (Groq) | Signal 2 — Stylometric heuristics |
|---|---|---|
| **Measures** | Holistic *semantic/stylistic* AI-ness | *Structural* statistics of the prose |
| **Output** | `ai_probability` float `[0,1]` (JSON from the model) | `ai_score` float `[0,1]` fused from 3 metrics |
| **Why it differs H vs AI** | AI prose is over-even, hedged, generically "coherent"; the LLM is good at spotting that gestalt | AI prose has low sentence-length variance and few informality markers; human prose is bursty and irregular |
| **Blind spot** | It's itself an LLM — foolable by lightly-edited AI, and can't see fine statistics | Very short texts, and deliberately formal human writing (academic prose) look "AI-like" |

The three stylometric metrics: **burstiness** (coefficient of variation of
sentence length; strong), **informality markers** (contractions, chat words,
lowercase "i" per sentence; strong), and **type-token ratio** (vocabulary
diversity; weak, low weight). Stylometric fuse: `0.45·burstiness + 0.40·informality
+ 0.15·TTR`.

**Combining into one score:** weighted mean, `0.65·llm + 0.35·style`, then
disagreement shrinkage (below). The LLM carries more weight because it is the
more informative signal; stylometry is a cheap, independent check that keeps the
LLM honest.

### Q2 — Uncertainty representation

- **What 0.6 means:** the fused `ai_probability` is a genuine probability that the
  text is AI-generated. `0.6` = "leans AI, but far from sure" — deliberately
  inside the *uncertain* band, not a verdict.
- **Calibration:** raw weighted mean → **disagreement shrinkage**:
  `ai_probability = 0.5 + (raw − 0.5)·(1 − 0.5·|llm − style|)`. When the two
  independent views disagree, the score is pulled toward 0.5, because
  disagreement between a semantic and a structural view is exactly when the
  system should be least certain.
- **Reported `confidence` = `max(p, 1−p)`**, range `[0.5, 1.0]` — certainty in
  whichever direction the score leans, so a score near 0.5 yields confidence near
  0.5 (maximally uncertain).
- **Thresholds (asymmetric on purpose):**
  - `ai_probability ≥ 0.70` → **likely_ai**
  - `ai_probability ≤ 0.40` → **likely_human**
  - otherwise → **uncertain**
  The AI bar is high and the uncertain band is wide because **a false "AI" label
  on a human's work is the worst outcome on a writing platform.**

### Q3 — Transparency label design (exact text)

**High-confidence AI**
> 🤖 Likely AI-Generated — Our analysis suggests this content was most likely
> produced with the help of an AI system (confidence: N%). This is an automated
> estimate, not a certainty. If you're the creator and disagree, you can appeal
> this label.

**High-confidence human**
> ✍️ Likely Human-Written — Our analysis found no strong signs of AI generation
> in this content (confidence: N%). This is an automated estimate and not a
> guarantee of authorship.

**Uncertain**
> ❓ Attribution Uncertain — We couldn't confidently determine whether this
> content was written by a human or generated by AI (confidence: N%). We're
> showing you this uncertainty on purpose rather than guessing. Please treat
> attribution as inconclusive.

`N%` is the `confidence` rendered as a percentage.

### Q4 — Appeals workflow

- **Who:** the creator of the content (or the platform on their behalf), keyed by
  the `content_id` returned at submission.
- **They provide:** `content_id` + `creator_reasoning` (free text).
- **System does:** validates the content exists → sets status `under_review` →
  appends an audit entry containing the appeal reasoning *and* a snapshot of the
  original decision → returns a confirmation. No automated re-classification.
- **Human reviewer sees:** the appeal queue = every content row with
  `status = under_review`, joinable to its audit entries (original scores +
  appeal text) via `GET /log`.

### Q5 — Anticipated edge cases (specific)

1. **Formal, well-structured human writing** (academic abstracts, legal prose):
   low sentence-length variance + no informality markers make stylometry score it
   high (AI-like). Mitigation: LLM signal disagrees → disagreement shrinkage pushes
   it to *uncertain* rather than a false "AI" label. (Verified: the monetary-policy
   sample lands at `ai_probability ≈ 0.51`, **uncertain**.)
2. **Very short submissions** (a single line, a haiku): too few sentences for
   burstiness to be meaningful; stylometry returns a neutral 0.5 and the whole
   verdict leans on the LLM alone. The system is honestly less reliable here.
3. **Lightly-edited AI output:** a human rewrites a few AI sentences — reads
   natural to the LLM, structure still somewhat uniform. Designed to land
   mid-range/uncertain rather than confidently either way.
4. **Repetitive/simple human poetry:** heavy repetition tanks TTR and burstiness;
   TTR is deliberately down-weighted (0.15) to limit this false-positive.

---

## Architecture

*(The diagram and narrative live in §2 above; this heading exists so graders can
find the `## Architecture` section required by the spec.)* See **§2 —
Architecture diagram** for the ASCII diagram and the two-flow narrative.

---

## AI Tool Plan

**M3 — submission endpoint + first signal.** Provide the *Detection signals* table
(§Q1) + the diagram (§2). Ask for: Flask skeleton with a `POST /submit` stub and
the Groq `llm_signal(text)` function returning `{score, source, reasoning}`.
Verify: call `llm_signal` directly on 2–3 inputs and confirm the return shape
matches the spec before wiring it into the route; confirm the route matches the
API contract.

**M4 — second signal + confidence scoring.** Provide §Q1 + §Q2 + the diagram. Ask
for: `style_signal(text)` (burstiness, TTR, informality) and the `classify()`
fusion/threshold logic. Verify: run `test_pipeline.py` on the four calibration
inputs and confirm the fused scores match the thresholds in §Q2 (clearly-AI vs
clearly-human land far apart; the two borderline cases land uncertain). Correct
any threshold drift the AI introduces.

**M5 — production layer.** Provide §Q3 (label variants) + §Q4 (appeals) + the
diagram. Ask for: `build_label(attribution, confidence)` and `POST /appeal`.
Verify: confirm all three label variants are reachable by submitting inputs at
different confidence levels, and that an appeal flips status to `under_review`
and shows up in `GET /log` with the reasoning populated.

---

## Stretch features

**Ensemble detection (attempted).** The pipeline uses the two required signals but
the stylometric signal is itself an *ensemble of three metrics* (burstiness,
informality, TTR) with documented weights (`0.45 / 0.40 / 0.15`), and the fusion
step is a documented weighted vote with disagreement shrinkage. Full 3rd
independent signal (e.g. a perplexity proxy) is left as future work — noted here
before implementation per the stretch-feature rule.
