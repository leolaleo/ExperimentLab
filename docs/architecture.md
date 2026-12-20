# From assignment to decision

```mermaid
flowchart TD
    A[Assigned customers] --> B[Join outcomes by row ID]
    B --> C{Integrity and allocation checks}
    C -->|Investigate| D[Stop before fitting]
    C -->|Pass| E[Customer split]
    E --> F[Train candidate models]
    F --> G[Select on validation]
    G --> H[Refit selected models]
    H --> I[Evaluate frozen rankings]
    C -->|Pass| J[Compare each email with control]
    C -->|Pass| K[Inject faults into copies]
    I --> L[Saved estimates]
    J --> L
    K --> L
    L --> M[Streamlit]
    L --> N[Aggregate tables]
    N --> O[Power BI report]
```

## Population and estimates

- Each test compares an email with no email. Both primary p-values enter Holm correction. The individual Newcombe intervals have no multiplicity adjustment.
- The hash split depends only on the seed and the source row number. Each classifier learns its own preprocessing. Only seven pre-campaign features are allowed.
- The policy estimator sums three times the purchases of selected campaign customers minus three times the purchases of selected controls and divides by all evaluation customers. The other email arm contributes zero. Apply the same formula to spend.
- The quota is the floor of the eligible count times capacity. An independent hash breaks score ties. The random baseline uses the expected gain for that exact quota.
- Each bootstrap sample preserves the sizes of the three arms. The same resampled rows fill each policy's quota. Intervals describe evaluation uncertainty conditional on fitted models.
- Qini uses cumulative treatment purchases minus cumulative control purchases scaled by the ratio of treatment and control counts. Its area is measured above the random line. AUUC integrates the cumulative difference in purchase rates times the prefix size. Both use the pairwise population fraction on the horizontal axis. Equal scores enter together.
- The five fault scenarios start with a trusted snapshot. Missing purchases upstream of both tables cannot be recovered. The full checker uses row membership and snapshot metadata. The allocation test sees group counts alone.
