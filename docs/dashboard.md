# A walk through ExperimentLab

The seven sections follow one mailing decision. Open the app with the saved results, or use the screen captures below to follow the analysis.

### 1. Study

The brief gives a team 3,000 contacts for an audience of 10,000. Start here for the experiment and the size of the decision.

![Study home with the mailing brief and envelope illustration](screenshots/study.webp)

### 2. Experiment

Start with the denominator. Every assigned customer counts, including people who never visited. The observed purchase rate rose from 0.57% without email to 1.25% for campaign A.

![Observed purchase rates and customer counts by randomized assignment](screenshots/experiment.webp)

### 3. Targeting

Four mailing lists get the same number of contacts. Recent buyers first has the highest point estimate for campaign A at the planned budget. The interval on the paired comparison shows how much the ranking could change with another sample.

![Four targeting strategies at equal contact capacity](screenshots/targeting.webp)

### 4. Budget

Change the audience, cost and margin to see what happens to net contribution. The break-even cost per email is a useful number to take into a budget discussion.

![Audience, cost and margin controls with estimated spend and contribution](screenshots/budget.webp)

### 5. Evaluation

Trace the gain curve to the 30% contact limit. The policy that ranks well across the full audience can still have a weak result at the only budget the team can afford.

![Evaluation curves with the planned contact budget marked](screenshots/evaluation.webp)

### 6. Verification

Try removing records after assignment. A group-size check asks whether the allocation still looks plausible. A snapshot check can identify which records or outcomes changed.

![Fault simulation controls and detection results](screenshots/verification.webp)

### 7. Dashboard

Switch between the two campaigns and move the contact-share control. The purchase-rate panel describes the original experiment. The targeting panel estimates additional buyers for the chosen mailing list. The downloadable Power BI project uses aggregate tables from the same run.

![Campaign dashboard with purchase rates and targeting estimates](screenshots/dashboard.webp)

[Run the app](../README.md) · [Power BI project](../powerbi/README.md)
