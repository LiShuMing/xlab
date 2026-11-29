SELECT r.label, SUM(s.amount) AS revenue, COUNT(*) AS n
FROM sales s
INNER JOIN customers c ON s.customer_id = c.id
INNER JOIN regions r ON c.region_id = r.id
WHERE c.active = TRUE AND s.amount > 0
GROUP BY r.label
