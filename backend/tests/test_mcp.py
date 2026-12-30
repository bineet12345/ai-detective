"""Starts the MCP server as a real AI app would, and uses its tools."""
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def talk(*calls):
    async def run():
        program = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server"], env=dict(os.environ))
        async with stdio_client(program) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            return names, [await session.call_tool(name, arguments) for name, arguments in calls]
    return asyncio.run(run())


def text(result) -> str:
    return "\n".join(c.text for c in result.content)


def test_tools_work_and_stay_safe():
    names, (cases, tables, good, bad, secret, missing) = talk(
        ("list_cases", {}),
        ("describe_tables", {"case_id": "case_04"}),
        ("run_query", {"case_id": "case_04", "sql": "SELECT count(*) AS n FROM warehouses"}),
        ("run_query", {"case_id": "case_04", "sql": "DELETE FROM orders"}),
        ("run_query", {"case_id": "case_04", "sql": "SELECT * FROM answer_key.answers"}),
        ("describe_tables", {"case_id": "answer_key"}),
    )
    assert names == {"list_cases", "describe_tables", "run_query"}
    assert "case_16" in text(cases) and "TABLE orders" in text(tables)
    assert json.loads(text(good))["rows"] == [["4"]]
    for result in (bad, secret, missing):
        assert result.is_error
    assert "SELECT" in text(bad) and "not available" in text(secret) and "No case" in text(missing)
