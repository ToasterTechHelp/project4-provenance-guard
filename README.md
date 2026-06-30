# Provenance Guard

A backend a creative-sharing platform can plug in to flag whether submitted text is human- or
AI-written. It runs two independent detection signals, blends them into one confidence score,
shows the reader a plain-language transparency label, lets creators appeal, and logs every
decision. Rate-limited and audited.

Built on Flask + Groq (`llama-3.3-70b-versatile`) + SQLite. Spec lives in `planning.md` (written
before any code).

## Setup

```bash
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash; use .venv/bin/activate on Mac/Linux
pip install -r requirements.txt
# put your key in .env:  GROQ_API_KEY=your_key_here   (gitignored, never commit it)
python app.py                      # serves on http://localhost:5000
```

## API

| Method | Route | Body | Returns |
|---|---|---|---|
| POST | `/submit` | `{text, creator_id}` | `content_id`, `attribution`, `confidence`, `label`, `signals` |
| POST | `/appeal` | `{content_id, creator_reasoning}` | status → `under_review` |
| GET | `/log` | — | recent audit-log entries |

## Architecture overview

The path one submission takes, input → label:

```
POST /submit {text, creator_id}
   │  raw text
   ├─► Signal 1: LLM classifier (Groq) ───────► p_ai_llm  (0–1)
   ├─► Signal 2: stylometry (pure Python) ────► p_ai_style (0–1)
   │       │ two independent scores
   ├─► combine() = 0.7*llm + 0.3*style ───────► p_ai (0–1)
   ├─► label_for(p_ai) ───────────────────────► attribution + reader label
   ├─► store: submissions row (status=classified) + audit_log append ("submit")
   └─► response {content_id, attribution, confidence, label, signals}

POST /appeal {content_id, creator_reasoning}
   ├─► set_status(content_id, "under_review")     # mutable status
   ├─► append_appeal(reasoning)                   # logged next to original, append-only
   └─► response {content_id, status: "under_review"}
```

Raw text fans out to both signals, the two scores blend into one `p_ai`, that maps to an
attribution band + the reader label, and everything persists before the response. Appeals look
up the content, flip its status to `under_review`, and append the creator's reasoning next to
the original decision — no automated re-classification.

**Storage:** one SQLite file, two tables. `submissions` holds current state with a *mutable*
`status`; `audit_log` is *append-only* event history. Split on purpose: appeals update status
while the log keeps the full story (so `/log` shows the original decision and the appeal side by
side).

## Detection signals

Two genuinely different signals — one semantic, one structural — so they're not measuring the
same thing twice (`signals.py`).

**Signal 1 — LLM classifier (Groq).** Asks the model to judge human vs AI and rate its own
confidence, parsed to `p_ai`. *Measures:* holistic semantic/stylistic coherence — the
generic-but-fluent, evenly-hedged texture LLMs produce. *Misses:* an LLM judging LLM text is
circular — it rates polished human writing (essays, journalism) as AI, and lightly-edited AI as
human, and it's confident either way. Fails *soft* to `p_ai=0.5` if the call breaks, so a dead
signal never produces a false accusation.

**Signal 2 — Stylometry (pure Python, no libraries).** Three structural metrics → one
`p_ai_style`:
- **Sentence-length variance (burstiness)** — humans mix short and long sentences; AI is uniform.
- **Type-token ratio** (vocab diversity over a 120-word window) — AI reuses a flatter vocabulary.
- **Punctuation regularity** (commas/sentence) — AI tends to steady, balanced clauses. Weakest tell, so it gets the smallest weight (0.2 vs 0.4/0.4).

*Misses:* it only sees shape, not meaning. Short texts (<~3 sentences) have no variance to
measure, so it abstains at 0.5. Poetry and texting-style writing break its assumptions.

## Confidence scoring

`p_ai = 0.7 * p_ai_llm + 0.3 * p_ai_style` (`scoring.py`). LLM weighted higher because it reads
meaning; stylometry is noisy but can nudge a borderline call. Bands:

| `p_ai` | attribution |
|---|---|
| `>= 0.75` | likely_ai |
| `0.40 – 0.75` | uncertain |
| `< 0.40` | likely_human |

