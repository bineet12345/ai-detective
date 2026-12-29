# AI Detective: "Why did sales drop?"

Ask why a business number moved. AI agents compete to explain it, and every claim links to the query behind it.

**Status: Phase 1 of 8.** The data and foundation are ready. There are no AI agents yet.

## Run it

You need Docker Desktop, open and running. In a terminal in this folder:

```
cp .env.example .env
docker compose up --build
```

The first start creates about 1.5 million rows. When you see `Application startup complete`, open http://localhost:8000.

## Useful commands

Run these in a second terminal while the app is running.

| Task | Command |
|---|---|
| Run the tests | `docker compose exec api pytest` |
| List the cases | `docker compose exec api python -m app.show_cases` |
| List the cases with answers | `docker compose exec api python -m app.show_cases --answers` |
| Open the database | `docker compose exec db psql -U detective` |
| Rebuild the data | `docker compose exec api python -m app.seed` |
| Stop | `docker compose down` |
| Stop and delete the data | `docker compose down -v` |

## How it works

There are 10 cases. Each is 180 days of a synthetic Indian online store in its own PostgreSQL schema (`case_01` to `case_10`).
Each has one planted cause and two distractors: real changes that look suspicious but barely matter.

The generator first creates the orders customers would have placed. Each effect then removes or changes some of them,
so the answer key holds the true cost of every effect.

| File | What it does |
|---|---|
| `backend/app/datagen/scenarios.py` | The 10 cases and their causes |
| `backend/app/datagen/generator.py` | Simulates the store |
| `backend/app/schema.sql` | Tables, with descriptions the agents will read |
| `backend/app/seed.py` | Loads the data and creates the read-only user |
| `backend/app/metrics.py` | The single definition of net revenue |
| `backend/app/main.py` | API |
| `backend/tests/` | Checks that each cause is visible and agents cannot cheat |

## Keeping the agents honest

Agents will connect as `detective_ro`. It can only read, its queries stop after 10 seconds, and it cannot open the
`answer_key` schema. Case names and questions never hint at the cause.

All data is synthetic. No real customers or companies are included.
