"""Question types for the training data, each with a correct query.

TRAIN types teach the model. NEW types are never used in training, so they show
whether it learned to write SQL for this store or only memorised patterns.
Every function gets a random generator and returns (question, sql).
"""
from datetime import date, timedelta

from app.datagen.generator import CATEGORIES, PAYMENTS, PLATFORMS, SOURCES, STATES, WAREHOUSES

MONTHS = [("January", 1), ("February", 2), ("March", 3), ("April", 4), ("May", 5), ("June", 6)]
BRANDS = [b for brands, *_ in CATEGORIES.values() for b in brands]
CATS = list(CATEGORIES)
STATE_NAMES = [s[0] for s in STATES]
HOUSES = [w[1] for w in WAREHOUSES]
CHANNELS = ["paid_search", "social", "display"]
WORDS = {"android": "Android", "ios": "iOS", "web": "web", "upi": "UPI", "card": "card", "cod": "cash on delivery",
         "netbanking": "netbanking", "paid_search": "paid search", "social": "social", "display": "display",
         "payment_failed": "payment failed", "completed": "completed", "cancelled": "cancelled"}
ITEMS = "orders o JOIN order_items i ON i.order_id = o.order_id"


def month(r):
    """A month: how to say it, its first day, and the first day of the next month."""
    name, m = r.choice(MONTHS)
    return r.choice([f"in {name} 2026", f"during {name} 2026", f"for {name} 2026"]), date(2026, m, 1), date(2026, m + 1, 1)


def ts(start, end, column="o.order_ts"):
    return f"{column} >= '{start}' AND {column} < '{end}'"


def days(start, end, column):
    return f"{column} BETWEEN '{start}' AND '{end - timedelta(days=1)}'"


def two_periods(r):
    """28 days before and after a date, as in a real investigation."""
    middle = date(2026, 1, 1) + timedelta(days=r.randrange(40, 145))
    return middle - timedelta(days=28), middle, middle + timedelta(days=28)


def say(r, *ways):
    return r.choice(ways)


# ---------------------------------------------------------------- types used for training
def orders_by_status(r):
    when, a, b = month(r)
    s = r.choice(["completed", "cancelled", "payment_failed"])
    return say(r, f"How many orders were {WORDS[s]} {when}?" if s != "payment_failed" else f"How many orders had a failed payment {when}?",
               f"Count the orders with status {s} {when}."), \
        f"SELECT count(*) AS orders FROM orders o WHERE o.status = '{s}' AND {ts(a, b)}"


def revenue_of_state(r):
    when, a, b = month(r)
    s = r.choice(STATE_NAMES)
    return say(r, f"What was the gross revenue from customers in {s} {when}?", f"How much did customers from {s} spend on completed orders {when}?"), \
        f"SELECT round(sum(i.line_total), 2) AS gross_revenue FROM {ITEMS} JOIN customers c ON c.customer_id = o.customer_id WHERE o.status = 'completed' AND c.state = '{s}' AND {ts(a, b)}"


def revenue_by_category(r):
    when, a, b = month(r)
    return say(r, f"What was the gross revenue of each category {when}?", f"Show sales by product category {when}."), \
        f"SELECT p.category, round(sum(i.line_total), 2) AS gross_revenue FROM {ITEMS} JOIN products p ON p.product_id = i.product_id WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY p.category ORDER BY gross_revenue DESC"


def top_products(r):
    when, a, b = month(r)
    n, c = r.choice([3, 5, 10]), r.choice(CATS)
    return say(r, f"Which {n} {c} products sold the most units {when}? Give the name and units.", f"Top {n} products in {c} by units sold {when}, with the number of units."), \
        f"SELECT p.name, sum(i.quantity) AS units FROM {ITEMS} JOIN products p ON p.product_id = i.product_id WHERE o.status = 'completed' AND p.category = '{c}' AND {ts(a, b)} GROUP BY p.product_id, p.name ORDER BY units DESC LIMIT {n}"


def top_brands(r):
    when, a, b = month(r)
    n = r.choice([3, 5])
    return say(r, f"Which {n} brands earned the most gross revenue {when}, and how much?", f"Top {n} brands by gross revenue {when}."), \
        f"SELECT p.brand, round(sum(i.line_total), 2) AS gross_revenue FROM {ITEMS} JOIN products p ON p.product_id = i.product_id WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY p.brand ORDER BY gross_revenue DESC LIMIT {n}"


