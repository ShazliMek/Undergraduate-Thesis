-- PostgreSQL data checks. Every executable statement is read-only.
-- Run individual checks in your SQL client, or run the entire file in one
-- REPEATABLE READ, READ ONLY transaction for a consistent snapshot.
-- The 2026-11-25 counts below are reference values, not fixed constraints.
-- Checks labelled "expect zero rows" identify integrity/consistency problems.
-- Review lists identify evidence gaps or disagreements, not necessarily errors.

-- 01: Stored row counts, including historical evidence and stale candidates.
-- Reference: 7,690 companies, 74,366 licences, 286,061 devices, 7,653 decisions.
SELECT 'public.mdall_companies' AS object_name, count(*) AS row_count
FROM public.mdall_companies
UNION ALL SELECT 'public.mdall_licences', count(*) FROM public.mdall_licences
UNION ALL SELECT 'public.mdall_devices', count(*) FROM public.mdall_devices
UNION ALL SELECT 'core.rds_decisions', count(*) FROM core.rds_decisions
UNION ALL SELECT 'core.rds_decision_licences', count(*) FROM core.rds_decision_licences
UNION ALL SELECT 'core.rds_match_candidates', count(*) FROM core.rds_match_candidates
UNION ALL SELECT 'raw.rds_records', count(*) FROM raw.rds_records
UNION ALL SELECT 'raw.rds_detail_records', count(*) FROM raw.rds_detail_records
UNION ALL SELECT 'raw.rds_detail_observations', count(*) FROM raw.rds_detail_observations
ORDER BY object_name;

-- 02: Recent ingestion attempts. Check failures/running attempts as well as
-- successes, because analytical views retain the last successful snapshot.
SELECT run_id, status, started_at, finished_at,
       finished_at - started_at AS run_duration, error_type,
       summary->>'fetched_records' AS bulk_rows,
       summary->>'normalized_device_records' AS cleaned_decisions,
       summary->'detail_status' AS detail_status,
       summary->>'detail_http_requests' AS detail_requests,
       summary->>'detail_cache_reuses' AS cached_responses
FROM core.ingestion_runs
WHERE source_name = 'rds'
ORDER BY started_at DESC
LIMIT 10;

-- 03: Current decision coverage. Reference: 7,653 decisions, 7,575 exact
-- matches, 4,545 distinct matched licences, 78 unresolved decisions.
SELECT count(*) AS current_decisions,
       count(*) FILTER (WHERE data_quality_status = 'valid') AS usable_decisions,
       count(*) FILTER (WHERE detail_status = 'accepted') AS validated_details,
       count(*) FILTER (WHERE match_status = 'matched_exact_licence') AS exact_matches,
       count(DISTINCT matched_licence_no) FILTER (
           WHERE match_status = 'matched_exact_licence'
       ) AS distinct_matched_licences,
       count(*) FILTER (WHERE match_status <> 'matched_exact_licence') AS unresolved_decisions,
       count(regulatory_elapsed_days) AS available_elapsed_times,
       count(*) FILTER (WHERE validation_issues <> '{}'::jsonb) AS decisions_with_invalid_fields
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run;

-- 04: Match distribution. Percentages use decision counts, never device counts.
SELECT match_status, count(*) AS decisions,
       round(100.0 * count(*) / NULLIF(sum(count(*)) OVER (), 0), 2) AS percentage
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run
GROUP BY match_status
ORDER BY match_status;

-- 05: Missing MDALL parent references. Expect all four counts to be zero.
-- Nullable foreign keys are counted separately from non-null orphan references.
SELECT 'licences_without_company_id' AS check_name, count(*) AS issue_count
FROM public.mdall_licences WHERE company_id IS NULL
UNION ALL
SELECT 'devices_without_licence_number', count(*)
FROM public.mdall_devices WHERE original_licence_no IS NULL
UNION ALL
SELECT 'licences_with_missing_parent_company', count(*)
FROM public.mdall_licences l
LEFT JOIN public.mdall_companies c USING (company_id)
WHERE l.company_id IS NOT NULL AND c.company_id IS NULL
UNION ALL
SELECT 'devices_with_missing_parent_licence', count(*)
FROM public.mdall_devices d
LEFT JOIN public.mdall_licences l USING (original_licence_no)
WHERE d.original_licence_no IS NOT NULL AND l.original_licence_no IS NULL
ORDER BY check_name;

