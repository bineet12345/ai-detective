# AI Detective: "Why did sales drop?"

Ask why a business number moved. AI agents compete to explain it, and every claim links to the query behind it.

A team of agents suggests causes, tests them with SQL, attacks weak ideas and writes a report. It is tested on 16 cases with
known answers.

**[Watch the demo or try a case yourself](https://bineet12345.github.io)** | **[See the test scores](backend/evals/RESULTS.md)**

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
| First look (no model) | Measures the drop: totals, weekly trend, where it happened, and what changed most in every table |
| Planner | Suggests up to 4 different causes, each with a test |
| Investigators | Write and run SQL for one cause each, at the same time |
| Skeptic | Rejects causes that are too small, badly timed or only symptoms. Can name a cause that others missed, or ask for one more round |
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
queried instead of which were planned. 

The second version was more careful, but it accepted "Electronics sales in Odisha fell to zero" as a cause. That is only a
symptom. The planner had suggested the real reason, an empty warehouse, but the investigator added up the stock of all
warehouses, which hid the problem, and guessed a warehouse id that does not exist. Now investigators get the full schema and
the real ids, and a favourite without proof of the event itself goes back for another look.

The third version solved that case, but still missed one where the shop had raised its own Electronics prices. The team tested
app releases, sales, competitors, stock and ads. Nobody thought of our own prices, although the data was there. Better prompts
would only have fixed this one case, so version four adds a **change scan**: plain SQL that compares every table before and
after, and lists the largest changes. It is built from the database schema and names no causes. It also lists misleading
changes, so the agents still have to judge what matters. The single-agent baseline gets the same scan, to keep the comparison fair.

In version four the scan worked, and one query even showed the answer: average price up 25%, units sold down from 3,101 to 1,218.
But that query was written to test a different idea, "cheaper new products", so the skeptic rejected the idea and the answer
with it. In version five the skeptic also reads the evidence on its own, and can name a cause that nobody suggested, as long
as it cites queries that really returned data.

When version five judged the same evidence again, it blamed a cut in display ads. The cut was real, 85%, but that channel
explains only 6% of the drop. Size is arithmetic, so it should not be left to a model's judgement. In version six the skeptic must
say which group its cause touched, and code looks up that group's share of the drop. Below 50%, the answer goes back once and is
then refused. The same report also had sums that were three times too high, because a query joined several daily tables. The SQL
rules now forbid that.

The first three full runs of version six show what these checks can and cannot do. It solved case 4 exactly, the case where version one had
invented an app release. In case 5 it named the right iOS release and measured the damage, but said that the evidence did not
prove the release had broken the checkout, so it reported the case as not solved. That counts as wrong. Stricter checks mean
fewer invented causes, and also more right answers that are not confirmed. The marking was not changed after seeing this; the
results table only counts such cases separately.

Case 6 was simply wrong, with high confidence. An Android version had been released just before the drop, so it appeared in the
"before" period and not in the "after" period. The team read that as the version being removed, and missed the real cause, slow
deliveries. The event check passed, because a query had looked at the releases table. It proves that somebody looked, not that
they understood what they saw.

The agents were frozen here. Versions two to six were improved using cases 1 to 10 only. Cases 11 to 16 were left for the final test.
Results of each version are kept apart (v1 to v6).

`python -m evals.rejudge case_02` runs only the skeptic and reporter again on saved evidence. It is a cheap check while
developing, and is never counted as a result.

`python -m evals.report` writes the scores of every version to [`backend/evals/RESULTS.md`](backend/evals/RESULTS.md).

### Limits

- The cases are synthetic, so real company data would be harder.
- Sixteen cases are enough to find mistakes, but too few for a precise accuracy figure.
- The app runs on your own computer. It has no login, so do not put it on the public internet as it is.

## Fine-tuning a small model

Can a small open model write SQL for this store as well as a large one behind an API? `backend/finetune/` tests that.

1. `make_data.py` creates 2,000 question and SQL pairs from 27 question types. Every query is run on the database first.
2. `train_on_kaggle.ipynb` trains Qwen2.5-Coder 1.5B with LoRA in plain PyTorch, on a free GPU.
3. `score.py` runs the model's SQL on the real database and compares the results.

The 132 test questions have three groups: hand-written ones, trained types with new values, and **8 types that were never
trained on**, which show whether the model learned or only memorised. The data comes from templates, so the
hand-written and new types matter most. Training examples that would give away a test answer are removed.

### Results

| Correct answers | 1.5B model, untrained | 1.5B model, tuned | 120B model, API |
|---|---|---|---|
| Hand-written questions | 7/18 | **16/18** | 18/18 |
| Trained types, new values | 12/50 | **50/50** | not tested |
| Types never trained on | 8/64 | **24/64** | not tested |
| SQL that failed to run | 61 of 132 | **14 of 132** | not tested |

Training took 51 minutes on one free T4 GPU and changed 1.2% of the model's weights.

**What this shows.** The tuned model is reliable on the kinds of question it was trained on, and close to the large model on
the hand-written ones. It does not generalise well: of the 8 new types, it gained 2, kept 1 and still failed 5.
The loss reached almost zero after 50 of 244 steps, so more training on the same data would not help. It needs more varied
question types. Until then, a sensible design sends known question types to the small model and the rest to the large one.

![Loss during training](backend/finetune/loss.png)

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