def spend_of_channel(r):
    when, a, b = month(r)
    c = r.choice(CHANNELS)
    return say(r, f"How much was spent on {WORDS[c]} ads {when}?", f"What was the {WORDS[c]} marketing spend {when}?"), \
        f"SELECT round(sum(spend_inr), 2) AS spend_inr FROM marketing_daily WHERE channel = '{c}' AND {days(a, b, 'day')}"


def sessions_by_platform(r):
    when, a, b = month(r)
    return say(r, f"How many sessions did each platform get {when}?", f"Website visits by platform {when}?"), \
        f"SELECT platform, sum(sessions) AS sessions FROM web_funnel_daily WHERE {days(a, b, 'day')} GROUP BY platform"


def payment_failure(r):
    when, a, b = month(r)
    m, p = r.choice(["upi", "card", "netbanking"]), r.choice(PLATFORMS)
    return say(r, f"What percentage of {WORDS[m]} orders on {WORDS[p]} had a failed payment {when}?", f"{WORDS[m]} payment failure rate on {WORDS[p]} {when}, in percent?"), \
        f"SELECT round(100.0 * count(*) FILTER (WHERE o.status = 'payment_failed') / count(*), 2) AS failed_pct FROM orders o WHERE o.payment_method = '{m}' AND o.platform = '{p}' AND {ts(a, b)}"


def orders_by_platform(r):
    when, a, b = month(r)
    return say(r, f"How many orders were placed on each platform {when}?", f"Number of orders by platform {when}, all statuses."), \
        f"SELECT o.platform, count(*) AS orders FROM orders o WHERE {ts(a, b)} GROUP BY o.platform"


def checkout_conversion(r):
    when, a, b = month(r)
    p = r.choice(PLATFORMS)
    return say(r, f"What percentage of started checkouts on {WORDS[p]} became placed orders {when}?", f"Checkout conversion on {WORDS[p]} {when}, in percent?"), \
        f"SELECT round(100.0 * sum(orders_placed) / sum(checkout_started), 2) AS checkout_conversion_pct FROM web_funnel_daily WHERE platform = '{p}' AND {days(a, b, 'day')}"


def late_deliveries(r):
    when, a, b = month(r)
    w = r.choice(HOUSES)
    return say(r, f"What percentage of delivered orders from the {w} warehouse arrived late, for orders placed {when}?", f"Late delivery rate in percent for the {w} warehouse, orders placed {when}?"), \
        f"SELECT round(100.0 * count(*) FILTER (WHERE o.delivered_date > o.promised_date) / count(*), 2) AS late_pct FROM orders o JOIN warehouses w ON w.warehouse_id = o.warehouse_id WHERE w.name = '{w}' AND o.delivered_date IS NOT NULL AND {ts(a, b)}"


def refunds_by_category(r):
    when, a, b = month(r)
    by = r.choice(["category", "brand"])
    return say(r, f"What was the total refund amount for each {by} {when}?", f"Refunds by {by} {when}, in INR."), \
        f"SELECT p.{by}, round(sum(r.amount), 2) AS refund_amount FROM refunds r JOIN products p ON p.product_id = r.product_id WHERE {days(a, b, 'r.refund_date')} GROUP BY p.{by} ORDER BY refund_amount DESC"


def refunds_by_reason(r):
    when, a, b = month(r)
    return say(r, f"How many refunds were there for each reason {when}?", f"Count refunds by reason {when}."), \
        f"SELECT reason, count(*) AS refunds FROM refunds WHERE {days(a, b, 'refund_date')} GROUP BY reason ORDER BY refunds DESC"


def competitor_price(r):
    when, a, b = month(r)
    return say(r, f"What was the average competitor price of each category for weeks starting {when}?", f"Average rival price by category, weeks starting {when}."), \
        f"SELECT p.category, round(avg(c.price), 2) AS avg_competitor_price FROM competitor_prices c JOIN products p ON p.product_id = c.product_id WHERE {days(a, b, 'c.week_start')} GROUP BY p.category"


def out_of_stock(r):
    when, a, b = month(r)
    w = r.choice(HOUSES)
    return say(r, f"How many different products were out of stock at the {w} warehouse on at least one day {when}?", f"Number of products with zero stock at any time at {w} {when}?"), \
        f"SELECT count(DISTINCT v.product_id) AS products FROM inventory_daily v JOIN warehouses w ON w.warehouse_id = v.warehouse_id WHERE w.name = '{w}' AND v.units_on_hand = 0 AND {days(a, b, 'v.day')}"


def active_customers(r):
    when, a, b = month(r)
    return say(r, f"How many customers of each segment placed an order {when}?", f"Active customers by segment {when}?"), \
        f"SELECT c.segment, count(DISTINCT o.customer_id) AS customers FROM orders o JOIN customers c ON c.customer_id = o.customer_id WHERE {ts(a, b)} GROUP BY c.segment"


