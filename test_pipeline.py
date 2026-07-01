"""Standalone calibration harness (Milestone 4 verification).

Runs the detection pipeline on deliberately chosen inputs spanning the
confidence range and prints both individual signal scores plus the fused
result, so you can see the scoring produces meaningful variation rather than a
constant. Run with:  python test_pipeline.py

Works with or without a GROQ_API_KEY (falls back to the lexical proxy).
"""

from detection import classify
from labels import build_label

CASES = {
    "Clearly AI-generated": (
        "Artificial intelligence represents a transformative paradigm shift in "
        "modern society. It is important to note that while the benefits of AI "
        "are numerous, it is equally essential to consider the ethical "
        "implications. Furthermore, stakeholders across various sectors must "
        "collaborate to ensure responsible deployment."
    ),
    "Clearly human-written (casual)": (
        "ok so i finally tried that new ramen place downtown and honestly? "
        "underwhelming. the broth was fine but they put WAY too much sodium in "
        "it and i was thirsty for like three hours after. my friend got the "
        "spicy version and said it was better. probably won't go back unless "
        "someone drags me there"
    ),
    "Borderline: formal human writing": (
        "The relationship between monetary policy and asset price inflation has "
        "been extensively studied in the literature. Central banks face a "
        "fundamental tension between their mandate for price stability and the "
        "unintended consequences of prolonged low interest rates on equity and "
        "real estate valuations."
    ),
    "Borderline: lightly edited AI output": (
        "I've been thinking a lot about remote work lately. There are genuine "
        "tradeoffs — flexibility and no commute on one side, isolation and "
        "blurred work-life boundaries on the other. Studies show productivity "
        "varies widely by individual and role type."
    ),
}


def main():
    print("=" * 78)
    for name, text in CASES.items():
        r = classify(text)
        label = build_label(r["attribution"], r["confidence"])
        print(f"\n### {name}")
        print(f"  llm_score      : {r['llm_score']:.3f}  ({r['signals']['llm']['source']})")
        print(f"  style_score    : {r['style_score']:.3f}")
        print(f"  disagreement   : {r['disagreement']:.3f}")
        print(f"  ai_probability : {r['ai_probability']:.3f}  (fused)")
        print(f"  attribution    : {r['attribution']}")
        print(f"  confidence     : {r['confidence']:.3f}")
        print(f"  label variant  : {label['variant']}")
    print("\n" + "=" * 78)


if __name__ == "__main__":
    main()