-- 06: Licences without device rows. This is a coverage gap, not an orphan.
-- Reference: 1,691 licences. Grouping avoids returning thousands of rows.
SELECT l.licence_status, l.appl_risk_class, count(*) AS licences_without_devices
FROM public.mdall_licences l
WHERE NOT EXISTS (
    SELECT 1 FROM public.mdall_devices d
    WHERE d.original_licence_no = l.original_licence_no
)
GROUP BY l.licence_status, l.appl_risk_class
ORDER BY l.licence_status, l.appl_risk_class;

-- 07: Completeness of current decision fields. Reference: all counts zero.
-- A nonzero count is reported as missing/unavailable, not filled with guesses.
SELECT count(*) FILTER (WHERE NULLIF(btrim(device_name), '') IS NULL) AS missing_product_name,
       count(*) FILTER (WHERE NULLIF(btrim(manufacturer), '') IS NULL) AS missing_manufacturer,
       count(*) FILTER (WHERE licence_no IS NULL) AS missing_licence_number,
       count(*) FILTER (WHERE date_filed IS NULL) AS missing_filing_date,
       count(*) FILTER (WHERE date_decision IS NULL) AS missing_decision_date,
       count(*) FILTER (WHERE rds_device_class IS NULL) AS missing_device_class,
       count(*) FILTER (WHERE detail_status <> 'accepted') AS unvalidated_details,
       count(*) FILTER (WHERE detail_source_url IS NULL OR detail_fetched_at IS NULL) AS missing_detail_provenance
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run;

-- 08: Duplicate analytical keys. Expect zero rows. A join must not multiply
-- the decision view or the one-row-per-licence overview.
SELECT 'decision_view' AS check_name, link_id AS duplicated_key, count(*) AS row_count
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run
GROUP BY link_id HAVING count(*) > 1
UNION ALL
SELECT 'licence_overview', original_licence_no::text, count(*)
FROM analytics.rds_licence_overview
GROUP BY original_licence_no HAVING count(*) > 1;

-- 09: Current primary licence bridge agrees with the normalized decision.
-- Expect zero rows. Additional confirmed bundle relationships are not treated
-- as duplicate primary references, and candidates are not used in this check.
WITH current_decisions AS (
    SELECT * FROM analytics.rds_regulatory_timelines WHERE observed_in_latest_run
)
SELECT d.link_id, d.licence_no, 'missing_reported_licence_reference' AS problem
FROM current_decisions d
WHERE d.data_quality_status = 'valid' AND d.licence_no IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM core.rds_decision_licences b
      WHERE b.link_id = d.link_id AND b.licence_no = d.licence_no
        AND b.relationship_role = 'reported_licence'
  )
UNION ALL
SELECT d.link_id, b.licence_no, 'inconsistent_reported_licence_reference'
FROM current_decisions d
JOIN core.rds_decision_licences b USING (link_id)
JOIN core.rds_decisions r USING (link_id)
WHERE b.relationship_role = 'reported_licence' AND (
    d.data_quality_status <> 'valid'
    OR b.licence_no IS DISTINCT FROM d.licence_no
    OR b.last_seen_run_id IS DISTINCT FROM r.last_seen_run_id
    OR (d.field_sources->>'licence_num' = 'rds_detail' AND (
        b.evidence_field <> 'licence_num_issued'
        OR b.detail_raw_record_id IS DISTINCT FROM d.raw_detail_id
    ))
);

-- 10: Accepted detail provenance and labelled licence agree with core.
-- Expect zero rows. Cast only bounded digit strings, so invalid raw values
-- remain inspectable without making the query fail.
WITH evidence AS (
    SELECT d.link_id, d.licence_no, d.detail_status, d.field_sources,
           o.fetch_status, o.identity_status, o.source_url, o.fetched_at,
           o.raw_detail_id, b.payload->>'link_id' AS bulk_link_id,
           p.payload->>'link_id' AS detail_link_id,
           p.payload->>'licence_num_issued' AS source_licence,
           CASE WHEN btrim(p.payload->>'licence_num_issued') ~ '^[0-9]{1,10}$'
                THEN btrim(p.payload->>'licence_num_issued')::bigint
           END AS source_licence_number
    FROM core.rds_decisions d
    JOIN analytics.rds_regulatory_timelines t USING (link_id)
    JOIN raw.rds_records b ON b.raw_record_id = d.raw_record_id
    LEFT JOIN raw.rds_detail_observations o
      ON o.run_id = d.detail_run_id AND o.link_id = d.link_id
    LEFT JOIN raw.rds_detail_records p ON p.raw_detail_id = o.raw_detail_id
    WHERE t.observed_in_latest_run AND d.detail_status = 'accepted'
)
SELECT link_id, licence_no, source_licence, bulk_link_id, detail_link_id,
       fetch_status, identity_status, source_url, fetched_at
