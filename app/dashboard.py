"""An offline summary and the optional Power BI Service view."""
from __future__ import annotations

import os
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from experimentlab.policy import project
from experimentlab.desktop import powerbi_zip
from presentation import note, table, title

RED, IVORY, GREY = "#ff593e", "#f3efe7", "#81817e"
LISTS = {"recent_buyers": "Recent buyers", "uplift": "Uplift",
         "random": "Random", "propensity": "Purchase probability"}


def report_url(raw):
    """Accept only the Microsoft secure report iframe, without credentials."""
    try:
        url = urlsplit(raw.strip())
    except ValueError:
        return None
    if url.scheme == "https" and url.netloc.lower() == "app.powerbi.com" and url.path == "/reportEmbed":
        query = parse_qs(url.query)
        if query.get("reportId") and not any("token" in k.lower() for k in query):
            return raw.strip()
    return None


def plot(fig, height=244):
    fig.update_layout(height=height, showlegend=False, margin=dict(l=8, r=25, t=10, b=5),
                      font=dict(family="Arial", size=13, color=IVORY), template="plotly_dark",
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    fig.update_yaxes(showgrid=False, automargin=True)
    fig.update_xaxes(gridcolor="#2c2c2c", zerolinecolor=GREY, automargin=True)
    st.plotly_chart(fig, theme=None, width="stretch", config={"displayModeBar": False})


def powerbi_access(root):
    archive = powerbi_zip(root)
    url = report_url(os.environ.get("POWERBI_EMBED_URL", ""))
    if archive:
        st.download_button("Download Power BI project", archive, "ExperimentLab_PowerBI.zip",
                           mime="application/zip", icon=":material/download:", type="primary",
                           key="pbip_download", width="stretch", on_click="ignore")
        st.caption("Extract the ZIP. Open ExperimentLab.pbip in Power BI Desktop and select Home > Refresh.")
    else:
        st.caption("The Power BI project needs a refresh. Follow the rebuild steps in powerbi/README.md.")
    return url


def show_dashboard(report, root, folder, source):
    left, right = st.columns([2.35, 1], vertical_alignment="center", gap="large")
    url = None
    with left:
        title("07 / 07", "Dashboard", "Campaign <em>dashboard.</em>",
              "Explore the saved results here or download the three-page report for Power BI Desktop." if source == "real"
              else "This dashboard uses simulated results. The Power BI report covers the real experiment.")
    if source == "real":
        with right:
            url = powerbi_access(root)
    if url:
        mode = st.radio("Report view", ["Local dashboard", "Power BI"], horizontal=True, key="report_view")
        if mode == "Power BI":
            st.caption("Microsoft sign-in and permission to view the report are required.")
            st.link_button("Open report in Power BI", url)
            if hasattr(st, "iframe"):
                st.iframe(url, height=800, alt="ExperimentLab Power BI report")
            else:
                import streamlit.components.v1 as components
                components.iframe(url, height=800, scrolling=True)
            return

    run = report["run"]
    a, b = st.columns([1, 2.35], gap="large")
    arm = a.selectbox("Campaign", ["A", "B"], key="campaign", persist_state="session",
                      format_func={"A": "A / Men's merchandise", "B": "B / Women's merchandise"}.get)
    grid = report["budgets"][arm]
    shares = [row["q"] for row in grid]
    share = b.select_slider("Contact share", options=shares, value=run["capacity"],
                            key="dashboard_share", persist_state="session", format_func=lambda v: f"{v:.0%}")
    scenario = next(row for row in grid if row["q"] == share)
    effect = report["experiment"]["arms"][arm]
    gain = effect["conversion_diff_pp"]
    st.html(f"""<div class="lab-strip">
        <div><b>{gain:+.2f} pp</b>purchase lift vs no email</div>
        <div><b>{scenario['k']:,} / {scenario['N']:,}</b>evaluation contacts</div>
        <div><b>{round(10000 * share):,}</b>emails per 10,000</div></div>""")
    c, d = st.columns([1, 1.25], gap="large")
    with c:
        st.markdown("#### Who bought?")
        groups = report["arm_summary"]
        rates = [row["conversion_rate"] for row in groups]
        labels = ["No email" if r["arm"] == "control" else "Campaign " + r["arm"] for r in groups]
        fig = go.Figure(go.Bar(x=rates, y=labels, orientation="h", width=0.45,
                               marker_color=[RED if r["arm"] == arm else IVORY for r in groups],
                               texttemplate="%{x:.2%}", textposition="outside", cliponaxis=False,
                               hovertemplate="%{y}   %{x:.2%}<extra></extra>"))
        fig.update_xaxes(range=[0, max(rates) * 1.28], tickformat=".1%")
        fig.update_yaxes(autorange="reversed")
        plot(fig)
        st.caption("Two-week purchase rates across all assignments. The contact slider only affects the mailing lists.")
    pol = scenario["policies"]
    with d:
        st.markdown("#### Extra buyers per 10,000")
        fig = go.Figure()
        for name, label in LISTS.items():
            row = pol[name]
            estimate = 10000 * row["purchase_gain_per_eligible"]
            lo, hi = [10000 * x for x in row["purchase_ci"]]
            tint = RED if name == "uplift" else IVORY
            fig.add_scatter(x=[estimate], y=[label], mode="markers",
                            marker={"color": tint, "size": 11}, name=label,
                            error_x=dict(type="data", symmetric=False, array=[max(0, hi-estimate)],
                                         arrayminus=[max(0, estimate-lo)], color=tint, width=5, thickness=1.5),
                            hovertemplate=f"{label}   {estimate:+.1f}<br>95% interval   {lo:+.1f} to {hi:+.1f}<extra></extra>")
        fig.update_xaxes(rangemode="tozero")
        fig.update_yaxes(autorange="reversed")
        plot(fig)
        st.caption("The dots show estimated gains over no email. The lines show individual 95% intervals.")
    st.markdown("#### What each list would cost and return")
    rows = []
    for key, label in LISTS.items():
        row = pol[key]
        econ = project(row, share, 10000, 0.10, 0.30)
        low, high = econ["net_ci"]
        rows.append([label, f"{row['purchase_gain_per_eligible'] * 10000:+.1f}",
                     f"${econ['contact_cost']:,.2f}", f"${econ['net_contribution']:,.2f}",
                     f"${low:,.2f} to ${high:,.2f}"])
    table(["Mailing list", "Extra buyers", "Contact cost", "Projected net", "95% interval for net"], rows,
          emphasis="Uplift")
    st.caption("Illustration for 10,000 customers at $0.10 per email and a 30% margin. Change the assumptions under Budget.")
    if any(pol[k]["low_evidence"] for k in LISTS):
        st.warning("At least one list has fewer than ten buyers in a comparison group. Interpret its estimate cautiously.")
    if share != run["capacity"]:
        st.caption(f"Exploratory scenario. The model selection budget was {run['capacity']:.0%}.")
    check = report["verification"]["confusion"]
    st.markdown("#### How many data errors did the checks catch?")
    note(f"{check['full']['faulty_detected']} / {check['n_faulty']}",
         f"The allocation check caught {check['allocation']['faulty_detected']} injected faults. "
         f"Comparing records with an earlier snapshot caught {check['full']['faulty_detected']}. "
         f"The full check flagged {check['full']['clean_flagged']} of {check['n_clean']} clean simulations.")
    split_file = folder / "split_sensitivity_A.csv"
    if source == "real" and split_file.exists():
        with st.expander("Campaign A at 30% capacity across ten data splits"):
            data = pd.read_csv(split_file)
            diff = data.uplift_minus_recency
            st.write(f"Uplift beat recent buyers on {sum(diff > 0)} splits, tied on {sum(diff == 0)} and trailed on {sum(diff < 0)}.")
            fig = go.Figure(go.Bar(x=data.seed.astype(str), y=diff,
                                   marker_color=[RED if x < 0 else IVORY for x in diff],
                                   hovertemplate="Seed %{x}   %{y:+.2f} buyers<extra></extra>"))
            fig.update_xaxes(type="category", title="Split seed", showgrid=False)
            fig.update_yaxes(title="Extra buyers per 10,000")
            plot(fig, 265)
            st.caption("Negative means the recent-buyer rule did better. The splits reuse customers.")
