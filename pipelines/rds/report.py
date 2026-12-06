"""Read-only coverage and timeline report; python -m pipelines.rds.report."""

from datetime import datetime, timezone
import json
from pathlib import Path

from sqlalchemy import text

from .sync import configured_engine


def build_report(engine):
    with engine.connect() as connection, connection.begin():
        # Coverage and metrics must describe the same completed ingestion.
        connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        latest = connection.execute(text("""
            SELECT run_id, started_at, finished_at, summary FROM core.ingestion_runs
            WHERE source_name = 'rds' AND status = 'succeeded'
            ORDER BY finished_at DESC, started_at DESC LIMIT 1
        """)).mappings().first()
        if latest is None:
            raise RuntimeError("No successful RDS ingestion; run python -m pipelines.rds.sync first")
        latest_attempt = dict(connection.execute(text("""
            SELECT run_id, status, started_at, finished_at, error_type
            FROM core.ingestion_runs WHERE source_name = 'rds'
            ORDER BY started_at DESC LIMIT 1
        """)).mappings().one())
        coverage = dict(connection.execute(text("""
            SELECT count(*) AS stored_device_decisions,
                count(*) FILTER (WHERE observed_in_latest_run) AS observed_device_decisions,
                count(*) FILTER (WHERE NOT observed_in_latest_run) AS not_observed_in_latest_run,
                count(*) FILTER (WHERE observed_in_latest_run AND data_quality_status = 'valid') AS usable_device_decisions,
                count(*) FILTER (WHERE observed_in_latest_run AND match_status = 'matched_exact_licence') AS matched_decisions,
                count(DISTINCT matched_licence_no) FILTER (
                    WHERE observed_in_latest_run AND match_status = 'matched_exact_licence'
                ) AS matched_mdall_licences,
                count(regulatory_elapsed_days) FILTER (
                    WHERE observed_in_latest_run AND data_quality_status = 'valid'
                ) AS decisions_with_elapsed_time,
                count(*) FILTER (WHERE observed_in_latest_run AND detail_status = 'accepted') AS decisions_with_validated_detail,
                count(*) FILTER (WHERE observed_in_latest_run AND detail_status = 'needs_review') AS decisions_with_detail_identity_mismatch,
                count(*) FILTER (WHERE observed_in_latest_run AND detail_status = 'unavailable') AS decisions_with_unavailable_detail,
                count(rds_device_class) FILTER (WHERE observed_in_latest_run) AS decisions_with_device_class,
                count(*) FILTER (WHERE observed_in_latest_run AND validation_issues <> '{}'::jsonb) AS decisions_with_validation_issues,
                count(*) FILTER (WHERE observed_in_latest_run AND match_status = 'matched_exact_licence'
                    AND rds_device_class <> mdall_risk_class) AS risk_class_disagreements,
                (SELECT count(*) FROM public.mdall_licences) AS mdall_licences
            FROM analytics.rds_regulatory_timelines
        """)).mappings().one())
        statuses = {}
        for column in ("match_status", "timeline_status", "detail_status"):
            statuses[column] = [dict(row) for row in connection.execute(text(f"""
                SELECT {column}, count(*) AS record_count
                FROM analytics.rds_regulatory_timelines WHERE observed_in_latest_run
                GROUP BY {column} ORDER BY {column}
            """)).mappings()]
        metrics = [dict(row) for row in connection.execute(text("""
            SELECT * FROM analytics.rds_regulatory_summary
            ORDER BY rds_device_class NULLS LAST, mdall_risk_class NULLS LAST,
                decision, application_type, type_submission, match_status
        """)).mappings()]
        candidates = [dict(row) for row in connection.execute(text("""
            SELECT review_status, count(*) AS candidate_pairs, count(DISTINCT link_id) AS decisions
            FROM analytics.rds_link_candidates GROUP BY review_status ORDER BY review_status
        """)).mappings()]
        conflicts = [dict(row) for row in connection.execute(text(
            'SELECT * FROM analytics.rds_source_conflicts ORDER BY link_id'
        )).mappings()]
        review_count = connection.scalar(text('SELECT count(*) FROM analytics.rds_review_queue'))
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "latest_successful_run": dict(latest),
        "latest_attempt": latest_attempt,
        "coverage": coverage,
        **statuses,
        "regulatory_metrics": metrics,
        "name_candidate_review": candidates,
        "source_id_conflicts": conflicts,
        "decisions_in_review_queue": review_count,
        "interpretation": [
            "Elapsed time is decision date minus filing date in calendar days, including any pauses.",
            "NULL elapsed times mean unavailable or invalid dates, never zero elapsed time.",
            "The analysis unit is an RDS decision, not a unique device or an original licence issuance.",
            "Matched records use one exact licence number; manufacturer or name similarity is not treated as a verified match.",
            "Detail fields are used only after validating the returned decision ID, product, manufacturer, and available application identifiers against bulk evidence.",
            "The detail service is the public website's backing endpoint, not a documented stable API contract; missing and changed responses are retained for review.",
            "Name candidates remain separate even when marked confirmed by a reviewer; review status does not silently create a source-declared licence link.",
            "RDS risk class describes the decision source; a different current MDALL class is reported separately and is not silently reconciled.",
            "Conflicting source IDs are quarantined in raw; identical duplicate rows count once in core.",
            "Records absent from the latest successful feed are retained and excluded from current metrics; absence is not cancellation.",
            "RDS coverage is selective and does not represent all MDALL licences or device risk classes.",
            "Regulatory decisions and licence matches do not establish commercial availability, funding, or patient access.",
        ],
    }


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Report RDS/MDALL matching coverage and regulatory elapsed time")
    parser.add_argument("--output", type=Path, help="Also save the JSON report to this file")
    args = parser.parse_args()
    report = build_report(configured_engine())
    rendered = json.dumps(report, indent=2, default=str)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n")
    print(rendered)


if __name__ == "__main__":
    main()
