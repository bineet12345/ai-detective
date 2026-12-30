"""Simulates 180 days of an Indian e-commerce store for one case.

Method: create the orders customers WOULD have placed, then let each effect
remove or change some of them. Because we know exactly which sales each effect
removed, the answer key has true numbers instead of guesses.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np

from .scenarios import DAYS, WINDOW, Case, day_to_date

WAREHOUSES = [(1, "Bhubaneswar", "East"), (2, "Gurugram", "North"),
              (3, "Mumbai", "West"), (4, "Bengaluru", "South")]
# state, warehouse, share of customers
STATES = [("Odisha", 1, .12), ("West Bengal", 1, .10), ("Delhi", 2, .11), ("Uttar Pradesh", 2, .10),
          ("Rajasthan", 2, .06), ("Maharashtra", 3, .20), ("Gujarat", 3, .09),
          ("Karnataka", 4, .09), ("Tamil Nadu", 4, .07), ("Telangana", 4, .06)]
# category: (brands, product types, lowest price, highest price, demand weight)
CATEGORIES = {
    "Electronics": (["Voltix", "Nexon", "Auralic"], ["Earbuds", "Smartwatch", "Power Bank", "Speaker", "Keyboard"], 900, 3200, .27),
    "Home & Kitchen": (["Gharana", "Cookwell", "Nestia"], ["Kettle", "Pan", "Lamp", "Bedsheet", "Mixer"], 500, 2200, .17),
    "Fashion": (["Tantu", "Urbanik", "Rang"], ["Kurta", "Jeans", "Sneakers", "Jacket", "Saree"], 500, 2000, .20),
    "Beauty": (["Nirmal", "Glowra", "Aroha"], ["Serum", "Face Wash", "Shampoo", "Perfume", "Sunscreen"], 200, 900, .14),
    "Grocery": (["Annam", "Freshly", "Desi Farm"], ["Rice", "Tea", "Almonds", "Honey", "Olive Oil"], 150, 800, .13),
    "Sports": (["Khelo", "Sprinta", "Fitora"], ["Yoga Mat", "Cricket Bat", "Dumbbell", "Football", "Cycle Helmet"], 400, 1800, .09),
}
PLATFORMS = ["web", "android", "ios"]
SOURCES = ["organic", "direct", "email", "paid_search", "social", "display"]
PAID = {"paid_search": 62.0, "social": 45.0, "display": 30.0}  # INR per click
PAYMENTS = ["upi", "card", "cod", "netbanking"]
FIRST = "Aarav Ananya Arjun Diya Ishaan Kavya Meera Neha Nikhil Priya Rahul Riya Rohan Sanya Tara Varun Vikram Zoya".split()
LAST = "Agarwal Das Gupta Iyer Jena Joshi Khan Mehta Mishra Nair Panda Patel Rao Reddy Sahoo Sharma Singh Verma".split()

N_CUSTOMERS = 5000
N_BUSINESS = 40
ORDERS_PER_DAY = 210
SHOPPER_RETURN_REASONS = ["changed mind", "wrong size", "arrived late", "damaged in transit"]


@dataclass
class GeneratedCase:
    tables: dict[str, list[tuple]]
    lost_revenue: list[float]  # per effect: INR lost in the 28 days after the change


def catalogue(rng):
    """60 products: ids 1-10 Electronics, 11-20 Home & Kitchen, and so on."""
    products, weights = [], []
    for category, (brands, types, low, high, share) in CATEGORIES.items():
        popularity = 0.80 ** np.arange(10)  # later ids in a category sell slowly
        popularity /= popularity.sum()
        for i in range(10):
            brand, kind = brands[i % 3], types[i % 5]
            price = round(float(rng.uniform(low, high)) / 10) * 10 - 1
            series = "Pro" if i >= 5 else "Classic"
            products.append((len(products) + 1, f"{brand} {kind} {series}", category, brand, float(price)))
            weights.append(share * popularity[i])
    return products, np.array(weights)


def generate(case: Case) -> GeneratedCase:
    rng = np.random.default_rng(case.seed)
    products, product_weights = catalogue(rng)
    base_price = np.array([p[4] for p in products])
    category = np.array([p[2] for p in products])
    brand = np.array([p[3] for p in products])

    # ---------- customers ----------
    state_idx = rng.choice(len(STATES), N_CUSTOMERS, p=[s[2] for s in STATES])
    state_warehouse = np.array([s[1] for s in STATES])
    customers = []
    for i in range(N_CUSTOMERS):
        business = i < N_BUSINESS
        name = f"{rng.choice(LAST)} Traders {i + 1}" if business else f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        customers.append((i + 1, name, "business" if business else "consumer",
                          STATES[state_idx[i]][0], day_to_date(-int(rng.integers(1, 700)))))
    # The first 12 business customers place 70% of business orders
    business_weights = np.r_[np.full(12, .70 / 12), np.full(N_BUSINESS - 12, .30 / (N_BUSINESS - 12))]

    # ---------- orders customers would like to place ----------
    demand = np.array([1.12 if day_to_date(d).weekday() >= 5 else 0.95 for d in range(DAYS)])
    demand *= 1 + 0.0003 * np.arange(DAYS)
    sale_days = np.zeros(DAYS, bool)
    events = [(day_to_date(16), day_to_date(25), "Republic Day Sale", "company_sale"),
              (day_to_date(25), day_to_date(25), "Republic Day", "holiday"),
              (day_to_date(62), day_to_date(62), "Holi", "holiday")]
    demand[16:26] *= 1.35
    sale_days[16:26] = True
    for e in case.effects:
        if e.kind == "sale_event":
            demand[e.day:e.end_day] *= e.params["uplift"]
            sale_days[e.day:e.end_day] = True
            events.append((day_to_date(e.day), day_to_date(e.end_day - 1), e.params["name"], "company_sale"))

    day = np.repeat(np.arange(DAYS), rng.poisson(ORDERS_PER_DAY * demand))
    n = len(day)
    is_business = rng.random(n) < 0.045
    customer = np.where(is_business, rng.choice(N_BUSINESS, n, p=business_weights),
                        rng.integers(N_BUSINESS, N_CUSTOMERS, n))
    platform = rng.choice(3, n, p=[.30, .48, .22])
    source = rng.choice(6, n, p=[.33, .22, .08, .22, .13, .02])
    payment = np.where(is_business, rng.choice([1, 3], n), rng.choice(4, n, p=[.55, .24, .15, .06]))
    warehouse = state_warehouse[state_idx[customer]]

    # ---------- items (one row per product in an order) ----------
    per_order = rng.choice([1, 2, 3], n, p=[.62, .27, .11])
    item_order = np.repeat(np.arange(n), per_order)
    item_product = rng.choice(60, len(item_order), p=product_weights / product_weights.sum())
    _, first = np.unique(item_order * 60 + item_product, return_index=True)  # no repeated product
    first.sort()
    item_order, item_product = item_order[first], item_product[first]
    m = len(item_order)
    item_day = day[item_order]
    quantity = np.where(is_business[item_order], rng.integers(3, 9, m), rng.choice([1, 2], m, p=[.85, .15]))
    discount = rng.choice([0, 5, 10], m, p=[.6, .25, .15]) + np.where(sale_days[item_day], 10, 0)

    # ---------- prices ----------
    price = np.tile(base_price, (DAYS, 1))
    price_history = [(p[0], day_to_date(0), p[4]) for p in products]

    def chosen_products(params) -> np.ndarray:
        if "category" in params:
            return category == params["category"]
        if "brand" in params:
            return brand == params["brand"]
        ids = params.get("product_ids") or [params["product_id"]]
        return np.isin(np.arange(1, 61), ids)

    for e in case.effects:
        if e.kind == "price_rise":
            for p in np.flatnonzero(chosen_products(e.params)):
                new = float(round(base_price[p] * (1 + e.params["pct"])))
                price[e.day:, p] = new
                price_history.append((int(p) + 1, day_to_date(e.day), new))
    unit_price = price[item_day, item_product]
    line_total = np.round(quantity * unit_price * (100 - discount) / 100, 2)
    # Value at the old price, so a price rise is not counted as a gain
    base_value = quantity * base_price[item_product] * (100 - discount) / 100

    # ---------- effects remove sales, in funnel order ----------
    # Losses count only inside the question's scope, e.g. only Odisha for case_01
    state_names = np.array([s[0] for s in STATES])[state_idx[customer]]
    in_scope = state_names == case.scope["state"] if "state" in case.scope else np.ones(n, bool)
    order_in_window = in_scope & (day >= case.change_day) & (day < case.change_day + WINDOW)
    in_window = order_in_window[item_order]
    alive = np.ones(m, bool)
    lost = [0.0] * len(case.effects)

    def remove(index: int, chance: np.ndarray) -> None:
        """Drop items with the given chance, and record what that effect cost."""
        nonlocal alive
        gone = alive & (rng.random(m) < chance)
        lost[index] += float(base_value[gone & in_window].sum())
        alive &= ~gone

    def remove_orders(index: int, chance_per_order: np.ndarray) -> None:
        nonlocal alive
        gone = alive & (rng.random(n) < chance_per_order)[item_order]
        lost[index] += float(base_value[gone & in_window].sum())
        alive &= ~gone

    def live_orders() -> np.ndarray:
        return np.bincount(item_order[alive], minlength=n) > 0

    effects = list(enumerate(case.effects))

    def active(e) -> np.ndarray:
        return (day >= e.day) & (day < e.end_day)

    # Stage 1: the customer never visits
    spend_level = {c: np.ones(DAYS) for c in PAID}
    for i, e in effects:
        if e.kind == "marketing_cut":
            spend_level[e.params["channel"]][e.day:e.end_day] = 1 - e.params["cut"]
            hit = active(e) & (source == SOURCES.index(e.params["channel"]))
            remove_orders(i, hit * e.params["cut"])
        elif e.kind == "customer_churn":
            remove_orders(i, (active(e) & (customer < e.params["top_business"])) * 1.0)
        elif e.kind == "delivery_delay":
            # Customers stay away gradually, over the first 10 days
            ramp = np.clip((day - e.day) / 10, 0, 1)
            remove_orders(i, active(e) * (warehouse == e.params["warehouse_id"]) * ramp * e.params["kill"])
    visited = live_orders()

    # Stage 2: visits, but does not add the product to the cart
    stocked_out = np.zeros((DAYS, 5, 60), bool)
    for i, e in effects:
        hit = active(e)[item_order]
        if e.kind == "stockout":
            chosen = chosen_products(e.params)
            stocked_out[e.day:e.end_day, e.params["warehouse_id"], :] |= chosen
            remove(i, (hit & chosen[item_product] & (warehouse[item_order] == e.params["warehouse_id"])) * 1.0)
        elif e.kind == "price_rise":
            chance = 1 - (1 + e.params["pct"]) ** -e.params["elasticity"]
            remove(i, (hit & chosen_products(e.params)[item_product]) * chance)
        elif e.kind in ("competitor_undercut", "quality_issue"):
            remove(i, (hit & chosen_products(e.params)[item_product]) * e.params["kill"])
    carted = live_orders()

    # Stage 3: starts checkout, but no order is created
    releases = [(day_to_date(20), "android", "6.0.0", "Bug fixes"), (day_to_date(22), "ios", "6.0.0", "Bug fixes"),
                (day_to_date(70), "android", "6.1.0", "Faster search"), (day_to_date(72), "ios", "6.1.0", "Faster search")]
    for i, e in effects:
        if e.kind == "app_release":
            releases.append((day_to_date(e.day), e.params["platform"], e.params["version"], e.params["notes"]))
            remove_orders(i, active(e) * (platform == PLATFORMS.index(e.params["platform"])) * e.params["kill"])
    placed = live_orders()

    # Stage 4: the order exists, but payment fails or it is cancelled
    order_value = np.bincount(item_order[alive], base_value[alive], minlength=n)
    failed = rng.random(n) < np.where(payment == PAYMENTS.index("cod"), 0, 0.04)
    cancelled = rng.random(n) < 0.03
    transit = rng.integers(2, 7, n)  # promised in 5 days, so about 1 in 5 is slightly late
    for i, e in effects:
        if e.kind == "payment_failure":
            hit = active(e) & (payment == PAYMENTS.index(e.params["method"]))
            if e.params["platform"]:
                hit &= platform == PLATFORMS.index(e.params["platform"])
            extra = hit & ~failed & (rng.random(n) < e.params["rate"])
            failed |= extra
            lost[i] += float(order_value[extra & placed & order_in_window].sum())
        elif e.kind == "delivery_delay":
            hit = active(e) & (warehouse == e.params["warehouse_id"])
            transit = transit + hit * (e.params["extra_days"] + rng.integers(-2, 3, n))
            extra = hit & ~cancelled & ~failed & (rng.random(n) < e.params["cancel"])
            cancelled |= extra
            lost[i] += float(order_value[extra & placed & order_in_window].sum())
    status = np.where(failed, "payment_failed", np.where(cancelled, "cancelled", "completed"))

    # ---------- write orders, numbered in time order so gaps give nothing away ----------
    # Most orders arrive in the evening
    hour = np.clip(rng.normal(17, 4, n), 0, 23.99)
    order_rows = np.flatnonzero(placed)
    order_rows = order_rows[np.argsort(day[order_rows] + hour[order_rows] / 24, kind="stable")]
    new_id = np.zeros(n, int)
    new_id[order_rows] = np.arange(1, len(order_rows) + 1)
    delivered_day = day + transit
    orders = []
    for o in order_rows:
        when = datetime.combine(day_to_date(day[o]), datetime.min.time()) + timedelta(seconds=int(hour[o] * 3600))
        arrived = status[o] == "completed" and delivered_day[o] < DAYS
        orders.append((int(new_id[o]), int(customer[o]) + 1, when, str(status[o]), PLATFORMS[platform[o]],
                       SOURCES[source[o]], PAYMENTS[payment[o]], int(warehouse[o]), day_to_date(day[o] + 5),
                       day_to_date(delivered_day[o]) if arrived else None))
    live = np.flatnonzero(alive)
    live = live[np.argsort(new_id[item_order[live]], kind="stable")]
    items = [(int(new_id[item_order[k]]), int(item_product[k]) + 1, int(quantity[k]), float(unit_price[k]),
              int(discount[k]), float(line_total[k])) for k in live]

    # ---------- refunds ----------
    refund_chance = np.full(m, 0.03)
    faulty = np.zeros(m, bool)
    for i, e in effects:
        if e.kind == "quality_issue":
            faulty |= (item_day >= e.day) & (item_day < e.end_day) & chosen_products(e.params)[item_product]
            refund_chance[faulty] = e.params["refund_rate"]
    refund_draw = rng.random(m)
    refund_day = delivered_day[item_order] + rng.integers(1, 6, m)
    refunded = alive & (status[item_order] == "completed") & (refund_draw < refund_chance) & (refund_day < DAYS)
    refund_in_window = (refund_day >= case.change_day) & (refund_day < case.change_day + WINDOW)
    for i, e in effects:
        if e.kind == "quality_issue":
            extra = refunded & faulty & refund_in_window & (refund_draw >= 0.03)
            lost[i] += float(line_total[extra].sum())
    refunds = []
    refund_rows = np.flatnonzero(refunded)
    for k in refund_rows[np.argsort(refund_day[refund_rows], kind="stable")]:
        reason = "defective" if faulty[k] or rng.random() < .15 else str(rng.choice(SHOPPER_RETURN_REASONS))
        refunds.append((len(refunds) + 1, int(new_id[item_order[k]]), int(item_product[k]) + 1,
                        day_to_date(refund_day[k]), float(line_total[k]), reason))

    # ---------- supporting tables ----------
    funnel, clicks = [], defaultdict(int)
    shape = (DAYS, 3, 6)

    def count(mask):
        out = np.zeros(shape, int)
        np.add.at(out, (day[mask], platform[mask], source[mask]), 1)
        return out

    n_visited, n_carted, n_placed = count(visited), count(carted), count(placed)
    checkout = n_carted + rng.poisson(n_carted * 0.5)
    cart = checkout + rng.poisson(n_carted * 0.9)
    sessions = cart + rng.poisson(n_visited * 28)
    for d in range(DAYS):
        for p in range(3):
            for s in range(6):
                funnel.append((day_to_date(d), PLATFORMS[p], SOURCES[s], int(sessions[d, p, s]),
                               int(cart[d, p, s]), int(checkout[d, p, s]), int(n_placed[d, p, s])))
                clicks[d, SOURCES[s]] += int(sessions[d, p, s])
    # A budget follows the plan, so spend = planned clicks x cost per click
    typical = {c: np.mean([clicks[d, c] for d in range(60, 100)]) for c in PAID}
    marketing = [(day_to_date(d), c, round(float(typical[c] * cpc * spend_level[c][d] * rng.normal(1, .04)), 2), clicks[d, c])
                 for d in range(DAYS) for c, cpc in PAID.items()]

    competitor = []
    for d in range(0, DAYS, 7):
        for p in range(60):
            factor = rng.normal(1.01, 0.02)
            for e in case.effects:
                if e.kind == "competitor_undercut" and d + 6 >= e.day and chosen_products(e.params)[p]:
                    factor *= 1 - e.params["pct"]
            competitor.append((day_to_date(d), p + 1, "BazaarNow", round(float(base_price[p] * factor), 2)))

    return GeneratedCase(
        tables={
            "warehouses": WAREHOUSES,
            "states": [(s[0], s[1]) for s in STATES],
            "customers": customers,
            "products": [(*p[:4], float(price[-1, i])) for i, p in enumerate(products)],
            "price_history": price_history,
            "orders": orders,
            "order_items": items,
            "refunds": refunds,
            "inventory_daily": _inventory(rng, item_product[alive], item_day[alive], quantity[alive],
                                          warehouse[item_order[alive]], stocked_out),
            "web_funnel_daily": funnel,
            "marketing_daily": marketing,
            "competitor_prices": competitor,
            "app_releases": sorted(releases),
            "calendar_events": events,
        },
        lost_revenue=[round(x, 2) for x in lost],
    )


def _inventory(rng, product, day, quantity, warehouse, stocked_out) -> list[tuple]:
    """Closing stock. It is 0 only when an effect says so, never by accident."""
    sold = np.zeros((DAYS, 5, 60), int)
    np.add.at(sold, (day, warehouse, product), quantity)
    peak = np.maximum(sold.max(axis=0), 3)
    capacity = peak * 6 + rng.integers(0, 6, peak.shape)
    stock = capacity.copy()
    rows = []
    for d in range(DAYS):
        stock = np.where(stock <= peak, capacity, stock) - sold[d]
        closing = np.where(stocked_out[d], 0, stock)
        for w in range(1, 5):
            for p in range(60):
                rows.append((day_to_date(d), w, p + 1, int(closing[w, p])))
        stock = np.where(stocked_out[d], 0, stock)
    return rows
