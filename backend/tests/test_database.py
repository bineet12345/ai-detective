"""Checks on the seeded database: drops are visible, clues exist, agents are locked down."""
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.db import admin_connection, readonly_connection
from app.main import app
from app.metrics import compare


@pytest.fixture(scope="module")
def conn():
    with admin_connection() as c:
        yield c


def cases():
    return [f"case_{i:02d}" for i in range(1, 17)]


def get_case(conn, case_id):
    return conn.execute("SELECT * FROM catalog.cases WHERE case_id = %s", [case_id]).fetchone()


@pytest.mark.parametrize("case_id", cases())
def test_revenue_drops_only_when_it_should(conn, case_id):
    change = compare(conn, get_case(conn, case_id))["change_pct"]
    if case_id in ("case_11", "case_12"):
        assert abs(change) < 3, "these cases have no real problem"
    else:
        assert change < -8


# For each case: (value for the affected part, value for a healthy part).
# {p} becomes the date filter, once for "before" and once for "after".
ORDERS_JOIN = "orders o JOIN order_items i USING (order_id) JOIN products p USING (product_id) WHERE o.order_ts::date {p}"
CLUES = {
    "case_01": ("SELECT avg(units_on_hand) FROM inventory_daily JOIN products p USING (product_id) WHERE day {p} AND warehouse_id=1 AND category='Electronics'",
                "SELECT avg(units_on_hand) FROM inventory_daily JOIN products p USING (product_id) WHERE day {p} AND warehouse_id=1 AND category<>'Electronics'"),
    "case_02": (f"SELECT sum(quantity) FROM {ORDERS_JOIN} AND category='Electronics'",
                f"SELECT sum(quantity) FROM {ORDERS_JOIN} AND category<>'Electronics'"),
    "case_03": ("SELECT sum(spend_inr) FROM marketing_daily WHERE day {p} AND channel='paid_search'",
                "SELECT sum(spend_inr) FROM marketing_daily WHERE day {p} AND channel='social'"),
    "case_04": ("SELECT avg((status<>'payment_failed')::int) FROM orders o WHERE order_ts::date {p} AND platform='android' AND payment_method='upi'",
                "SELECT avg((status<>'payment_failed')::int) FROM orders o WHERE order_ts::date {p} AND platform<>'android' AND payment_method='upi'"),
    "case_05": ("SELECT sum(orders_placed)::float/sum(checkout_started) FROM web_funnel_daily WHERE day {p} AND platform='ios'",
                "SELECT sum(orders_placed)::float/sum(checkout_started) FROM web_funnel_daily WHERE day {p} AND platform<>'ios'"),
    "case_06": ("SELECT avg((delivered_date<=promised_date)::int) FROM orders WHERE order_ts::date {p} AND delivered_date IS NOT NULL AND warehouse_id=3",
                "SELECT avg((delivered_date<=promised_date)::int) FROM orders WHERE order_ts::date {p} AND delivered_date IS NOT NULL AND warehouse_id<>3"),
    "case_07": ("SELECT 1-(SELECT sum(amount) FROM refunds JOIN products p USING (product_id) WHERE refund_date {p} AND brand='Voltix')/sum(line_total) FROM " + ORDERS_JOIN + " AND brand='Voltix'",
                "SELECT 1-(SELECT sum(amount) FROM refunds JOIN products p USING (product_id) WHERE refund_date {p} AND brand<>'Voltix')/sum(line_total) FROM " + ORDERS_JOIN + " AND brand<>'Voltix'"),
    "case_08": ("SELECT avg(price) FROM competitor_prices JOIN products p USING (product_id) WHERE week_start {p} AND category='Electronics'",
                "SELECT avg(price) FROM competitor_prices JOIN products p USING (product_id) WHERE week_start {p} AND category<>'Electronics'"),
    "case_09": ("SELECT count(*) FROM orders JOIN customers USING (customer_id) WHERE order_ts::date {p} AND segment='business'",
                "SELECT count(*) FROM orders JOIN customers USING (customer_id) WHERE order_ts::date {p} AND segment='consumer'"),
    "case_13": ("SELECT avg(units_on_hand) FROM inventory_daily JOIN products p USING (product_id) WHERE day {p} AND warehouse_id=3 AND category='Fashion'",
                "SELECT avg(units_on_hand) FROM inventory_daily JOIN products p USING (product_id) WHERE day {p} AND warehouse_id=3 AND category<>'Fashion'"),
    "case_14": ("SELECT avg((status<>'payment_failed')::int) FROM orders o WHERE order_ts::date {p} AND payment_method='netbanking'",
                "SELECT avg((status<>'payment_failed')::int) FROM orders o WHERE order_ts::date {p} AND payment_method<>'netbanking'"),
    "case_15": ("SELECT sum(orders_placed)::float/sum(checkout_started) FROM web_funnel_daily WHERE day {p} AND platform='android'",
                "SELECT sum(orders_placed)::float/sum(checkout_started) FROM web_funnel_daily WHERE day {p} AND platform<>'android'"),
    "case_16": ("SELECT sum(spend_inr) FROM marketing_daily WHERE day {p} AND channel='social'",
                "SELECT sum(spend_inr) FROM marketing_daily WHERE day {p} AND channel='paid_search'"),
}


