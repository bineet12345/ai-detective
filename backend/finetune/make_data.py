"""Creates the training and test files. No model needed.

python -m finetune.make_data

Every query is run on the database, and only those that work and return real values
are kept. Nothing in the training file may give away a test answer: not the same question,
not the same SQL for another case, and not other SQL with the same result.
"""
import json
import random
import re
from collections import Counter
from pathlib import Path

import psycopg
import sqlglot
from sqlglot import exp

from app.agent.analyst import SQL_RULES, describe
from app.agent.retriever import load_tables, retrieve
from app.agent.sql_tool import run_sql
from app.datagen.scenarios import CASES
from evals.questions import QUESTIONS
from evals.run_phase2 import matches

from .questions import NEW, TRAIN

DATA = Path(__file__).parent / "data"
SYSTEM = """You write one PostgreSQL SELECT query for an online store. Reply with the SQL only.

{rules}

{context}"""


def messages(case_id: str, question: str) -> list[dict]:
    """The same tables and business terms that the real agent would get."""
    return [{"role": "system", "content": SYSTEM.format(rules=SQL_RULES, context=describe(retrieve(case_id, question)))},
            {"role": "user", "content": question}]


def works(case_id: str, question: str, query: str) -> bool:
    known = {t.name for t in load_tables(case_id)}
    needed = {t.name for t in sqlglot.parse_one(query, read="postgres").find_all(exp.Table)} & known
    if not needed <= {t.name for t in retrieve(case_id, question).tables}:
        return False  # the model could not know about a missing table
    try:
        rows = run_sql(query, case_id, known).rows
        if limit := re.search(r"LIMIT (\d+)$", query):  # a tie for the last place has no single right answer
            more = run_sql(re.sub(r"LIMIT \d+$", f"LIMIT {int(limit[1]) + 1}", query), case_id, known).rows
            if len(more) > len(rows) and list(more[-1].values())[-1] == list(rows[-1].values())[-1]:
                return False
    except psycopg.Error:
        return False
    return bool(rows) and all(v is not None for row in rows for v in row.values())


class Secret:
    """Everything the training data must stay away from."""

    def __init__(self, hand: list[dict]):
        self.questions, self.sql, self.checked = set(), set(), {}
        self.answers = [(e["case_id"], self._run(e["case_id"], e["sql"])) for e in hand]
        self.add(hand)

    @staticmethod
    def _run(case_id: str, query: str) -> list[dict]:
        return run_sql(query, case_id, {t.name for t in load_tables(case_id)}).rows

    def add(self, examples: list[dict]) -> None:
        self.questions |= {e["question"].lower() for e in examples}
        self.sql |= {e["sql"] for e in examples}

    def leaks(self, question: str, query: str) -> bool:
        if question.lower() in self.questions or query in self.sql:
            return True
        if query not in self.checked:  # does it answer a hand-written question in other words?
            self.checked[query] = any(matches(rows, self._run(case_id, query)) for case_id, rows in self.answers)
        return self.checked[query]


def make(types: dict, count: int, group: str, r: random.Random, seen: set[str], secret: Secret) -> list[dict]:
    examples, names = [], sorted(types)
    tries = 0
    while len(examples) < count and tries < count * 20:
        name = names[tries % len(names)]
        tries += 1
        case_id = r.choice(CASES).case_id
        question, query = types[name](r)
        key = f"{case_id} {question.lower()}"
        if key in seen or secret.leaks(question, query) or not works(case_id, question, query):
            continue
        seen.add(key)
        examples.append({"id": f"{group}_{len(examples):04d}", "group": group, "type": name, "case_id": case_id,
                         "question": question, "messages": messages(case_id, question), "sql": query})
    return examples


def main() -> None:
    r = random.Random(7)
    hand = [{"id": qid, "group": "hand_written", "type": "hand_written", "case_id": c, "question": q, "messages": messages(c, q), "sql": s}
            for qid, c, q, s in QUESTIONS if s]
    seen = {f"{e['case_id']} {e['question'].lower()}" for e in hand}
    secret = Secret(hand)
    # These types have only two possible queries, so keeping one for the test would leave little to train on
    varied = {k: f for k, f in TRAIN.items() if k not in ("releases", "customers_per_state")}
    known = make(varied, 50, "known_type", r, seen, secret)
    secret.add(known)
    new = make(NEW, 64, "new_type", r, seen, secret)
    secret.add(new)
    test = hand + known + new
    train = make(TRAIN, 2000, "train", r, seen, secret)
    r.shuffle(train)
    DATA.mkdir(exist_ok=True)
    for name, examples in (("train", train), ("test", test)):
        with open(DATA / f"{name}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            f.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in examples)
        print(f"{name}: {len(examples)} examples, {dict(Counter(e['group'] for e in examples))}")
    print("types per training question:", len({e["type"] for e in train}))


if __name__ == "__main__":
    main()
