"""Run with: python -m pipelines.rds.sync (from the repository root)."""

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid
import sys

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from .client import RDSClient, SOURCE_URL, extract_records
from .normalize import group_records, medical_device_flag, normalize_record, normalize_with_detail, record_hash
from .details import cached_details, detail_batches, store_details
from .candidates import refresh_candidates


MIGRATION = Path(__file__).resolve().parents[2] / "database/migration/001_rds.sql"
LOCK_ID = 724593201  # Serializes RDS writers, including migration and run creation.


def configured_engine():
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    # Reuse the configured MDALL connection and its URL normalization.
    from pipelines.mdall.database import engine

    return engine


def migrate(connection):
    if connection.scalar(text("SELECT to_regclass('public.mdall_licences')")) is None:
        raise RuntimeError("Run MDALL ingestion first: public.mdall_licences is required")
    connection.exec_driver_sql("""
        CREATE SCHEMA IF NOT EXISTS core;
        CREATE TABLE IF NOT EXISTS core.schema_migrations (
            version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
    """)
    for path in sorted(MIGRATION.parent.glob('[0-9][0-9][0-9]_*.sql')):
        if not connection.scalar(text('SELECT EXISTS (SELECT 1 FROM core.schema_migrations WHERE version = :version)'), {'version': path.name}):
            connection.execute(text(path.read_text()))
            connection.execute(text('INSERT INTO core.schema_migrations (version) VALUES (:version)'), {'version': path.name})


