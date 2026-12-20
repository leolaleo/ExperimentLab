"""Build a portable import model from the aggregate campaign results."""

import csv
import hashlib
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
REPORTS = BASE.parent / "reports"
EXPORTS = BASE / "exports"
NUM = {"text": "string", "whole": "int64", "decimal": "double"}
M_TYPE = {"text": "type text", "whole": "Int64.Type", "decimal": "type number"}
COUNT, RATE, POINTS = "#,0", "0.00%", '+0.00" pp";-0.00" pp";0.00" pp"'
GAIN, MONEY = '+0.0;-0.0;0.0', '"$"#,0.00;("$"#,0.00);"$"0.00'


def read_rows(file):
    with file.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def table(name, fields, rows, measures):
    """Literal rows keep the report usable after a clone, without a local CSV path."""
    columns = []
    for label, kind in fields:
        col = dict(name=label, dataType=NUM[kind], sourceColumn=label, summarizeBy="none")
        if label == "Share":
            col["formatString"] = "0%"
        columns.append(col)

    def m_list(values):
        return "{" + ", ".join(json.dumps(x, allow_nan=False) for x in values) + "}"

    types = ", ".join('{"' + key + '", ' + M_TYPE[typ] + "}" for key, typ in fields)
    m = ["let", "    Source = #table(" + m_list([f[0] for f in fields]) + ", {"]
    m += ["        " + m_list(row) + ("," if i + 1 < len(rows) else "") for i, row in enumerate(rows)]
    m += ["    }),", '    Typed = Table.TransformColumnTypes(Source, {' + types + '}, "en-US")',
          "in", "    Typed"]
    metrics = []
    for label, formula, fmt in measures:
        spec = dict(name=label, expression=formula)
        if fmt:
            spec["formatString"] = fmt
        metrics.append(spec)
    return dict(name=name, columns=columns, measures=metrics,
                partitions=[dict(name=name, mode="import", source=dict(type="m", expression=m))])


