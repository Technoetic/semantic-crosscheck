SELECT component, count(*) AS active_count
FROM sxc_temporal.bom_line
WHERE valid_from <= CAST(:day AS date)
  AND valid_until > CAST(:day AS date)
GROUP BY component
