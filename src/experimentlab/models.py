"""Splitting, ranking policies and uplift metrics.

Policies compared:
  * recent buyers first (heuristic, no fit; added in policy.py)
  * purchase propensity: P(purchase | emailed), from the email arm
  * T-learner: separate purchase models in the email and control arms
  * X-learner: outcome models, imputed effects in the opposite arm, two effect
    regressions blended with the two-arm propensity of 0.5

A customer assigned the other email is never a control for this campaign. The
split is by a hash of the seed and the technical row id, so membership is stable
and does not depend on row order.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier

from .config import Plan
from . import policy

# np.trapezoid was added in NumPy 2.0 and np.trapz removed in 2.x; support both.
_trapz = np.trapezoid if hasattr(np, "trapezoid") else np.trapz


# --------------------------------------------------------------------------- #
# Deterministic split
# --------------------------------------------------------------------------- #
def _unit(row_id: int, seed: int, salt: str) -> float:
    h = hashlib.sha256(f"{salt}:{seed}:{int(row_id)}".encode()).hexdigest()
    return int(h[:15], 16) / float(16**15)


def assign_split(data: pd.DataFrame, plan: Plan) -> pd.Series:
    """Allocate ~50/20/30 to train/validation/evaluation by a hashed row id."""
    seed = plan.seed
    frac = plan["split"]
    u = data["row_id"].map(lambda r: _unit(r, seed, "split"))
    train_end = frac["train"]
    val_end = frac["train"] + frac["validation"]
    out = np.where(u < train_end, "train", np.where(u < val_end, "validation", "evaluation"))
    return pd.Series(out, index=data.index, name="split")


# --------------------------------------------------------------------------- #
# Preprocessing and estimators
# --------------------------------------------------------------------------- #
def make_preprocessor(plan: Plan) -> ColumnTransformer:
    numeric = make_pipeline(SimpleImputer(strategy="median"), StandardScaler())
    categorical = OneHotEncoder(handle_unknown="ignore", min_frequency=25, sparse_output=False)
    return ColumnTransformer([("num", numeric, plan.numeric), ("cat", categorical, plan.categorical)])


def _classifier(kind: str, seed: int):
    if kind == "logistic":
        return LogisticRegression(max_iter=2000, C=1.0, random_state=seed)
    if kind == "xgboost":
        return XGBClassifier(
            n_estimators=300,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.9,
            colsample_bytree=0.9,
            min_child_weight=10,
            reg_lambda=2.0,
            tree_method="hist",
            n_jobs=1,
            eval_metric="logloss",
            random_state=seed,
        )
    raise ValueError(kind)


def _outcome_pipeline(plan: Plan, kind: str, seed: int) -> Pipeline:
    return Pipeline([("prep", make_preprocessor(plan)), ("clf", _classifier(kind, seed))])


def _proba(model: Pipeline, X: pd.DataFrame) -> np.ndarray:
    return model.predict_proba(X)[:, 1]


# --------------------------------------------------------------------------- #
# Ranking policies
# --------------------------------------------------------------------------- #
@dataclass
class Propensity:
    model: Pipeline
    features: list[str]

    def score(self, df: pd.DataFrame) -> np.ndarray:
        return _proba(self.model, df[self.features])


@dataclass
class TLearner:
    m_email: Pipeline
    m_control: Pipeline
    features: list[str]

    def score(self, df: pd.DataFrame) -> np.ndarray:
        X = df[self.features]
        return _proba(self.m_email, X) - _proba(self.m_control, X)


@dataclass
class XLearner:
    m_email: Pipeline
    m_control: Pipeline
    tau_email: Pipeline
    tau_control: Pipeline
    features: list[str]

    def score(self, df: pd.DataFrame) -> np.ndarray:
        X = df[self.features]
        te = self.tau_email.predict(X)
        tc = self.tau_control.predict(X)
        return 0.5 * tc + 0.5 * te  # two-arm propensity is 0.5


def fit_propensity(train: pd.DataFrame, campaign: str, plan: Plan, kind: str) -> Propensity:
    email = train[train["arm"] == campaign]
    model = _outcome_pipeline(plan, kind, plan.seed)
    model.fit(email[plan.features], email["conversion"])
    return Propensity(model=model, features=plan.features)


def fit_t_learner(train: pd.DataFrame, campaign: str, plan: Plan) -> TLearner:
    email = train[train["arm"] == campaign]
    control = train[train["arm"] == "control"]
    me = _outcome_pipeline(plan, "logistic", plan.seed)
    mc = _outcome_pipeline(plan, "logistic", plan.seed)
    me.fit(email[plan.features], email["conversion"])
    mc.fit(control[plan.features], control["conversion"])
    return TLearner(m_email=me, m_control=mc, features=plan.features)


def fit_x_learner(train: pd.DataFrame, campaign: str, plan: Plan) -> XLearner:
    email = train[train["arm"] == campaign]
    control = train[train["arm"] == "control"]
    me = _outcome_pipeline(plan, "logistic", plan.seed)
    mc = _outcome_pipeline(plan, "logistic", plan.seed)
    me.fit(email[plan.features], email["conversion"])
    mc.fit(control[plan.features], control["conversion"])

    # Imputed effects in the opposite arm.
    d_email = email["conversion"].to_numpy(float) - _proba(mc, email[plan.features])
    d_control = _proba(me, control[plan.features]) - control["conversion"].to_numpy(float)
    tau_e = Pipeline([("prep", make_preprocessor(plan)), ("reg", Ridge(alpha=5.0))])
    tau_c = Pipeline([("prep", make_preprocessor(plan)), ("reg", Ridge(alpha=5.0))])
    tau_e.fit(email[plan.features], d_email)
    tau_c.fit(control[plan.features], d_control)
    return XLearner(m_email=me, m_control=mc, tau_email=tau_e, tau_control=tau_c, features=plan.features)


# --------------------------------------------------------------------------- #
# Uplift metrics (one implementation, reused everywhere)
# --------------------------------------------------------------------------- #
def qini_curve(score: np.ndarray, treat: np.ndarray, y: np.ndarray) -> dict:
    """Qini curve on a two-arm (campaign vs control) set with a binary treat flag.

    Ordering is by score descending. At each prefix the Qini value is
    Yt_cum - Yc_cum * (Nt_cum / Nc_cum). The coefficient is the area between the
    model curve and the random diagonal, in incremental-purchase units.
    """
    order = np.argsort(-score, kind="stable")
    t, yv = treat[order].astype(float), y[order].astype(float)
    # Only use complete score groups with support from both arms.
    boundary = np.r_[np.diff(score[order]) != 0, True]
    nt, nc = np.cumsum(t), np.cumsum(1 - t)
    take = boundary & (nt > 0) & (nc > 0)
    if not take.any():
        raise ValueError("Both randomized groups are needed for uplift curves.")
    yt, yc = np.cumsum(yv * t)[take], np.cumsum(yv * (1 - t))[take]
    nt, nc = nt[take], nc[take]
    x = np.r_[0.0, (nt + nc) / len(t)]
    curve = np.r_[0.0, yt - yc * nt / nc]
    gain = np.r_[0.0, (yt / nt - yc / nc) * (nt + nc)]
    random_line = x * curve[-1]
    grid = np.unique(np.linspace(0, len(x) - 1, 200).astype(int))
    return {
        "qini_coefficient": float(_trapz(curve - random_line, x)),
        "auuc": float(_trapz(gain, x)),
        "fraction": x[grid].tolist(),
        "gain": gain[grid].tolist(),
        "curve": curve[grid].tolist(),
        "random": random_line[grid].tolist(),
    }


def response_metrics(model: Pipeline, arm_df: pd.DataFrame, plan: Plan) -> dict:
    """Average precision and Brier for a response model on its observed arm."""
    y = arm_df["conversion"].to_numpy(int)
    p = _proba(model, arm_df[plan.features])
    return {
        "average_precision": float(average_precision_score(y, p)),
        "brier": float(brier_score_loss(y, p)),
    }


# --------------------------------------------------------------------------- #
# Orchestration: fit, select, freeze, refit
# --------------------------------------------------------------------------- #
@dataclass
class Fitted:
    campaign: str
    propensity: Propensity
    uplift: TLearner | XLearner
    propensity_kind: str
    uplift_kind: str
    selection: dict


def _val_gain(score: np.ndarray, val: pd.DataFrame, campaign: str, plan: Plan) -> float:
    """Validation purchase gain at the budget for one ranking (selection criterion)."""
    p = plan.assignment_probability
    contrib = policy.contribution(val["arm"].to_numpy(), val["conversion"].to_numpy(float), campaign, p)
    k = policy.budget_k(len(val), plan.capacity)
    mask = policy.select_top(score, val["row_id"].to_numpy(), k)
    return policy.gain_per_eligible(mask, contrib)


def fit_campaign(data: pd.DataFrame, split: pd.Series, campaign: str, plan: Plan) -> Fitted:
    """Fit candidates on train, select on validation, refit on train+validation."""
    if not data.index.equals(split.index) or not data.row_id.is_unique:
        raise ValueError("Misaligned split or duplicate row keys.")
    train = data[split == "train"]
    val = data[split == "validation"]

    # Propensity family: logistic vs xgboost.
    prop_candidates = {k: fit_propensity(train, campaign, plan, k) for k in ("logistic", "xgboost")}
    prop_gain = {k: _val_gain(m.score(val), val, campaign, plan) for k, m in prop_candidates.items()}
    # Tie-break toward the simpler model (logistic).
    prop_kind = max(("logistic", "xgboost"), key=lambda k: (prop_gain[k], k == "logistic"))

    # Uplift family: T-learner vs X-learner.
    t = fit_t_learner(train, campaign, plan)
    x = fit_x_learner(train, campaign, plan)
    uplift_gain = {
        "t_learner": _val_gain(t.score(val), val, campaign, plan),
        "x_learner": _val_gain(x.score(val), val, campaign, plan),
    }
    uplift_kind = max(("t_learner", "x_learner"), key=lambda k: (uplift_gain[k], k == "t_learner"))

    # Freeze choices and refit on train + validation.
    fit_df = data[split.isin(["train", "validation"])]
    propensity = fit_propensity(fit_df, campaign, plan, prop_kind)
    uplift = (
        fit_t_learner(fit_df, campaign, plan)
        if uplift_kind == "t_learner"
        else fit_x_learner(fit_df, campaign, plan)
    )

    selection = {
        "propensity_val_gain": prop_gain,
        "propensity_chosen": prop_kind,
        "uplift_val_gain": uplift_gain,
        "uplift_chosen": uplift_kind,
    }
    return Fitted(
        campaign=campaign,
        propensity=propensity,
        uplift=uplift,
        propensity_kind=prop_kind,
        uplift_kind=uplift_kind,
        selection=selection,
    )


def score_frame(fitted: Fitted, df: pd.DataFrame) -> dict[str, np.ndarray]:
    """Ranking scores for the evaluation frame: propensity and uplift."""
    return {"propensity": fitted.propensity.score(df), "uplift": fitted.uplift.score(df)}
