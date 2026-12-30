"""Ask the agent from the terminal.

python -m app.ask case_01 "How many orders were completed in March 2026?"
"""
import sys

from .agent.analyst import ask, result_table
from .agent.llm import LLM, LLMError
from .agent.sql_tool import QueryResult


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit('Usage: python -m app.ask case_01 "your question"')
    try:
        a = ask(sys.argv[1], sys.argv[2], LLM())
    except LLMError as e:
        sys.exit(str(e))
    except KeyError:
        sys.exit(f"No case called {sys.argv[1]}. Use case_01 to case_10.")
    print(f"\nTables given to the model: {', '.join(a.tables_given)}")
    for i, step in enumerate(a.steps, start=1):
        print(f"\nAttempt {i}\n{step.sql}")
        print(f"  -> {step.error or f'{step.row_count} rows'}")
    if a.rows:
        print("\n" + result_table(QueryResult(a.columns, a.rows, a.truncated)))
    print(f"\nANSWER ({a.status}): {a.answer}")
    if a.unverified_numbers:
        print(f"WARNING: not found in the result: {', '.join(a.unverified_numbers)}")
    print(f"[{a.llm_calls} model calls, {a.tokens:,} tokens, {a.llm_seconds}s]")


if __name__ == "__main__":
    main()
