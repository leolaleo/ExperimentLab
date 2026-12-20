"""Load the Hillstrom experiment, snapshot it, and build the working tables.

Design choices worth defending:
  * There is no stable customer id in this release, so we assign a technical
    row_id from source row position. It is unique within one file only. Identical
    customer profiles can be legitimate and are kept.
  * Assignments and outcomes are held as separate tables and joined left from
    assignments, with a cardinality check. A missing outcome is unknown; a
    recorded zero is an observation.
  * A trusted manifest (source, hash, rows, assignment counts, field meanings) is
    recorded before any deliberate corruption in the verification module.
"""

from __future__ import annotations

import gzip
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

from .config import HILLSTROM_FIELDS, RAW_REAL, SQL_DIR
from .config import Plan
from . import synth

MIRROR_URL = (
    "https://github.com/maks-sh/scikit-uplift-data/releases/download/"
    "hillstrom-v1/hillstorm_no_indices.csv.gz"
)
CACHE = RAW_REAL / "hillstrom.csv.gz"


@dataclass(frozen=True)
class Cohort:
    """The trusted, immutable snapshot plus its manifest."""

    data: pd.DataFrame  # row_id, features, arm, segment, outcomes
    manifest: dict

    @property
    def row_count(self) -> int:
        return len(self.data)


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def _looks_like_csv(text: str) -> bool:
    head = text.lstrip()[:400].lower()
    if head.startswith("<!doctype") or head.startswith("<html"):
        return False
    return "recency" in head and "segment" in head


def _read_csv_bytes(raw: bytes, name: str) -> pd.DataFrame:
    if raw.startswith(b"\x1f\x8b"):
        text = gzip.decompress(raw).decode("utf-8-sig")
    else:
        text = raw.decode("utf-8-sig")
    if not _looks_like_csv(text):
        raise ValueError(f"{name} does not look like the Hillstrom CSV (got an error page?).")
    return pd.read_csv(io.StringIO(text))


def _download_mirror(dest: Path) -> Path:
    import urllib.request

    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(MIRROR_URL, timeout=60) as resp:
        raw = resp.read()
    # Validate before caching so a bad download is never trusted.
    _validate(_read_csv_bytes(raw, "hillstrom.csv.gz"))
    dest.write_bytes(raw)
    return dest


REFERENCE_HASH = "00a6a868e05a9ffe7382da51629f6d6dce88c5acfc945e79d314ebc78fd3a2c0"


def _validate(frame):
    if frame.shape != (64000, 12) or set(frame.columns) != set(HILLSTROM_FIELDS):
        raise ValueError(f"Expected 64,000 rows and the 12 Hillstrom fields. Found {frame.shape}.")
    frame = frame[HILLSTROM_FIELDS].copy()
    if source_hash(frame) != REFERENCE_HASH:
        raise ValueError(
            "File differs from the reference Hillstrom release. "
            "Use the original CSV or gzip without sorting or editing rows."
        )
    return frame


def load_raw(source="real", csv=None, seed=42):
    """Download once when no local file exists. Simulation requires an explicit request."""
    if source == "synthetic" and csv is None:
        return synth.generate(seed=seed)
    if source != "real":
        raise ValueError("Choose real or synthetic and pass a file only for real data.")
    path = Path(csv).expanduser() if csv is not None else CACHE
    if csv is None and not path.is_file():
        try:
            _download_mirror(path)
        except (OSError, ValueError, EOFError) as error:
            raise RuntimeError(
                f"Download Hillstrom manually and save it as {CACHE} or pass --csv. Source: {MIRROR_URL}"
            ) from error
    return _validate(_read_csv_bytes(path.read_bytes(), path.name))


