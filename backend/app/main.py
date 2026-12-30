"""The API: browse the cases and ask questions. It never exposes the answer key."""
from functools import lru_cache

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from .agent.analyst import Answer, ask
from .agent.llm import LLM, LLMError
from .agent.team import Report, investigate
from .db import readonly_connection
from .metrics import compare, daily_revenue

app = FastAPI(title="AI Detective", version="0.3.0",
              description="Why did sales drop? Phase 3: a team of agents finds the cause.")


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
    with readonly_connection() as conn:
        return conn.execute("SELECT * FROM catalog.cases ORDER BY case_id").fetchall()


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


@app.post("/cases/{case_id}/investigate")
def investigate_case(case_id: str, llm=Depends(get_llm)) -> Report:
    """Sends the detective team to find the cause. Takes a few minutes on a free model plan."""
    try:
        return investigate(case_id, llm)
    except KeyError:
        raise HTTPException(404, f"No case called {case_id}")
    except LLMError as e:
        raise HTTPException(503, str(e))