def batches(items, size=250):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def ingest_records(connection, records, run_id, details=None):
    """The caller owns one transaction for raw, core, and successful run status."""
    records = extract_records(records)
    observed_at = datetime.now(timezone.utc)
    hashes = [record_hash(record) for record in records]
    raw_insert = text("""
        INSERT INTO raw.rds_records (link_id, record_hash, payload, first_run_id)
        VALUES (:link_id, :record_hash, :payload, :run_id)
        ON CONFLICT (record_hash) DO NOTHING
    """).bindparams(bindparam("payload", type_=JSONB))
    raw_params = [
        {"link_id": row["link_id"].strip(), "record_hash": digest,
         "payload": row, "run_id": run_id}
        for row, digest in zip(records, hashes)
    ]
    for batch in batches(raw_params):
        connection.execute(raw_insert, batch)
    raw_ids = dict(connection.execute(text("""
        SELECT record_hash, raw_record_id FROM raw.rds_records
        WHERE record_hash = ANY(:hashes)
    """), {"hashes": list(set(hashes))}).all())
    observations = [
        {"run_id": run_id, "position": position, "raw_id": raw_ids[digest]}
        for position, digest in enumerate(hashes)
    ]
    for batch in batches(observations):
        connection.execute(text("""
            INSERT INTO raw.rds_observations (run_id, source_position, raw_record_id)
            VALUES (:run_id, :position, :raw_id)
        """), batch)

    unique, conflicts, exact_duplicates = group_records(records)
    device_records = [r for r in unique if medical_device_flag(r.get("is_md")) is True]
    normalized = []
    for source in device_records:
        if details is None:
            record = normalize_record(source)
            record.update(detail_status='not_requested', field_sources={})
        else:
            record, _ = normalize_with_detail(source, details.get(source['link_id'].strip()))
        record['raw_record_id'] = raw_ids[record_hash(source)]
        record['detail_run_id'] = run_id if details is not None and source['link_id'].strip() in details else None
        normalized.append(record)
    existing = dict(connection.execute(text("SELECT link_id, record_hash FROM core.rds_decisions")).all())
    counts = Counter()
    for record in normalized:
        previous_hash = existing.get(record["link_id"])
        counts["new_records" if previous_hash is None else
               "unchanged_records" if previous_hash == record["record_hash"] else
               "changed_records"] += 1
        record.update(
            observed_at=observed_at,
            run_id=run_id,
        )
    columns = [
        "link_id", "raw_record_id", "licence_num", "licence_no", "device_name",
        "manufacturer", "device_class", "date_filed", "date_decision",
        "application_number", "application_type", "type_submission", "control_number",
        "decision", "decision_descr", "reason_decision", "source_updated_at",
        "record_hash", "validation_issues",
        "detail_status", "detail_run_id", "field_sources",
    ]
    # Column names are fixed above; only values come from the source feed.
    statement = text(f"""
        INSERT INTO core.rds_decisions (
            {', '.join(columns)}, first_seen_at, last_seen_at, ingested_at, last_seen_run_id
        ) VALUES (
            {', '.join(':' + col for col in columns)}, :observed_at, :observed_at,
            :observed_at, :run_id
        ) ON CONFLICT (link_id) DO UPDATE SET
            {', '.join(col + ' = EXCLUDED.' + col for col in columns if col != 'link_id')},
            last_seen_at = EXCLUDED.last_seen_at,
            ingested_at = EXCLUDED.ingested_at,
            last_seen_run_id = EXCLUDED.last_seen_run_id,
            data_quality_status = 'valid'
    """).bindparams(bindparam("validation_issues", type_=JSONB), bindparam('field_sources', type_=JSONB))
    for batch in batches(normalized):
        connection.execute(statement, batch)

    # Conflicting variants remain in raw. Do not arbitrarily pick a winner.
    # Previously accepted rows are flagged so stale data cannot enter summaries.
    for ids, status in (
        (conflicts, "conflicting_source_id"),
        ([r["link_id"].strip() for r in unique if medical_device_flag(r.get("is_md")) is not True],
         "source_type_changed"),
    ):
        if ids:
            connection.execute(text("""
                UPDATE core.rds_decisions
                SET data_quality_status = :status, last_seen_at = :observed_at,
                    last_seen_run_id = :run_id
                WHERE link_id = ANY(:ids)
            """), {"ids": ids, "status": status, "observed_at": observed_at, "run_id": run_id})

    # A current relationship must be backed by the current unambiguous source.
    connection.execute(text('DELETE FROM core.rds_decision_licences WHERE link_id = ANY(:ids)'),
                       {'ids': [r['link_id'].strip() for r in records]})
    connection.execute(text("""
        INSERT INTO core.rds_decision_licences (
            link_id, licence_no, matching_method, evidence_field,
            bulk_raw_record_id, detail_raw_record_id, last_seen_run_id
        )
        SELECT r.link_id, r.licence_no, 'exact_licence_number',
            CASE WHEN r.field_sources->>'licence_num' = 'rds_detail' THEN 'licence_num_issued' ELSE 'licence_num' END,
            CASE WHEN r.field_sources->>'licence_num' = 'rds_detail' THEN NULL ELSE r.raw_record_id END,
            CASE WHEN r.field_sources->>'licence_num' = 'rds_detail' THEN o.raw_detail_id ELSE NULL END,
            :run_id
        FROM core.rds_decisions r
        LEFT JOIN raw.rds_detail_observations o ON o.run_id = r.detail_run_id AND o.link_id = r.link_id
        WHERE r.last_seen_run_id = :run_id AND r.data_quality_status = 'valid'
            AND r.detail_status <> 'needs_review' AND r.licence_no IS NOT NULL
    """), {'run_id': run_id})

    candidate_count = refresh_candidates(connection, run_id)

    summary = {
        "fetched_records": len(records),
        "medical_device_source_rows": sum(medical_device_flag(r.get("is_md")) is True for r in records),
        "normalized_device_records": len(normalized),
        "non_device_records": sum(medical_device_flag(r.get("is_md")) is False for r in unique),
        "unknown_product_type_records": sum(medical_device_flag(r.get("is_md")) is None for r in unique),
        "identical_duplicate_rows": exact_duplicates,
        "conflicting_source_ids": conflicts,
        "new_records": counts["new_records"],
        "changed_records": counts["changed_records"],
        "unchanged_records": counts["unchanged_records"],
        "records_with_validation_issues": sum(bool(r["validation_issues"]) for r in normalized),
        "records_with_licence_number": sum(r["licence_no"] is not None for r in normalized),
        "records_with_filing_date": sum(r["date_filed"] is not None for r in normalized),
        "records_with_decision_date": sum(r["date_decision"] is not None for r in normalized),
        "records_with_device_class": sum(r['device_class'] is not None for r in normalized),
        "detail_status": dict(Counter(r['detail_status'] for r in normalized)),
        "detail_http_requests": sum(not r.cached for r in (details or {}).values()),
        "detail_cache_reuses": sum(r.cached for r in (details or {}).values()),
        "name_candidate_pairs": candidate_count,
        "new_raw_versions": connection.scalar(text(
            "SELECT count(*) FROM raw.rds_records WHERE first_run_id = :run_id"
        ), {"run_id": run_id}),
        "previous_records_not_observed": connection.scalar(text(
            "SELECT count(*) FROM core.rds_decisions WHERE last_seen_run_id <> :run_id"
        ), {"run_id": run_id}),
    }
    connection.execute(text("""
        UPDATE core.ingestion_runs
        SET status = 'succeeded', finished_at = clock_timestamp(), summary = :summary
        WHERE run_id = :run_id
    """).bindparams(bindparam("summary", type_=JSONB)), {"summary": summary, "run_id": run_id})
    return {"run_id": str(run_id), **summary}


