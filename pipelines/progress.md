# Canadian Medical Device Access Tracker — project progress

Reviewed: **December 1, 2026**, America/Toronto.

**Source inventory follow-up, December 8, 2026:** The
[source inventory](../docs/source-inventory.md) now records the sources in the
October project brief, the RDS detail service discovery, and entry points for all
13 provinces and territories. It includes dated public-endpoint verification
evidence and marks unresolved access and coverage explicitly. This documentation
follow-up did not refresh the research database or reassess the other components
reviewed below.

**Current stage:** The project has an implemented and tested regulatory research
data foundation: MDALL ingestion, enriched RDS decisions, exact licence matching,
source evidence, and SQL analysis. The React research dashboard and read-only
PostgreSQL API were added on December 8. Funding and patient-access tracking
remain unfinished.

**Application follow-up, December 8, 2026:** The existing client now uses React
and TypeScript for annual decision/elapsed-time charts, risk-class comparisons,
search, filters, pagination, licence decision histories, source provenance,
review records, conflicts and CSV exports. The FastAPI server reads the existing
PostgreSQL analytics views using enforced read-only transactions. The unrelated
ImageKit/media implementation and empty SQLite database were removed, the Python
workspace was corrected, and setup documentation was added. The client production
build and real database/API proxy checks passed. Browser automation was unavailable;
rendered layout and browser interactions remain unverified. The December 1 review
sections below record the earlier state and should be read with this update.

This assessment covers the full parent `Thesis/` project: pipeline modules,
database migrations, research queries and saved reports, server, client,
configuration, and tests. Installed dependencies, generated build files, and
binary assets were excluded from source review. Database observations below were
checked against the configured research database using read-only transactions;
no source ingestion or research-data updates were performed.

## Documents that guide the project

The project guidance and supporting research are recorded below.

| Document | What it establishes |
| --- | --- |
| [Project README](../README.md) | Project purpose, current data findings, setup and verification commands, directory responsibilities, and remaining work on research reviews, Ontario funding, scheduling, and the application. |
| [RDS integration and research methods](../docs/rds-integration.md) | Data model, source history, identity checks, matching rules, analytical units, date interpretation, provenance, and limitations. This is the strongest existing methodological guide. |
| [Source inventory](../docs/source-inventory.md) | Access, fields, historical coverage, publication frequency, limitations, verification evidence and remaining acquisition gaps for federal, comparator, provincial, HTA and procurement sources. Added December 8, 2026. |
| [Research queries](../research/queries/rds_mdall.sql) | Reproducible questions the current dataset can answer: decision histories, elapsed times, licence coverage, unresolved references, and class disagreements. |
| [Data checks](../research/queries/check_rds_mdall.sql) | Sixteen checks covering counts, integrity, completeness, evidence, review lists, and interval distributions. |

The goals supported by these documents are to collect Canadian medical-device
regulatory data, link decisions to licences with explicit evidence, support
defensible regulatory-timeline research, and eventually add independently sourced
funding/access information and an explorer application.

**A formal thesis proposal or complete product requirements document was not
found in the reviewed project.** The precise research question, pilot device
cohort, Ontario funding sources, definition of an access milestone, evaluation
criteria, and delivery dates still need to be established. The client README is
the starter template; the server README is empty. Neither adds project goals.

## Progress by component

| Component | Status | Evidence and remaining work |
| --- | --- | --- |
| MDALL ingestion | Implemented; database populated | [Client](mdall/clinets.py), [models](mdall/models.py), and [sync](mdall/sync.py) fetch companies plus active and archived licences/devices, parse dates, and upsert PostgreSQL entities in parent-first order. Refreshes update current rows; historical source snapshots and ingestion-run tracking are absent. |
| RDS bulk ingestion | Implemented and tested | [Client](rds/client.py), [normalization](rds/normalize.py), and [sync](rds/sync.py) retain bulk evidence, filter explicit device records, collapse identical duplicates, and quarantine conflicting IDs. |
| RDS detail enrichment | Implemented and tested | [Detail processing](rds/details.py) validates returned identities, supplies licence numbers and dates, checkpoints evidence, uses bounded concurrent requests, and reuses unchanged evidence younger than 24 hours. |
| Exact decision/licence relationships | Implemented and tested | Source-declared licence numbers resolve against MDALL. References absent from MDALL remain stored. Name candidates stay separate from exact links. |
| Database and analytical views | Implemented and tested | [Migration 001](../database/migration/001_rds.sql) and [migration 002](../database/migration/002_rds_details.sql) add raw/core/analytics objects and a migration ledger. Seven analytical views cover timelines, summaries, licence histories/overviews, candidates, review records, and source conflicts. |
| Research reporting | Implemented; interpretation/review continues | [JSON report](rds/report.py), research queries, and data checks expose coverage, medians, date availability, provenance, and review queues. Saved reports document the November 24–25 investigation. |
| FastAPI server | Scaffold only for this project's purpose | [Application](../server/app/app.py) implements media upload, feed, and deletion through ImageKit and a separate SQLite `posts` database. There are no MDALL/RDS search, history, or analytics endpoints. |
| Next.js client | Starter scaffold | [Home page](../client/medical-devices-access-tracker/app/page.tsx) still displays the Next.js getting-started screen. No device search, filters, regulatory timeline, API integration, or funding/access interface is implemented. |
| Ontario funding and access data | Not implemented | No funding-source ingestion, funding/access milestone tables, linked funding records, or regulatory-to-funding interval calculations were found. |
| Scheduling and deployment | Not configured in the reviewed files | Pipeline CLIs support manual runs. No scheduler, CI workflow, deployment configuration, or freshness/failure alerting was found. |