**The bands are deliberately asymmetric.** A false positive — calling a human's work AI — is the
worst outcome on a writing platform, so "likely_ai" has a high bar and "uncertain" is wide. With
these weights the LLM alone (`0.7 * 1.0 = 0.70`) *can't* cross 0.75 — stylometry has to agree
too. **One signal can't convict.**

### How I validated it's meaningful (real runs)

I ran the spec's deliberately-chosen inputs through the live pipeline:

| input | `p_ai_llm` | `p_ai_style` | combined | attribution |
|---|---|---|---|---|
| clearly AI (short, 45 words) | 0.80 | 0.232 | **0.63** | uncertain |
| clearly human (casual) | 0.10 | 0.085 | **0.096** | likely_human |
| borderline: formal human (econ) | 0.80 | 0.167 | **0.61** | uncertain |
| borderline: lightly-edited AI | 0.70 | 0.208 | **0.552** | uncertain |
| clearly AI (uniform, ~95 words) | 0.90 | 0.474 | **0.772** | likely_ai |

Scores vary meaningfully (0.096 → 0.772) and all three labels are reachable. The key validation
result: **short clearly-AI text (0.63) and formal human writing (0.61) land almost on top of each
other.** That's not a bug — it's the point. My signals genuinely can't separate those two, so the
system refuses to convict either and calls both "uncertain" rather than risking a false positive
on the human writer.

**Two example submissions with noticeably different confidence:**
- *High-confidence:* the uniform "time management" essay → `p_ai = 0.772` → **likely_ai** (label shows 76%). It only crossed the bar because *both* signals fired (LLM 0.90 **and** stylometry 0.47).
- *Lower-confidence:* the lightly-edited remote-work paragraph → `p_ai = 0.552` → **uncertain** (label shows 55%). Exactly the kind of "leaning AI but not sure" case the uncertain band exists for.

## Transparency label (3 variants)

The reader-facing text. Plain language, confidence stated as a percentage that matches the words,
and the AI variant is phrased as a *flag with an appeal path*, not a verdict. `{pct}` is the
confidence in the stated direction.

**high-confidence AI** (`likely_ai`):
> 🤖 Likely AI-generated. Our checks strongly suggest this text was produced by AI (confidence: {pct}%). The creator can appeal this if they believe it's wrong.

**high-confidence human** (`likely_human`):
> ✍️ Likely human-written. Our checks found no strong signs of AI generation (confidence: {pct}%).

**uncertain** (`uncertain`):
> ❓ Can't say for sure. Our checks were mixed on whether this is human- or AI-written, so we're not labeling it either way (AI-likelihood: {pct}%). Treat this as inconclusive.

Real example (likely_ai at 76%): `🤖 Likely AI-generated. Our checks strongly suggest this text
was produced by AI (confidence: 76%). The creator can appeal this if they believe it's wrong.`

## Appeals workflow

A creator who thinks the call is wrong sends `POST /appeal {content_id, creator_reasoning}`. The
system looks up the content (404 if unknown), flips `status` → `under_review`, appends an `appeal`
event to the log carrying the reasoning *next to* the original decision, and confirms. No
automated re-classification — a human decides, and `/log` gives a reviewer the original scores and
the creator's argument in one place.

## Rate limiting

`@limiter.limit("10 per minute;100 per day")` on `/submit` (Flask-Limiter, in-memory storage).

**Reasoning:** a real creator submits their own work occasionally — a few pieces an hour, tops. 10
per minute never gets in a genuine writer's way, even if they're iterating on edits, while 100 per
day caps sustained abuse. The per-minute limit is the real defense against a script flooding the
endpoint (each `/submit` costs a Groq call, so flooding is both an abuse and a cost problem). The
numbers are generous to humans and tight on bots — the asymmetry that matters here.

**Real test** — 12 rapid requests (`for i in $(seq 1 12)`), output:
```
200
200
200
200
200
200
200
200
200
200
429
429
```
First 10 succeed, then `429`. The 429 body:
```json
{"error": "rate limit exceeded", "detail": "10 per 1 minute"}
```

