"""Central configuration and tuning constants for Provenance Guard.

Keeping the thresholds and weights in one place makes the calibration
described in planning.md auditable: every "magic number" the pipeline
uses lives here with a comment explaining why.
"""

import os

from dotenv import load_dotenv

load_dotenv()

# --- Groq (Detection Signal 1) -------------------------------------------
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

# --- Storage --------------------------------------------------------------
DB_PATH = os.getenv("PROVENANCE_DB", "provenance.db")

# --- Signal fusion --------------------------------------------------------
# The LLM signal is the more informative of the two, so it carries more
# weight. Stylometry is a cheap, independent structural check that keeps the
# system honest when the LLM is over-confident.
WEIGHT_LLM = 0.65
WEIGHT_STYLE = 0.35

# --- Decision thresholds (on the fused AI-probability) --------------------
# Asymmetric on purpose: labeling a human's work as AI is the worst outcome
# on a writing platform, so we demand a HIGH fused score before we say
# "likely AI" (0.70), but accept "likely human" more readily (<= 0.45).
# Everything in between is surfaced honestly as "uncertain".
THRESHOLD_AI = 0.70
THRESHOLD_HUMAN = 0.40

# --- Rate limiting --------------------------------------------------------
# See README for the full reasoning behind these numbers.
SUBMIT_RATE_LIMIT = "10 per minute;100 per day"

# --- Attribution labels (internal codes) ----------------------------------
ATTR_AI = "likely_ai"
ATTR_HUMAN = "likely_human"
ATTR_UNCERTAIN = "uncertain"
