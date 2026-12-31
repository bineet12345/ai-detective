"""The first look every analyst takes before guessing. Plain SQL, no model.

F1 how much net revenue moved and through what (orders, sales, refunds)
F2 week by week, starting well before the change
F3 which states, categories, platforms and so on lost the most
F4 what changed most in every other table (change_scan.py)
It shows WHERE the drop is and what else moved. Finding out WHY is the agents' job.
"""
from psycopg import sql

from ..db import readonly_connection
from .change_scan import change_scan
from .evidence import Evidence

# Named differently from the orders table, because refunds need ALL orders, not only recent ones
SCOPED_ORDERS = """period_orders AS (
  SELECT o.*, c.state, c.segment, CASE WHEN order_ts::date <= '{before_end}' THEN 'before' ELSE 'after' END AS period
  FROM orders o JOIN customers c USING (customer_id)
  WHERE order_ts >= '{before_start}' AND order_ts < '{after_end}'::date + 1{scope}
)"""

TOTALS = """WITH {orders}, facts AS (
  SELECT period, 'gross_revenue' AS metric, sum(line_total) AS v FROM period_orders JOIN order_items USING (order_id) WHERE status = 'completed' GROUP BY 1
  UNION ALL SELECT CASE WHEN refund_date <= '{before_end}' THEN 'before' ELSE 'after' END, 'refunds', sum(amount)
    FROM refunds JOIN orders o USING (order_id) JOIN customers c USING (customer_id)
    WHERE refund_date BETWEEN '{before_start}' AND '{after_end}'{scope} GROUP BY 1
  UNION ALL SELECT period, status || '_orders', count(*) FROM period_orders GROUP BY 1, 2
), sides AS (
  SELECT metric, sum(v) FILTER (WHERE period = 'before') AS before, sum(v) FILTER (WHERE period = 'after') AS after FROM facts GROUP BY 1
)
SELECT metric, round(before) AS before, round(after) AS after, round(100 * (after - before) / before, 1) AS change_pct FROM (
  SELECT 'net_revenue' AS metric, sum(CASE metric WHEN 'gross_revenue' THEN before WHEN 'refunds' THEN -before END) AS before,
         sum(CASE metric WHEN 'gross_revenue' THEN after WHEN 'refunds' THEN -after END) AS after FROM sides
  UNION ALL SELECT * FROM sides
) t ORDER BY metric"""

WEEKLY = """SELECT (('{before_start}'::date - 42) + 7 * ((order_ts::date - ('{before_start}'::date - 42)) / 7)) AS week_start,
       round(sum(line_total)) AS gross_revenue, count(DISTINCT order_id) AS completed_orders
FROM orders o JOIN order_items i USING (order_id) JOIN customers c USING (customer_id)
WHERE status = 'completed' AND order_ts >= '{before_start}'::date - 42 AND order_ts < '{after_end}'::date + 1{scope}
GROUP BY 1 ORDER BY 1"""

BREAKDOWN = """WITH {orders}, sales AS (
  SELECT o.*, p.category, i.line_total, w.name AS warehouse
  FROM period_orders o JOIN order_items i USING (order_id) JOIN products p USING (product_id) JOIN warehouses w USING (warehouse_id)
  WHERE status = 'completed'
)
SELECT split_by, value, round(b) AS before, round(a) AS after, round(100 * (a / nullif(b, 0) - 1), 1) AS change_pct,
       CASE WHEN sum(a) OVER everyone < 0.95 * sum(b) OVER everyone
            THEN round(100 * (b - a) / (sum(b) OVER everyone - sum(a) OVER everyone)) END AS share_of_drop_pct
FROM (SELECT d.split_by, d.value, coalesce(sum(line_total) FILTER (WHERE period = 'before'), 0) AS b,
             coalesce(sum(line_total) FILTER (WHERE period = 'after'), 0) AS a
      FROM sales, LATERAL (VALUES ('state', state), ('category', category), ('platform', platform), ('traffic_source', traffic_source),
                            ('payment_method', payment_method), ('segment', segment), ('warehouse', warehouse)) AS d(split_by, value)
      GROUP BY 1, 2) t
WINDOW everyone AS (PARTITION BY split_by) ORDER BY 1, 3 DESC"""


def first_look(case: dict) -> list[Evidence]:
    values = {k: case[k].isoformat() for k in ("before_start", "before_end", "after_start", "after_end")}
    state = case["scope"].get("state")
    values["scope"] = f" AND c.state = '{state}'" if state else ""
    values["orders"] = SCOPED_ORDERS.format(**values)
    found = []
    with readonly_connection() as conn:
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(case["case_id"])))
        for number, (purpose, query) in enumerate([("Totals before and after", TOTALS), ("Weekly trend", WEEKLY),
                                                   ("Gross revenue split by group. share_of_drop_pct = how much of the whole drop this group explains", BREAKDOWN)], start=1):
            text = query.format(**values)
            rows = conn.execute(text).fetchall()
            found.append(Evidence(id=f"F{number}", purpose=purpose, sql=text, columns=list(rows[0]), rows=rows))
    return [*found, change_scan(case)]