The MDALL client also exposes a device-identifier fetch method, but the current
sync does not call it and there is no corresponding identifier model.

## Verified data position

The existing report was regenerated read-only during this review. It agrees with
the saved [November 25 coverage report](../research/analysis/rds-coverage-2026-11-25.json).
**The latest ingestion attempt and latest successful run both remain November 25,
2026, at 10:10:59 EST**, run
`714b4f9b-4e1b-441e-8484-176dbdb2fb18`. A fresh report describes the stored snapshot;
it does not refresh Health Canada's sources.

| Measure | Verified value |
| --- | ---: |
| MDALL companies | 7,690 |
| MDALL licences | 74,366 |
| MDALL devices | 286,061 |
| Bulk rows in the latest RDS ingestion | 8,763 |
| Medical-device source rows before duplicate/conflict handling | 7,678 |
| Identical duplicate rows collapsed | 1 |
| Conflicting bulk IDs quarantined | 12 IDs, representing 24 source rows |
| Unambiguous current RDS device decisions | 7,653 |
| Decisions with validated detail, licence number, filing date, decision date, and class | 7,653 |
| Decisions with calculable regulatory elapsed time | 7,653 |
| Decisions matched to MDALL by exact licence number | 7,575 (98.98% of current RDS decisions) |
| Distinct matched MDALL licences | 4,545 (6.11% of stored MDALL licences) |
| Decisions whose declared licence is absent from MDALL | 78 |
| Current name candidates | 69 pairs across 57 decisions; all pending review |
| RDS/MDALL risk-class disagreements | 22 decisions |
| Current detail identity mismatches, unavailable details, or invalid normalized fields | 0 |

All 7,653 decisions have a stored source-declared licence reference, including the
78 unresolved against MDALL. These are different counts from successful matches.
There are 71 stored candidate pairs overall; 69 are current. Historical candidates
are retained without being presented as current evidence.

The full data-check file executed successfully. Parent-reference checks found no
missing company/licence identifiers or orphan references. Checks for duplicate
analytical keys, inconsistent licence bridges, inconsistent accepted-detail
evidence, and reversed/future dates or inconsistent elapsed times returned zero
problem rows. The unresolved references, name candidates, source conflicts, and
class disagreements are outstanding review work, not failed integrity checks.

An important completed milestone was resolving the bulk feed's missing licence
numbers and filing dates. The saved November 24 bulk-only report had zero exact
matches and zero elapsed intervals. Validated detail enrichment now supports
7,575 exact matches and 7,653 intervals. The final November 25 repeat reused all
7,653 detail responses and issued zero detail HTTP requests.

## Research safeguards and remaining gaps

The RDS implementation retains content-hashed bulk/detail versions, per-run
observations, evidence URLs, original detail-fetch times, field provenance, and
ingestion outcomes. An advisory lock rejects overlapping RDS runs. Detail evidence
is checkpointed separately; final decision/link/candidate updates commit with the
successful run status. Failed processing preserves the previous successful core
state. Missing records remain stored and leave current metrics.

The following limits still matter to the project's goals:

- **Regulatory coverage:** An RDS decision is an application event, including
  amendments. It is neither a unique device nor necessarily an original licence
  issuance. RDS covers a subset of MDALL; the current snapshot contains approved
  decisions only and cannot establish an approval rate.
- **Access measurement:** Filing-to-decision intervals are calendar days,
  including pauses. They do not measure active review, time to funding,
  commercial availability, or patient access. Those outcomes require additional
  sources and explicit milestone definitions.
