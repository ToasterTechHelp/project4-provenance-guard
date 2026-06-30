# Provenance Guard — planning.md

Spec written before any code. This is the contract the implementation has to match.
Goal: a backend a writing platform can plug in to flag whether submitted text is human-
or AI-written, score how sure it is, show the reader a plain label, and let creators appeal.

Core principle that drives every threshold below: **a false positive (calling a human's
work AI) is the worst outcome on a writing platform.** So I bias toward "uncertain" and
make "likely AI" hard to reach.

## 1. Detection signals

Two genuinely different signals — one semantic, one structural — so they don't just
re-measure the same thing.

**Signal 1 — LLM classifier (Groq `llama-3.3-70b-versatile`).**
- Measures: holistic semantic + stylistic coherence. "Does this *read* like a machine wrote
  it" — the generic-but-fluent, evenly-hedged texture LLMs produce.
- Output: I prompt for a verdict + a self-rated confidence, and map it to `p_ai ∈ [0,1]`
  (probability the text is AI). Fixed two-line format (`VERDICT:` / `CONFIDENCE:`), parsed
  with regex, fail-soft to `p_ai=0.5` if it won't parse.
- Blind spot: an LLM judging LLM text is circular — it rates polished *human* writing (essays,
  journalism) as AI, and rates lightly-edited AI as human. Confident and wrong.

**Signal 2 — Stylometric heuristics (pure Python, no libraries).**
Three measurable properties, each pushed to a 0–1 "looks AI" sub-score, then averaged:
- **Sentence-length variance (burstiness).** Humans mix short and long sentences; AI is
  uniform. Low variance ⇒ higher `p_ai`.
- **Type-token ratio (vocab diversity).** Over a fixed window. AI reuses a mid-range
  vocabulary; very low *or* oddly flat TTR ⇒ higher `p_ai`.
- **Punctuation density.** AI leans on commas/semicolons in even, balanced clauses; near-zero
  or hyper-regular punctuation is a weak AI tell.
- Output: `p_ai_style ∈ [0,1]`.
- Blind spot: it only sees shape, not meaning. Short texts (< ~3 sentences) have no real
  variance to measure, so it guesses. Poetry, lists, and texting-style writing break its
  assumptions completely.

**Combine:** `p_ai = 0.7 * p_ai_llm + 0.3 * p_ai_style`. LLM weighted higher because it reads
meaning; stylometry is noisy and gets the smaller vote but can pull a borderline LLM call.

## 2. Uncertainty representation

`p_ai` is "probability this is AI," 0–1. I don't collapse it to a yes/no — I map it to three
bands, and the bands are **deliberately asymmetric** to respect the false-positive cost:

| `p_ai` range | attribution | meaning |
|---|---|---|
| `>= 0.75` | `likely_ai` | strong agreement from both signals — high bar on purpose |
| `0.40` – `0.75` | `uncertain` | wide band — most real-world ambiguous text lands here |
| `< 0.40` | `likely_human` | default-friendly to creators |

What `0.6` means here: "leaning AI but not enough to say so out loud" → shows the uncertain
label, never the accusatory one. To call something AI I need ~both signals agreeing high,
because LLM's 0.7 weight alone (`0.7*1.0 = 0.70`) can't cross `0.75` without stylometry also
chipping in. That's intentional: one signal can't convict.

Validation plan: run the 4 deliberately-chosen inputs from the spec (clear AI, clear human,
2 borderline) and confirm clear-AI scores noticeably higher than clear-human, and that the
borderline cases actually land in `uncertain` rather than flipping hard.

## 3. Transparency label (3 variants — exact text)

What the reader sees under a piece of content. Plain language, confidence made meaningful to a
non-technical person, and the AI one is phrased as a *flag*, not a verdict.

**high-confidence AI** (`likely_ai`):
> 🤖 **Likely AI-generated.** Our checks strongly suggest this text was produced by AI
> (confidence: {pct}%). The creator can appeal this if they believe it's wrong.

**high-confidence human** (`likely_human`):
> ✍️ **Likely human-written.** Our checks found no strong signs of AI generation
> (confidence: {pct}%).

**uncertain** (`uncertain`):
> ❓ **Can't say for sure.** Our checks were mixed on whether this is human- or AI-written, so
> we're not labeling it either way (AI-likelihood: {pct}%). Treat this as inconclusive.

`{pct}` = the confidence *in the stated direction*, rounded: for AI/uncertain it's
`round(p_ai*100)`, for human it's `round((1-p_ai)*100)`. So the number always matches the words.

## 4. Appeals workflow

- **Who:** the creator of a piece of content (in this backend, anyone with the `content_id`;
  a real platform would auth this to the logged-in creator).
- **They provide:** `content_id` + `creator_reasoning` (free text — why they think the call
  is wrong).