@pytest.mark.parametrize("case_id", CLUES)
def test_clue_points_to_the_right_place(conn, case_id):
    case = get_case(conn, case_id)
    conn.execute(f"SET search_path TO {case_id}")

    def ratio(query):
        values = []
        for part in ("before", "after"):
            period = f"BETWEEN '{case[part + '_start']}' AND '{case[part + '_end']}'"
            values.append(float(next(iter(conn.execute(query.replace("{p}", period)).fetchone().values()))))
        return values[1] / values[0]

    affected, healthy = CLUES[case_id]
    assert ratio(affected) < 0.78, "the planted problem should be visible"
    assert 0.88 < ratio(healthy) < 1.12, "the healthy part should look normal"


def test_case_10_returns_to_the_level_before_the_sale(conn):
    case = get_case(conn, "case_10")
    row = conn.execute("""
        SELECT sum(line_total) FILTER (WHERE order_ts::date BETWEEN %(a)s::date - 42 AND %(a)s::date - 15) AS pre_sale,
               sum(line_total) FILTER (WHERE order_ts::date BETWEEN %(a)s AND %(b)s) AS after_sale
        FROM case_10.orders JOIN case_10.order_items USING (order_id) WHERE status = 'completed'
        """, {"a": case["after_start"], "b": case["after_end"]}).fetchone()
    assert 0.92 < float(row["after_sale"] / row["pre_sale"]) < 1.08


@pytest.mark.parametrize("case_id", cases())
def test_funnel_agrees_with_orders(conn, case_id):
    row = conn.execute(f"""SELECT (SELECT sum(orders_placed) FROM {case_id}.web_funnel_daily) AS funnel,
                                  (SELECT count(*) FROM {case_id}.orders) AS orders""").fetchone()
    assert row["funnel"] == row["orders"]


@pytest.mark.parametrize("statement", [
    "DELETE FROM case_01.orders",
    "DROP TABLE case_01.orders",
    "UPDATE case_01.products SET current_price = 1",
    "CREATE TABLE case_01.hack (x int)",
    "SELECT * FROM answer_key.answers",
])
def test_readonly_user_is_blocked(statement):
    # Switch off the read-only default first: permissions alone must still stop it.
    with readonly_connection() as c:
        c.execute("SET default_transaction_read_only = off")
        c.commit()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(statement)


def test_api():
    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok", "cases": 16}
    assert len(client.get("/cases").json()) == 16
    assert len(client.get("/cases/case_01/revenue").json()) == 56
    assert len(client.get("/cases/case_01/tables").json()) == 14
    assert client.get("/cases/nope").status_code == 404
    assert "cause" not in client.get("/cases/case_01").text
