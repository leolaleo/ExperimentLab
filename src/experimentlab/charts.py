"""Figures for the experiment, targeting comparison and quality checks."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

INK = "#080808"
TEXT = "#f4f0e8"
RED = "#ff583e"
IVORY = "#f4f0e8"
GREY = "#aca8a1"


def _canvas(title: str, subtitle: str, size=(9.5, 4.6)):
    fig, ax = plt.subplots(figsize=size)
    fig.patch.set_facecolor(INK)
    ax.set_facecolor(INK)
    fig.text(0.07, 0.92, title, fontsize=14, color=TEXT, weight="bold")
    fig.text(0.07, 0.86, subtitle, fontsize=9.5, color=GREY)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(colors=GREY, labelsize=9, length=0)
    ax.grid(axis="y", color="#26282c", linewidth=0.7)
    ax.set_axisbelow(True)
    fig.subplots_adjust(left=0.1, right=0.96, top=0.74, bottom=0.14)
    return fig, ax


def _save(fig, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150, facecolor=INK)
    plt.close(fig)


def arm_conversion(experiment: dict, out: Path):
    arms = experiment["arms"]
    labels = ["Control", "A / Men's merchandise", "B / Women's merchandise"]
    rates = [
        arms["A"]["conversion_rate"]["control"] * 100,
        arms["A"]["conversion_rate"]["arm"] * 100,
        arms["B"]["conversion_rate"]["arm"] * 100,
    ]
    fig, ax = _canvas(
        "Did the email increase purchases?", "Purchase rate per assigned customer, two-week window"
    )
    colors = [IVORY, RED, RED]
    bars = ax.bar(labels, rates, color=colors, width=0.6)
    for b, r in zip(bars, rates):
        ax.text(
            b.get_x() + b.get_width() / 2,
            r,
            f"{r:.2f}%",
            ha="center",
            va="bottom",
            color=TEXT,
            fontsize=10,
        )
    ax.set_ylabel("Purchase rate (%)", color=GREY)
    ax.set_ylim(0, max(rates) * 1.25)
    _save(fig, out)


def policy_gains(targeting: dict, campaign: str, out: Path):
    pol = targeting["policies"]
    order = ["random", "recent_buyers", "propensity", "uplift"]
    names = ["Random", "Recent buyers", "Purchase propensity", "Uplift"]
    vals = [pol[p]["purchase_gain_per_eligible"] * 10000 for p in order]
    colors = [GREY, GREY, IVORY, RED]
    fig, ax = _canvas(
        f"Incremental purchases at {targeting['q']:.0%} capacity, campaign {campaign}",
        "Estimated extra purchases per 10,000 eligible, over emailing nobody",
    )
    bars = ax.bar(names, vals, color=colors, width=0.62)
    for b, v in zip(bars, vals):
        ax.text(
            b.get_x() + b.get_width() / 2,
            v,
            f"{v:.1f}",
            ha="center",
            va="bottom" if v >= 0 else "top",
            color=TEXT,
            fontsize=10,
        )
    ax.margins(y=0.20)
    ax.axhline(0, color=GREY, linewidth=0.8)
    ax.set_ylabel("Extra purchases / 10k", color=GREY)
    _save(fig, out)


def qini(targeting: dict, campaign: str, out: Path):
    q = targeting["qini"]
    curve = np.array(q["curve"])
    rand = np.array(q["random"])
    x = 100 * np.array(q["fraction"])
    fig, ax = _canvas(
        f"Qini curve, campaign {campaign}",
        f"Cumulative incremental purchases by uplift rank · coefficient {q['qini_coefficient']:.2f}",
    )
    ax.plot(x, curve, color=RED, lw=2, label="Uplift ranking")
    ax.plot(x, rand, color=GREY, lw=1.2, ls=":", label="Random")
    ax.set_xlabel("Share of held-out customers targeted (%)", color=GREY)
    ax.set_ylabel("Cumulative incremental purchases", color=GREY)
    ax.legend(frameon=False, labelcolor=TEXT, fontsize=9)
    _save(fig, out)


def verification(confusion: dict, out: Path):
    fig, ax = _canvas(
        "Can the checks catch a broken experiment?",
        f"Faults detected out of {confusion['n_faulty']} · false alarms out of {confusion['n_clean']} clean",
    )
    groups = ["Allocation only", "Full checker"]
    detected = [confusion["allocation"]["faulty_detected"], confusion["full"]["faulty_detected"]]
    flagged = [confusion["allocation"]["clean_flagged"], confusion["full"]["clean_flagged"]]
    x = np.arange(len(groups))
    ax.bar(x - 0.2, detected, 0.38, color=RED, label="Faults detected")
    ax.bar(x + 0.2, flagged, 0.38, color=IVORY, label="Clean false alarms")
    for i, (d, f) in enumerate(zip(detected, flagged)):
        ax.text(i - 0.2, d, str(d), ha="center", va="bottom", color=TEXT, fontsize=10)
        ax.text(i + 0.2, f, str(f), ha="center", va="bottom", color=TEXT, fontsize=10)
    ax.set_xticks(x, groups)
    ax.set_ylim(0, confusion["n_faulty"] * 1.2)
    ax.set_ylabel("Scenarios", color=GREY)
    ax.legend(frameon=False, labelcolor=TEXT, fontsize=9, ncols=2, loc="upper left")
    _save(fig, out)


def all_figures(results: dict, figures_dir: Path) -> dict:
    primary = results["run"]["primary_campaign"]
    arm_conversion(results["experiment"], figures_dir / "arm_conversion.png")
    policy_gains(results["targeting"][primary], primary, figures_dir / "policy_gains.png")
    qini(results["targeting"][primary], primary, figures_dir / "qini.png")
    verification(results["verification"]["confusion"], figures_dir / "verification.png")
    return {
        "arm_conversion": "reports/figures/arm_conversion.png",
        "policy_gains": "reports/figures/policy_gains.png",
        "qini": "reports/figures/qini.png",
        "verification": "reports/figures/verification.png",
    }