- **Outstanding source review:** The 78 unresolved decisions, 69 candidate pairs,
  12 conflicting IDs, and 22 class disagreements remain open. Candidate review
  does not automatically create an exact source-declared relationship.
- **Historical MDALL evidence:** MDALL upserts current rows and commits batches;
  it lacks the RDS pipeline's raw version history, run ledger, and whole-run
  transaction. Current names/classes cannot independently establish historical
  values. The relationship schema can represent multiple explicit licences, but
  the extractor currently accepts one unambiguous labelled licence per decision.
- **Source stability and freshness:** The detail endpoint is the public site's
  backing service, without a documented stable API contract in the existing
  research. Response validation is implemented; scheduled refreshes and monitoring
  are still needed. This review did not check for source changes after November 25.
- **Application integration:** The server uses SQLite media records rather than
  the research PostgreSQL schema. Its user module contains authentication comments
  only. The unused post schemas do not match the persisted post fields, and the
  delete handler catches its own intended 404 and converts it to a 500. No server
  behavior tests or complete application flow were found.
- **Project setup:** The root [Python workspace](../pyproject.toml) lists
  `server-fastapi`, while the actual backend directory is `server`. That mismatch
  needs correction before relying on workspace installation. Generated research
  JSON files are Git-ignored local artifacts, so reproducible sharing needs an
  explicit report/export process.

## Verification completed for this review

| Verification | Result |
| --- | --- |
| Existing unit and PostgreSQL integration suite | **40 passed, zero skipped**, using the existing isolated temporary PostgreSQL runner. |
| Existing read-only RDS coverage report | Completed against the configured research database; latest ingestion and coverage confirmed. |
| Existing SQL data-check pack | All 16 statements executed in one repeatable-read, read-only transaction; integrity results and review counts recorded above. |
| Python syntax review | All 22 project Python source files parsed successfully. |
| Client ESLint | `npm run lint` passed. |
| Client TypeScript | `./node_modules/.bin/tsc --noEmit --incremental false` passed. |

The automated suite covers RDS normalization, source identities, licence matching,
date handling, raw history, changes/reversions, duplicates/conflicts, missing
records, rollback, concurrent-run rejection, enrichment, caching, provenance,
candidate-review preservation, and execution of the research query pack.
It does not provide dedicated MDALL, server, or frontend behavior coverage.
The server was not started, uploads were not exercised, and a production frontend
build or browser flow was not validated.

To repeat the principal checks, run these from the parent `Thesis/` directory:

```sh
# Full existing suite, using a disposable PostgreSQL cluster:
pipelines/.venv/bin/python tests/run_postgres.py

# Read-only report of the stored research snapshot:
pipelines/.venv/bin/python -m pipelines.rds.report

# Client static checks:
npm --prefix client/medical-devices-access-tracker run lint
(cd client/medical-devices-access-tracker && ./node_modules/.bin/tsc --noEmit --incremental false)
```

The isolated test runner requires `initdb`, `pg_ctl`, and `psql`. Running ordinary
unittest discovery without `TEST_DATABASE_URL` skips database tests, so it does
not provide the same verification as the full run above.

## Suggested next milestones

These priorities follow from the existing documents and implementation; they are
recommendations rather than an already approved thesis schedule.

1. **Define the research scope and completion criteria.** Record the thesis
   question, pilot cohort, study dates, Ontario funding sources, access milestone
   definitions, and evaluation criteria in a dedicated project-goals document.
2. **Review the remaining regulatory evidence.** Investigate missing MDALL
   licences, record decisions on pending name candidates, examine class
   disagreements, and document the treatment of conflicting RDS IDs. Preserve
   source-declared references and both risk-class values.
3. **Make the data workflow repeatable over time.** Align the Python workspace,
   document backend setup, establish MDALL snapshot/version requirements, and add
   scheduled refreshes with freshness/failure reporting and automated checks.
4. **Implement the first funding/access dataset.** After selecting source files
   and scope, add provenance-backed milestone storage and ingestion. Define and
   validate linkage rules before calculating regulatory-to-funding intervals.
5. **Connect a research API to PostgreSQL.** Expose licence/device lookup,
   decision histories, summaries, and evidence with documented filtering and
   pagination; resolve the unrelated media scaffold as part of backend design.
6. **Build and validate the explorer.** Replace the starter screen with search,
   record details, regulatory timelines, and source/review status. Add funding or
   access information when supported by the new dataset, then verify the complete
   database-to-API-to-client flow.