- **System does, on `POST /appeal`:**
  1. look up the submission by `content_id` (404 if unknown),
  2. set its `status` from `classified` → `under_review`,
  3. append an `appeal` event to the audit log *next to* the original decision (history kept,
     not overwritten), storing the reasoning,
  4. return a confirmation `{content_id, status: "under_review"}`.
- **No** automated re-classification (not required) — a human decides.
- **Reviewer queue view:** `GET /log` (or a status filter) shows every `under_review` item
  with its original scores, both signal scores, and the creator's reasoning side by side — so
  a human reviewer has the original decision and the creator's argument in one place.

## 5. Anticipated edge cases (specific, with why)

1. **Free-verse poetry with heavy repetition + simple vocabulary.** Low TTR and low
   sentence-length variance are exactly what my stylometry reads as "AI," so a deliberately
   sparse human poem can get pushed toward `likely_ai`. The LLM's 0.7 weight + the high 0.75
   bar should keep it in `uncertain` instead of a false accusation — but this is the case most
   likely to wrong a real creator.
2. **Polished formal human writing (academic / journalism).** The monetary-policy sample in
   the spec is the type — clean, even, hedged prose. The LLM tends to rate this as AI because
   it *looks* machine-generated, and stylometry agrees (low burstiness). Both signals can be
   confidently wrong in the same direction, which is the dangerous failure: high `p_ai` on
   genuine human work. The widened `uncertain` band is my main defense.
3. **Very short submissions (< ~3 sentences).** Stylometry has no variance to measure and
   basically guesses; the LLM also has little to go on. Combined score is unreliable. I'll note
   this honestly rather than pretend the score means much.

## Architecture

```
POST /submit {text, creator_id}
   │  raw text
   ├─► Signal 1: LLM classifier (Groq) ───────► p_ai_llm  (0–1) + reason
   ├─► Signal 2: stylometry (pure Python) ────► p_ai_style (0–1)
   │       │ two independent scores
   ├─► scoring.combine() = 0.7*llm + 0.3*style ─► p_ai (0–1)
   ├─► scoring.label_for(p_ai) ──────────────► attribution + label text
   ├─► store: submissions row (status=classified) + audit_log append ("submit")
   └─► response {content_id, attribution, confidence, label, signals}

POST /appeal {content_id, creator_reasoning}
   ├─► store.set_status(content_id, "under_review")   # mutable status
   ├─► store.append_log("appeal", reasoning)          # alongside original, append-only
   └─► response {content_id, status: "under_review"}

GET /log ──► store.recent_log() ──► {entries: [...]}  (≥3 structured entries)
```

Submission flow: raw text fans out to both signals in parallel-ish (sequential calls), their
two scores combine into one `p_ai`, which maps to an attribution band + the reader-facing
label; everything persists (current status in `submissions`, the event in append-only
`audit_log`) before the JSON response. Appeal flow: looks up the content, flips its status to
`under_review`, appends an appeal event carrying the creator's reasoning next to the original
decision, and confirms — no re-classification.

Storage = one SQLite file (`provenance.db`), two tables: `submissions` (mutable `status`) and
`audit_log` (append-only events). Split on purpose so appeals can *update* status while the log
*keeps* full history.

## AI Tool Plan

Honest about it: I (the developer) am directing an AI coding tool to generate implementation
code from this spec, then reviewing/editing before use. Per milestone:

**M3 — submission endpoint + signal 1.**
- Provide: §1 (detection signals, LLM part) + the Architecture diagram.
- Ask for: Flask app skeleton with `POST /submit` stub + the `llm_signal(text)` function
  (Groq call, fixed-format prompt, regex parse, fail-soft).
- Verify: call `llm_signal` directly on 2–3 inputs and inspect the parsed `p_ai` *before*
  wiring it into the route; confirm the route returns the hardcoded shape first.

**M4 — signal 2 + confidence scoring.**
- Provide: §1 (stylometry) + §2 (uncertainty) + diagram.
- Ask for: `stylometry_signal(text)` (the 3 metrics → `p_ai_style`) + `combine()`.
- Verify: that the generated `combine()` actually uses my `0.7/0.3` weights and `0.75/0.40`
  thresholds — AI tends to silently invent reasonable-looking but wrong numbers. Run the 4
  test inputs and check scores spread and match intuition.

**M5 — production layer.**
- Provide: §3 (label variants, exact text) + §4 (appeals) + diagram.
- Ask for: `label_for(p_ai)` mapping to the 3 exact label strings + `POST /appeal` endpoint.
- Verify: ask it to print all 3 variants and confirm the text matches §3 character-for-
  character; confirm an appeal flips status to `under_review` and lands in the log before
  calling it done.

Stretch features: skipping all for this submission. Will update this section before starting
any.
