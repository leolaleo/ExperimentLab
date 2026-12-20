# Campaign decisions in Power BI

Open [ExperimentLab.pbip](project/ExperimentLab.pbip) in current Power BI Desktop on Windows. Extract the entire ZIP first, preferably to a short local path such as `C:\Projects`. Leave both project subfolders beside the PBIP file.

1. Open the project. If prompted, enable the Power BI Project and enhanced report format options under **File > Options and settings > Options > Preview features**. Restart Desktop after changing settings.
2. Select **Home > Refresh**. The project includes the aggregate rows as Power Query tables. The local data cache is excluded from Git. There is no CSV path or credential to enter.
3. Check the pages below. Once the numbers and layout look right, use **File > Save As** to save a PBIX copy if needed.

| Report page | What to check |
| --- | --- |
| 01 Campaigns | 64,000 customers. Purchases were 122 of 21,306 with no email, 267 of 21,307 for A and 189 of 21,387 for B. |
| 02 Targeting | Select A and 30%. Each list uses 5,742 of 19,140 evaluation customers. In a 10,000-customer scenario, that means 3,000 emails. |
| 03 Reliability | Compare uplift with recent buyers across ten overlapping splits. Check the simulated fault results separately. |

At A and 30%, the estimated gain per 10,000 eligible customers is 25.1 buyers for recent buyers first, 21.9 for uplift, 19.7 for random selection and 15.7 for purchase probability. The uplift net estimate is $828.08. Its 95% interval includes losses. Changing to 0% should yield zero contacts and zero gain. At 100% all lists should agree. Use one campaign and one contact share at a time.

The campaign effect uses all assignments. The policy estimates use a held-out subset. A rate for the full study and an estimated gain for one list have different denominators. Individual list intervals cannot replace the paired comparison in the [analysis](../analysis/compare_recency.py).

## Data model

```mermaid
flowchart TD
    A["Campaigns (2 rows)"] -->|"Campaign   1 to many"| R["Rankings (168 rows)"]
    B["Budgets (21 shares)"] -->|"Share   1 to many"| R
    R --> D["Extra buyers and projected contribution"]
    X["Experiment (3 groups)"] --> Y["Purchase rates"]
    V["Verification (2 checks)"] --> W["Detection rates"]
    S["Splits (10 seeds)"] --> U["Uplift vs recent buyers"]
```

Only the two arrows into Rankings represent relationships. The other arrows show how the measures use each table. The model keeps the three independent analyses separate.

- The [model builder](model.py) defines Power Query import tables and DAX measures. Contribution uses 30% of estimated incremental spending less $0.10 for each planned contact.
- The [report builder](build_report.py) creates the three page layouts and binds native visuals to fields. The model stores aggregate results only.
- [Import settings](power_query.md) and [standalone DAX examples](measures.dax) are optional for a separate manual CSV build. The included project already defines its own measures.
- Refresh reloads the embedded snapshot. To change the data, run the [reproduction commands](../README.md) first. Regeneration rewrites the generated report files. Keep a copy of any manual Desktop edits.

## Verification status

The release was checked against the Microsoft report schemas. The tabular model was loaded and round-tripped with Microsoft Analysis Services. The Power Query parser accepted the six queries. Automated tests reconcile the aggregate data, field references, page bounds and visual positions. A Windows Desktop refresh, DAX evaluation and visual inspection are still required.

This is a local report project. To make a Power BI Service dashboard, publish a reviewed report to your workspace and pin selected visuals. No cloud workspace or publishing step is needed to review the project locally.

[Microsoft project guide](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview) · [Dashboard tiles](https://learn.microsoft.com/en-us/power-bi/create-reports/service-dashboard-tiles)

## From Streamlit

Choose **Dashboard** on the right of the navigation bar, then **Download Power BI project**. Extract the whole archive before opening the PBIP file. The local charts and the report use the same run. Changes in Streamlit do not overwrite the saved report.

### Optional hosted report

If you have already published the report in your Power BI workspace, use **File > Embed report > Website or portal** to copy the secure report URL. In PowerShell, set the URL in the same terminal that starts Streamlit.

```powershell
$env:POWERBI_EMBED_URL = 'https://app.powerbi.com/reportEmbed?reportId=REPLACE_WITH_YOUR_ID'
python -m streamlit run app/app.py
```

Paste the entire secure URL provided by Microsoft. **Dashboard** will offer a Power BI view alongside the local dashboard. Viewers need access to the report and may need to sign in. The default installation makes no requests to Microsoft. Do not put credentials or access tokens in the URL.

[Microsoft guide to secure embedding](https://learn.microsoft.com/en-us/power-bi/collaborate-share/service-embed-secure)