def order_value(r):
    when, a, b = month(r)
    p = r.choice(PLATFORMS)
    return say(r, f"What was the average order value on {WORDS[p]} {when}?", f"AOV for {WORDS[p]} {when}?"), \
        f"SELECT round(sum(i.line_total) / count(DISTINCT o.order_id), 2) AS average_order_value FROM {ITEMS} WHERE o.status = 'completed' AND o.platform = '{p}' AND {ts(a, b)}"


def net_revenue(r):
    if r.random() < .5:
        when, a, b = month(r)
    else:
        a, _, b = two_periods(r)
        when = f"from {a} to {b - timedelta(days=1)}"
    return say(r, f"What was the net revenue {when}?", f"Give the net revenue after refunds {when}."), \
        f"SELECT round((SELECT sum(i.line_total) FROM {ITEMS} WHERE o.status = 'completed' AND {ts(a, b)}) - (SELECT coalesce(sum(amount), 0) FROM refunds WHERE {days(a, b, 'refund_date')}), 2) AS net_revenue"


def units_of_brand(r):
    when, a, b = month(r)
    b_ = r.choice(BRANDS)
    return say(r, f"How many units of {b_} products were sold {when}?", f"Units sold for the brand {b_} {when}?"), \
        f"SELECT sum(i.quantity) AS units FROM {ITEMS} JOIN products p ON p.product_id = i.product_id WHERE o.status = 'completed' AND p.brand = '{b_}' AND {ts(a, b)}"


def price_on_day(r):
    d, c = date(2026, 1, 5) + timedelta(days=r.randrange(170)), r.choice(CATS)
    return say(r, f"What was the average list price of {c} products on {d}?", f"Average {c} list price as of {d}?"), \
        f"SELECT round(avg(h.price), 2) AS avg_price FROM products p JOIN LATERAL (SELECT price FROM price_history x WHERE x.product_id = p.product_id AND x.valid_from <= '{d}' ORDER BY x.valid_from DESC LIMIT 1) h ON true WHERE p.category = '{c}'"


def cost_per_click(r):
    when, a, b = month(r)
    return say(r, f"What was the cost per click of each marketing channel {when}?", f"Compare cost per click by channel {when}."), \
        f"SELECT channel, round(sum(spend_inr) / sum(clicks), 2) AS cost_per_click FROM marketing_daily WHERE {days(a, b, 'day')} GROUP BY channel"


def _split(a, m, b, column="o.order_ts"):
    return f"{column} >= '{a}' AND {column} < '{m}'", f"{column} >= '{m}' AND {column} < '{b}'"


def _periods(a, m, b):
    return f"{a} to {m - timedelta(days=1)} (before) with {m} to {b - timedelta(days=1)} (after)"


def compare_orders(r):
    a, m, b = two_periods(r)
    by = r.choice(["platform", "payment_method", "traffic_source"])
    before, after = _split(a, m, b)
    return f"Compare completed orders by {by.replace('_', ' ')} for {_periods(a, m, b)}.", \
        f"SELECT o.{by}, count(*) FILTER (WHERE {before}) AS before_orders, count(*) FILTER (WHERE {after}) AS after_orders FROM orders o WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY o.{by}"


def compare_spend(r):
    a, m, b = two_periods(r)
    before, after = _split(a, m, b, "day")
    return f"Compare marketing spend by channel for {_periods(a, m, b)}.", \
        f"SELECT channel, round(sum(spend_inr) FILTER (WHERE {before}), 2) AS before_spend, round(sum(spend_inr) FILTER (WHERE {after}), 2) AS after_spend FROM marketing_daily WHERE day >= '{a}' AND day < '{b}' GROUP BY channel"


def compare_revenue(r):
    a, m, b = two_periods(r)
    by = r.choice(["category", "brand"])
    before, after = _split(a, m, b)
    return f"Compare gross revenue by {by} for {_periods(a, m, b)}.", \
        f"SELECT p.{by}, round(sum(i.line_total) FILTER (WHERE {before}), 2) AS before_revenue, round(sum(i.line_total) FILTER (WHERE {after}), 2) AS after_revenue FROM {ITEMS} JOIN products p ON p.product_id = i.product_id WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY p.{by}"


def releases(r):
    p = r.choice(["android", "ios"])
    return say(r, f"Which {WORDS[p]} app versions were released, and when?", f"List all {WORDS[p]} app releases with their dates."), \
        f"SELECT release_date, version FROM app_releases WHERE platform = '{p}' ORDER BY release_date"


