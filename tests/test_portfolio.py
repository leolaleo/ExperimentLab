"""Reconcile published figures with their Python source and check notebook drift."""
import ast
import base64
import csv
import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
PBIP = ROOT / "powerbi" / "project"
MODEL = PBIP / "ExperimentLab.SemanticModel" / "model.bim"
PAGES = PBIP / "ExperimentLab.Report" / "definition" / "pages"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_embedded_sources():
    notebook = ROOT / "notebooks/ExperimentLab_Studio.ipynb"
    if not notebook.is_file():
        pytest.skip("A standalone Colab session has no local notebook file.")
    embedded = {}
    for cell in load(notebook)["cells"]:
        text = "".join(cell["source"])
        if cell["cell_type"] != "code" or "\nsource_file(" not in text:
            continue
        call = ast.parse(text).body[0].value
        assert call.func.id == "source_file"
        path, body = map(ast.literal_eval, call.args)
        assert path not in embedded
        assert (ROOT / path).read_text(encoding="utf-8") == body, path
        embedded[path] = body

    art = next(c for c in load(notebook)["cells"] if c["id"] == "el-artwork")
    tree = ast.parse("".join(art["source"]))
    encoded = next(n for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "encoded")
    assert base64.b64decode(ast.literal_eval(encoded.value)) == (ROOT / "app/assets/post.webp").read_bytes()

    for pattern in ("src/experimentlab/*.py", "app/*.css", "app/*.py", "tests/*.py", "config/*.yml",
                    "sql/*.sql", "powerbi/*.py", "analysis/*.py", "README.md"):
        for file in ROOT.glob(pattern):
            assert file.relative_to(ROOT).as_posix() in embedded, file


def model_tables():
    model = load(MODEL)["model"]
    run_id = hashlib.sha256((REPORTS / "results.json").read_bytes()).hexdigest()[:16]
    assert {"name": "ExperimentLabRun", "value": run_id} in model["annotations"]
    return {table["name"]: table for table in model["tables"]}


def m_rows(table):
    # The import model has a flat, typed Power Query table for each aggregate.
    lines = table["partitions"][0]["source"]["expression"]
    rows = []
    for line in lines:
        if line.startswith("        {"):
            row = json.loads("[" + line.strip().rstrip(",")[1:-1] + "]")
            assert len(row) == len(table["columns"])
            rows.append(row)
    return rows


def test_campaign_and_scenario_numbers():
    r = load(REPORTS / "results.json")
    tables = model_tables()
    totals = m_rows(tables["Experiment"])
    assert sum(row[1] for row in totals) == r["manifest"]["rows"]
    rates = {name.split()[0]: buyers / n for name, n, buyers in totals}
    for arm, diff, lo, hi in m_rows(tables["Campaigns"]):
        assert diff == pytest.approx(100 * (rates[arm] - rates["No"]))
        assert [lo, hi] == pytest.approx(r["experiment"]["arms"][arm]["conversion_ci_pp"])

    policy = {"Recent buyers": "recent_buyers", "Random": "random",
              "Purchase probability": "propensity", "Uplift": "uplift"}
    rows = m_rows(tables["Rankings"])
    grid = {(arm, round(b["q"], 8)): b for arm, group in r["budgets"].items() for b in group}
    assert len(rows) == len({tuple(row[:3]) for row in rows}) == len(grid) * 4
    for arm, share, name, selected, n, *values in rows:
        b = grid[arm, round(share, 8)]
        p = b["policies"][policy[name]]
        assert (selected, n) == (b["k"], b["N"])
        assert (values[-1] == "Sparse") == p["low_evidence"]
        for i, field in ((0, "purchase"), (3, "spend")):
            expected = [p[field + "_gain_per_eligible"], *p[field + "_ci"]]
            assert values[i:i+3] == pytest.approx([x * 10000 for x in expected])
    checks = m_rows(tables["Verification"])
    stats = r["verification"]["confusion"]
    for label, detected, faults, false, controls in checks:
        checker = stats["full" if label == "Full checks" else "allocation"]
        assert (detected, faults) == (checker["faulty_detected"], stats["n_faulty"])
        assert (false, controls) == (checker["clean_flagged"], stats["n_clean"])


def test_split_numbers():
    with (REPORTS / "split_sensitivity_A.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [int(row["seed"]) for row in rows] == list(range(42, 52))
    assert m_rows(model_tables()["Splits"]) == [
        [row["seed"], float(row["uplift_minus_recency"])] for row in rows
    ]
    for row in rows:
        assert float(row["uplift_minus_recency"]) == pytest.approx(
            float(row["uplift"]) - float(row["recent_buyers"]), abs=2e-8)
    base = load(REPORTS / "results.json")
    if base["run"]["seed"] == 42:
        for label in ("uplift", "recent_buyers", "propensity", "random"):
            p = base["targeting"]["A"]["policies"][label]
            assert float(rows[0][label]) == pytest.approx(10000 * p["purchase_gain_per_eligible"], abs=1e-7)


def test_report_pages_and_bindings():
    tables = model_tables()
    root = load(PBIP / "ExperimentLab.pbip")["artifacts"][0]["report"]["path"]
    report = PBIP / root
    link = load(report / "definition.pbir")["datasetReference"]["byPath"]["path"]
    assert (report / link).resolve() == MODEL.parent
    order = load(PAGES / "pages.json")["pageOrder"]
    assert len(order) == 3
    for key in order:
        page = load(PAGES / key / "page.json")
        boxes = []
        for path in sorted((PAGES / key).glob("visuals/*/visual.json")):
            obj = load(path)
            pos = obj["position"]
            x, y = pos["x"], pos["y"]
            right, bottom = x + pos["width"], y + pos["height"]
            assert 0 <= x < right <= page["width"]
            assert 0 <= y < bottom <= page["height"]
            for l, t, r, b in boxes:
                assert x >= r or y >= b or right <= l or bottom <= t, path
            boxes.append((x, y, right, bottom))
            visual = obj["visual"]
            if visual["visualType"] == "textbox":
                continue
            for role in visual["query"]["queryState"].values():
                for item in role["projections"]:
                    ((kind, ref),) = item["field"].items()
                    table = tables[ref["Expression"]["SourceRef"]["Entity"]]
                    assert ref["Property"] in {c["name"] for c in table[kind.lower() + "s"]}
        assert len(boxes) >= 7
