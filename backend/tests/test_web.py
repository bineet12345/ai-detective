"""Checks on the parts of the API that the web page uses."""
import json

import pytest
from fastapi.testclient import TestClient

import app.main as main
import app.saved as saved
from app.agent.llm import LLMError
from app.agent.team import investigate
from tests.test_team import ScriptedTeam


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(saved, "SAVED", tmp_path / "saved")
    monkeypatch.setattr(saved, "RESULTS", tmp_path / "results")
    main.app.dependency_overrides[main.get_llm] = lambda: ScriptedTeam()
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def events(response) -> list[tuple[str, dict]]:
    found = []
    for block in response.text.strip().split("\n\n"):
        if block.startswith("event:"):
            name, data = block.split("\n", 1)
            found.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return found


def test_investigation_streams_every_step_and_is_saved(client):
    assert client.get("/cases/case_04/report").status_code == 404
    got = events(client.post("/cases/case_04/investigate"))
    assert [d.get("agent", name) for name, d in got] == ["first_look", "planner", "investigator", "investigator", "skeptic", "reporter", "done"]
    assert client.get("/cases/case_04/report").json()["main_cause"] == "H1"
    listed = {c["case_id"]: c for c in client.get("/cases").json()}
    assert listed["case_04"]["has_report"] and not listed["case_05"]["has_report"]
    assert listed["case_04"]["net_revenue"]["change_pct"] == -14.4


def test_user_can_suggest_a_cause(client):
    got = events(client.post("/cases/case_04/investigate", json={"suggestion": "Marketing was stopped"}))
    mine = [h for h in got[1][1]["hypotheses"] if h["from_user"]]
    assert [(h["id"], h["claim"]) for h in mine] == [("H3", "Marketing was stopped")]


def test_errors_reach_the_page_and_the_lock_is_released(client):
    class Broken:
        def complete(self, *a, **k):
            raise LLMError("The model's usage limit is reached.")
    main.app.dependency_overrides[main.get_llm] = lambda: Broken()
    for _ in range(2):  # the second try must not say that another investigation is running
        name, data = events(client.post("/cases/case_04/investigate"))[-1]
        assert name == "failed" and "usage limit" in data["message"]


def test_only_one_investigation_at_a_time(client):
    assert main.running.acquire(blocking=False)
    try:
        assert client.post("/cases/case_04/investigate").status_code == 409
    finally:
        main.running.release()


def test_reports_from_test_runs_can_be_replayed(client):
    report = investigate("case_04", ScriptedTeam()).model_dump(mode="json")
    saved.RESULTS.mkdir()
    for name, text in (("phase3_x-20b", "small"), ("team_openai-gpt-oss-120b", "large")):
        (saved.RESULTS / f"{name}.json").write_text(json.dumps({"case_04": {**report, "cause": text}}))
    assert client.get("/cases/case_04/report").json()["cause"] == "large"


def test_answer_is_for_people_only(client):
    answer = client.get("/cases/case_04/answer").json()
    assert "UPI" in answer["cause"] and len(answer["distractors"]) == 2
    assert client.get("/cases/nope/answer").status_code == 404