def source_hash(frame: pd.DataFrame) -> str:
    """A stable content hash of the ordered raw rows."""
    payload = frame[HILLSTROM_FIELDS].to_csv(index=False, lineterminator="\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


# --------------------------------------------------------------------------- #
# Snapshot and tables
# --------------------------------------------------------------------------- #
def build_cohort(frame: pd.DataFrame, plan: Plan, source: str, csv: str | None = None) -> Cohort:
    """Assign row_id, map arms, join assignments to outcomes, build the manifest."""
    frame = frame.reset_index(drop=True).copy()
    s_hash = source_hash(frame)
    frame.insert(0, "row_id", range(len(frame)))

    segment_to_arm = {
        plan.campaigns["A"]: "A",
        plan.campaigns["B"]: "B",
        plan.campaigns["control"]: "control",
    }
    unknown = set(frame["segment"].unique()) - set(segment_to_arm)
    if unknown:
        raise ValueError(f"Unexpected segment labels: {sorted(unknown)}")
    frame["arm"] = frame["segment"].map(segment_to_arm)

    # Separate assignment and outcome tables, then left join and check cardinality.
    assignments = frame[["row_id", "arm", "segment"] + plan.features].copy()
    outcomes = frame[["row_id", "visit", "conversion", "spend"]].copy()
    cohort = join_outcomes(assignments, outcomes)
    if len(cohort) != len(assignments):
        raise ValueError("Join changed the row count (duplicate outcome keys?).")
    if cohort[["visit", "conversion", "spend"]].isna().any().any():
        raise ValueError("Missing outcome after join; a missing outcome is unknown, not zero.")

    counts = cohort["arm"].value_counts().to_dict()
    manifest = {
        "source": source,
        "csv": Path(csv).name if csv else None,
        "source_sha256": s_hash,
        "rows": int(len(cohort)),
        "assignments": {k: int(v) for k, v in counts.items()},
        "segment_map": segment_to_arm,
        "fields": {
            "recency": "months since last purchase",
            "history": "prior 12-month spend (USD)",
            "history_segment": "prior-spend band (reporting only)",
            "mens": "bought mens merchandise in prior year (0/1)",
            "womens": "bought womens merchandise in prior year (0/1)",
            "newbie": "new customer in prior 12 months (0/1)",
            "zip_code": "area type (Urban/Surburban/Rural)",
            "channel": "prior purchase channel",
            "segment": "assigned email arm",
            "visit": "visited site within two weeks (0/1)",
            "conversion": "purchased within two weeks (0/1)",
            "spend": "USD spent within two weeks (0 for non-buyers)",
        },
    }
    return Cohort(data=cohort, manifest=manifest)


# --------------------------------------------------------------------------- #
# SQL summaries (DuckDB over the in-memory snapshot)
# --------------------------------------------------------------------------- #
def _sql(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


def arm_summary(cohort: Cohort) -> pd.DataFrame:
    with duckdb.connect() as con:
        con.register("cohort", cohort.data)
        return con.execute(_sql("arm_summary.sql")).df()


def channel_summary(cohort: Cohort) -> pd.DataFrame:
    with duckdb.connect() as con:
        con.register("cohort", cohort.data)
        return con.execute(_sql("channel_breakdown.sql")).df()


def reconcile(cohort: Cohort) -> pd.DataFrame:
    """Confirm the per-arm SQL totals add up to the whole snapshot."""
    with duckdb.connect() as con:
        con.register("cohort", cohort.data)
        return con.execute(_sql("reconcile.sql")).df()


def join_outcomes(assignments, outcomes):
    if set(assignments.row_id) != set(outcomes.row_id):
        raise ValueError("Unmatched assignment and outcome keys.")
    return assignments.merge(outcomes, on="row_id", how="left", validate="one_to_one")


def check_sql(raw, cohort):
    """Compare the SQL summaries with independent totals from the original file."""
    from pandas.testing import assert_frame_equal

    expected = (
        raw.groupby("segment")
        .agg(
            assigned=("segment", "size"),
            visitors=("visit", "sum"),
            buyers=("conversion", "sum"),
            total_spend=("spend", "sum"),
        )
        .rename(index=cohort.manifest["segment_map"])
        .rename_axis("arm")
        .sort_index()
    )
    observed = arm_summary(cohort).set_index("arm").sort_index()
    assert_frame_equal(
        observed[list(expected)],
        expected,
        check_dtype=False,
        check_index_type=False,
        atol=0.0001,
        rtol=0,
    )
    if reconcile(cohort).iloc[0]["distinct_keys"] != len(raw):
        raise ValueError("Row keys changed during the join.")
