"""Fetch, validate and checkpoint detail evidence without changing decision state."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from .client import DetailResult
from .normalize import record_hash, validate_detail


def cached_details(connection, records, max_age_hours=24):
    if max_age_hours <= 0 or not records:
        return {}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    bulk_hashes = {r['link_id'].strip(): record_hash(r) for r in records}
    rows = connection.execute(text("""
        SELECT DISTINCT ON (o.link_id) o.link_id, o.bulk_record_hash,
            o.fetched_at, o.http_status, r.payload
        FROM raw.rds_detail_observations o
        JOIN raw.rds_detail_records r USING (raw_detail_id)
        WHERE o.fetch_status = 'fetched' AND o.fetched_at >= :cutoff
            AND o.link_id = ANY(:ids)
        ORDER BY o.link_id, o.fetched_at DESC
    """), {"cutoff": cutoff, "ids": list(bulk_hashes)}).mappings()
    return {
        row['link_id']: DetailResult(
            row['link_id'], row['payload'], row['fetched_at'],
            http_status=row['http_status'], cached=True,
        )
        for row in rows if bulk_hashes[row['link_id']] == row['bulk_record_hash']
    }


def detail_batches(client, records, cached, workers=4, batch_size=50):
    """Bounded requests; every yielded batch can be saved before fetching more."""
    if not 1 <= workers <= 8:
        raise ValueError("Detail workers must be between 1 and 8")

    def fetch(record):
        link_id = record['link_id'].strip()
        return cached.get(link_id) or client.fetch_detail(link_id)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        for start in range(0, len(records), batch_size):
            batch = records[start:start + batch_size]
            yield list(zip(batch, executor.map(fetch, batch)))


def store_details(connection, batch, run_id):
    """Raw checkpoints can survive a failed run; core is committed separately."""
    versions = {}
    for _, result in batch:
        if result.payload is not None or result.fetch_status == 'fetched':
            versions[record_hash(result.payload)] = result.payload
    insert_record = text("""
        INSERT INTO raw.rds_detail_records (record_hash, payload, first_run_id)
        VALUES (:hash, :payload, :run_id) ON CONFLICT (record_hash) DO NOTHING
    """).bindparams(bindparam('payload', type_=JSONB))
    if versions:
        connection.execute(insert_record, [
            {"hash": digest, "payload": payload, "run_id": run_id}
            for digest, payload in versions.items()
        ])
        raw_ids = dict(connection.execute(text("""
            SELECT record_hash, raw_detail_id FROM raw.rds_detail_records
            WHERE record_hash = ANY(:hashes)
        """), {"hashes": list(versions)}).all())
    else:
        raw_ids = {}
    observations = []
    for bulk, result in batch:
        issues = validate_detail(bulk, result.payload) if result.fetch_status == 'fetched' else {}
        status = ('needs_review' if issues else 'accepted') if result.fetch_status == 'fetched' else 'unavailable'
        observations.append({
            "run_id": run_id, "link_id": bulk['link_id'].strip(),
            "raw_id": raw_ids.get(record_hash(result.payload)),
            "bulk_hash": record_hash(bulk), "source_url": result.source_url,
            "fetched_at": result.fetched_at, "cached": result.cached,
            "fetch_status": result.fetch_status, "identity_status": status,
            "issues": issues, "http_status": result.http_status, "error_type": result.error_type,
        })
    if observations:
        connection.execute(text("""
            INSERT INTO raw.rds_detail_observations (
                run_id, link_id, raw_detail_id, bulk_record_hash, source_url, fetched_at,
                cached, fetch_status, identity_status, identity_issues, http_status, error_type
            ) VALUES (
                :run_id, :link_id, :raw_id, :bulk_hash, :source_url, :fetched_at,
                :cached, :fetch_status, :identity_status, :issues, :http_status, :error_type
            )
        """).bindparams(bindparam('issues', type_=JSONB)), observations)
