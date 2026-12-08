# RDS and MDALL: data model and research methods

## What each dataset represents

MDALL identifies companies, licences, and devices. RDS identifies regulatory
decisions on applications, including amendments. A decision is not a unique
device, and an amendment is not a new licence issuance.

The inspected MDALL snapshot has 7,690 companies, 74,366 licences and 286,061
devices, with no orphan licences or devices. There are 1,691 licences without
device rows; an inner join to devices would drop them. These are snapshot
observations, not a guarantee of complete historical MDALL coverage.

```mermaid
erDiagram
    MDALL_COMPANY ||--o{ MDALL_LICENCE : holds
    MDALL_LICENCE ||--o{ MDALL_DEVICE : contains
    RDS_DECISION ||--o{ DECISION_LICENCE_REFERENCE : declares
    MDALL_LICENCE o|--o{ DECISION_LICENCE_REFERENCE : resolves
    RDS_DECISION ||--o{ NAME_CANDIDATE : has_for_review
```

The reference table deliberately has no foreign key to MDALL: a valid source
licence number remains useful when absent from the local snapshot. The diagram
shows optional resolution, not a database constraint. The bridge supports
multiple explicit relationships without duplicating decisions. The current
extractor accepts one labelled positive integer per decision; it does not infer
additional bundle members or comparators from prose.

## Bulk and detail sources

The [source inventory](source-inventory.md) records access methods, fields,
historical coverage, publication frequencies, limitations and verification status
for these routes and the project's other source candidates. Its December 8, 2026
read-only audit confirmed the bulk counts below and rechecked two detail
identities; it did not rerun full detail enrichment or refresh the database.

