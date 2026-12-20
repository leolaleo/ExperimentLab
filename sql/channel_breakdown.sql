-- Conversion by prior purchase channel and arm. Descriptive only: channel is a
-- pre-campaign feature, so these are subgroup rates, not causal effects.
SELECT
    channel,
    arm,
    COUNT(*)                         AS assigned,
    SUM(conversion)                  AS buyers,
    SUM(conversion) * 1.0 / COUNT(*) AS conversion_rate
FROM cohort
GROUP BY channel, arm
ORDER BY channel, CASE arm WHEN 'control' THEN 0 WHEN 'A' THEN 1 ELSE 2 END;
