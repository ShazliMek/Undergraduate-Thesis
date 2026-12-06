-- Detail source evidence is separate from immutable bulk feed evidence.
CREATE TABLE IF NOT EXISTS raw.rds_detail_records (
    raw_detail_id BIGSERIAL PRIMARY KEY,
    record_hash TEXT NOT NULL UNIQUE,
    payload JSONB NOT NULL,
    first_ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    first_run_id UUID NOT NULL REFERENCES core.ingestion_runs(run_id)
);

CREATE TABLE IF NOT EXISTS raw.rds_detail_observations (
    run_id UUID NOT NULL REFERENCES core.ingestion_runs(run_id),
    link_id TEXT NOT NULL,
    raw_detail_id BIGINT REFERENCES raw.rds_detail_records(raw_detail_id),
    bulk_record_hash TEXT NOT NULL,
    source_url TEXT NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL,
    cached BOOLEAN NOT NULL DEFAULT false,
    fetch_status TEXT NOT NULL CHECK (fetch_status IN ('fetched', 'unavailable')),
    identity_status TEXT NOT NULL CHECK (identity_status IN ('accepted', 'needs_review', 'unavailable')),
    identity_issues JSONB NOT NULL DEFAULT '{}'::jsonb,
    http_status INTEGER,
    error_type TEXT,
    PRIMARY KEY (run_id, link_id)
);
CREATE INDEX IF NOT EXISTS rds_detail_cache_idx
    ON raw.rds_detail_observations(link_id, fetched_at DESC);

ALTER TABLE core.rds_decisions ADD COLUMN IF NOT EXISTS detail_status TEXT NOT NULL
    DEFAULT 'not_requested' CHECK (detail_status IN ('not_requested', 'accepted', 'needs_review', 'unavailable'));
ALTER TABLE core.rds_decisions ADD COLUMN IF NOT EXISTS detail_run_id UUID;
ALTER TABLE core.rds_decisions ADD COLUMN IF NOT EXISTS field_sources JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE core.rds_decisions ADD CONSTRAINT rds_decisions_detail_observation_fkey
    FOREIGN KEY (detail_run_id, link_id) REFERENCES raw.rds_detail_observations(run_id, link_id);

-- These are current source-declared references, including licences absent from
-- MDALL. Multiple explicit relationships can be represented without duplicating
-- a decision. The current extractor accepts only one unambiguous labelled number.
CREATE TABLE IF NOT EXISTS core.rds_decision_licences (
    link_id TEXT NOT NULL REFERENCES core.rds_decisions(link_id),
    licence_no INTEGER NOT NULL CHECK (licence_no > 0),
    relationship_role TEXT NOT NULL DEFAULT 'reported_licence'
        CHECK (relationship_role IN ('reported_licence', 'confirmed_bundle_licence')),
    matching_method TEXT NOT NULL CHECK (matching_method = 'exact_licence_number'),
    evidence_field TEXT NOT NULL CHECK (evidence_field IN ('licence_num', 'licence_num_issued')),
    bulk_raw_record_id BIGINT REFERENCES raw.rds_records(raw_record_id),
    detail_raw_record_id BIGINT REFERENCES raw.rds_detail_records(raw_detail_id),
    last_seen_run_id UUID NOT NULL REFERENCES core.ingestion_runs(run_id),
    CHECK (num_nonnulls(bulk_raw_record_id, detail_raw_record_id) = 1),
    PRIMARY KEY (link_id, licence_no, relationship_role)
);
CREATE INDEX IF NOT EXISTS rds_decision_licences_licence_idx ON core.rds_decision_licences(licence_no);

-- Name candidates never enter the exact-match bridge or numerical summaries.
CREATE TABLE IF NOT EXISTS core.rds_match_candidates (
    link_id TEXT NOT NULL REFERENCES core.rds_decisions(link_id),
    candidate_licence_no INTEGER NOT NULL CHECK (candidate_licence_no > 0),
    candidate_method TEXT NOT NULL CHECK (candidate_method = 'normalized_manufacturer_product'),
    evidence JSONB NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'confirmed', 'rejected')),
    review_note TEXT,
    reviewed_at TIMESTAMPTZ,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_run_id UUID NOT NULL REFERENCES core.ingestion_runs(run_id),
    PRIMARY KEY (link_id, candidate_licence_no, candidate_method)
);

