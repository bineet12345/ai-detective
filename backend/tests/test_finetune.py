"""Checks on the fine-tuning data and marking. No GPU or model needed."""
import json

import pytest

import finetune.score as score
from evals.questions import QUESTIONS
from finetune.make_data import DATA
from finetune.questions import NEW, TRAIN


def load(name):
    return [json.loads(line) for line in (DATA / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def data():
    return load("train"), load("test")


def test_nothing_from_the_test_is_in_the_training_data(data):
    train, test = data
    assert not {e["question"].lower() for e in train} & {e["question"].lower() for e in test}
    assert not {e["sql"] for e in train} & {e["sql"] for e in test}
    assert not {e["type"] for e in train} & set(NEW)
    assert {e["type"] for e in train} == set(TRAIN)
    assert not {q[2].lower() for q in QUESTIONS} & {e["question"].lower() for e in train}


def test_every_correct_query_passes_its_own_marking(data):
    for e in data[1]:
        assert score.check(e, f"```sql\n{e['sql']}\n```") == "correct", e["id"]


def test_marking_rejects_wrong_and_unsafe_sql(data):
    example = data[1][0]
    assert score.check(example, "SELECT 1") == "wrong result"
    assert score.check(example, "DELETE FROM orders").startswith("error")
    assert score.check(example, "I think the answer is 5").startswith("error")


def test_score_report(data, monkeypatch, tmp_path, capsys):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "test.jsonl").write_text((DATA / "test.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(score, "HERE", tmp_path)
    file = tmp_path / "predictions.json"
    file.write_text(json.dumps({"about": {"model": "x"}, "answers": {"small model, tuned": {e["id"]: e["sql"] for e in data[1]}}}))
    monkeypatch.setattr("sys.argv", ["score", str(file)])
    score.main()
    assert "18/18" in capsys.readouterr().out and (tmp_path / "RESULTS.md").exists()
