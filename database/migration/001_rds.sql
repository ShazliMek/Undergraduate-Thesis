-- Additive and repeatable. Existing public.mdall_* tables remain the MDALL source.
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE IF NOT EXISTS core.ingestion_runs (
    run_id UUID PRIMARY KEY,
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_type TEXT
);

-- One immutable copy of each distinct source payload. Observation rows preserve
-- every occurrence, including exact duplicates and A -> B -> A changes.
CREATE TABLE IF NOT EXISTS raw.rds_records (
    raw_record_id BIGSERIAL PRIMARY KEY,
    link_id TEXT NOT NULL,
    record_hash TEXT NOT NULL UNIQUE,
    payload JSONB NOT NULL,
    first_ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    first_run_id UUID NOT NULL REFERENCES core.ingestion_runs(run_id)
);
CREATE INDEX IF NOT EXISTS rds_records_link_id_idx ON raw.rds_records(link_id);

CREATE TABLE IF NOT EXISTS raw.rds_observations (
    run_id UUID NOT NULL REFERENCES core.ingestion_runs(run_id),
    source_position INTEGER NOT NULL,
    raw_record_id BIGINT NOT NULL REFERENCES raw.rds_records(raw_record_id),
    PRIMARY KEY (run_id, source_position)
);
CREATE INDEX IF NOT EXISTS rds_observations_record_idx ON raw.rds_observations(raw_record_id);

CREATE TABLE IF NOT EXISTS core.rds_decisions (
    link_id TEXT PRIMARY KEY,
    raw_record_id BIGINT NOT NULL REFERENCES raw.rds_records(raw_record_id),
    licence_num TEXT,
    licence_no INTEGER,
    device_name TEXT,
    manufacturer TEXT,
    device_class SMALLINT CHECK (device_class IN (2, 3, 4)),
    date_filed DATE,
    date_decision DATE,
    application_number TEXT,
    application_type TEXT,
    type_submission TEXT,
    control_number TEXT,
    decision TEXT,
    decision_descr TEXT,
    reason_decision TEXT,
    first_seen_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL,
    source_updated_at TIMESTAMPTZ,
    record_hash TEXT NOT NULL,
    last_seen_run_id UUID NOT NULL REFERENCES core.ingestion_runs(run_id),
    data_quality_status TEXT NOT NULL DEFAULT 'valid'
        CHECK (data_quality_status IN ('valid', 'conflicting_source_id', 'source_type_changed')),
    validation_issues JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS rds_decisions_licence_idx ON core.rds_decisions(licence_no);

CREATE OR REPLACE VIEW analytics.rds_regulatory_timelines AS
WITH latest AS (
    SELECT run_id FROM core.ingestion_runs
    WHERE source_name = 'rds' AND status = 'succeeded'
    ORDER BY finished_at DESC, started_at DESC LIMIT 1
)
SELECT
    r.link_id, r.device_name, r.manufacturer,
    r.licence_num AS source_licence_num, r.licence_no,
    l.original_licence_no AS matched_licence_no,
    l.licence_name, l.licence_status,
    r.device_class AS rds_device_class, l.appl_risk_class AS mdall_risk_class,
    l.first_licence_status_dt AS mdall_first_licence_date,
    r.date_filed, r.date_decision, r.decision, r.application_type,
    r.type_submission, r.application_number, r.control_number,
    CASE
        WHEN r.data_quality_status <> 'valid' THEN r.data_quality_status
        WHEN r.validation_issues ? 'licence_num' THEN 'invalid_licence_number'
        WHEN r.licence_no IS NULL THEN 'missing_licence_number'
        WHEN l.original_licence_no IS NULL THEN 'licence_not_in_mdall'
        ELSE 'matched_exact_licence'
    END AS match_status,
    CASE WHEN l.original_licence_no IS NOT NULL AND r.data_quality_status = 'valid'
        THEN 'exact_licence_number' END AS matching_method,
    CASE
        WHEN r.data_quality_status <> 'valid' THEN 'source_record_needs_review'
        WHEN r.validation_issues ? 'date_filed' OR r.validation_issues ? 'date_decision'
            THEN 'invalid_source_date'
        WHEN r.date_filed IS NULL AND r.date_decision IS NULL THEN 'missing_both_dates'
        WHEN r.date_filed IS NULL THEN 'missing_filing_date'
        WHEN r.date_decision IS NULL THEN 'missing_decision_date'
        WHEN r.date_decision < r.date_filed THEN 'decision_precedes_filing'
        ELSE 'available'
    END AS timeline_status,
    CASE WHEN r.data_quality_status = 'valid' AND r.date_decision >= r.date_filed
        THEN r.date_decision - r.date_filed END AS regulatory_elapsed_days,
    r.last_seen_run_id = latest.run_id AS observed_in_latest_run,
    r.validation_issues, r.data_quality_status,
    r.first_seen_at, r.last_seen_at, r.source_updated_at, r.raw_record_id,
    'https://health-products.canada.ca/api/summary-report/api/regulatorydecision/?lang=en&type=json'::text AS source_url
FROM core.rds_decisions r
LEFT JOIN public.mdall_licences l ON l.original_licence_no = r.licence_no
LEFT JOIN latest ON true;

-- Only current, unambiguous records enter numerical summaries. Matched and
-- unmatched records, decision outcomes, and application types remain separate.
CREATE OR REPLACE VIEW analytics.rds_regulatory_summary AS
SELECT
    rds_device_class, mdall_risk_class, decision, application_type,
    type_submission, match_status,
    count(*) AS record_count,
    count(regulatory_elapsed_days) AS records_with_elapsed_time,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY regulatory_elapsed_days)
        AS median_elapsed_days,
    min(regulatory_elapsed_days) AS min_elapsed_days,
    max(regulatory_elapsed_days) AS max_elapsed_days
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run AND data_quality_status = 'valid'
GROUP BY rds_device_class, mdall_risk_class, decision, application_type,
    type_submission, match_status;

COMMENT ON COLUMN analytics.rds_regulatory_timelines.regulatory_elapsed_days IS
    'Calendar days from source filing to decision, including pauses. Not active review time, time to funding, or proof of patient access.';
COMMENT ON COLUMN core.rds_decisions.licence_no IS
    'Normalized source reference; unmatched references are retained. The analytics view resolves it against public.mdall_licences without dropping unmatched RDS records.';