-- Preserve the original view's column order; append new research/provenance fields.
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
        WHEN r.detail_status = 'needs_review' THEN 'detail_identity_mismatch'
        WHEN r.validation_issues ? 'licence_num' THEN 'invalid_licence_number'
        WHEN r.licence_no IS NULL THEN 'missing_licence_number'
        WHEN l.original_licence_no IS NULL THEN 'licence_not_in_mdall'
        ELSE 'matched_exact_licence'
    END AS match_status,
    CASE WHEN l.original_licence_no IS NOT NULL AND r.data_quality_status = 'valid'
            AND r.detail_status <> 'needs_review'
        THEN 'exact_licence_number' END AS matching_method,
    CASE
        WHEN r.data_quality_status <> 'valid' OR r.detail_status = 'needs_review' THEN 'source_record_needs_review'
        WHEN r.validation_issues ? 'date_filed' OR r.validation_issues ? 'date_decision' THEN 'invalid_source_date'
        WHEN r.date_filed IS NULL AND r.date_decision IS NULL THEN 'missing_both_dates'
        WHEN r.date_filed IS NULL THEN 'missing_filing_date'
        WHEN r.date_decision IS NULL THEN 'missing_decision_date'
        WHEN r.date_decision < r.date_filed THEN 'decision_precedes_filing'
        ELSE 'available'
    END AS timeline_status,
    CASE WHEN r.data_quality_status = 'valid' AND r.detail_status <> 'needs_review'
            AND r.date_decision >= r.date_filed
        THEN r.date_decision - r.date_filed END AS regulatory_elapsed_days,
    r.last_seen_run_id = latest.run_id AS observed_in_latest_run,
    r.validation_issues,
    CASE WHEN r.data_quality_status = 'valid' AND r.detail_status = 'needs_review'
        THEN 'detail_identity_mismatch' ELSE r.data_quality_status END AS data_quality_status,
    r.first_seen_at, r.last_seen_at, r.source_updated_at, r.raw_record_id,
    CASE WHEN r.detail_status = 'accepted' THEN o.source_url ELSE
        'https://health-products.canada.ca/api/summary-report/api/regulatorydecision/?lang=en&type=json'::text END AS source_url,
    r.detail_status, o.source_url AS detail_source_url, o.fetched_at AS detail_fetched_at,
    o.identity_issues AS detail_identity_issues, o.raw_detail_id, o.cached AS detail_cached,
    r.field_sources,
    CASE WHEN lower(r.type_submission) LIKE 'amendment%' THEN 'amendment'
         WHEN lower(r.type_submission) LIKE 'new%' THEN 'new' ELSE 'other' END AS submission_kind
FROM core.rds_decisions r
LEFT JOIN public.mdall_licences l ON l.original_licence_no = r.licence_no
LEFT JOIN raw.rds_detail_observations o ON o.run_id = r.detail_run_id AND o.link_id = r.link_id
LEFT JOIN latest ON true;

CREATE OR REPLACE VIEW analytics.rds_licence_history AS
SELECT b.link_id, b.licence_no, b.relationship_role, b.matching_method, b.evidence_field,
    b.bulk_raw_record_id, b.detail_raw_record_id,
    l.licence_name, l.licence_status, l.appl_risk_class AS mdall_risk_class,
    l.original_licence_no IS NOT NULL AS licence_present_in_mdall,
    d.device_name, d.manufacturer, d.date_filed, d.date_decision,
    d.type_submission, d.submission_kind, d.decision, d.regulatory_elapsed_days,
    d.observed_in_latest_run, d.data_quality_status, d.detail_source_url, d.detail_fetched_at
