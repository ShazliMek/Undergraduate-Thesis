# Research API

FastAPI serves the PostgreSQL database populated by MDALL and RDS. All research
queries run inside repeatable-read, read-only transactions with a 20-second
statement timeout. No startup migrations, ingestion, editing, or deletion occurs.
The old ImageKit uploads, media feed, SQLite post database and unused user/post
scaffolding have been removed.

## Start

From the repository root:

```sh
uv sync --all-packages
.venv/bin/python server/main.py
```

The API listens on `127.0.0.1:8000`; interactive documentation is at `/docs`.
It reuses `DATABASE_URL` from `pipelines/.env` and the pipeline URL normalization.
Existing environment variables take precedence. MDALL ingestion and both RDS
migrations must already have been completed by the pipelines.

The root `uv.lock` is authoritative for the corrected Python workspace.
The previous server-specific lockfile is no longer used.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Process health; does not check the database |
| GET | `/api/dashboard` | Filtered summary, annual/class charts, match statuses, paginated decisions, global source totals and quarantined IDs |
| GET | `/api/decisions/{link_id}` | Source evidence, validation, licence decision history and separate name candidates |
| GET | `/api/export.csv` | All decisions matching the current filters, with spreadsheet formula escaping |

Dashboard and export share these query parameters:

- `q`: literal, case-insensitive device/manufacturer/decision/licence search.
- `risk_class`: 2, 3, or 4, using the RDS source class.
- `submission`: `all`, `new`, `amendment`, or `other`.
- `quality`: `all`, `matched`, `review`, or `class_disagreement`.
- `start_date`, `end_date`: inclusive decision dates in YYYY-MM-DD format.

Dashboard also accepts `page` (starting at 1), `page_size` (1–100; default 15)
and `sort` (`newest`, `oldest`, `longest`, `shortest`, `name`).
Unsupported filters/sorts return 422; unknown decisions return 404.
Missing configuration, database connections or analytics views return an
actionable 503 without exposing SQL or credentials.

Only decisions observed in the latest successful ingestion enter current
metrics. Licence histories may include retained older observations, marked in
the client. Dataset totals and source conflicts are global and explicitly
labelled as independent of filters.

## Verify

```sh
# From the repository root; starts its own disposable PostgreSQL cluster.
.venv/bin/python tests/run_postgres.py
```

Requires PostgreSQL `initdb`, `pg_ctl`, and `psql` on PATH. The API tests never
connect to or alter the configured research database.
