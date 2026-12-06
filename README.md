# Canadian Medical Device Access Tracker

Python ingestion and PostgreSQL storage for research on Canadian medical device
regulation and access. The existing MDALL pipeline stores manufacturers, licences,
and devices. The RDS pipeline adds versioned source records, conservative cleaning,
exact licence matching, and regulatory timeline views.

## Current data finding

The bulk RDS feed omits licence numbers and filing dates for device decisions,
but Health Canada's medical-device detail service supplies them. The pipeline
now discovers IDs in bulk, validates each detail response against its bulk
identity, and links explicit licence numbers to MDALL.

The **2026-11-25** enrichment covers 7,653 unambiguous decisions, with **7,575 exact
matches across 4,545 MDALL licences**. All decisions have validated detail responses,
licence numbers, filing dates and device classes. There are 78 decisions whose
declared licence is absent from the local MDALL snapshot; they remain stored for
review. The 12 conflicting bulk IDs remain quarantined. Name candidates are kept
separate from exact links: 69 candidates cover 57 unresolved decisions. RDS and
MDALL risk classes disagree on 22 linked decisions; both values are preserved.
Regenerate the report below for current counts.

See [the data model and methodology](docs/rds-integration.md) for source history,
table purposes, identity checks, interpretation rules and the relationship diagram.

## Run the pipelines

From this directory, use the existing Python environment or create one and install
the pipeline dependencies:

```sh
python3 -m venv pipelines/.venv
pipelines/.venv/bin/python -m pip install -r pipelines/requirements.txt
```

Create `pipelines/.env` using [.env.example](.env.example), pointing to the same
PostgreSQL database used by MDALL. Do not replace an existing configuration.
Environment variables take precedence over `.env` values.

```sh
# Only when MDALL needs to be loaded/refreshed:
pipelines/.venv/bin/python -m pipelines.mdall.sync

# Fetch bulk RDS, enrich details, and apply additive migrations automatically:
pipelines/.venv/bin/python -m pipelines.rds.sync

# Read-only JSON coverage and regulatory metrics report:
pipelines/.venv/bin/python -m pipelines.rds.report \
  --output research/analysis/rds-coverage.json
```

RDS requires `public.mdall_licences` to exist. Its database user needs permission
to create `raw`, `core`, and `analytics` schemas and objects on first run, then
read/write its ingestion tables and read MDALL. It does not move or change the
existing MDALL tables. Detail evidence is checkpointed during fetching; the final
decision and relationship update is atomic. Runs reject concurrent RDS ingestion
and preserve missing records for review. Unchanged bulk rows reuse detail responses
younger than 24 hours; `--refresh-details` bypasses that cache.

## Query the analysis

```sql
SELECT link_id, device_name, matched_licence_no, match_status,
       date_filed, date_decision, regulatory_elapsed_days, timeline_status
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run
ORDER BY date_decision DESC NULLS LAST;

SELECT * FROM analytics.rds_regulatory_summary;

-- One row per licence, with new-application and amendment counts:
SELECT * FROM analytics.rds_licence_overview;

-- Separate review surfaces; candidates do not enter exact-match metrics:
SELECT * FROM analytics.rds_review_queue;
SELECT * FROM analytics.rds_link_candidates;
SELECT * FROM analytics.rds_source_conflicts;

SELECT run_id, started_at, status, summary, error_type
FROM core.ingestion_runs
WHERE source_name = 'rds'
ORDER BY started_at DESC;
```

[Read-only research queries](research/queries/rds_mdall.sql) also cover licence
histories, raw source comparisons and risk-class disagreements.
Use [the data checks](research/queries/check_rds_mdall.sql) to verify coverage,
relationships, provenance, dates, duplicate keys and unresolved records.

## Verify changes

Unit tests require only the pipeline dependencies. Without `TEST_DATABASE_URL`,
PostgreSQL tests are explicitly skipped:

```sh
pipelines/.venv/bin/python -m unittest discover -s tests -v
```

To run all tests against an isolated temporary PostgreSQL cluster, install
PostgreSQL's `initdb`, `pg_ctl`, and `psql` on your PATH, then run:

```sh
pipelines/.venv/bin/python tests/run_postgres.py
```

The test server uses a private Unix socket, stops on completion, and retains its
temporary files for diagnosis. It never connects to the configured MDALL database.
Alternatively, set `TEST_DATABASE_URL` to an empty, disposable database whose name
starts with `thesis_rds_test_` and run the unittest command. The database tests
create and truncate their own fixtures there.

## Project layout

- `pipelines/mdall/`: existing Health Canada licence/device ingestion.
- `pipelines/rds/`: RDS API client, normalization, transactional sync, and report.
- `database/migration/`: numbered additive migrations for decisions, detail
  evidence, licence relationships, candidates and research views.
- `research/queries/rds_mdall.sql`: reproducible, read-only analysis queries.
- `docs/rds-integration.md`: verified coverage, data rules, and next research work.
- `tests/`: unit tests and isolated PostgreSQL integration tests.
- `server/` and `client/`: existing application scaffolding; research endpoints and
  the device explorer remain future work.

The next research steps are reviewing source licences absent from MDALL, checking
risk-class disagreements and validating the separate name candidates. Ontario
funding ingestion can proceed once pilot scope and source files are established.
Daily scheduling and other source integrations are not yet configured.
