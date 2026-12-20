-- One row per arm: assigned customers, visitors, buyers, spend and the
-- per-assigned rates. The denominator is everyone assigned, zeros included.
SELECT
    arm,
    COUNT(*)                               AS assigned,
    SUM(visit)                             AS visitors,
    SUM(conversion)                        AS buyers,
    ROUND(SUM(spend), 2)                   AS total_spend,
    SUM(visit)      * 1.0 / COUNT(*)       AS visit_rate,
    SUM(conversion) * 1.0 / COUNT(*)       AS conversion_rate,
    ROUND(SUM(spend) / COUNT(*), 4)        AS spend_per_assigned
FROM cohort
GROUP BY arm
ORDER BY CASE arm WHEN 'control' THEN 0 WHEN 'A' THEN 1 ELSE 2 END;
