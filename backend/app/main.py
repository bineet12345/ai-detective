"""The API behind the web page: cases, questions and investigations.

The agents never see the answer key. Only /answer reads it, so a person can check
the team's work afterwards.
"""
import json
import queue
import threading
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from .agent.analyst import Answer, ask
from .agent.llm import LLM, LLMError
from .agent.team import Report, investigate
from .db import admin_connection, readonly_connection
from .metrics import compare, daily_revenue
from .saved import has_report, load_report, save_report

app = FastAPI(title="AI Detective", version="0.5.0",
              description="Why did sales drop? A team of agents finds the cause.")


def find_case(conn, case_id: str) -> dict:
    case = conn.execute("SELECT * FROM catalog.cases WHERE case_id = %s", [case_id]).fetchone()
    if case is None:
        raise HTTPException(404, f"No case called {case_id}")
    return case


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/docs")


@app.get("/health")
def health():
    with readonly_connection() as conn:
        count = conn.execute("SELECT count(*) AS n FROM catalog.cases").fetchone()["n"]
    return {"status": "ok", "cases": count}


@app.get("/cases")
def list_cases():
    return [{**case, "has_report": has_report(case["case_id"])} for case in cases_with_change()]


@lru_cache
def cases_with_change() -> list[dict]:
    """Worked out once, because the data never changes while the app runs."""
    with readonly_connection() as conn:
        cases = conn.execute("SELECT * FROM catalog.cases ORDER BY case_id").fetchall()
        return [{**case, "net_revenue": compare(conn, case)} for case in cases]


@app.get("/cases/{case_id}")
def get_case(case_id: str):
    with readonly_connection() as conn:
        case = find_case(conn, case_id)
        return {**case, "net_revenue": compare(conn, case)}


@app.get("/cases/{case_id}/revenue")
def get_revenue(case_id: str):
    """Daily net revenue for the 56 days around the change."""
    with readonly_connection() as conn:
        case = find_case(conn, case_id)
        return daily_revenue(conn, case_id, case["before_start"], case["after_end"], case["scope"])


@app.get("/cases/{case_id}/tables")
def get_tables(case_id: str):
    """Table names, descriptions and columns: what an agent needs before writing SQL."""
    with readonly_connection() as conn:
        find_case(conn, case_id)
        return conn.execute(
            """
            SELECT c.relname AS table_name,
                   obj_description(c.oid) AS description,
                   json_agg(json_build_object('column', a.attname,
                                              'type', format_type(a.atttypid, a.atttypmod),
                                              'description', col_description(c.oid, a.attnum))
                            ORDER BY a.attnum) AS columns
            FROM pg_class c
            JOIN pg_namespace s ON s.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
            WHERE s.nspname = %s AND c.relkind = 'r'
            GROUP BY c.oid, c.relname ORDER BY c.relname
            """, [case_id]).fetchall()


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500, examples=["How many orders were completed in March 2026?"])


@lru_cache
def shared_llm() -> LLM:
    return LLM()  # one shared client, so the pacing covers all requests


def get_llm() -> LLM:
    try:
        return shared_llm()
    except LLMError as e:
        raise HTTPException(503, str(e))


@app.post("/cases/{case_id}/ask")
def ask_question(case_id: str, body: Question, llm=Depends(get_llm)) -> Answer:
    """Turns a question into SQL, runs it safely and explains the result."""
    try:
        return ask(case_id, body.question, llm)
    except KeyError:
        raise HTTPException(404, f"No case called {case_id}")
    except LLMError as e:
        raise HTTPException(503, str(e))


class Start(BaseModel):
    suggestion: str | None = Field(None, max_length=300, description="A cause you want the team to check")


running = threading.Lock()  # one investigation at a time, to protect the model limit


@app.post("/cases/{case_id}/investigate")
def investigate_case(case_id: str, body: Start | None = None, llm=Depends(get_llm)) -> StreamingResponse:
    """Runs the team and streams each step as it happens (server-sent events)."""
    with readonly_connection() as conn:
        find_case(conn, case_id)
    if not running.acquire(blocking=False):
        raise HTTPException(409, "Another investigation is running. Wait for it to finish.")
    events: queue.Queue = queue.Queue()
    suggestion = (body.suggestion or "").strip() if body else ""

    def work():
        try:
            report = investigate(case_id, llm, lambda agent, change: events.put(("step", {"agent": agent, **jsonable_encoder(change)})),
                                 suggestion=suggestion or None)
            save_report(report)
            events.put(("done", {}))
        except LLMError as e:
            events.put(("failed", {"message": str(e)}))
        except Exception as e:  # tell the page, instead of leaving it waiting forever
            events.put(("failed", {"message": f"The investigation stopped: {type(e).__name__}"}))
            raise
        finally:
            running.release()

    def stream():
        while True:
            try:
                name, data = events.get(timeout=10)
            except queue.Empty:
                yield ": still working\n\n"  # keeps the connection open while waiting for the model
                continue
            yield f"event: {name}\ndata: {json.dumps(data)}\n\n"
            if name != "step":
                return

    threading.Thread(target=work, daemon=True).start()
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/cases/{case_id}/report")
def saved_report(case_id: str) -> Report:
    """The latest saved investigation. Free to replay: it does not call the model."""
    report = load_report(case_id)
    if report is None:
        raise HTTPException(404, "This case has not been investigated yet.")
    return report


@app.get("/cases/{case_id}/answer")
def real_answer(case_id: str):
    """The planted cause, for a person who wants to check the team's work."""
    with admin_connection() as conn:
        answer = conn.execute("SELECT cause, effects FROM answer_key.answers WHERE case_id = %s", [case_id]).fetchone()
    if answer is None:
        raise HTTPException(404, f"No case called {case_id}")
    return {"cause": answer["cause"], "distractors": [e["description"] for e in answer["effects"] if e["role"] == "distractor"]}