FROM core.rds_decision_licences b
JOIN analytics.rds_regulatory_timelines d USING (link_id)
LEFT JOIN public.mdall_licences l ON l.original_licence_no = b.licence_no;

CREATE OR REPLACE VIEW analytics.rds_link_candidates AS
SELECT c.*, l.licence_name, l.licence_status, l.appl_risk_class AS mdall_risk_class,
    d.device_name, d.manufacturer, d.match_status, d.detail_status
FROM core.rds_match_candidates c
JOIN analytics.rds_regulatory_timelines d USING (link_id)
LEFT JOIN public.mdall_licences l ON l.original_licence_no = c.candidate_licence_no
JOIN core.ingestion_runs r ON r.run_id = c.last_seen_run_id
WHERE d.observed_in_latest_run AND d.data_quality_status = 'valid'
    AND d.match_status <> 'matched_exact_licence'
    AND c.last_seen_run_id = (SELECT run_id FROM core.ingestion_runs
        WHERE source_name = 'rds' AND status = 'succeeded'
        ORDER BY finished_at DESC, started_at DESC LIMIT 1);

CREATE OR REPLACE VIEW analytics.rds_review_queue AS
SELECT d.link_id, d.device_name, d.manufacturer, d.licence_no, d.match_status,
    d.detail_status, d.validation_issues, d.detail_identity_issues,
    d.detail_source_url, d.detail_fetched_at,
    (SELECT count(*) FROM analytics.rds_link_candidates c WHERE c.link_id = d.link_id) AS candidate_count
FROM analytics.rds_regulatory_timelines d
WHERE d.observed_in_latest_run AND (
    d.match_status <> 'matched_exact_licence' OR d.detail_status <> 'accepted'
    OR d.validation_issues <> '{}'::jsonb
);

CREATE OR REPLACE VIEW analytics.rds_source_conflicts AS
SELECT r.link_id, count(DISTINCT r.record_hash) AS variant_count,
    array_agg(DISTINCT r.payload->>'drug_name') AS product_names,
    array_agg(DISTINCT r.payload->>'manufacturer') AS manufacturers,
    array_agg(DISTINCT r.payload->>'control_number') AS application_numbers
FROM raw.rds_observations o JOIN raw.rds_records r USING (raw_record_id)
WHERE o.run_id = (SELECT run_id FROM core.ingestion_runs
    WHERE source_name = 'rds' AND status = 'succeeded'
    ORDER BY finished_at DESC, started_at DESC LIMIT 1)
GROUP BY r.link_id HAVING count(DISTINCT r.record_hash) > 1;

CREATE OR REPLACE VIEW analytics.rds_licence_overview AS
SELECT l.original_licence_no, l.licence_name, l.licence_status, l.appl_risk_class,
    l.first_licence_status_dt,
    count(d.link_id) AS rds_decision_count,
    count(d.link_id) FILTER (WHERE d.submission_kind = 'new') AS new_application_decisions,
    count(d.link_id) FILTER (WHERE d.submission_kind = 'amendment') AS amendment_decisions,
    min(d.date_decision) AS earliest_rds_decision,
    max(d.date_decision) AS latest_rds_decision
FROM public.mdall_licences l
LEFT JOIN analytics.rds_regulatory_timelines d ON d.matched_licence_no = l.original_licence_no
    AND d.observed_in_latest_run AND d.match_status = 'matched_exact_licence'
GROUP BY l.original_licence_no;

COMMENT ON TABLE core.rds_decisions IS 'One current unambiguous RDS decision per link_id, enriched only after bulk/detail identity validation. Not one row per device.';
COMMENT ON TABLE core.rds_decision_licences IS 'Current explicit source licence references. Absence from MDALL does not discard the relationship. Names and narrative comparator numbers never create these links.';
COMMENT ON TABLE core.rds_match_candidates IS 'Reviewable name candidates for unresolved decisions only. Human review status is preserved on reruns; candidates never silently enter exact-match metrics.';
