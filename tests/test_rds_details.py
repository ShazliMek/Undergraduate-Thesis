from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import requests
from sqlalchemy import create_engine, text

from pipelines.rds.client import DETAIL_URL, DetailResult, RDSClient
from pipelines.rds.normalize import normalize_with_detail, parse_source_date, validate_detail
from pipelines.rds.report import build_report
from pipelines.rds.sync import migrate, sync
from test_rds import device


def detail_payload(link_id='RDS_TEST', **changes):
    return {
        'link_id': link_id, 'is_md': True, 'drug_name': 'Example device',
        'manufacturer': 'Example manufacturer', 'application_number': 42,
        'licence_num_issued': '123', 'device_class': 'Class IV',
        'type_application': 'New device licence application',
        'date_filed': '2024-01-01', 'date_decision': '2024-02-01', **changes,
    }


class DetailClient:
    def __init__(self, rows, payloads):
        self.rows = rows
        self.payloads = payloads
        self.calls = []

    def fetch(self):
        return deepcopy(self.rows)

    def fetch_detail(self, link_id):
        self.calls.append(link_id)
        value = self.payloads[link_id]
        if isinstance(value, DetailResult):
            return deepcopy(value)
        return DetailResult(link_id, deepcopy(value), datetime.now(timezone.utc))


class DetailNormalizationTests(unittest.TestCase):
    def test_microsoft_dates_keep_source_calendar_date(self):
        self.assertEqual(parse_source_date('/Date(1608094800000-0500)/'), date(2020, 12, 16))
        self.assertEqual(parse_source_date('/Date(0-0500)/'), date(1969, 12, 31))
        self.assertEqual(parse_source_date('/Date(0+0530)/'), date(1970, 1, 1))
        self.assertEqual(parse_source_date('/Date(-86400000)/'), date(1969, 12, 31))
        for bad in ('/Date(0+2460)/', '/Date(0-9999)/', '/Date(foo)/', '/Date(0)/garbage'):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                parse_source_date(bad)

    def test_detail_identity_validates_all_identifiers(self):
        bulk = device(control_number='00042')
        self.assertEqual(validate_detail(bulk, detail_payload(drug_name='EXAMPLE-DEVICE')), {})
        for changes, expected in (
            ({'link_id': 'RDS_OTHER'}, 'link_id'),
            ({'manufacturer': 'Different company'}, 'manufacturer'),
            ({'drug_name': None}, 'drug_name'),
            ({'application_number': 43}, 'control_number'),
            ({'application_number': None}, 'control_number'),
            ({'licence_num_issued': '124'}, 'licence_num'),
            ({'date_decision': '2024-02-02'}, 'date_decision'),
            ({'is_md': False}, 'is_md'),
        ):
            with self.subTest(changes=changes):
                self.assertIn(expected, validate_detail(bulk, detail_payload(**changes)))
        self.assertEqual(validate_detail(bulk, []), {'response': 'expected_object'})

    def test_enrichment_preserves_raw_and_outcome(self):
        bulk = device(licence_num=None, date_filed=None, device_class=None, control_number='42')
        before = deepcopy(bulk)
        detail = detail_payload(decision='Approved; long HTML explanation')
        normalized, issues = normalize_with_detail(bulk, DetailResult('RDS_TEST', detail, datetime.now(timezone.utc)))
        self.assertEqual(bulk, before)
        self.assertFalse(issues)
        self.assertEqual(normalized['detail_status'], 'accepted')
        self.assertEqual(normalized['licence_no'], 123)
        self.assertEqual(normalized['device_class'], 4)
        self.assertEqual(normalized['date_filed'], date(2024, 1, 1))
        self.assertEqual(normalized['decision'], 'Approved')
        self.assertEqual(normalized['field_sources']['licence_num'], 'rds_detail')

    def test_mismatch_does_not_fill_missing_fields(self):
        bulk = device(licence_num=None, date_filed=None)
        result = DetailResult('RDS_TEST', detail_payload(manufacturer='Wrong'), datetime.now(timezone.utc))
        normalized, issues = normalize_with_detail(bulk, result)
        self.assertIn('manufacturer', issues)
        self.assertEqual(normalized['detail_status'], 'needs_review')
        self.assertIsNone(normalized['licence_no'])
        self.assertIsNone(normalized['date_filed'])

    def test_french_class_label_in_english_response_is_explicitly_supported(self):
        result = DetailResult('RDS_TEST', detail_payload(device_class='Classe III'), datetime.now(timezone.utc))
        normalized, _ = normalize_with_detail(device(), result)
        self.assertEqual(normalized['device_class'], 3)
        self.assertNotIn('device_class', normalized['validation_issues'])

    def test_multi_licence_field_is_not_guessed_and_narrative_is_ignored(self):
        bulk = device(licence_num=None)
        for issued in ('123, 456', '123 / 456'):
            result = DetailResult('RDS_TEST', detail_payload(licence_num_issued=issued), datetime.now(timezone.utc))
            normalized, _ = normalize_with_detail(bulk, result)
            self.assertIsNone(normalized['licence_no'])
            self.assertIn('licence_num', normalized['validation_issues'])
        result = DetailResult('RDS_TEST', detail_payload(what_app_for='Comparator MDL#999'), datetime.now(timezone.utc))
        self.assertEqual(normalize_with_detail(bulk, result)[0]['licence_no'], 123)

    def test_detail_http_request_and_failed_response_evidence(self):
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = detail_payload()
        client = RDSClient(session=session, detail_delay=0)
        result = client.fetch_detail('RDS_TEST')
        self.assertEqual(result.fetch_status, 'fetched')
        session.get.assert_called_once_with(
            DETAIL_URL, params={'linkID': 'RDS_TEST', 'pType': 'rdsmd', 'lang': 'en'}, timeout=(15, 45)
        )
        session.get.return_value.status_code = 503
        session.get.return_value.raise_for_status.side_effect = requests.HTTPError()
        result = client.fetch_detail('RDS_TEST')
        self.assertEqual(result.fetch_status, 'unavailable')
        self.assertEqual(result.http_status, 503)
        self.assertEqual(result.payload['link_id'], 'RDS_TEST')
        session.get.return_value.raise_for_status.side_effect = None
        session.get.return_value.json.side_effect = ValueError()
        session.get.return_value.text = '<html>unavailable</html>'
        result = client.fetch_detail('RDS_TEST')
        self.assertEqual(result.payload, {'response_text': '<html>unavailable</html>'})
        self.assertEqual(result.fetch_status, 'unavailable')