def sync(engine=None, client=None, *, enrich_details=True, detail_workers=4, cache_hours=24, progress=None):
    engine = engine if engine is not None else configured_engine()
    owns_client = client is None
    client = client if client is not None else RDSClient()
    run_id = uuid.uuid4()
    # A session lock covers fetching as well as writing. A second scheduler
    # invocation exits immediately instead of loading an older concurrent feed.
    with engine.connect() as connection:
        locked = connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_ID})
        connection.commit()
        if not locked:
            if owns_client:
                client.close()
            raise RuntimeError("An RDS ingestion is already running")
        run_created = False
        try:
            with connection.begin():
                migrate(connection)
                connection.execute(text("""
                    INSERT INTO core.ingestion_runs (run_id, source_name, source_url, status)
                    VALUES (:run_id, 'rds', :source_url, 'running')
                """), {"run_id": run_id, "source_url": SOURCE_URL})
            run_created = True
            records = client.fetch()
            details = None
            if enrich_details:
                unique, _, _ = group_records(extract_records(records))
                device_rows = [r for r in unique if medical_device_flag(r.get('is_md')) is True]
                cache = cached_details(connection, device_rows, cache_hours)
                connection.commit()
                details = {}
                for batch in detail_batches(client, device_rows, cache, workers=detail_workers):
                    # Checkpoint source evidence. Failed/interrupted runs never
                    # replace core decisions, and retries can reuse these fetches.
                    with connection.begin():
                        store_details(connection, batch, run_id)
                    details.update((r.link_id, r) for _, r in batch)
                    if progress:
                        progress(len(details), len(device_rows), sum(r.cached for r in details.values()))
                if device_rows and not any(r.fetch_status == 'fetched' for r in details.values()):
                    raise RuntimeError('All detail requests failed; previous decision state preserved')
                if device_rows and not any(
                    r.fetch_status == 'fetched' and isinstance(r.payload, dict) and r.payload.get('link_id')
                    for r in details.values()
                ):
                    raise RuntimeError('Detail response contract changed; previous decision state preserved')
            with connection.begin():
                return ingest_records(connection, records, run_id, details)
        except Exception as exc:
            connection.rollback()
            if run_created:
                with connection.begin():
                    connection.execute(text("""
                        UPDATE core.ingestion_runs SET status = 'failed',
                            finished_at = clock_timestamp(), error_type = :error_type
                        WHERE run_id = :run_id
                    """), {"run_id": run_id, "error_type": type(exc).__name__})
            raise
        finally:
            connection.rollback()
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_ID})
            connection.commit()
            if owns_client:
                client.close()


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Ingest RDS into raw/core and refresh regulatory analytics")
    parser.add_argument('--detail-workers', type=int, choices=range(1, 9), default=4)
    parser.add_argument('--refresh-details', action='store_true', help='Fetch details again instead of reusing unchanged source observations younger than 24 hours')
    args = parser.parse_args()
    try:
        def progress(done, total, cached):
            if done % 500 == 0 or done == total:
                print(f'RDS details: {done}/{total} processed ({cached} cached)', file=sys.stderr, flush=True)
        result = sync(detail_workers=args.detail_workers, cache_hours=0 if args.refresh_details else 24, progress=progress)
    except Exception as exc:
        # Driver errors can include credentials or entire source payloads.
        parser.exit(1, f"RDS ingestion failed ({type(exc).__name__}); inspect core.ingestion_runs and connection configuration.\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
