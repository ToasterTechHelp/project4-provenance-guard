"""Confidence scoring + transparency label (planning.md §2, §3)."""

from config import (
    AI_THRESHOLD,
    HUMAN_THRESHOLD,
    LLM_WEIGHT,
    STYLE_WEIGHT,
)


def combine(p_ai_llm: float, p_ai_style: float) -> float:
    """Weighted blend of the two signals into a single p_ai in [0,1].

    LLM weighted higher (0.7) because it reads meaning; stylometry (0.3) is
    noisier but can nudge a borderline LLM call. With these weights the LLM
    alone (0.7 * 1.0 = 0.70) cannot cross the 0.75 "likely_ai" bar — stylometry
    has to agree too. One signal can't convict.
    """
    return round(LLM_WEIGHT * p_ai_llm + STYLE_WEIGHT * p_ai_style, 3)


def attribution_for(p_ai: float) -> str:
    if p_ai >= AI_THRESHOLD:
        return "likely_ai"
    if p_ai < HUMAN_THRESHOLD:
        return "likely_human"
    return "uncertain"


def label_for(p_ai: float) -> dict:
    """Map p_ai to {attribution, label} with the exact text from planning.md §3.

    `confidence` shown to the reader is the strength of the stated claim, so the
    percentage always agrees with the words.
    """
    attribution = attribution_for(p_ai)

    if attribution == "likely_ai":
        pct = round(p_ai * 100)
        label = (
            f"🤖 Likely AI-generated. Our checks strongly suggest this text was "
            f"produced by AI (confidence: {pct}%). The creator can appeal this if "
            f"they believe it's wrong."
        )
    elif attribution == "likely_human":
        pct = round((1 - p_ai) * 100)
        label = (
            f"✍️ Likely human-written. Our checks found no strong signs of AI "
            f"generation (confidence: {pct}%)."
        )
    else:  # uncertain
        pct = round(p_ai * 100)
        label = (
            f"❓ Can't say for sure. Our checks were mixed on whether this is human- "
            f"or AI-written, so we're not labeling it either way (AI-likelihood: "
            f"{pct}%). Treat this as inconclusive."
        )

    return {"attribution": attribution, "label": label}
