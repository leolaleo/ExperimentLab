# ExperimentLab

**Who gets the email?** I have 10,000 customers and room for 3,000 messages. A customer who likes the store might buy this week anyway. What I want to know before spending the mailing budget is whose purchase the email could change.

[Run the original notebook in Colab](https://colab.research.google.com/github/leolaleo/ExperimentLab/blob/main/notebooks/ExperimentLab_Studio.ipynb) · [Read the decision memo](../reports/DECISION_MEMO.md) · [See the seven dashboard views](../docs/dashboard.md)

<a href="../docs/dashboard.md"><img src="../docs/screenshots/study.webp" alt="ExperimentLab home screen. Who gets the email? Four envelopes illustrate the mailing decision." width="510"></a>

## Two emails worked. The mailing list was the harder call.

Kevin Hillstrom’s experiment randomly assigned 64,000 customers to a men’s merchandise email, a women’s merchandise email, or no email. I counted purchases over the following two weeks. Everyone assigned to a group stays in its denominator, including people who never visited the site. Restricting the analysis to visitors would let the email itself change who gets counted.

| Assignment | Customers | Buyers | Purchase rate | Difference from no email |
| --- | ---: | ---: | ---: | ---: |
| No email | 21,306 | 122 | 0.57% | Reference |
| Men’s merchandise (A) | 21,307 | 267 | 1.25% | +0.68 percentage points |
| Women’s merchandise (B) | 21,387 | 189 | 0.88% | +0.31 percentage points |

Both comparisons held up after adjusting for the two tests. For A, the difference amounts to about 68 additional buyers per 10,000 if everyone receives the email. That still leaves the practical question of which 3,000 people to contact. [Experiment results](../reports/RUN_SUMMARY.md) · [Original study and dataset](../data/README.md)

## Four ways to spend the same budget

I kept 19,140 customers aside for evaluation. Each strategy got 5,742 contacts, exactly 30% of that group. The table scales its estimated gain to an audience of 10,000 so the numbers correspond to the original decision.

| Campaign A mailing list | How it chooses | Estimated extra buyers per 10,000 eligible |
| --- | --- | ---: |
| Recent buyers first | Smallest number of months since the last purchase | 25.1 |
| Uplift | Largest estimated change in purchase probability if emailed | 21.9 |
| Random | Expected result of choosing the same number at random | 19.7 |
| Purchase propensity | Highest predicted probability of buying after an email | 15.7 |

**I would keep recent buyers first as the benchmark.** Uplift beat purchase propensity by an estimated 6.3 buyers per 10,000, but the paired 95% interval ran from 12.5 fewer to 26.6 more. Against recency, uplift’s estimate was 3.1 buyers lower, with an interval from 23.5 fewer to 15.7 more. I checked that second comparison after seeing the results. Across ten overlapping splits, uplift finished ahead of recency three times, tied once and trailed six times. A fresh randomized comparison at equal capacity would settle more than another reshuffle of these customers. [Paired comparison](../analysis/compare_recency.py) · [Ten-split results](../reports/split_sensitivity_A.csv)

## Inside the analysis

- **Assignment and outcomes.** DuckDB reconciles the arm totals with the original rows. The analysis plan sets the primary outcome, the shared control, seven pre-campaign features and the contact budget. [SQL](../sql/) · [Analysis plan](../config/analysis.yml)
- **Training and evaluation.** Customers get a stable train, validation or evaluation assignment. For campaign A, validation selected XGBoost for purchase propensity and a T-learner for uplift. The T-learner fits purchase response separately for emailed and control customers, then subtracts their predictions. Both rankings are fixed before evaluation. [Training code](../src/experimentlab/models.py) · [Architecture diagram](../docs/architecture.md)
- **Estimating a list’s value.** For the customers a strategy selects, the estimator weights observed purchases by the chance of receiving each randomized assignment. It compares emailed and control outcomes and divides by the whole eligible audience. The 2,000 paired bootstrap samples reuse the same customers for competing lists and hold the fitted models fixed. [Policy estimator](../src/experimentlab/policy.py)
- **Checking what breaks.** Removing buyers can distort a campaign result while leaving the three arm sizes balanced. An allocation-only check flagged 15 of 100 injected faults. Checking against the original assignment snapshot caught all 100, with zero alerts on 100 simulated clean controls. A purchase missing before the snapshot would still be invisible. [Verification cases](../reports/verification_cases.csv)

## Explore the project

| If you want to… | Start here |
| --- | --- |
| Walk through the actual analysis, cell by cell | [Original Jupyter notebook](../notebooks/ExperimentLab_Studio.ipynb) |
| Inspect the interface before installing it | [Dashboard walkthrough with seven screen captures](../docs/dashboard.md) |
| Change the contact share, mailing cost or gross margin | [Streamlit app](../app/app.py) |
| Open the three-page report in Power BI Desktop | [Desktop project and refresh instructions](../powerbi/README.md) |
| Audit a published number | [Run metadata and estimates](../reports/results.json) · [Aggregate tables](../powerbi/exports/) |
| See the checks behind the dashboard | [Statistical, data, dashboard and Power BI tests](../tests/) |

## Run the dashboard

The checkout includes the saved results. You can explore the dashboard before training a model. From a terminal with Python 3.12:

```bash
git clone https://github.com/leolaleo/ExperimentLab.git
cd ExperimentLab
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m streamlit run app/app.py
```

On Windows PowerShell, use `.\.venv\Scripts\Activate.ps1` for the activation step. Open the local address Streamlit prints. In **Budget**, change the cost per email and watch how the break-even point moves. In **Verification**, remove purchase receipts and compare what the two checks catch.

To rerun the analysis, use the following commands from the repository root. The first downloads the original compressed CSV. If you already have it, append `--csv "path/to/hillstrom.csv.gz"` to that command. For the recorded Linux package versions, install [requirements-tested.txt](../requirements-tested.txt) in the Python 3.12 environment first.

```bash
python -m experimentlab run --source real --seed 42
python analysis/compare_recency.py
python analysis/split_sensitivity.py
python powerbi/build_exports.py
python powerbi/build_report.py
python -m pytest -q
```

The budget page estimates contribution from observed spend and the margin and contact cost you enter. Those dollar amounts are projections. The experiment measured visits, purchases and spend for two weeks. [Full reproduction notes](../README.md) · [MIT license](../LICENSE)

**Reproduction check.** A fresh Python 3.12 run on the supplied Hillstrom file reproduced the campaign effects, all four targeting estimates, and all ten split results. All 39 tests passed after rebuilding the Power BI exports and report. The tests check report bindings and values. Visual review in Power BI Desktop on Windows is still outstanding.

**Abhirami Kathirvel** · [Portfolio](https://abhirami-kathirvel.netlify.app/)