FROM evidence
WHERE fetch_status IS DISTINCT FROM 'fetched'
   OR identity_status IS DISTINCT FROM 'accepted'
   OR raw_detail_id IS NULL OR source_url IS NULL OR fetched_at IS NULL
   OR btrim(bulk_link_id) IS DISTINCT FROM link_id
   OR btrim(detail_link_id) IS DISTINCT FROM link_id
   OR (field_sources->>'licence_num' = 'rds_detail'
       AND source_licence_number IS DISTINCT FROM licence_no);

-- 11: Reversed/future dates or inconsistent elapsed times. Expect zero rows.
-- Missing dates are counted by check 07. Calendar days include review pauses.
SELECT link_id, date_filed, date_decision, regulatory_elapsed_days,
       timeline_status, validation_issues
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run AND (
    date_decision < date_filed
    OR date_filed > CURRENT_DATE OR date_decision > CURRENT_DATE
    OR regulatory_elapsed_days < 0
    OR (timeline_status = 'available' AND (
        date_filed IS NULL OR date_decision IS NULL
        OR regulatory_elapsed_days IS DISTINCT FROM date_decision - date_filed
    ))
)
ORDER BY link_id;

-- 12: Unresolved references and response problems. Reference: 78 decisions
-- with a licence absent from this MDALL snapshot. Do not silently substitute
-- the candidate licence or the RDS application/control number.
SELECT d.link_id, d.device_name, d.manufacturer, d.licence_no,
       d.application_number, d.match_status, d.detail_status,
       d.validation_issues, d.detail_identity_issues, d.detail_source_url
FROM analytics.rds_regulatory_timelines d
WHERE d.observed_in_latest_run AND (
    d.match_status <> 'matched_exact_licence' OR d.detail_status <> 'accepted'
)
ORDER BY d.match_status, d.link_id;

-- 13: Candidate review. Reference: 69 candidate pairs across 57 decisions.
-- The source-declared licence and proposed candidate are deliberately separate.
SELECT c.link_id, c.device_name, c.manufacturer,
       d.licence_no AS source_declared_licence,
       c.candidate_licence_no, c.licence_name, c.review_status,
       count(*) OVER (PARTITION BY c.link_id) AS candidate_count_for_decision,
       c.evidence, c.review_note
FROM analytics.rds_link_candidates c
JOIN analytics.rds_regulatory_timelines d USING (link_id)
ORDER BY c.link_id, c.candidate_licence_no;

-- 14: Source ID collisions. Reference: 12 IDs, each with two variants.
-- These records are quarantined before core ingestion. A duplicate ID is
-- different from two decisions that legitimately reference the same licence.
SELECT * FROM analytics.rds_source_conflicts ORDER BY link_id;

-- 15: Source class disagreements. Reference: 22 decisions. A difference may
-- reflect historical changes or a source error, so preserve and review both.
SELECT link_id, device_name, matched_licence_no, date_decision,
       rds_device_class, mdall_risk_class, detail_source_url
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run AND match_status = 'matched_exact_licence'
  AND rds_device_class <> mdall_risk_class
ORDER BY link_id;

-- 16: Interval distribution, keeping new applications and amendments apart.
-- Extreme values warrant source review but are not automatically invalid.
SELECT submission_kind, decision, rds_device_class, match_status,
       count(*) AS decisions,
       count(regulatory_elapsed_days) AS available_intervals,
       min(regulatory_elapsed_days) AS minimum_days,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY regulatory_elapsed_days) AS median_days,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY regulatory_elapsed_days) AS p95_days,
       max(regulatory_elapsed_days) AS maximum_days
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run AND data_quality_status = 'valid'
GROUP BY submission_kind, decision, rds_device_class, match_status
ORDER BY submission_kind, decision, rds_device_class, match_status;
