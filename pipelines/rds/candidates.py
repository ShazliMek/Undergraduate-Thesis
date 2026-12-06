"""Full normalized name candidates; never promote them to verified links."""

from collections import defaultdict

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from .normalize import normalized_name


def refresh_candidates(connection, run_id):
    unresolved = list(connection.execute(text("""
        SELECT r.link_id, r.device_name, r.manufacturer
        FROM core.rds_decisions r LEFT JOIN public.mdall_licences l
            ON l.original_licence_no = r.licence_no
        WHERE r.last_seen_run_id = :run_id AND r.data_quality_status = 'valid'
            AND r.detail_status <> 'needs_review' AND l.original_licence_no IS NULL
    """), {"run_id": run_id}).mappings())
    if not unresolved:
        return 0
    # Older minimal MDALL fixtures/imports may not have company/device data.
    for name in ('public.mdall_companies', 'public.mdall_devices'):
        if connection.scalar(text('SELECT to_regclass(:name)'), {'name': name}) is None:
            return 0
    companies = defaultdict(set)
    for row in connection.execute(text('SELECT company_id, company_name FROM public.mdall_companies')).mappings():
        if name := normalized_name(row['company_name']):
            companies[name].add(row['company_id'])
    licences = {}
    names = defaultdict(lambda: defaultdict(set))
    for row in connection.execute(text('SELECT original_licence_no, company_id, licence_name FROM public.mdall_licences')).mappings():
        licence = row['original_licence_no']
        licences[licence] = row['company_id']
        if name := normalized_name(row['licence_name']):
            names[name][licence].add('licence_name')
    for row in connection.execute(text('SELECT original_licence_no, trade_name FROM public.mdall_devices')).mappings():
        if (name := normalized_name(row['trade_name'])) and row['original_licence_no'] in licences:
            names[name][row['original_licence_no']].add('trade_name')
    candidates = []
    for row in unresolved:
        manufacturer = normalized_name(row['manufacturer'])
        product = normalized_name(row['device_name'])
        owners = companies.get(manufacturer, set())
        for licence, fields in names.get(product, {}).items():
            if licences[licence] in owners:
                candidates.append({
                    'id': row['link_id'], 'licence': licence, 'run_id': run_id,
                    'evidence': {'manufacturer': manufacturer, 'product': product,
                                 'matched_fields': sorted(fields), 'status': 'candidate_only'},
                })
    statement = text("""
        INSERT INTO core.rds_match_candidates (
            link_id, candidate_licence_no, candidate_method, evidence, last_seen_run_id
        ) VALUES (:id, :licence, 'normalized_manufacturer_product', :evidence, :run_id)
        ON CONFLICT (link_id, candidate_licence_no, candidate_method) DO UPDATE SET
            evidence = EXCLUDED.evidence, last_seen_run_id = EXCLUDED.last_seen_run_id
    """).bindparams(bindparam('evidence', type_=JSONB))
    for start in range(0, len(candidates), 250):
        connection.execute(statement, candidates[start:start + 250])
    return len(candidates)
