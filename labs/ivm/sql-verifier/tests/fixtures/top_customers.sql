SELECT c_custkey, SUM(l_quantity) AS quantity
FROM customer
JOIN orders ON c_custkey = o_custkey
JOIN lineitem ON o_orderkey = l_orderkey
WHERE l_quantity > 0
GROUP BY c_custkey
ORDER BY quantity DESC, c_custkey
LIMIT 10
