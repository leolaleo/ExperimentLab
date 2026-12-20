"""Shared navigation, typography and the campaign opening page."""
import base64
from html import escape
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
PAGES = ("Study", "Experiment", "Targeting", "Budget", "Evaluation", "Verification", "Dashboard")


def navigate(page):
    st.session_state.section = page


def header():
    st.html(HERE / "style.css")
    with st.container(key="masthead", horizontal=True, horizontal_alignment="distribute",
                      vertical_alignment="center", gap="small"):
        st.html("""
        <div class="lab-mark">
ExperimentLab
        </div>""", width="content")
        return st.radio("Sections", PAGES, key="section", horizontal=True, label_visibility="collapsed")


def kicker(number, name):
    return f'<div class="lab-kicker"><b>{number}</b><i></i>{name}</div>'


def title(number, name, heading, text):
    st.html(f'<div class="lab-title">{kicker(number, name)}<h1>{heading}</h1>'
            f'<div class="lab-deck">{text}</div></div>')


def note(figure, text):
    st.html(f'<div class="lab-note"><strong>{escape(figure)}</strong><div>{escape(text)}</div></div>')


def table(columns, rows, emphasis=None):
    head = "".join(f"<th scope='col'>{escape(c)}</th>" for c in columns)
    body = []
    for row in rows:
        tag = ' class="highlight"' if row[0] == emphasis else ""
        values = "".join(f"<td>{escape(str(v))}</td>" for v in row)
        body.append(f"<tr{tag}>{values}</tr>")
    st.html(f'<div class="lab-table"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def cover(report):
    run = report["run"]
    n = report["manifest"]["rows"]
    plan = run["planning"]
    audience = plan["audience"]
    k = round(audience * run["capacity"])
    source = "Hillstrom" if run["data_source"] == "real" else "Simulation"
    image = base64.b64encode((HERE / "assets/post.webp").read_bytes()).decode("ascii")
    with st.container(key="cover"):
        st.html(f"""
        <div class="lab-cover">
          {kicker("01 / 07", f"{source} &nbsp; / &nbsp; Email experiment")}
          <h1>Who gets<br><em>the email<span>?</span></em></h1>
          <div class="lab-deck">You can email {k:,} of {audience:,} customers. Which ones would buy because of the offer?</div>
          <div class="lab-visual" aria-hidden="true" style="background-image:url(data:image/webp;base64,{image})">
             <span class="lab-cross one">+</span><span class="lab-cross two">+</span>
             <span class="lab-folio">Fig. 01 &nbsp; / &nbsp; Mailing list</span>
          </div>
        </div>""")
        with st.container(key="cover_actions", horizontal=True, gap="small"):
            st.button("View results", key="open_study", type="primary", icon=":material/arrow_forward:",
                      on_click=navigate, args=("Experiment",))
            st.button("Dashboard + Power BI", key="open_bi", on_click=navigate, args=("Dashboard",))

    labels = {"control": "No email", "A": "Campaign A", "B": "Campaign B"}
    figures = []
    for group in report["arm_summary"]:
        key = group["arm"]
        figures.append(f"""<div><div class="lab-key"><i class="{key.lower()}"></i>{labels[key]}</div>
        <div class="lab-amount">{group['conversion_rate']:.2%}</div>
        <div class="lab-small">{group['buyers']:,.0f} of {group['assigned']:,} bought</div></div>""")
    st.html(f"""<div class="lab-report">
       <div><div class="lab-key">Two weeks</div><div class="lab-lead">Purchase<br>rates</div></div>
       {''.join(figures)}
       </div>""")
    if run["data_source"] == "real":
        insight = ("Both emails increased purchases. With a limited mailing list, "
                   "neither model clearly beat the rule of contacting recent buyers first.")
    else:
        insight = "This simulation illustrates how the choice of mailing list affects the estimated gain."
    st.html(f'<div class="lab-brief"><div class="lab-tag">{n:,} customers</div>'
            f'<div class="lab-insight">{insight}</div></div>')


def footer(run):
    label = "Hillstrom email study" if run["data_source"] == "real" else "Simulated data"
    st.html(f'<div class="lab-foot"><span>ExperimentLab &nbsp; / &nbsp; {label}</span>'
            '<span>Abhirami Kathirvel</span></div>')
