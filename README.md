# AI Detective: "Why did sales drop?"

Ask why a business number moved. AI agents compete to explain it, and every claim links to the query behind it.

**Status: Phase 5 of 8.** A team of agents suggests causes, tests them with SQL, attacks weak ideas and writes a report.
It is compared with a single agent on 16 cases with known answers.

## Run it

You need Docker Desktop, open and running. In a terminal in this folder:

```
cp .env.example .env
docker compose up --build
```

Put your model key in `.env` as `LLM_API_KEY` before you start. A free Groq key works.

The first start creates about 2.4 million rows. When you see `Application startup complete`, open the web page at http://localhost:3000. The API is at http://localhost:8000.

## Useful commands

Run these in a second terminal while the app is running.

| Task | Command |
|---|---|
| Investigate a case | `docker compose exec api python -m app.investigate case_04` |
| Test the team on all cases | `docker compose exec api python -m evals.run` |
| Test the single-agent baseline | `docker compose exec api python -m evals.run --solo` |
| Compare the results | `docker compose exec api python -m evals.report` |
| Ask a simple question | `docker compose exec api python -m app.ask case_01 "How many orders were completed in March 2026?"` |
| Run the 20-question test | `docker compose exec api python -m evals.run_phase2` |
| Run the tests | `docker compose exec api pytest` |
| List the cases | `docker compose exec api python -m app.show_cases` |
| List the cases with answers | `docker compose exec api python -m app.show_cases --answers` |
| Open the database | `docker compose exec db psql -U detective` |
| Rebuild the data | `docker compose exec api python -m app.seed` |
| Stop | `docker compose down` |
| Stop and delete the data | `docker compose down -v` |

## How it works

There are 16 cases. Each is 180 days of a synthetic Indian online store in its own PostgreSQL schema (`case_01` to `case_16`).
Most have one planted cause and two distractors: real changes that look suspicious but barely matter.
In cases 11 and 12 nothing is wrong, so a good investigator must say so.

The generator first creates the orders customers would have placed. Each effect then removes or changes some of them,
so the answer key holds the true cost of every effect.

| File | What it does |
|---|---|
| `backend/app/datagen/scenarios.py` | The 16 cases and their causes |
| `backend/app/datagen/generator.py` | Simulates the store |
| `backend/app/schema.sql` | Tables, with descriptions the agents will read |
| `backend/app/seed.py` | Loads the data and creates the read-only user |
| `backend/app/metrics.py` | The single definition of net revenue |
| `backend/app/main.py` | API |
| `backend/tests/` | Checks that each cause is visible and agents cannot cheat |

## The web page

Built with Next.js and TypeScript, in `frontend/`.

- Watch the agents work live, or replay a saved investigation without using the model.
- Click any evidence tag to see the numbers and the exact SQL behind it.
- Suggest your own cause, and the team tests it like any other.
- Check the real cause afterwards, and ask follow-up questions.

FastAPI streams each agent's step to the browser with server-sent events.

## Use the tools from other AI apps (MCP)

`backend/app/mcp_server.py` offers three tools, `list_cases`, `describe_tables` and `run_query`, through the Model Context
Protocol. They use the same SQL safety locks as the agents. With the app running, add this to an MCP app such as Claude Desktop:

```json
{
  "mcpServers": {
    "ai-detective": {
      "command": "docker",
      "args": ["compose", "-f", "FULL/PATH/TO/ai-detective/docker-compose.yml", "exec", "-T", "api", "python", "-m", "app.mcp_server"]
    }
  }
}
```

## Automatic tests

GitHub Actions runs all backend tests against a real PostgreSQL, builds the web page and builds the Docker images on every push.

## How the detective team works

```
first look -> planner -> investigators (parallel) -> skeptic -> reporter
                               ^                        |
                               +-- needs more proof ----+
```

| Agent | Job |
|---|---|
| First look (no model) | Measures the drop: totals, weekly trend and where it happened |
| Planner | Suggests up to 4 different causes, each with a test |
| Investigators | Write and run SQL for one cause each, at the same time |
| Skeptic | Rejects causes that are too small, badly timed or only symptoms. Can ask for one more round |
| Reporter | Names the cause. Every claim must cite a query |

Code enforces the rules: claims without real evidence are removed, numbers that are not in the cited evidence
are flagged, and investigators stop after 12 model calls. The team is in `backend/app/agent/team.py`.

## How it is tested

- **Marking** (`backend/evals/marking.py`): *exact* means the right event with every detail, *partial* means some details are missing.
- **Fresh cases:** 11 to 16 were added after the agents were built.
- **False alarms:** two cases have no real drop. Inventing a cause scores zero.
- **Baseline** (`backend/app/agent/solo.py`): one agent with the same model, tables, safety and reporting rules.

### What testing changed

The first version solved some cases but blamed one drop on "a new Android app version". The numbers in the report were
all correct, yet no query had checked that a release happened, and none had. Checking numbers was not enough.
Now an event named in the cause needs a query on the matching table, and the skeptic sees which tables were really
queried instead of which were planned. Results from before and after are kept apart as v1 and v2.

Results are saved in `backend/evals/RESULTS.md`. The cases are synthetic, so real company data would be harder.

## How the question agent works

1. **Retrieve:** find the tables and business terms the question needs (BM25 keyword search).
2. **Write:** the model writes one SQL query, or says the data cannot answer.
3. **Check and run:** the query passes four safety locks, then runs.
4. **Repair:** if it fails, the model sees the real error and tries again, up to 3 attempts.
5. **Explain:** the model writes a short answer. Any number that is not in the result is flagged.

| File | What it does |
|---|---|
| `backend/app/agent/retriever.py` | Finds the right tables and terms |
| `backend/app/agent/glossary.md` | Business definitions, such as net revenue |
| `backend/app/agent/sql_tool.py` | The safety locks |
| `backend/app/agent/analyst.py` | The agent loop and the number check |
| `backend/app/agent/llm.py` | Talks to the model and respects its limits |
| `backend/evals/` | 20 questions with correct answers |

To use another OpenAI-compatible service, change `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` in `.env`.

## Keeping the agents honest

Agents connect as `detective_ro`. It can only read, its queries stop after 10 seconds, and it cannot open the
`answer_key` schema. Case names and questions never hint at the cause.

All data is synthetic. No real customers or companies are included.
