"""The one official definition of net revenue. Everything else must reuse it.

net revenue = line totals of completed orders (by order date)
            - refunds (by refund date)
"""
from datetime import date

from psycopg import sql

DAILY_REVENUE = """
WITH days AS (
    SELECT generate_series(%(start)s::date, %(end)s::date, interval '1 day')::date AS day
), sales AS (
    SELECT o.order_ts::date AS day, sum(i.line_total) AS amount, count(DISTINCT o.order_id) AS orders
    FROM {schema}.orders o
    JOIN {schema}.order_items i USING (order_id)
    JOIN {schema}.customers c USING (customer_id)
    WHERE o.status = 'completed'
      AND o.order_ts >= %(start)s::date AND o.order_ts < %(end)s::date + 1
      AND (%(state)s::text IS NULL OR c.state = %(state)s)
    GROUP BY 1
), returned AS (
    SELECT r.refund_date AS day, sum(r.amount) AS amount
    FROM {schema}.refunds r
    JOIN {schema}.orders o USING (order_id)
    JOIN {schema}.customers c USING (customer_id)
    WHERE r.refund_date BETWEEN %(start)s AND %(end)s
      AND (%(state)s::text IS NULL OR c.state = %(state)s)
    GROUP BY 1
)
SELECT days.day,
       coalesce(sales.orders, 0) AS orders,
       coalesce(sales.amount, 0) AS gross_revenue,
       coalesce(returned.amount, 0) AS refunds,
       coalesce(sales.amount, 0) - coalesce(returned.amount, 0) AS net_revenue
FROM days LEFT JOIN sales USING (day) LEFT JOIN returned USING (day)
ORDER BY days.day
"""


def daily_revenue(conn, schema: str, start: date, end: date, scope: dict | None = None) -> list[dict]:
    query = sql.SQL(DAILY_REVENUE).format(schema=sql.Identifier(schema))
    return conn.execute(query, {"start": start, "end": end, "state": (scope or {}).get("state")}).fetchall()


def compare(conn, case: dict) -> dict:
    """Net revenue in the 28 days before the change against the 28 days after."""
    def total(start, end):
        return float(sum(r["net_revenue"] for r in daily_revenue(conn, case["case_id"], start, end, case["scope"])))

    before = total(case["before_start"], case["before_end"])
    after = total(case["after_start"], case["after_end"])
    return {"before": round(before, 2), "after": round(after, 2),
            "change_pct": round(100 * (after - before) / before, 1)}
