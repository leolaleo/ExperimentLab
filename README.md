# ExperimentLab

**If I can send 3,000 emails to 10,000 customers, who should receive them?**

I used a randomized email experiment to answer two questions. Did the campaigns increase purchases? Could a model use the same contact budget more effectively than a simple rule?

[Notebook](notebooks/ExperimentLab_Studio.ipynb) · [Results](reports/RUN_SUMMARY.md) · [Decision memo](reports/DECISION_MEMO.md) · [Methods](docs/architecture.md) · [Data](data/README.md) · [Power BI](powerbi/README.md)

## Where to start

Open **Study** for the observed purchase rates. **Targeting** compares the four lists. **Budget** lets you vary costs and margin. **Evaluation** covers model selection and **Verification** shows how bad data can change the decision.

**Dashboard** is the final section. Change campaign or contact share to see the estimated return, the uncertainty around it and the size of the mailing list. Select **Download Power BI project** to take the three report pages into Power BI Desktop. The app works locally without signing into Microsoft.

## The decision

A regular customer might buy even without an email. A second customer might buy only after seeing the offer. A purchase model ranks likely buyers. An uplift model estimates how much the purchase rate changes for customers with similar histories when they get an email.

The experiment tells us the average effect of each email. I used the original randomized assignments to estimate how four mailing lists would have performed. I did not send new emails or observe both outcomes for any one customer.

## What I found

Among 64,000 assignments, the no-email group purchased at 0.57%. The rates were 1.25% for campaign A and 0.88% for B. Both comparisons with control passed Holm correction. The experiment covers two weeks.

| Campaign A at 30% capacity | Estimated extra purchases per 10,000 eligible |
| --- | ---: |
| Recent buyers first | 25.1 |
| Uplift | 21.9 |
| Random selection | 19.7 |
| Purchase propensity | 15.7 |

I used 19,140 held-out customers to compare the lists. The uplift estimate exceeded propensity by 6.3 purchases per 10,000 before rounding. The paired 95% interval ran from -12.5 to +26.6. I would keep the recency rule as a benchmark and test the policies on fresh customers before switching.

![Campaign A targeting comparison](reports/figures/policy_gains.png)

### How did uplift compare with recent buyers?

I checked this comparison after reviewing the results. Both lists used 5,742 contacts from the same 19,140 evaluation customers. The estimated difference for uplift minus recency was **-3.1 purchases per 10,000**. The 95% paired bootstrap interval ranged from **-23.5 to +15.7**. Either ranking could lead on fresh customers.

This comparison is exploratory. The original validation and model choices are unchanged. After running the real analysis, use [the paired comparison script](analysis/compare_recency.py) with `python analysis/compare_recency.py`. It checks each policy against the saved estimates before calculating their difference.

### Would a different split change the recommendation?

I repeated campaign A model training and selection with seeds 42 through 51. Uplift beat recent buyers in three splits, tied once and trailed in six. The differences ranged from -18.7 to +6.2 buyers per 10,000 eligible customers. Each split changes the training and evaluation rows. The splits overlap and provide a sensitivity check on one dataset. Seed 42 remains the main result.

[Split results](reports/split_sensitivity_A.csv) · [Reproduce the comparison](analysis/split_sensitivity.py)

## Open the Power BI report

Extract the full project. In Power BI Desktop, open [ExperimentLab.pbip](powerbi/project/ExperimentLab.pbip) and select **Home > Refresh**. The three pages cover the campaign results, the mailing budget and the reliability checks. The data is an aggregate snapshot. Use the [Desktop checklist](powerbi/README.md) to verify the report. A local Windows rendering check remains outstanding.

## Run Streamlit on Windows

Extract the ZIP and open PowerShell inside the folder containing `pyproject.toml`. Python 3.12 is recommended.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m streamlit run app/app.py
```

The dashboard opens with saved results. To train from scratch, stop the server with Ctrl+C and run the following commands.

```powershell
.\.venv\Scripts\python.exe -m experimentlab run --source real --seed 42
.\.venv\Scripts\python.exe analysis/compare_recency.py
.\.venv\Scripts\python.exe analysis/split_sensitivity.py
.\.venv\Scripts\python.exe powerbi/build_exports.py
.\.venv\Scripts\python.exe powerbi/build_report.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m streamlit run app/app.py
```

If the browser stays closed, use the Local URL printed by Streamlit while the terminal is running. On macOS or Linux use `python3.12 -m venv .venv` and `source .venv/bin/activate`, then use `python` for each command.

## Run the notebook

Open the notebook in a fresh CPU runtime and choose **Run all**. It includes the project source and downloads the [Hillstrom data](data/README.md). If the download is blocked, upload the compressed file when prompted in Colab. Section 05 trains both model families. Section 11 reruns the sensitivity check, builds the Power BI project and runs tests. Section 12 shows a summary and provides the report download. The notebook export is a runtime copy. Keep this repository as the source for code and the clean notebook.

## How to inspect the work

| Question | Where to look |
| --- | --- |
| Which customers counted? | [DuckDB totals](sql/arm_summary.sql) and [integrity checks](src/experimentlab/checks.py) |
| Which model trained? | [Training code](src/experimentlab/models.py) and [split counts](reports/split_counts.csv) |
| What did the budget change? | [Policy estimates](src/experimentlab/policy.py) and [scenario table](powerbi/exports/policy_by_budget.csv) |
| What can break the analysis? | [Fault injection](src/experimentlab/verify.py) and [verification results](reports/verification_by_severity.csv) |

The allocation check caught 15 of 100 injected faults. The full check caught all 100 and raised no alerts on 100 simulated controls. It had access to the original assignments. These are controlled cases, and a purchase missing from the original source could escape both checks.

## Reproducibility

The reference results use seed 42 and a 50/20/30 hash split. The run records the input, split and configuration hashes, software versions, selection scores and model settings in `reports/results.json`. The two selected pipelines per campaign are stored together in each local model file. The dashboard reads the report, so changing the budget never refits a model. Estimates from other budgets are exploratory.

To run without a data download, use `python -m experimentlab run --source synthetic`. Set `$env:EXPERIMENTLAB_SOURCE="synthetic"` in PowerShell before launching the app. Remove the variable to switch back. The synthetic run has its own output directory.

The report project uses aggregate data from this run. The bootstrap intervals condition on the fitted models. Testing a mailing policy on fresh customers is still necessary before changing how contacts are assigned.
