"""The database tools as an MCP server, so other AI apps can use them too.

MCP (Model Context Protocol) is a standard way to give tools to AI apps. An app such
as Claude Desktop starts this program and talks to it through standard input/output:

    docker compose exec -T api python -m app.mcp_server

It uses the same four SQL safety locks as our own agents, and has no tool for the answers.
"""
import psycopg
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .agent.analyst import as_text
from .agent.retriever import load_tables
from .agent.sql_tool import SQLRejected, explain_error, run_sql
from .db import readonly_connection

server = MCPServer("ai-detective", instructions="Find out why revenue changed at an online store. "
                   "Pick a case, read its tables, then run SELECT queries to test possible causes.")


def _tables(case_id: str):
    with readonly_connection() as conn:
        if not conn.execute("SELECT 1 FROM catalog.cases WHERE case_id = %s", [case_id]).fetchone():
            raise ToolError(f"No case called {case_id}. Use list_cases to see them.")
    return load_tables(case_id)


@server.tool()
def list_cases() -> list[dict]:
    """The cases to investigate: a question and the two periods to compare."""
    with readonly_connection() as conn:
        rows = conn.execute("SELECT * FROM catalog.cases ORDER BY case_id").fetchall()
    return [{k: v if k == "scope" else as_text(v) for k, v in row.items()} for row in rows]


@server.tool()
def describe_tables(case_id: str) -> str:
    """Tables, columns, meanings and example values for one case. Read this before writing SQL."""
    return "\n\n".join(t.text for t in _tables(case_id))


@server.tool()
def run_query(case_id: str, sql: str) -> dict:
    """Runs one PostgreSQL SELECT query on a case. Read-only, 10 seconds and 200 rows at most."""
    allowed = {t.name for t in _tables(case_id)}
    try:
        result = run_sql(sql, case_id, allowed)
    except (SQLRejected, psycopg.Error) as e:
        raise ToolError(explain_error(e)) from e
    return {"columns": result.columns, "truncated": result.truncated,
            "rows": [[None if row[c] is None else as_text(row[c]) for c in result.columns] for row in result.rows]}


if __name__ == "__main__":
    server.run()
