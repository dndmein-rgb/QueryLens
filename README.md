# QueryLens

**Ask your data in plain English. See exactly how every answer was computed.**

QueryLens turns natural-language business questions into PostgreSQL queries, runs them safely against a read-only role, and shows you the SQL, the tables it touched, the assumptions it made, and any join the schema cannot prove.

---

## ✨ Highlights

- 🗣️ **Plain-English questions** over your own PostgreSQL data
- 🔍 **Transparent answers**: SQL, tables read, assumptions, and join evidence on every result
- 🛡️ **Defense in depth**: AST validation, a read-only database role, statement timeouts, cost ceilings, and row limits
- 🔁 **Self-correcting**: failed queries go back to the model with the exact error, inside a bounded retry budget
- ❓ **Asks before guessing**: clarifying questions only when wording has a genuinely ambiguous meaning
- 📈 **Analysis, not just lookups**: period comparisons, contribution breakdowns, and anomaly detection, computed deterministically and checked before they are described
- 📊 **Charts and CSV export** generated from validated results
- 🧾 **Append-only audit trail** of every question, with no result rows stored

---

## 🧭 How It Works

```
Question ──▶ Schema context ──▶ LLM proposes SQL or a clarifying question
                                        │
                                        ▼
                     AST validation  ──▶  read-only execution
                                        (timeout · cost cap · row limit)
                                        │
                                        ▼
              Explanation: tables · joins · assumptions  ──▶  Answer, chart, or CSV
```

Every stage emits structured JSON logs and OpenTelemetry spans that share one request ID, so any answer can be traced end to end.

---

## 🧱 Tech Stack

| Layer | Technology |
|---|---|
| Orchestration | LangGraph, LangChain |
| LLM providers | Groq, Google Gemini |
| API | FastAPI, Uvicorn |
| Database | PostgreSQL 16, psycopg 3, psycopg-pool |
| SQL analysis | sqlglot (AST validation) |
| Cache and sessions | Redis |
| Auth | Argon2id, JWT (HS256), rotating refresh tokens |
| Frontend | Next.js 16, React 19, Tailwind CSS 4, Motion, Recharts |
| Observability | OpenTelemetry, structured JSON logs, LangSmith |
| Testing and quality | pytest, pyright, ruff, GitHub Actions |

---

## 📁 Project Structure

```
QueryLens/
├── src/querylens/          # Python backend (the core package)
│   ├── api.py              # FastAPI app: /query, /rerun, /export.csv, auth, databases
│   ├── app.py              # Wiring: builds the pipeline from settings
│   ├── cli.py              # `querylens ask | chat | eval | audit`
│   ├── config.py           # Environment settings, read once
│   ├── llm.py              # LLM protocol, Groq and Gemini adapters
│   ├── audit.py            # Append-only audit records
│   ├── export.py           # Streamed CSV export
│   ├── token_cap.py        # Daily token budget, enforced before model calls
│   ├── observability.py    # Request IDs, JSON logging, tracing
│   ├── checkpoint.py       # Postgres checkpointer for the pipeline
│   ├── chat.py             # Interactive terminal conversation
│   ├── analysis/           # Deterministic comparisons and anomaly detection
│   ├── auth/               # Passwords, JWTs, refresh rotation, rate limits
│   ├── charts/             # Chart specs: proposed by the model, validated by the server
│   ├── databases/          # User-registered database connections (encrypted)
│   ├── evals/              # Gold-set runner, comparison, gate, conversations
│   ├── pipeline/           # LangGraph workflow: generate, validate, execute, explain
│   ├── safety/             # Validator, executor, policy, connection pools
│   ├── schema/             # Introspection, caching, prompt rendering
│   └── seed/               # Deterministic sample business data generator
├── apps/web/               # Next.js chat interface
│   ├── app/                # Routes and global styles
│   ├── components/         # Chat, results table, chart, explain panel, auth
│   └── lib/                # API client, auth context, schemas, chat state
├── evals/
│   ├── gold/               # Hand-written questions and reference SQL
│   └── runs/               # Saved eval reports and the committed baseline
├── infra/
│   ├── docker/             # docker-compose and ordered SQL init scripts
│   └── seed/               # Ground-truth file describing planted patterns
├── tests/                  # pytest suite (offline and database-backed)
├── scripts/                # Debugging helpers
└── .github/workflows/      # CI: lint, type check, tests, accuracy gate
```

### Module roles

| Module | Responsibility |
|---|---|
| `pipeline/graph.py` | LangGraph state machine: load schema → generate → validate → execute → explain → format, with a bounded correction loop |
| `pipeline/output.py` | Parses the model's reply into either SQL or a clarifying question, rejecting anything malformed |
| `pipeline/prompt.py` | System prompt, worked examples, and per-question context |
| `safety/validator.py` | Parses SQL into an AST and rejects anything that is not one safe SELECT |
| `safety/executor.py` | Runs validated SQL with a cost check, row limit, and read-only session |
| `safety/pools.py` | One connection pool per database, validating and recycling connections |
| `analysis/service.py` | Runs comparisons and anomaly scans, anchored to the latest data date |
| `analysis/grounding.py` | Rejects any generated summary that quotes a number the analysis did not compute |
| `schema/introspect.py` | Reads tables, keys, and allowlisted sample values from the database |
| `evals/runner.py` | Scores each gold case by result equivalence, not string matching |
| `auth/refresh.py` | Rotating refresh tokens; reuse of an old token revokes the whole family |

