"""Load and hash the frozen analysis plan.

The plan lives in config/analysis.yml and is read once per run. Its hash goes into run
metadata so a reader can tell whether two runs used the same decisions.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
import json
import math
from pathlib import Path

import yaml

# The package lives in src/experimentlab/; the project root is three levels up.
ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "analysis.yml"
SQL_DIR = ROOT / "sql"
REPORTS = ROOT / "reports"
ARTIFACTS = REPORTS / "artifacts"
RAW_REAL = ROOT / "data" / "raw"
RAW_SYNTH = ROOT / "data" / "synthetic"

HILLSTROM_FIELDS = [
    "recency",
    "history_segment",
    "history",
    "mens",
    "womens",
    "zip_code",
    "newbie",
    "channel",
    "segment",
    "visit",
    "conversion",
    "spend",
]


@dataclass(frozen=True)
class Plan:
    """A thin typed view over the YAML plan plus its content hash."""

    raw: dict
    config_hash: str

    @property
    def seed(self) -> int:
        return int(self.raw["seed"])

    @property
    def campaigns(self) -> dict:
        return self.raw["campaigns"]

    @property
    def features(self) -> list[str]:
        return list(self.raw["features"])

    @property
    def categorical(self) -> list[str]:
        return list(self.raw["categorical"])

    @property
    def numeric(self) -> list[str]:
        return list(self.raw["numeric"])

    @property
    def capacity(self) -> float:
        return float(self.raw["targeting"]["capacity"])

    @property
    def primary_campaign(self) -> str:
        return self.raw["targeting"]["primary_campaign"]

    @property
    def assignment_probability(self) -> float:
        return float(self.raw["assignment_probability"])

    def __getitem__(self, key):
        return self.raw[key]


def load_plan(path: str | Path = CONFIG_PATH, seed: int | None = None) -> Plan:
    """Hash effective settings including CLI overrides."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if seed is not None:
        raw["seed"] = seed
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
    plan = Plan(raw, digest)
    allowed = {"recency", "history", "mens", "womens", "newbie", "zip_code", "channel"}
    features = plan.numeric + plan.categorical
    if (
        set(features) != set(plan.features)
        or not set(features) <= allowed
        or len(features) != len(set(features))
        or len(plan.features) != len(features)
    ):
        raise ValueError("Check the pre-campaign feature list and column types.")
    if plan.campaigns != {"A": "Mens E-Mail", "B": "Womens E-Mail", "control": "No E-Mail"}:
        raise ValueError("Campaign labels must match the Hillstrom design.")
    if plan.assignment_probability != 1 / 3 or plan.primary_campaign not in ("A", "B"):
        raise ValueError("Expected three equal arms.")
    fractions = [raw["split"][key] for key in ("train", "validation", "evaluation")]
    if min(fractions) <= 0 or not math.isclose(sum(fractions), 1.0):
        raise ValueError("Split fractions must be positive and sum to one.")
    if not 0 <= plan.seed < 2**32 or not 0 <= plan.capacity <= 1:
        raise ValueError("Invalid seed or targeting capacity.")
    if raw["inference"]["bootstrap_replicates"] < 1:
        raise ValueError("At least one bootstrap replicate is required.")
    return plan
