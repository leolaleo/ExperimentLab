"""Hillstrom-shaped synthetic data for tests and offline demonstrations.

The generator mirrors the 12 source fields and the three-arm design. It is used
for the offline demo, for the known-effect sign test, and to create the clean
control scenarios in the verification benchmark. Synthetic results are always
labelled and never substituted into a real run.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import RAW_SYNTH

SEGMENTS = ["Mens E-Mail", "Womens E-Mail", "No E-Mail"]
ZIP_CODES = ["Urban", "Surburban", "Rural"]
CHANNELS = ["Phone", "Web", "Multichannel"]
HISTORY_BANDS = [
    (0, 100, "1) $0 - $100"),
    (100, 200, "2) $100 - $200"),
    (200, 350, "3) $200 - $350"),
    (350, 500, "4) $350 - $500"),
    (500, 750, "5) $500 - $750"),
    (750, 1000, "6) $750 - $1,000"),
    (1000, 1e9, "7) $1,000 +"),
]


def _band(amount: float) -> str:
    for lo, hi, label in HISTORY_BANDS:
        if lo <= amount < hi:
            return label
    return HISTORY_BANDS[-1][2]


def generate(
    n: int = 64000,
    seed: int = 42,
    visit_lift: float = 0.05,
    conversion_lift: float = 0.004,
    spend_lift: float = 0.6,
) -> pd.DataFrame:
    """Generate a Hillstrom-shaped frame with a small, known positive email effect.

    Visit and purchase lifts are probability shifts. Spend lift changes the
    basket in dollars conditional on a purchase. Tests
    use them to confirm that estimators recover a positive direction. Set them to
    zero for a true-null simulation.
    """
    rng = np.random.default_rng(seed)
    recency = rng.integers(1, 13, n)
    history = np.round(np.exp(rng.normal(4.6, 0.75, n)), 2).clip(1, None)
    mens = rng.integers(0, 2, n)
    womens = rng.integers(0, 2, n)
    newbie = rng.integers(0, 2, n)
    zip_code = rng.choice(ZIP_CODES, n, p=[0.45, 0.45, 0.10])
    channel = rng.choice(CHANNELS, n, p=[0.42, 0.45, 0.13])
    segment = rng.choice(SEGMENTS, n)  # roughly equal thirds

    # A pre-campaign propensity to buy, driven only by features known at assignment.
    z = (
        -4.2
        - 0.06 * (recency - 6)
        + 0.0016 * (history - 240)
        + 0.25 * mens
        + 0.20 * womens
        - 0.15 * newbie
    )
    base_visit = 1 / (1 + np.exp(-(z + 2.3)))
    base_conv = 1 / (1 + np.exp(-z))

    emailed = segment != "No E-Mail"
    visit_p = np.clip(base_visit + visit_lift * emailed, 0, 1)
    conv_p = np.clip(base_conv + conversion_lift * emailed, 0, 1)

    # A shared draw preserves each marginal rate and nests purchases inside visits.
    if (conv_p > visit_p).any():
        raise ValueError("Purchase probability cannot exceed visit probability.")
    u = rng.random(n)
    visit = (u < visit_p).astype(int)
    conversion = (u < conv_p).astype(int)
    # Spend only for buyers; emails lift the mean basket slightly.
    basket = np.exp(rng.normal(4.6, 0.5, n)) + spend_lift * emailed
    spend = np.round(conversion * basket, 2)

    frame = pd.DataFrame(
        {
            "recency": recency,
            "history_segment": [_band(h) for h in history],
            "history": history,
            "mens": mens,
            "womens": womens,
            "zip_code": zip_code,
            "newbie": newbie,
            "channel": channel,
            "segment": segment,
            "visit": visit,
            "conversion": conversion,
            "spend": spend,
        }
    )
    return frame


def write(out_dir=RAW_SYNTH, **kwargs) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "hillstrom_synthetic.csv"
    generate(**kwargs).to_csv(path, index=False)
    (out_dir / "SYNTHETIC_DATA.txt").write_text("Generated sample. Not the real experiment.")
    return str(path)