---

## 🧭 Request Lifecycle

1. The web app or CLI sends a question with an optional session ID.
2. The API checks the bearer token, resolves the target database, and checks the daily token cap.
3. If the question asks for analysis, the deterministic service runs. Otherwise the SQL pipeline runs.
4. The model returns SQL or one clarifying question. Clarifications stop the run and wait for a reply.
5. The validator rejects anything outside the allowlist. Rejections go back to the model with the rule that failed.
6. The executor runs the query under the read-only role, then the explainer lists tables and joins.
7. The result, chart payload, and explanation are returned. The audit row is written either way.

---

## 🚀 Quick Start

### Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Node.js 22+ (for the web app)
- Docker (for the sample PostgreSQL database and Redis)
- A Groq or Google Gemini API key

### Setup

```bash
# 1. Start the sample database, Redis, and seed data
docker compose -f infra/docker/docker-compose.yml up -d

# 2. Install Python dependencies
uv sync

# 3. Create your environment file and fill in the values
cp .env.example .env

# 4. Ask a question from the terminal
uv run querylens ask "What was revenue by month in 2025?"

# 5. Run the API
uv run uvicorn querylens.api:create_app --factory --reload

# 6. Run the web app
cd apps/web && npm install && npm run dev
```

### Key environment variables

| Variable | Purpose |
|---|---|
| `QUERYLENS_PROVIDER` | `groq` or `gemini` |
| `QUERYLENS_MODEL` | Model name for the chosen provider |
| `GROQ_API_KEY` / `GEMINI_API_KEY` | Provider credentials |
| `QUERYLENS_RO_DSN` | Read-only role used to run generated queries |
| `QUERYLENS_AUTH_DSN` | Application database for users, tokens, and audit rows |
| `QUERYLENS_REDIS_URL` | Sessions, schema cache, rate limits |
| `QUERYLENS_JWT_SECRET` | Signing key for access tokens (32+ bytes) |
| `QUERYLENS_ENCRYPTION_KEY` | Encrypts stored database credentials |
| `QUERYLENS_DAILY_TOKEN_CAP` | Daily token budget |
| `QUERYLENS_EVAL_DELAY_S` | Pause between eval cases, to respect rate limits |

---

## 🛡️ Safety Model

| Layer | What it stops |
|---|---|
| AST validator | Writes, stacked statements, system catalogs, unlisted functions, clock functions |
| Read-only role | Any write that slips past the validator |
| Session limits | Runaway queries (`statement_timeout`) and idle transactions |
| Cost ceiling | Expensive plans, checked before execution |
| Row limit | Oversized results |
| Daily token cap | Runaway spend, enforced before any model call |
| Login limiter | Brute-force attempts per email and per IP |

Credentials for user-registered databases are encrypted at rest. Passwords use Argon2id. Refresh tokens are stored only as hashes.

---

## 📐 Evaluation

QueryLens is measured, not just demonstrated. The gold set covers easy lookups, date ranges, joins, traps (such as cancelled orders that have no payment), anti-joins, and ambiguity.

Each run reports:

- Execution accuracy against hand-written reference queries
- Clarification precision and recall
- Validation rejection rate and recovery by error category
- Median latency and tokens per question
- Consistency across multi-turn conversations

```bash
uv run querylens eval                  # full run, saves a report
uv run querylens eval --gate           # fail if accuracy drops beyond the margin
uv run querylens eval --promote        # make the latest run the baseline
```

Promote a baseline only after reviewing the run. The gate compares against it.

---

## 🧪 Testing

```bash
uv run pytest                          # full suite
uv run pytest --ignore=tests/test_audit_db.py   # skip audit-role checks locally
uv run pyright                         # type checking
uv run ruff check . && uv run ruff format --check .
```

Tests run offline by default. Tests that need the sample database are skipped when it is unreachable. Set `QUERYLENS_REQUIRE_DB_TESTS=1` in CI to make missing databases a failure instead of a skip.

---

## 🗺️ Roadmap

- [x] Validated, read-only SQL execution
- [x] Bounded self-correction loop
- [x] Multi-turn sessions with clarification
- [x] Deterministic analysis and anomaly detection
- [x] Auth, registered databases, audit trail


---

## 🤝 Contributing

1. Create a branch per issue.
2. Keep diffs small and targeted.
3. Run tests, lint, and type checks before opening a pull request.
4. Describe any change to the safety layer or the prompt in the PR, since both affect eval results.

---

## 📄 License

MIT. See [LICENSE](LICENSE) for details.

---

<p align="center">
  <sub>Built to make data answers checkable, not just fast.</sub>
</p>
