"""Exercise controls and compare displayed values with the saved run."""

import json
import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = os.getenv("EXPERIMENTLAB_SOURCE", "real")
RESULTS = ROOT / "reports" / ("synthetic" if SOURCE == "synthetic" else "") / "results.json"
pytestmark = pytest.mark.skipif(not RESULTS.is_file(), reason="Generate the report first.")


def app():
    instance = AppTest.from_file(str(ROOT / "app" / "app.py"), default_timeout=60).run()
    assert not instance.exception and not instance.error
    return instance


def metrics(instance):
    assert not instance.exception and not instance.error
    return {item.label: item.value for item in instance.metric}


def open_page(section):
    instance = app()
    instance.radio(key="section").set_value(section).run()
    assert not instance.exception and not instance.error
    return instance


def test_sections_and_downloads():
    a = app()
    assert a.radio(key="section").options == [
        "Study", "Experiment", "Targeting", "Budget", "Evaluation", "Verification", "Dashboard"
    ]
    assert any("Simulated customers" in item.value for item in a.warning) == (SOURCE == "synthetic")
    a.button(key="open_study").click().run()
    assert a.radio(key="section").value == "Experiment"
    for label in ("Experiment", "Budget", "Evaluation", "Verification"):
        a.radio(key="section").set_value(label).run()
        assert not a.exception and len(a.get("download_button")) == 1


def test_dashboard_switches_budget_and_group():
    a = app()
    a.button(key="open_bi").click().run()
    assert a.radio(key="section").value == "Dashboard" and not a.exception
    assert len(a.get("download_button")) == int(SOURCE == "real")
    r = json.loads(RESULTS.read_text(encoding="utf-8"))
    for arm, fraction in [("A", 0.3), ("B", 0.0), ("B", 1.0), ("B", 0.35)]:
        a.selectbox(key="campaign").select(arm)
        a.select_slider(key="dashboard_share").set_value(fraction).run()
        assert not a.exception
        html = " ".join(h.proto.body for h in a.get("html"))
        row = next(b for b in r["budgets"][arm] if b["q"] == fraction)
        assert f"{row['k']:,} / {row['N']:,}" in html
        assert f"{row['policies']['uplift']['purchase_gain_per_eligible'] * 10000:+.1f}" in html
    a.radio(key="section").set_value("Targeting").run()
    assert a.selectbox(key="campaign").value == "B"


def test_powerbi_archive_and_embed():
    import sys
    import io
    from zipfile import ZipFile
    sys.path.insert(0, str(ROOT / "app"))
    from dashboard import report_url
    from experimentlab.desktop import powerbi_zip
    link = "https://app.powerbi.com/reportEmbed?reportId=example"
    assert report_url(link) == link
    assert not report_url(link.replace(".com/", ".com.example.org/"))
    assert not report_url(link + "&access_token=value")
    assert not report_url("https://app.powerbi.com/view?r=public")
    assert not report_url("")
    with ZipFile(io.BytesIO(powerbi_zip(ROOT))) as z:
        assert z.testzip() is None
        assert "ExperimentLab.pbip" in z.namelist()
        assert sum(n.endswith("/page.json") for n in z.namelist()) == 3
        assert not any(".pbi/" in n or n.endswith(".parquet") for n in z.namelist())


def test_budget_updates_values_without_fitting(monkeypatch):
    from experimentlab import models

    monkeypatch.setattr(models, "fit_campaign", lambda *args: pytest.fail("App tried to retrain"))
    r = json.loads(RESULTS.read_text(encoding="utf-8"))
    a = open_page("Budget")
    for q in (0.0, 0.1, 1.0, 0.30):
        a.select_slider(key="budget").set_value(q).run()
        values = metrics(a)
        point = next(row for row in r["budgets"][r["run"]["primary_campaign"]] if row["q"] == q)
        spend = point["policies"]["uplift"]["spend_gain_per_eligible"] * 10000
        assert values["Incremental spend"] == "$" + f"{spend:,.2f}"
        assert values["Net contribution"] == "$" + f"{spend * 0.30 - int(10000 * q) * 0.1:,.2f}"
    a.selectbox(key="strategy").select("none").run()
    assert metrics(a)["Contacts"] == "0"
    assert metrics(a)["Break-even per email"] == "N/A"
    a.selectbox(key="strategy").select("uplift").run()
    a.number_input(key="audience").set_value(0).run()
    assert metrics(a)["Net contribution"] == "$0.00"


def test_campaign_and_reveal():
    a = open_page("Experiment")
    a.selectbox(key="campaign").select("B").run()
    r = json.loads(RESULTS.read_text(encoding="utf-8"))
    delta = r["experiment"]["arms"]["B"]["conversion_diff_pp"]
    assert metrics(a)["Difference"] == f"{delta:+.2f} pp"
    a.radio(key="section").set_value("Targeting").run()
    if r["targeting"]["B"]["example"]:
        assert not any("Actual assignment" in m.value for m in a.markdown)
        a.toggle(key="reveal_B").set_value(True).run()
        assert any("Actual assignment" in m.value for m in a.markdown)


def test_fault_zero_and_reset():
    before = RESULTS.read_bytes()
    a = open_page("Verification")
    a.toggle(key="denom").set_value(True).run()
    assert metrics(a)["Email minus control"] == "-2.50 pp"
    for kind in ("biased_removal", "drop_from_A", "duplicate_buyers", "visitor_filter", "spend_erased"):
        a.selectbox(key="fault").select(kind).run()
        assert metrics(a)["Full check"] == "Blocked"
    a.selectbox(key="severity").select(0.0).run()
    assert "Full check" not in metrics(a)
    a.button(key="reset").click().run()
    assert a.selectbox(key="fault").value == "clean"
    assert metrics(a)["Email minus control"] == "+0.50 pp"
    assert RESULTS.read_bytes() == before
