SELECT part_id, sum(qty) AS firm_qty
FROM sxc_window.orders
WHERE status = 'FIRM' AND part_id = :part
  AND due_on >= DATE '2026-01-01'
  AND due_on <= CAST(:date_to AS date)
GROUP BY part_id
