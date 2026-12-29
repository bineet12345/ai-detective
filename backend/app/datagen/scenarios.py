"""The 10 cases, i.e. the answer key in code form.

Each case has effects:
  role="cause"      - the real reason revenue moved
  role="distractor" - a real change that looks suspicious but barely matters

Nothing here may reach the agents. Questions must never hint at the cause.
Day numbers count from START_DATE (day 0).
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

START_DATE = date(2026, 1, 1)
DAYS = 180
WINDOW = 28  # compare the 28 days before the change with the 28 days after


def day_to_date(day: int) -> date:
    return START_DATE + timedelta(days=int(day))


@dataclass(frozen=True)
class Effect:
    kind: str
    day: int
    params: dict
    description: str
    role: str = "cause"
    end_day: int = DAYS


@dataclass(frozen=True)
class Case:
    case_id: str
    question: str
    change_day: int
    cause_type: str
    effects: tuple[Effect, ...]
    evidence: str
    scope: dict = field(default_factory=dict)  # e.g. {"state": "Odisha"}
    seed: int = 0

    @property
    def before(self) -> tuple[date, date]:
        return day_to_date(self.change_day - WINDOW), day_to_date(self.change_day - 1)

    @property
    def after(self) -> tuple[date, date]:
        return day_to_date(self.change_day), day_to_date(self.change_day + WINDOW - 1)


def distract(kind: str, day: int, params: dict, description: str, end_day: int = DAYS) -> Effect:
    return Effect(kind, day, params, description, "distractor", end_day)


def _small_price_rise(day: int, product_id: int) -> Effect:
    return distract("price_rise", day, {"product_id": product_id, "pct": 0.15, "elasticity": 2.0},
                    f"Price of slow-selling product {product_id} rose 15%")


def _display_cut(day: int) -> Effect:
    return distract("marketing_cut", day, {"channel": "display", "cut": 0.6},
                    "Display ad spend was cut 60%, but display brings very few orders")


def _harmless_release(day: int, platform: str) -> Effect:
    return distract("app_release", day, {"platform": platform, "version": "6.2.0", "kill": 0.0,
                                         "notes": "New home screen and performance improvements"},
                    f"A normal {platform} app release with no effect on orders")


def _minor_stockout(day: int, product_id: int, warehouse_id: int) -> Effect:
    return distract("stockout", day, {"product_ids": [product_id], "warehouse_id": warehouse_id},
                    f"Slow-selling product {product_id} was out of stock for 6 days at warehouse {warehouse_id}",
                    end_day=day + 6)


# In each category, the last product ids sell slowly (see catalogue() in generator.py).
CASES: list[Case] = [
    Case(
        "case_01", "Revenue from customers in Odisha fell sharply from mid-April. Why?", 105, "stockout",
        (
            Effect("stockout", 105, {"category": "Electronics", "warehouse_id": 1},
                   "All Electronics ran out of stock at the Bhubaneswar warehouse, which serves Odisha and West Bengal",
                   end_day=140),
            _display_cut(103), _harmless_release(104, "android"),
        ),
        "inventory_daily shows 0 units for Electronics at warehouse 1; other categories and warehouses are normal",
        scope={"state": "Odisha"},
    ),
    Case(
        "case_02", "Our net revenue dropped in May compared with April. What happened?", 121, "price_increase",
        (
            Effect("price_rise", 121, {"category": "Electronics", "pct": 0.25, "elasticity": 4.0},
                   "Electronics list prices rose 25% and customers bought far fewer units"),
            _minor_stockout(120, 30, 3), _display_cut(119),
        ),
        "price_history has new higher Electronics prices; Electronics units fall while stock is available",
    ),
    Case(
        "case_03", "Sales have been weak since late April. What is the main reason?", 114, "marketing_cut",
        (
            Effect("marketing_cut", 114, {"channel": "paid_search", "cut": 0.85},
                   "Paid search spend was cut 85%, so paid search visits and orders collapsed"),
            _small_price_rise(113, 20), _harmless_release(115, "ios"),
        ),
        "marketing_daily spend and web_funnel_daily sessions fall for paid_search only; conversion is unchanged",
    ),
    Case(
        "case_04", "Why did sales go down from the second week of May?", 128, "payment_failure",
        (
            Effect("payment_failure", 128, {"method": "upi", "platform": "android", "rate": 0.65},
                   "UPI payments on Android started failing about 65% of the time"),
            _display_cut(126), _minor_stockout(129, 40, 2),
        ),
        "orders with status payment_failed jump for upi on android; web and iOS are normal",
    ),
    Case(
        "case_05", "Revenue slipped in early June and has not recovered. Find out why.", 151, "checkout_bug",
        (
            Effect("app_release", 151, {"platform": "ios", "version": "6.2.0", "kill": 0.85,
                                        "notes": "Redesigned address form at checkout"},
                   "iOS release 6.2.0 broke checkout, so most iOS checkouts never became orders"),
            _small_price_rise(150, 50), _display_cut(149),
        ),
        "web_funnel_daily: iOS checkout_started is steady but orders_placed collapses after release 6.2.0",
    ),
    Case(
        "case_06", "What caused the fall in revenue after 20 April?", 110, "delivery_delay",
        (
            Effect("delivery_delay", 110, {"warehouse_id": 3, "extra_days": 8, "kill": 0.45, "cancel": 0.30},
                   "Deliveries from the Mumbai warehouse became about 8 days slower; customers cancelled and stopped ordering"),
            _harmless_release(109, "android"), _small_price_rise(111, 10),
        ),
        "orders from warehouse 3 are delivered long after promised_date, with more cancellations and fewer orders",
    ),
    Case(
        "case_07", "Net revenue has been down since early May. Why?", 124, "product_quality",
        (
            Effect("quality_issue", 124, {"brand": "Voltix", "refund_rate": 0.75, "kill": 0.15},
                   "A defective batch from the brand Voltix caused a wave of refunds"),
            _display_cut(125), _minor_stockout(123, 60, 4),
        ),
        "refunds jump for brand Voltix with reason 'defective'; other brands keep their usual refund rate",
    ),
    Case(
        "case_08", "Revenue fell in the second half of May. What is behind it?", 135, "competitor_pricing",
        (
            Effect("competitor_undercut", 135, {"category": "Electronics", "pct": 0.30, "kill": 0.50},
                   "A competitor cut Electronics prices 30% and took about half of those sales"),
            _harmless_release(134, "ios"), _minor_stockout(136, 20, 2),
        ),
        "competitor_prices fall for Electronics while our prices and stock are unchanged; Electronics units fall",
    ),
    Case(
        "case_09", "Why has revenue been lower since the middle of April?", 107, "customer_churn",
        (
            Effect("customer_churn", 107, {"top_business": 12},
                   "The 12 biggest business customers stopped ordering"),
            _display_cut(108), _small_price_rise(105, 30),
        ),
        "12 business customers who ordered regularly have no orders after the change; consumers are steady",
    ),
    Case(
        "case_10", "Revenue crashed in the middle of May. What went wrong?", 134, "seasonal_normalisation",
        (
            Effect("sale_event", 120, {"uplift": 1.7, "name": "Summer Mega Sale"},
                   "Nothing broke. The Summer Mega Sale ended and revenue returned to its pre-sale level",
                   end_day=134),
            _display_cut(133), _harmless_release(135, "android"),
        ),
        "calendar_events shows the sale ending; revenue after it matches the weeks before the sale",
    ),
]
CASES = [Case(**{**c.__dict__, "seed": 1000 + i}) for i, c in enumerate(CASES, start=1)]