def customers_per_state(r):
    s = r.choice(["consumer", "business"])
    return say(r, f"How many {s} customers are there in each state?", f"Number of {s} customers by state?"), \
        f"SELECT state, count(*) AS customers FROM customers WHERE segment = '{s}' GROUP BY state ORDER BY customers DESC"


def daily_orders(r):
    a = date(2026, 1, 3) + timedelta(days=r.randrange(160))
    b = a + timedelta(days=7)
    return f"Show the number of completed orders per day from {a} to {b - timedelta(days=1)}.", \
        f"SELECT o.order_ts::date AS day, count(*) AS orders FROM orders o WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY 1 ORDER BY 1"


# ---------------------------------------------------------------- types NEVER used for training
def new_failure_by_method(r):
    a, m, b = two_periods(r)
    before, after = _split(a, m, b)
    return f"Compare the payment failure percentage by payment method, without cash on delivery, for {_periods(a, m, b)}.", \
        f"SELECT o.payment_method, round(100.0 * count(*) FILTER (WHERE o.status = 'payment_failed' AND {before}) / count(*) FILTER (WHERE {before}), 2) AS before_failed_pct, round(100.0 * count(*) FILTER (WHERE o.status = 'payment_failed' AND {after}) / count(*) FILTER (WHERE {after}), 2) AS after_failed_pct FROM orders o WHERE o.payment_method <> 'cod' AND {ts(a, b)} GROUP BY o.payment_method"


def new_average_discount(r):
    when, a, b = month(r)
    return f"What was the average discount percentage of items in each category, for completed orders {when}?", \
        f"SELECT p.category, round(avg(i.discount_pct), 2) AS avg_discount_pct FROM {ITEMS} JOIN products p ON p.product_id = i.product_id WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY p.category"


def new_best_day(r):
    when, a, b = month(r)
    return f"Which day had the highest gross revenue {when}, and how much was it?", \
        f"SELECT o.order_ts::date AS day, round(sum(i.line_total), 2) AS gross_revenue FROM {ITEMS} WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY 1 ORDER BY gross_revenue DESC LIMIT 1"


def new_top_customers(r):
    when, a, b = month(r)
    n = r.choice([3, 5])
    return f"Who were the {n} customers with the highest gross revenue {when}? Give the name and amount.", \
        f"SELECT c.name, round(sum(i.line_total), 2) AS gross_revenue FROM {ITEMS} JOIN customers c ON c.customer_id = o.customer_id WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY c.customer_id, c.name ORDER BY gross_revenue DESC LIMIT {n}"


def new_stock_on_day(r):
    d, w = date(2026, 1, 5) + timedelta(days=r.randrange(170)), r.choice(HOUSES)
    return f"How many units of stock did the {w} warehouse have on {d}, for each category?", \
        f"SELECT p.category, sum(v.units_on_hand) AS units FROM inventory_daily v JOIN products p ON p.product_id = v.product_id JOIN warehouses w ON w.warehouse_id = v.warehouse_id WHERE w.name = '{w}' AND v.day = '{d}' GROUP BY p.category"


def new_delivery_by_state(r):
    when, a, b = month(r)
    return f"What was the average delivery time in days for each customer state, for orders placed {when}?", \
        f"SELECT c.state, round(avg(o.delivered_date - o.order_ts::date), 2) AS avg_days FROM orders o JOIN customers c ON c.customer_id = o.customer_id WHERE o.delivered_date IS NOT NULL AND {ts(a, b)} GROUP BY c.state"


def new_share_of_source(r):
    when, a, b = month(r)
    s = r.choice(SOURCES)
    return f"What percentage of all orders placed {when} came from {s.replace('_', ' ')}?", \
        f"SELECT round(100.0 * count(*) FILTER (WHERE o.traffic_source = '{s}') / count(*), 2) AS share_pct FROM orders o WHERE {ts(a, b)}"


def new_many_products(r):
    when, a, b = month(r)
    return f"How many completed orders contained more than one product {when}?", \
        f"SELECT count(*) AS orders FROM (SELECT o.order_id FROM {ITEMS} WHERE o.status = 'completed' AND {ts(a, b)} GROUP BY o.order_id HAVING count(*) > 1) t"


ALL = {k: f for k, f in list(globals().items()) if callable(f) and getattr(f, "__module__", "") == __name__ and not k.startswith("_")}
HELPERS = {"month", "ts", "days", "two_periods", "say"}
NEW = {k: f for k, f in ALL.items() if k.startswith("new_")}
TRAIN = {k: f for k, f in ALL.items() if k not in NEW and k not in HELPERS}
