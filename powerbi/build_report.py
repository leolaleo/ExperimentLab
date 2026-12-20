"""Write the three report pages and local import model for Power BI Desktop."""

import hashlib
import json
from pathlib import Path

from model import model

DEST = Path(__file__).resolve().parent / "project"
REPORT = DEST / "ExperimentLab.Report"
DEFINITION = REPORT / "definition"
SEMANTIC = DEST / "ExperimentLab.SemanticModel"
SCHEMAS = "https://developer.microsoft.com/json-schemas/fabric/"
DEFS = "item/report/definition/"
INK, VERMILION, CHARCOAL, PAPER = "#0B0B0A", "#CB381C", "#393730", "#E8E5DE"


def write(path, value, schema=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if schema:
        value = {"$schema": SCHEMAS + schema + "/schema.json", **value}
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def key(label):
    return hashlib.sha256(label.encode()).hexdigest()[:20]


def literal(value):
    if type(value) is bool:
        v = str(value).lower()
    elif isinstance(value, int):
        v = str(value) + "D"
    else:
        v = "'" + value.replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": v}}}


def color(hex_code):
    return {"solid": {"color": literal(hex_code)}}


def props(**kwargs):
    return [{"properties": kwargs}]


def field(ref):
    # A leading # identifies a column. All numeric results use explicit measures.
    entity, label = ref.lstrip("#").split(".", 1)
    kind = "Column" if ref.startswith("#") else "Measure"
    return {kind: {"Expression": {"SourceRef": {"Entity": entity}}, "Property": label}}


def projection(ref):
    obj = dict(field=field(ref), queryRef=ref.lstrip("#"), nativeQueryRef=ref.split(".")[1])
    if ref.startswith("#"):
        obj["active"] = True
    return obj


class Page:
    def __init__(self, name, heading, subtitle):
        self.name = key(name)
        self.path = DEFINITION / "pages" / self.name
        self.order = 0
        write(self.path / "page.json", dict(
            name=self.name, displayName=name, displayOption="FitToPage", width=1360, height=780,
            objects={"background": props(color=color(PAPER), transparency=literal(0))},
        ), DEFS + "page/2.0.0")
        self.text((0, 0, 1360, 96), heading, subtitle, True)

    def add(self, rect, visual, title="", background="#FFFFFF"):
        x, y, w, h = rect
        self.order += 1
        uid = key(f"{self.name}-{self.order}")
        style = {"background": props(show=literal(True), color=color(background), transparency=literal(0))}
        if title:
            style["title"] = props(show=literal(True), text=literal(title), fontColor=color(INK),
                                   fontSize=literal(13), bold=literal(True), alignment=literal("left"))
        visual["visualContainerObjects"] = style
        pos = dict(x=x, y=y, width=w, height=h, z=self.order * 1000, tabOrder=self.order * 1000)
        write(self.path / "visuals" / uid / "visual.json",
              dict(name=uid, position=pos, visual=visual), DEFS + "visualContainer/2.1.0")

    def text(self, rect, heading, copy, dark=False):
        def line(content, size, tint, weight):
            style = dict(fontFamily="Segoe UI", fontSize=f"{size}pt", color=tint, fontWeight=weight)
            return {"textRuns": [{"value": content, "textStyle": style}]}
        lines = [
            line(heading, 21 if dark else 14, "#FFFFFF" if dark else VERMILION, "bold"),
            line(copy, 12, "#F2EEE5" if dark else INK, "normal"),
        ]
        obj = {"general": props(paragraphs=lines)}
        self.add(rect, dict(visualType="textbox", objects=obj), background=INK if dark else "#FFFFFF")

    def data(self, rect, kind, title, roles, options, sort=None):
        state = {name: {"projections": [projection(ref) for ref in refs]} for name, refs in roles.items()}
        query = {"queryState": state}
        if sort:
            target, direction = sort
            query["sortDefinition"] = {"sort": [dict(field=field(target), direction=direction)]}
        self.add(rect, dict(visualType=kind, query=query, objects=options, drillFilterOtherVisuals=True), title)

    def card(self, rect, title, measure):
        self.data(rect, "card", title, {"Values": [measure]},
                  {"categoryLabels": props(show=literal(False)),
                   "labels": props(color=color(VERMILION), fontSize=literal(25), labelDisplayUnits=literal(0))})

    def chart(self, rect, title, category, measure, columns=False, tint=VERMILION):
        sort = (category, "Ascending") if columns else (measure, "Descending")
        self.data(rect, "clusteredColumnChart" if columns else "clusteredBarChart", title,
                  {"Category": [category], "Y": [measure]},
                  {"labels": props(show=literal(True), labelDisplayUnits=literal(0)),
                   "categoryAxis": props(showAxisTitle=literal(False)),
                   "valueAxis": props(showAxisTitle=literal(False)),
                   "dataPoint": props(defaultColor=color(tint))}, sort)

    def table(self, rect, title, *fields):
        self.data(rect, "tableEx", title, {"Values": fields},
                  {"total": props(totals=literal(False)),
                   "grid": props(rowPadding=literal(5)),
                   "values": props(fontSize=literal(11)),
                   "columnHeaders": props(fontSize=literal(11), fontColor=color(INK))})

    def slicer(self, rect, title, column):
        self.data(rect, "slicer", title, {"Values": [column]},
                  {"data": props(mode=literal("Dropdown")),
                   "header": props(show=literal(False)),
                   "selection": props(singleSelect=literal(True), selectAllCheckboxEnabled=literal(False))})


def pages():
    a = Page("01 Campaigns", "01    Did the emails change buying behavior?",
             "Hillstrom experiment    /    Random assignment    /    Purchases within two weeks    /    A and B refer to merchandise.")
    a.card((20, 112, 428, 113), "Customers assigned", "Experiment.Assigned customers")
    a.card((466, 112, 428, 113), "Campaign A vs no email", "Campaigns.A lift")
    a.card((912, 112, 428, 113), "Campaign B vs no email", "Campaigns.B lift")
    a.chart((20, 241, 620, 386), "Purchase rate by assigned group", "#Experiment.Group", "Experiment.Purchase rate")
    a.table((656, 241, 684, 194), "Every assigned customer counts", "#Experiment.Group",
            "Experiment.Assigned", "Experiment.Purchased", "Experiment.Purchase rate")
    a.table((656, 451, 684, 176), "Change vs no email   /   Individual 95% intervals",
            "#Campaigns.Campaign", "Campaigns.Change", "Campaigns.Low", "Campaigns.High")
    a.text((20, 643, 1320, 117), "Both emails increased purchases relative to no email.",
           "The tests account for both comparisons using Holm correction. The intervals are unadjusted. A direct test of A against B would answer a separate question. The next page compares four mailing lists at the same budget.")

    b = Page("02 Targeting", "02    Who gets an email when the budget is limited?",
             "Select a campaign and contact share. Clearing a selection restores campaign A or 30%. The other budgets are exploratory.")
    b.slicer((20, 112, 188, 116), "Campaign", "#Campaigns.Campaign")
    b.slicer((224, 112, 188, 116), "Contact share", "#Budgets.Share")
    b.card((428, 112, 225, 116), "Active scenario", "Budgets.Scenario")
    b.card((669, 112, 202, 116), "Evaluation pool", "Rankings.Evaluation customers")
    b.card((887, 112, 215, 116), "Evaluation contacts", "Rankings.Evaluation contacts")
    b.card((1118, 112, 222, 116), "Emails per 10,000", "Budgets.Planned emails")
    b.chart((20, 244, 533, 410), "Extra buyers per 10,000 eligible", "#Rankings.List", "Rankings.Extra buyers")
    b.table((569, 244, 771, 197), "Extra buyers vs no email   /   95% intervals",
            "#Rankings.List", "Rankings.Extra buyers", "Rankings.Buyers low", "Rankings.Buyers high", "Rankings.Support")
    b.table((569, 457, 771, 197), "Projected net contribution   /   10,000 customers, 30% margin, $0.10 per email",
            "#Rankings.List", "Rankings.Net USD", "Rankings.Net low", "Rankings.Net high")
    b.text((20, 670, 1320, 90), "Purchase probability ranks likely buyers. Uplift ranks the estimated change caused by the email.",
           "Sparse means fewer than ten buyers in either comparison group on that list. Random shows the expected result. Intervals hold the fitted models fixed. The financial scenario uses assumed costs and margins.")

    c = Page("03 Reliability", "03    Would the recommendation hold up?",
             "Campaign A    /    30% contact budget    /    Ten overlapping train, validation and evaluation splits    /    Each split repeats model selection.")
    for i, label in enumerate(["Wins", "Ties", "Losses"]):
        c.card((20 + 446 * i, 112, 428, 113), "Uplift vs recent buyers   /   " + label.lower(), "Splits." + label)
    c.chart((20, 241, 795, 368), "Extra buyers per 10,000   /   Uplift minus recent buyers by seed",
            "#Splits.Seed", "Splits.Uplift minus recent buyers", columns=True)
    c.chart((831, 241, 509, 368), "Detection rate across 100 injected faults",
            "#Verification.Check", "Verification.Detection rate", tint=CHARCOAL)
    c.text((20, 625, 795, 135), "Keep the simple rule as the benchmark.",
           "Below zero, the recent-buyer list did better. The splits reuse customers, so these are sensitivity checks. To decide whether to switch, test the two lists on fresh customers at equal capacity.")
    c.text((831, 625, 509, 135), "What the checks can see",
           "The full check compares records with an earlier snapshot. Neither method raised a false alert in 100 clean simulations. Errors already in the snapshot can escape detection.")
    return [a.name, b.name, c.name]


def main():
    dataset = model()
    write(DEST / "ExperimentLab.pbip",
          {"version": "1.0", "artifacts": [{"report": {"path": REPORT.name}}],
           "settings": {"enableAutoRecovery": True}}, "pbip/pbipProperties/1.0.0")
    write(SEMANTIC / "definition.pbism", {"version": "1.0", "settings": {}},
          "item/semanticModel/definitionProperties/1.0.0")
    write(SEMANTIC / "model.bim", dataset)
    write(REPORT / "definition.pbir",
          {"version": "4.0", "datasetReference": {"byPath": {"path": "../" + SEMANTIC.name}}},
          "item/report/definitionProperties/2.0.0")
    write(DEFINITION / "version.json", {"version": "2.0.0"}, DEFS + "versionMetadata/1.0.0")
    write(DEFINITION / "report.json", {"themeCollection": {}}, DEFS + "report/3.0.0")
    order = pages()
    write(DEFINITION / "pages" / "pages.json", {"pageOrder": order, "activePageName": order[0]},
          DEFS + "pagesMetadata/1.0.0")
    print("Power BI project:", DEST / "ExperimentLab.pbip")


if __name__ == "__main__":
    main()