@unittest.skipUnless(os.environ.get('TEST_DATABASE_URL'), 'Requires disposable PostgreSQL')
class DetailPostgreSQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(os.environ['TEST_DATABASE_URL'])
        if not (cls.engine.url.database or '').startswith('thesis_rds_test_'):
            raise RuntimeError('Isolated test database required')
        with cls.engine.begin() as c:
            # The older suite also uses this database; the real MDALL shape has
            # these three tables, while the older tests need only licences.
            c.execute(text('CREATE TABLE IF NOT EXISTS public.mdall_companies (company_id INTEGER PRIMARY KEY, company_name TEXT)'))
            c.execute(text('CREATE TABLE IF NOT EXISTS public.mdall_licences (original_licence_no INTEGER PRIMARY KEY, licence_name TEXT, licence_status TEXT, appl_risk_class INTEGER, first_licence_status_dt DATE)'))
            c.execute(text('ALTER TABLE public.mdall_licences ADD COLUMN IF NOT EXISTS company_id INTEGER'))
            c.execute(text('CREATE TABLE IF NOT EXISTS public.mdall_devices (device_id INTEGER PRIMARY KEY, original_licence_no INTEGER, trade_name TEXT)'))
            migrate(c)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        with self.engine.begin() as c:
            c.execute(text('TRUNCATE core.ingestion_runs CASCADE'))
            c.execute(text('TRUNCATE public.mdall_licences, public.mdall_companies, public.mdall_devices'))
            c.execute(text("INSERT INTO public.mdall_companies VALUES (1, 'Example manufacturer')"))
            c.execute(text("INSERT INTO public.mdall_licences (original_licence_no, licence_name, company_id, appl_risk_class) VALUES (123, 'Example device', 1, 4)"))
            c.execute(text("INSERT INTO public.mdall_devices VALUES (1001, 123, 'Example device')"))

    def scalar(self, sql):
        with self.engine.connect() as c:
            return c.scalar(text(sql))

    def ingest(self, rows=None, payloads=None, **kwargs):
        rows = rows if rows is not None else [device(licence_num=None, date_filed=None, control_number='42')]
        client = DetailClient(rows, payloads if payloads is not None else {'RDS_TEST': detail_payload()})
        result = sync(self.engine, client, **kwargs)
        return result, client

    def test_detail_enrichment_bridge_and_provenance(self):
        result, _ = self.ingest()
        report = build_report(self.engine)
        self.assertEqual(result['detail_status'], {'accepted': 1})
        self.assertEqual(report['coverage']['matched_decisions'], 1)
        self.assertEqual(report['coverage']['decisions_with_elapsed_time'], 1)
        self.assertEqual(self.scalar("SELECT evidence_field FROM core.rds_decision_licences"), 'licence_num_issued')
        self.assertEqual(self.scalar('SELECT count(*) FROM raw.rds_detail_records'), 1)
        self.assertIn('pType=rdsmd', self.scalar('SELECT detail_source_url FROM analytics.rds_regulatory_timelines'))
        self.assertEqual(self.scalar('SELECT rds_decision_count FROM analytics.rds_licence_overview WHERE original_licence_no = 123'), 1)

    def test_cache_reuses_payload_and_retains_original_fetch_time(self):
        self.ingest()
        fetched = self.scalar('SELECT fetched_at FROM raw.rds_detail_observations')
        result, client = self.ingest()
        self.assertEqual(client.calls, [])
        self.assertEqual(result['detail_cache_reuses'], 1)
        self.assertEqual(result['unchanged_records'], 1)
        self.assertEqual(self.scalar('SELECT count(*) FROM raw.rds_detail_records'), 1)
        self.assertEqual(self.scalar('SELECT count(*) FROM raw.rds_detail_observations'), 2)
        self.assertEqual(self.scalar('SELECT detail_fetched_at FROM analytics.rds_regulatory_timelines'), fetched)

    def test_changed_bulk_requires_fresh_detail_and_mismatch_removes_old_link(self):
        self.ingest()
        rows = [device(licence_num=None, date_filed=None, control_number='43')]
        result, client = self.ingest(rows)
        self.assertEqual(client.calls, ['RDS_TEST'])
        self.assertEqual(result['detail_status'], {'needs_review': 1})
        self.assertEqual(self.scalar('SELECT count(*) FROM core.rds_decision_licences'), 0)
        self.assertEqual(self.scalar('SELECT match_status FROM analytics.rds_regulatory_timelines'), 'detail_identity_mismatch')
        self.assertIsNone(self.scalar('SELECT regulatory_elapsed_days FROM analytics.rds_regulatory_timelines'))
        self.assertEqual(self.scalar('SELECT count(*) FROM analytics.rds_review_queue'), 1)

    def test_raw_checkpoint_survives_failed_transform_and_is_reused(self):
        with patch('pipelines.rds.sync.ingest_records', side_effect=RuntimeError('fail')):
            with self.assertRaises(RuntimeError):
                self.ingest()
        self.assertEqual(self.scalar('SELECT count(*) FROM core.rds_decisions'), 0)
        self.assertEqual(self.scalar('SELECT count(*) FROM raw.rds_detail_observations'), 1)
        _, client = self.ingest()
        self.assertEqual(client.calls, [])
        self.assertEqual(self.scalar('SELECT count(*) FROM core.rds_decisions'), 1)

    def test_all_detail_failures_preserve_previous_success(self):
        self.ingest()
        bad = DetailResult('RDS_TEST', {'error': 'unavailable'}, datetime.now(timezone.utc), 'unavailable', 'HTTPError', 503)
        with self.assertRaisesRegex(RuntimeError, 'All detail'):
            self.ingest(payloads={'RDS_TEST': bad}, cache_hours=0)
        self.assertEqual(self.scalar('SELECT count(*) FROM core.rds_decision_licences'), 1)
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_detail_observations WHERE fetch_status = 'unavailable'"), 1)
        self.assertEqual(build_report(self.engine)['coverage']['matched_decisions'], 1)

    def test_conflicting_bulk_ids_are_not_fetched_or_repaired_arbitrarily(self):
        rows = [device(), device(manufacturer='Other')]
        _, client = self.ingest(rows, {})
        self.assertEqual(client.calls, [])
        self.assertEqual(self.scalar('SELECT count(*) FROM core.rds_decisions'), 0)
        self.assertEqual(self.scalar('SELECT variant_count FROM analytics.rds_source_conflicts'), 2)

    def test_candidates_are_only_for_unresolved_and_review_survives_rerun(self):
        payloads = {'RDS_TEST': detail_payload(licence_num_issued=None)}
        self.ingest(payloads=payloads)
        self.assertEqual(self.scalar('SELECT count(*) FROM core.rds_decision_licences'), 0)
        self.assertEqual(self.scalar('SELECT count(*) FROM analytics.rds_link_candidates'), 1)
        with self.engine.begin() as c:
            c.execute(text("UPDATE core.rds_match_candidates SET review_status = 'rejected', review_note = 'Different device', reviewed_at = now()"))
        self.ingest(payloads=payloads)
        self.assertEqual(self.scalar('SELECT review_status FROM analytics.rds_link_candidates'), 'rejected')
        self.assertEqual(build_report(self.engine)['coverage']['matched_decisions'], 0)
        self.ingest(cache_hours=0)
        self.assertEqual(self.scalar('SELECT count(*) FROM analytics.rds_link_candidates'), 0)
        self.assertEqual(self.scalar('SELECT review_note FROM core.rds_match_candidates'), 'Different device')

    def test_unknown_licence_keeps_explicit_reference(self):
        self.ingest(payloads={'RDS_TEST': detail_payload(licence_num_issued='999')})
        self.assertEqual(self.scalar('SELECT licence_no FROM core.rds_decision_licences'), 999)
        self.assertEqual(self.scalar('SELECT match_status FROM analytics.rds_regulatory_timelines'), 'licence_not_in_mdall')
        self.assertFalse(self.scalar('SELECT licence_present_in_mdall FROM analytics.rds_licence_history'))

    def test_detail_changes_and_reversions_preserve_versions(self):
        self.ingest()
        first_seen = self.scalar('SELECT first_seen_at FROM core.rds_decisions')
        self.ingest(payloads={'RDS_TEST': detail_payload(licence_num_issued='999')}, cache_hours=0)
        self.ingest(cache_hours=0)
        self.assertEqual(self.scalar('SELECT count(*) FROM raw.rds_detail_records'), 2)
        self.assertEqual(self.scalar('SELECT count(*) FROM raw.rds_detail_observations'), 3)
        self.assertEqual(self.scalar('SELECT licence_no FROM core.rds_decision_licences'), 123)
        self.assertEqual(self.scalar('SELECT first_seen_at FROM core.rds_decisions'), first_seen)

    def test_partial_detail_failure_does_not_create_stale_link(self):
        rows = [device(licence_num=None), device('RDS_OTHER', licence_num=None)]
        bad = DetailResult('RDS_OTHER', None, datetime.now(timezone.utc), 'unavailable', 'ConnectionError', None)
        self.ingest(rows, {'RDS_TEST': detail_payload(), 'RDS_OTHER': bad})
        self.assertEqual(build_report(self.engine)['coverage']['matched_decisions'], 1)
        self.assertEqual(self.scalar("SELECT detail_status FROM core.rds_decisions WHERE link_id = 'RDS_OTHER'"), 'unavailable')
        self.assertEqual(self.scalar("SELECT count(*) FROM core.rds_decision_licences WHERE link_id = 'RDS_OTHER'"), 0)

    def test_empty_detail_contract_fails_without_replacing_decisions(self):
        self.ingest()
        with self.assertRaisesRegex(RuntimeError, 'contract changed'):
            self.ingest(payloads={'RDS_TEST': {}}, cache_hours=0)
        report = build_report(self.engine)
        self.assertEqual(report['latest_attempt']['status'], 'failed')
        self.assertEqual(report['coverage']['matched_decisions'], 1)

    def test_expired_detail_cache_is_refetched(self):
        self.ingest()
        with self.engine.begin() as c:
            c.execute(text("UPDATE raw.rds_detail_observations SET fetched_at = now() - interval '25 hours'"))
        _, client = self.ingest()
        self.assertEqual(client.calls, ['RDS_TEST'])

    def test_research_query_pack_runs_against_the_schema(self):
        self.ingest()
        source = Path(__file__).resolve().parents[1] / 'research/queries/rds_mdall.sql'
        with self.engine.connect() as c, c.begin():
            c.execute(text('SET TRANSACTION READ ONLY'))
            for statement in source.read_text().split(';'):
                if statement.strip():
                    c.execute(text(statement)).fetchall()


if __name__ == '__main__':
    unittest.main()
