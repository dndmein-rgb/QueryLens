# QueryLens

**Ask your data in plain English. See exactly how every answer was computed.**

QueryLens turns natural-language business questions into PostgreSQL queries, runs them safely against a read-only role, and shows you the SQL, the tables it touched, and any join it could not prove.

---

## ✨ Highlights

- 🗣️ **Plain-English questions** over your own PostgreSQL data
- 🔍 **Transparent answers**: the SQL, the tables read, the assumptions made, and join evidence
- 🛡️ **Defense in depth**: an AST validator, a read-only database role, statement timeouts, and cost ceilings
- 🔁 **Self-correcting**: failed queries are sent back to the model with the exact error, within a bounded retry budget
- ❓ **Asks before guessing**: clarifying questions when wording is genuinely ambiguous
- 📈 **Analysis, not just lookups**: period comparisons, contribution breakdowns, and anomaly detection, computed deterministically and checked before they're described
- 📊 **Charts and CSV export** generated from validated results
- 🧾 **Append-only audit trail** of every question, with no result rows stored

---

## 🧭 How It Works

```
Question ──▶ Schema context ──▶ LLM proposes SQL or a clarifying question
                                        │
                                        ▼
                     AST validation  ──▶  read-only execution (timeouts, cost cap, row limit)
                                        │
                                        ▼
              Explanation: tables · joins · assumptions  ──▶  Answer, chart, or CSV
```

Every stage emits structured logs and OpenTelemetry spans that share one request ID, so any answer can be traced end to end.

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

## 🚀 Quick Start

```bash
# 1. Start the sample database, Redis, and seed data
docker compose -f infra/docker/docker-compose.yml up -d

# 2. Install dependencies
uv sync

# 3. Configure environment
cp .env.example .env   # add your provider key and database URLs

# 4. Ask a question from the terminal
uv run querylens ask "What was revenue by month in 2025?"

# 5. Or run the API and web app
uv run uvicorn querylens.api:create_app --factory --reload
```

---

## 🛡️ Safety Model

| Layer | What it stops |
|---|---|
| AST validator | Writes, stacked statements, system catalogs, unlisted functions, clock functions |
| Read-only role | Any write that slips past the validator |
| Session limits | Runaway queries (`statement_timeout`), idle transactions |
| Cost ceiling | Expensive plans, checked before execution |
| Row limit | Oversized results |
| Daily token cap | Runaway spend, enforced before any model call |

---

## 📐 Evaluation

QueryLens is measured, not just demoed. The gold set covers easy lookups, date ranges, joins, traps (such as cancelled orders that have no payment), anti-joins, and ambiguity.

Each run reports:

- Execution accuracy against hand-written reference queries
- Clarification precision and recall
- Validation rejection rate and recovery by error category
- Latency and token cost per question

An accuracy gate fails CI when accuracy drops beyond a set margin.

```bash
uv run querylens eval            # full run
uv run querylens eval --gate     # fail on regression
```

---

## 🗺️ Roadmap

- [x] Validated, read-only SQL execution
- [x] Bounded self-correction loop
- [x] Multi-turn sessions with clarification
- [x] Deterministic analysis and anomaly detection
- [x] Auth, registered databases, audit trail

---

## 🤝 Contributing

Pull requests are welcome. Please run the test suite and linters before submitting:

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
```

---

## 📄 License

MIT. See [LICENSE](LICENSE) for details.

---

<p align="center">
  <sub>Built to make data answers checkable, not just fast.</sub>
</p>
