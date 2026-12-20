-- Reconciliation: the per-arm totals must sum back to the whole snapshot.
-- A mismatch means a join fan-out or a dropped row.
WITH per_arm AS (
    SELECT arm, COUNT(*) AS assigned, SUM(conversion) AS buyers, SUM(spend) AS spend
    FROM cohort GROUP BY arm
)
SELECT
    (SELECT SUM(assigned) FROM per_arm)        AS arm_assigned_total,
    (SELECT COUNT(*) FROM cohort)              AS snapshot_rows,
    (SELECT SUM(buyers) FROM per_arm)          AS arm_buyers_total,
    (SELECT SUM(conversion) FROM cohort)       AS snapshot_buyers,
    ROUND((SELECT SUM(spend) FROM per_arm), 2) AS arm_spend_total,
    ROUND((SELECT SUM(spend) FROM cohort), 2)  AS snapshot_spend,
    (SELECT COUNT(DISTINCT row_id) FROM cohort) AS distinct_keys;