def model():
    raw = (REPORTS / "results.json").read_bytes()
    run_id = hashlib.sha256(raw).hexdigest()[:16]
    results = json.loads(raw)
    if results["run"]["data_source"] != "real":
        raise ValueError("The report requires a real Hillstrom run.")

    def records(stem):
        rows = read_rows(EXPORTS / (stem + ".csv"))
        if {r["run_id"] for r in rows} != {run_id}:
            raise ValueError(f"Stale export: {stem}. Run build_exports.py first.")
        return rows

    labels = {"control": "No email", "A": "A   Men's merchandise", "B": "B   Women's merchandise"}
    arms = table("Experiment", [("Group", "text"), ("Customers", "whole"), ("Buyers", "whole")],
                 [[labels[r["arm"]], int(r["assigned"]), int(float(r["buyers"]))]
                  for r in records("arm_totals")], [
        ("Assigned customers", "CALCULATE(SUM('Experiment'[Customers]), REMOVEFILTERS('Experiment'))", COUNT),
        ("Assigned", "SUM('Experiment'[Customers])", COUNT),
        ("Purchased", "SUM('Experiment'[Buyers])", COUNT),
        ("Purchase rate", "DIVIDE([Purchased], [Assigned])", RATE),
    ])

    contrasts = table("Campaigns", [("Campaign", "text"), ("Difference", "decimal"),
                                    ("Lower", "decimal"), ("Upper", "decimal")],
                      [[r["campaign"], float(r["diff_pp"]), float(r["ci_low_pp"]), float(r["ci_high_pp"])]
                       for r in records("campaign_contrasts")], [
        ("Active campaign", """IF(NOT ISFILTERED('Campaigns'[Campaign]), "A", SELECTEDVALUE('Campaigns'[Campaign]))""", None),
        ("A lift", """CALCULATE(MAX('Campaigns'[Difference]), 'Campaigns'[Campaign] = "A")""", POINTS),
        ("B lift", """CALCULATE(MAX('Campaigns'[Difference]), 'Campaigns'[Campaign] = "B")""", POINTS),
        ("Change", "SELECTEDVALUE('Campaigns'[Difference])", POINTS),
        ("Low", "SELECTEDVALUE('Campaigns'[Lower])", POINTS),
        ("High", "SELECTEDVALUE('Campaigns'[Upper])", POINTS),
    ])

    grid = records("policy_by_budget")
    keys = {(r["campaign"], float(r["budget"]), r["policy"]) for r in grid}
    shares = sorted({k[1] for k in keys})
    if len(grid) != len(keys) or len(keys) != 8 * len(shares) or 0.30 not in shares:
        raise ValueError("Expected four lists per campaign and budget, including 30%.")
    budgets = table("Budgets", [("Share", "decimal")], [[b] for b in shares], [
        ("Active budget", "IF(NOT ISFILTERED('Budgets'[Share]), 0.30, SELECTEDVALUE('Budgets'[Share]))", "0%"),
        ("Scenario", 'IF(NOT ISBLANK([Active campaign]) && NOT ISBLANK([Active budget]), '
         '[Active campaign] & "   /   " & FORMAT([Active budget], "0%"), "Select one value")', None),
        ("Planned emails", "IF(NOT ISBLANK([Active budget]), ROUND(10000 * [Active budget], 0))", COUNT),
    ])

    names = {"recent_buyers": "Recent buyers", "random": "Random", "uplift": "Uplift",
             "propensity": "Purchase probability"}
    values = ["purchase_gain_per_10k", "purchase_low", "purchase_high",
              "spend_gain_per_10k", "spend_low", "spend_high"]
    support = {(c, round(b["q"], 8), p): v["low_evidence"]
               for c, blocks in results["budgets"].items()
               for b in blocks for p, v in b["policies"].items()}
    rows = []
    for r in grid:
        arm, share, key = r["campaign"], float(r["budget"]), r["policy"]
        sparse = support[(arm, round(share, 8), key)]
        flag = "Sparse" if sparse else ("Expected" if key == "random" else "")
        rows.append([arm, share, names[key], int(r["selected"]), int(r["eligible"]),
                     *[float(r[col]) for col in values], flag])

    # Apply the default scenario if both slicers are cleared. Multiple choices return blank.
    def at_scenario(column):
        return (f"VAR chosenArm = [Active campaign] VAR chosenShare = [Active budget] "
                f"RETURN IF(NOT ISBLANK(chosenArm) && NOT ISBLANK(chosenShare), "
                f"CALCULATE(SELECTEDVALUE('Rankings'[{column}]), "
                f"'Rankings'[Campaign] = chosenArm, 'Rankings'[Share] = chosenShare))")

    def by_list(column):
        return "IF(HASONEVALUE('Rankings'[List]), " + at_scenario(column) + ")"

    fields = [("Campaign", "text"), ("Share", "decimal"), ("List", "text"),
              ("Selected", "whole"), ("Eligible", "whole")]
    fields += [(key, "decimal") for key in values] + [("Evidence", "text")]
    metrics = [
        ("Evaluation contacts", at_scenario("Selected"), COUNT),
        ("Evaluation customers", at_scenario("Eligible"), COUNT),
        ("Extra buyers", by_list(values[0]), GAIN),
        ("Buyers low", by_list(values[1]), GAIN),
        ("Buyers high", by_list(values[2]), GAIN),
        ("Support", by_list("Evidence"), None),
    ]
    for label, column in zip(("Net USD", "Net low", "Net high"), values[3:]):
        metrics.append((label, f"VAR sales = {by_list(column)} "
                        "RETURN IF(NOT ISBLANK(sales), sales * 0.30 - [Planned emails] * 0.10)", MONEY))
    policies = table("Rankings", fields, rows, metrics)

    checks = table("Verification", [("Check", "text"), ("Detected", "whole"), ("Faults", "whole"),
                                    ("Alerts", "whole"), ("Clean", "whole")],
                   [["Full checks" if r["checker"] == "full" else "Allocation only",
                     *[int(r[k]) for k in ("faults_detected", "n_faulty", "false_alarms", "n_clean")]]
                    for r in records("verification_scenarios")], [
        ("Detection rate", "DIVIDE(SUM('Verification'[Detected]), SUM('Verification'[Faults]))", "0%"),
        ("False alerts", "SUM('Verification'[Alerts])", COUNT),
    ])

    splits = read_rows(REPORTS / "split_sensitivity_A.csv")
    sensitivity = table("Splits", [("Seed", "text"), ("Delta", "decimal")],
                        [[r["seed"], float(r["uplift_minus_recency"])] for r in splits], [
        ("Uplift minus recent buyers", "SELECTEDVALUE('Splits'[Delta])", GAIN),
        ("Wins", "COUNTROWS(FILTER(ALL('Splits'), 'Splits'[Delta] > 0)) + 0", COUNT),
        ("Ties", "COUNTROWS(FILTER(ALL('Splits'), 'Splits'[Delta] = 0)) + 0", COUNT),
        ("Losses", "COUNTROWS(FILTER(ALL('Splits'), 'Splits'[Delta] < 0)) + 0", COUNT),
    ])

    return {
        "name": "ExperimentLab", "compatibilityLevel": 1600,
        "model": {
            "culture": "en-US", "defaultPowerBIDataSourceVersion": "powerBI_V3",
            "sourceQueryCulture": "en-US",
            "tables": [arms, contrasts, budgets, policies, checks, sensitivity],
            "relationships": [
                dict(name="Campaign selection", fromTable="Rankings", fromColumn="Campaign",
                     toTable="Campaigns", toColumn="Campaign", crossFilteringBehavior="oneDirection"),
                dict(name="Budget selection", fromTable="Rankings", fromColumn="Share",
                     toTable="Budgets", toColumn="Share", crossFilteringBehavior="oneDirection"),
            ],
            "annotations": [{"name": "ExperimentLabRun", "value": run_id}],
        },
    }
