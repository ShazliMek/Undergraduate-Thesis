-- Read-only starting points. A decision is not a device or an access milestone.

-- 1. One row per current decision, with exact matching and source evidence.
SELECT link_id, device_name, manufacturer, application_number,
       matched_licence_no, licence_name, licence_status,
       rds_device_class, mdall_risk_class, submission_kind,
       date_filed, date_decision, regulatory_elapsed_days,
       match_status, timeline_status, detail_status,
       detail_source_url, detail_fetched_at
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run
ORDER BY date_decision DESC NULLS LAST, link_id;

-- 2. Licence decision history. Replace 105613. Device rows cannot multiply events.
SELECT licence_no, licence_name, licence_present_in_mdall,
       link_id, submission_kind, date_filed, date_decision,
       decision, regulatory_elapsed_days
FROM analytics.rds_licence_history
WHERE observed_in_latest_run AND data_quality_status = 'valid'
  AND licence_no = 105613
ORDER BY date_decision, link_id;

-- 3. New applications and amendments are separate strata.
SELECT submission_kind, rds_device_class, mdall_risk_class,
       decision, match_status, count(*) AS decision_count,
       count(regulatory_elapsed_days) AS available_intervals,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY regulatory_elapsed_days)
           AS median_calendar_days
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run AND data_quality_status = 'valid'
GROUP BY submission_kind, rds_device_class, mdall_risk_class, decision, match_status
ORDER BY submission_kind, rds_device_class, mdall_risk_class, decision, match_status;

-- 4. Licence coverage. Zero RDS links does not mean zero regulatory activity.
SELECT * FROM analytics.rds_licence_overview
ORDER BY rds_decision_count DESC, original_licence_no;

-- 5. Missing references, fetch failures and identity disagreements.
SELECT * FROM analytics.rds_review_queue
ORDER BY match_status, detail_status, link_id;

-- 6. Candidates are never exact-match evidence.
SELECT link_id, device_name, manufacturer, candidate_licence_no,
       licence_name, candidate_method, evidence, review_status, review_note
FROM analytics.rds_link_candidates
ORDER BY link_id, candidate_licence_no;

-- 7. Collisions, including IDs excluded before core ingestion.
SELECT * FROM analytics.rds_source_conflicts ORDER BY link_id;

-- 8. Compare current bulk and detail evidence for one decision.
SELECT d.link_id, b.payload AS bulk_payload, r.payload AS detail_payload,
       o.source_url, o.fetched_at, o.cached, o.fetch_status,
       o.identity_status, o.identity_issues, d.field_sources
FROM core.rds_decisions d
JOIN raw.rds_records b ON b.raw_record_id = d.raw_record_id
LEFT JOIN raw.rds_detail_observations o
  ON o.run_id = d.detail_run_id AND o.link_id = d.link_id
LEFT JOIN raw.rds_detail_records r USING (raw_detail_id)
WHERE d.link_id = 'RDS11136';

-- 9. Detail history, including explicitly labelled failed-run checkpoints.
SELECT o.run_id, i.status AS run_status, o.link_id, o.fetched_at, o.cached,
       o.fetch_status, o.identity_status, o.identity_issues, o.source_url,
       r.record_hash, r.payload
FROM raw.rds_detail_observations o
JOIN core.ingestion_runs i USING (run_id)
LEFT JOIN raw.rds_detail_records r USING (raw_detail_id)
WHERE o.link_id = 'RDS11136'
ORDER BY i.started_at, o.fetched_at;

-- 10. Historical/source risk-class disagreements. Preserve both values.
SELECT link_id, device_name, matched_licence_no, date_decision,
       rds_device_class, mdall_risk_class, detail_source_url
FROM analytics.rds_regulatory_timelines
WHERE observed_in_latest_run AND match_status = 'matched_exact_licence'
  AND rds_device_class <> mdall_risk_class
ORDER BY link_id;