## Audit log

Every decision and appeal is written to the `audit_log` table (structured rows, surfaced as JSON
via `GET /log`) — not print statements. Real entries from a submit → submit → appeal run:

```json
{
  "entries": [
    {
      "event": "appeal", "content_id": "b47769c1-...", "creator_id": "writer_alice",
      "timestamp": "2026-06-30T02:21:15.860022+00:00",
      "attribution": "likely_ai", "confidence": 0.772,
      "llm_score": 0.9, "style_score": 0.474,
      "status": "under_review",
      "appeal_reasoning": "I actually wrote this for a productivity blog, it's mine."
    },
    {
      "event": "submit", "content_id": "b4112915-...", "creator_id": "writer_bob",
      "timestamp": "2026-06-30T02:21:15.810883+00:00",
      "attribution": "likely_human", "confidence": 0.1,
      "llm_score": 0.1, "style_score": 0.1,
      "status": "classified", "appeal_reasoning": null
    },
    {
      "event": "submit", "content_id": "b47769c1-...", "creator_id": "writer_alice",
      "timestamp": "2026-06-30T02:21:15.481632+00:00",
      "attribution": "likely_ai", "confidence": 0.772,
      "llm_score": 0.9, "style_score": 0.474,
      "status": "classified", "appeal_reasoning": null
    }
  ]
}
```

Each entry logs the timestamp, content ID, attribution, combined confidence, **both** individual
signal scores, status, and (on appeals) the creator's reasoning. The appeal event keeps the
original scores so a reviewer sees the full picture.

## Known limitations

**Short, formal human writing is the failure case I'd worry about most.** Tied directly to my
signals: the LLM rates clean, evenly-hedged prose as AI (its circularity blind spot), and
stylometry agrees because formal writing has low sentence-length variance — *both signals wrong in
the same direction.* In testing, the formal economics paragraph scored 0.61, basically tied with
genuinely-AI text at 0.63. The only thing saving the human writer is the 0.75 bar parking it in
"uncertain" instead of "likely_ai." If I tuned the threshold down to catch more real AI, I'd start
falsely accusing these writers — which is the exact trade-off the asymmetric design refuses to
make.

**Short text generally.** Under ~3 sentences, stylometry has no variance to measure and abstains
at 0.5, so classification leans entirely on the (circular) LLM. Confidence scores on short
submissions mean less than they look like they do.

## Spec reflection

**Where the spec helped:** writing `planning.md` first forced me to define each signal's *output
shape* (`p_ai` in 0–1) and the three thresholds before coding. So `combine()` and `label_for()`
had a concrete contract to implement against instead of me inventing numbers mid-code — the bands
were a design decision, not an afterthought.

**Where I diverged:** the plan implied the spec's "clearly AI" sample would land in `likely_ai`.
It didn't — at 45 words, stylometry only scored it 0.232, so combined it hit 0.63 (uncertain). I
*kept* the divergence instead of forcing the threshold down, because real testing showed that
sample sits right next to formal *human* text (0.61) — convicting one would convict the other. So
I demonstrate `likely_ai` with a longer, uniform AI sample (0.772) and treat the short-text gap as
a documented blind spot. The spec's planned threshold survived contact with real data; my
assumption about which inputs would trip it did not.

## AI usage

I used an AI coding assistant to generate implementation code from `planning.md`, reviewing and
editing before use. Two specific instances:

1. **Stylometry signal.** I directed it to turn the three metrics in my spec into a single
   `p_ai_style`. It produced reasonable metric→score mappings, but after I ran real inputs I found
   short clearly-AI text collided with formal human text. I *overrode* the temptation to lower the
   AI threshold to "fix" it — that would create false positives on human writers — and instead
   kept the FP-averse 0.75 bar and documented the blind spot.

2. **LLM signal prompt + parsing.** I directed it to write the Groq prompt and a fixed
   `VERDICT/CONFIDENCE` parser. I revised the failure behavior to fail *soft* to `p_ai = 0.5`
   (rather than defaulting to "AI"), so a broken or unparseable LLM response can never produce a
   false accusation — consistent with the whole system's false-positive aversion.
