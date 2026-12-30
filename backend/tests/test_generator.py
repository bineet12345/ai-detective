"""Checks on the simulation itself. No database needed."""
import re

import pytest

from app.datagen.generator import generate
from app.datagen.scenarios import CASES


@pytest.fixture(scope="module", params=CASES, ids=lambda c: c.case_id)
def pair(request):
    return request.param, generate(request.param)


def test_real_cause_costs_far_more_than_distractors(pair):
    case, data = pair
    if case.cause_type in ("seasonal_normalisation", "no_problem"):
        pytest.skip("nothing removed orders in this case")
    cause = sum(l for e, l in zip(case.effects, data.lost_revenue) if e.role == "cause")
    noise = sum(l for e, l in zip(case.effects, data.lost_revenue) if e.role == "distractor")
    assert noise < 0.2 * cause


def test_order_ids_have_no_gaps(pair):
    """A gap would tell an agent that orders were removed."""
    _, data = pair
    assert [o[0] for o in data.tables["orders"]] == list(range(1, len(data.tables["orders"]) + 1))


def test_same_seed_gives_same_data():
    assert generate(CASES[0]).tables == generate(CASES[0]).tables


def test_questions_do_not_give_away_the_cause():
    hints = ["stock", "price", "marketing", "payment", "upi", "ios", "android", "app", "delivery",
             "refund", "competitor", "business customer", "sale ended", "voltix", "electronics"]
    for case in CASES:
        assert not [h for h in hints if re.search(rf"\b{h}s?\b", case.question.lower())], case.case_id