The documented [Summary Reports API](https://health-products.canada.ca/api/documentation/summary-report-documentation-en.html?wbdisable=true)
provides the [bulk English feed](https://health-products.canada.ca/api/summary-report/api/regulatorydecision/?lang=en&type=json).
Its documented parameters are `id`, `lang`, and `type`; medical-device filtering
is local and uses an explicit `is_md` value.

The initial bulk audit on 2026-11-24 found 8,763 rows, including 7,678 device
rows. Every device row had a decision date, but none had a licence number,
filing date, or device class. One identical duplicate was collapsed; 24 rows
sharing 12 conflicting IDs were quarantined, leaving 7,653 core decisions.
The **bulk-only** ingestion consequently had zero licence matches or calculable
elapsed times. This describes that API route, not all published RDS data.

Further investigation found the separate service used by Health Canada's
[medical-device pages](https://hpr-rps.hres.ca/reg-content/regulatory-decision-summary-medical-device-detail.php?lang=en&linkID=RDS11136)
and their [JavaScript](https://hpr-rps.hres.ca/static/js/dhpr.js):

```text
https://health-products.canada.ca/api/dhpr/controller/dhprController.ashx?linkID=RDS11136&pType=rdsmd&lang=en
```

It supplies `licence_num_issued`, `application_number`, `type_application`,
`device_class`, `date_filed`, and `date_decision`. RDS11136 explicitly reports
licence 105613 for VISCALOR / VOCO GMBH, agreeing with its
[MDALL record](https://health-products.canada.ca/api/medical-devices/licence/?id=105613&lang=en&type=json).
RDS10030 explicitly reports licence 96031, resolving a name-based ambiguity for
the Lutonix catheter. Full-run coverage is measured in the generated report;
these samples do not establish completeness.

This is the public website's backing service. No public stable API contract was
found for it. Responses are validated and retained rather than assuming fields
will remain present.

The completed 2026-11-25 run and cache-only repeat verified:

| Observation | Count |
| --- | ---: |
| Unambiguous device decisions with validated detail | 7,653 |
| Decisions with licence number, filing date, decision date and class | 7,653 |
| Exact licence matches | 7,575 |
| Distinct matched MDALL licences | 4,545 |
| Declared licence absent from the local MDALL snapshot | 78 decisions |
| Current name candidates | 69 pairs across 57 decisions |
| Conflicting bulk IDs | 12, excluded from core |
| RDS/MDALL class disagreements | 22 decisions, both values retained |

Two initially failed requests succeeded on retry. One `Classe III` label in an
English response is normalized to class 3, with the original label retained in
raw. A final repeat reused all 7,653 detail responses and made zero detail HTTP
requests. These counts are a snapshot; regenerate the report for current data.
The local report is `research/analysis/rds-coverage-2026-11-25.json`.

## Tables and views

| Object | Grain and purpose |
| --- | --- |
| `public.mdall_*` | Existing company, licence and device entities; preserved |
| `core.rds_decisions` | One current unambiguous decision per `link_id`, with normalized fields and provenance |
| `core.rds_decision_licences` | Current explicit decision-to-licence references, including licences absent from MDALL |
| `core.rds_match_candidates` | Name candidates for unresolved decisions, with human review status and notes |
| `core.ingestion_runs` | Source URL, timing, status, counts and failure type |
| `core.schema_migrations` | Applied numbered migrations |
| `raw.rds_records` / `raw.rds_observations` | Immutable bulk JSON versions and every source occurrence/position per run |
| `raw.rds_detail_records` | Immutable content-hashed detail responses, including rejected shapes |
| `raw.rds_detail_observations` | Requested ID, URL, original fetch time, cache flag, HTTP/fetch status and identity result per run |
| `analytics.rds_regulatory_timelines` | One decision per row with exact match status, elapsed time and detail provenance |
| `analytics.rds_regulatory_summary` | Current metrics by outcome, application type, match status and both source risk classes |
| `analytics.rds_licence_history` | Source-declared licence references with decision events and evidence pointers |
| `analytics.rds_licence_overview` | One MDALL licence per row, with RDS counts and first/latest decision dates |
| `analytics.rds_review_queue` | Unresolved decisions, identity mismatches and invalid normalized values |
| `analytics.rds_link_candidates` | Current name candidates, separate from exact-match results |
| `analytics.rds_source_conflicts` | Conflicting bulk IDs, including those never accepted into core |

A second generic `decisions` table or copies of MDALL entities would duplicate
these responsibilities. Introduce funding/access milestones when independently
sourced funding data is available, with its own identifiers, dates and provenance.
Regulatory decisions alone cannot establish funding or patient access.

## Identity checks and matching

1. Discover unambiguous device decisions in bulk. Conflicting IDs stay in raw;
   a detail result never arbitrarily resolves a bulk ID collision.
2. Fetch detail using `linkID` and `pType=rdsmd`. Require the same returned ID
   and an explicit medical-device flag.
3. Require full product and manufacturer name agreement after Unicode, HTML
   entity, case, punctuation and whitespace normalization. Company suffixes and
   aliases are not silently removed.
4. Compare detail `application_number` with every populated bulk application
   identifier, including `control_number`. This checks two RDS representations;
   it never substitutes application number for licence number. Compare populated
   licence numbers and decision dates too.
5. Only validated detail fields enrich the decision. Preserve the bulk outcome;
   longer detail HTML does not create a new outcome category. `field_sources`
   identifies enriched fields.
6. Resolve normalized `licence_num_issued` against MDALL `original_licence_no`.
   Store the evidence field, raw pointer, run and `exact_licence_number` method.

Licence values must be single positive PostgreSQL integers. Lists, floats,
booleans, mixed prose and out-of-range values are invalid rather than guessed.
Do not extract narrative comparator numbers: [FILTEK's RDS](https://hpr-rps.hres.ca/reg-content/regulatory-decision-summary-medical-device-detail.php?linkID=RDS16541)
mentions comparator 84294 but its own issued licence is 114654.

Identity mismatches set `detail_status = 'needs_review'`, block enrichment and
exclude the decision from usable numerical summaries. Failed requests retain
their URL, time, error type and response when available. Bulk evidence remains.
If every detail request fails, the run fails and preserves the previous success.

## Name candidates and review

Only unresolved, unambiguous decisions generate candidates. Both normalized
manufacturer/company and full product/licence name or device trade name must
agree. All candidate licences are retained. One candidate is not proof of identity;
the first implementation uses full-string equality, not fuzzy scores or aliases.

Evidence records the compared names and matching fields. Review status is
`pending`, `confirmed`, or `rejected`, with `review_note` and `reviewed_at`.
Reruns preserve these human fields. Stale candidates remain stored but leave the
current view. Even reviewer-confirmed candidates do not silently become exact
source-declared relationships or enter exact-match metrics. Any future use of
reviewed links needs a separate research method and validation.

## Dates and analysis units

ISO dates and detail `/Date(milliseconds±offset)/` values are supported.
Milliseconds define the UTC instant; the explicit source offset determines the
calendar date, never the machine timezone. Original values remain in raw. See
Microsoft's [serialization format](https://learn.microsoft.com/en-us/dotnet/framework/wcf/feature-details/stand-alone-json-serialization).

Elapsed time is decision minus filing in calendar days, including clock pauses,
not active review time. Same-day decisions are zero; missing, invalid or reversed
dates yield NULL with a separate status. Publication, first observation, issuance
and filing are different events and never substitute for one another.

`submission_kind` separates `new`, `amendment`, and `other`. RDS risk class stays
distinct from MDALL's current class. A licence reference does not establish that
every device under it was affected. Joining multiple decisions to multiple device
rows multiplies observations; aggregate decisions before that join or state a
distinct-decision denominator.

Health Canada's [publication policy](https://www.canada.ca/en/health-canada/services/drugs-health-products/drug-products/regulatory-decision-summary.html)
describes selective, phased RDS coverage, not a census of MDALL. An all-approved
snapshot cannot establish an approval rate. Include active and archived MDALL
records. The [archive shows the most recent manufacturer and licence name](https://www.canada.ca/en/health-canada/services/drugs-health-products/medical-devices/licences/overview.html),
so historical name differences require review.

## History and failure handling

Canonical JSON hashes retain changed versions and reuse identical payloads.
Bulk observations preserve duplicate positions; detail observations preserve
each run's use of a response. First/last observations are not approval dates.
Source timestamps are populated only when a timezone is established.

Detail fetching uses bounded concurrency, a shared request interval, transient
retries and timeouts. Batches of 50 are checkpointed as raw evidence. Checkpoints
from failed/interrupted runs do not replace core state. Unchanged bulk records
can reuse detail evidence younger than 24 hours, including interrupted-run
checkpoints. It is revalidated and keeps its **original** fetch time. Use
`--refresh-details` to bypass the cache. Unavailable responses are retried.

Final bulk observations, enriched decisions, current references, candidates and
successful status commit atomically. An advisory lock covers the entire run.
Missing records remain stored but leave current metrics; absence is not
cancellation. Source type changes and conflicting IDs exclude stale decisions.

Additive numbered migrations are recorded in `core.schema_migrations` and are
not replayed. RDS migrations do not alter MDALL tables. Scheduling, stale-run
monitoring and historical MDALL versioning remain separate work.

## Run and inspect

```sh
pipelines/.venv/bin/python -m pipelines.rds.sync
pipelines/.venv/bin/python -m pipelines.rds.report \
  --output research/analysis/rds-coverage-current.json
```

Use the [read-only research queries](../research/queries/rds_mdall.sql) for
licence histories, summaries, candidates, conflicts and source comparisons.
Generated JSON reports are local, Git-ignored artifacts.

```sh
# Unit tests; database tests skip without TEST_DATABASE_URL:
pipelines/.venv/bin/python -m unittest discover -s tests -v
# Full suite on an isolated temporary PostgreSQL cluster:
pipelines/.venv/bin/python tests/run_postgres.py
```

The isolated runner never connects to the configured research database.
