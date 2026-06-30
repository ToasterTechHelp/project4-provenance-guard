import os

from dotenv import load_dotenv

load_dotenv()

# --- Groq ---
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
LLM_MODEL = "llama-3.3-70b-versatile"

# --- Storage ---
DB_PATH = os.getenv("DB_PATH", "provenance.db")

# --- Scoring (see planning.md §1, §2) ---
# Combined p_ai = LLM_WEIGHT * p_ai_llm + STYLE_WEIGHT * p_ai_style.
# LLM weighted higher: it reads meaning; stylometry is noisy.
LLM_WEIGHT = 0.7
STYLE_WEIGHT = 0.3

# Asymmetric thresholds: "likely_ai" is hard to reach on purpose, because a
# false positive (calling a human's work AI) is the worst outcome on a writing
# platform. The "uncertain" band is wide so ambiguous text doesn't get accused.
AI_THRESHOLD = 0.75       # p_ai >= this  -> likely_ai
HUMAN_THRESHOLD = 0.40    # p_ai <  this  -> likely_human
# between the two -> uncertain

# --- Rate limiting (see README for reasoning) ---
SUBMIT_RATE_LIMIT = "10 per minute;100 per day"
