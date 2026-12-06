from copy import deepcopy
from datetime import date, datetime, timezone
import os
import unittest
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, text

from pipelines.rds.client import BASE_URL, RDSClient, extract_records
from pipelines.rds.normalize import (
    group_records, medical_device_flag, normalize_record, parse_licence,
    parse_source_date, parse_source_timestamp, record_hash,
)
from pipelines.rds.report import build_report
from pipelines.rds.sync import LOCK_ID, migrate, sync


def device(link_id="RDS_TEST", **changes):
    return {
        "link_id": link_id, "is_md": True, "drug_name": "Example device",
        "manufacturer": "Example manufacturer", "licence_num": "000123",
        "device_class": "IV", "date_filed": "2024-01-01",
        "date_decision": "2024-02-01", "decision": "Approved",
        "modified_date": "2024-02-02T12:30:00Z", **changes,
    }


class StaticClient:
    def __init__(self, records):
        self.records = records

    def fetch(self):
        return deepcopy(self.records)


class NormalizationTests(unittest.TestCase):
    def test_response_shapes(self):
        row = device()
        for payload in (row, [row], {"result": row}, {"result": [row]}):
            self.assertEqual(extract_records(payload), [row])
        for bad in (None, "error", [], {}, {"result": []}, [None], [{"link_id": None}]):
            with self.subTest(payload=bad), self.assertRaises(ValueError):
                extract_records(bad)

    def test_client_request_and_http_error(self):
        session = Mock()
        session.get.return_value.json.return_value = {"result": [device()]}
        client = RDSClient(session=session)
        self.assertEqual(client.fetch(), [device()])
        session.get.assert_called_once_with(
            BASE_URL, params={"lang": "en", "type": "json"}, timeout=(15, 180)
        )
        session.get.return_value.raise_for_status.side_effect = RuntimeError("HTTP error")
        with self.assertRaises(RuntimeError):
            client.fetch()
        client.close()
        session.close.assert_called_once()

    def test_medical_device_flag_is_explicit(self):
        for value in (True, 1, "True", " 1 ", "yes"):
            self.assertIs(medical_device_flag(value), True)
        for value in (False, 0, "False", "0", "no"):
            self.assertIs(medical_device_flag(value), False)
        for value in (None, "", "unknown", 2, 1.0):
            self.assertIsNone(medical_device_flag(value))

    def test_licence_numbers_do_not_guess(self):
        self.assertEqual(parse_licence(" 000123 "), 123)
        self.assertEqual(parse_licence(123), 123)
        self.assertIsNone(parse_licence(None))
        self.assertIsNone(parse_licence(" "))
        for bad in ("123,456", "Licence 123", "123 / 456", 123.0, True, "-1", "0", "2147483648"):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                parse_licence(bad)

    def test_dates_are_validated_and_missing_stays_unknown(self):
        self.assertEqual(parse_source_date("2024-02-29"), date(2024, 2, 29))
        self.assertEqual(parse_source_date("2024-02-29T23:00:00Z"), date(2024, 2, 29))
        self.assertIsNone(parse_source_date(""))
        for bad in ("2023-02-29", "2024-01", "2024-01-01garbage", "0000-00-00", "2024-02-29T99:00:00"):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                parse_source_date(bad)
        self.assertIsNone(parse_source_timestamp("2024-02-01"))
        self.assertIsNone(parse_source_timestamp("2024-02-01T12:00:00"))
        self.assertEqual(
            parse_source_timestamp("2024-02-01T12:00:00-05:00"),
            datetime(2024, 2, 1, 17, tzinfo=timezone.utc),
        )

    def test_normalization_preserves_raw_and_flags_bad_values(self):
        original = device(licence_num="123,456", date_filed="not a date", device_class="V")
        before = deepcopy(original)
        normalized = normalize_record(original)
        self.assertEqual(original, before)
        self.assertIsNone(normalized["licence_no"])
        self.assertEqual(normalized["licence_num"], "123,456")
        self.assertIsNone(normalized["date_filed"])
        self.assertEqual(set(normalized["validation_issues"]), {"licence_num", "date_filed", "device_class"})
        reversed_dates = normalize_record(device(date_filed="2024-03-01"))
        self.assertEqual(reversed_dates["validation_issues"]["date_order"], "decision_precedes_filing")

    def test_hash_and_duplicate_conflicts(self):
        original = device()
        reordered = dict(reversed(list(original.items())))
        self.assertEqual(record_hash(original), record_hash(reordered))
        changed = device(manufacturer="Different manufacturer")
        self.assertNotEqual(record_hash(original), record_hash(changed))
        unique, conflicts, duplicates = group_records([original, reordered, changed, device("RDS_OTHER")])
        self.assertEqual([r["link_id"] for r in unique], ["RDS_OTHER"])
        self.assertEqual(conflicts, ["RDS_TEST"])
        self.assertEqual(duplicates, 1)


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "Set TEST_DATABASE_URL to a disposable thesis_rds_test_* database")
class PostgreSQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(os.environ["TEST_DATABASE_URL"])
        if not (cls.engine.url.database or "").startswith("thesis_rds_test_"):
            raise RuntimeError("Database tests require an isolated database named thesis_rds_test_*")
        with cls.engine.begin() as connection:
            connection.execute(text("""
                CREATE TABLE public.mdall_licences (
                    original_licence_no INTEGER PRIMARY KEY,
                    licence_name TEXT, licence_status TEXT, appl_risk_class INTEGER,
                    first_licence_status_dt DATE
                )
            """))
            migrate(connection)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        with self.engine.begin() as connection:
            connection.execute(text("TRUNCATE core.ingestion_runs CASCADE"))
            connection.execute(text("TRUNCATE public.mdall_licences"))
            connection.execute(text("""
                INSERT INTO public.mdall_licences VALUES
                (123, 'Example licence', 'A', 4, '2023-12-01')
            """))

    def run_sync(self, rows):
        return sync(self.engine, StaticClient(rows), enrich_details=False)

    def scalar(self, sql):
        with self.engine.connect() as connection:
            return connection.scalar(text(sql))

    def timeline(self, link_id="RDS_TEST"):
        with self.engine.connect() as connection:
            return dict(connection.execute(text("""
                SELECT * FROM analytics.rds_regulatory_timelines WHERE link_id = :id
            """), {"id": link_id}).mappings().one())

    def test_migration_is_repeatable(self):
        with self.engine.begin() as connection:
            migrate(connection)
            migrate(connection)

    def test_exact_match_and_elapsed_time_are_per_decision(self):
        result = self.run_sync([
            device(), device("RDS_AMENDMENT", application_type="Amendment"),
            device("RDS_DRUG", is_md=False),
        ])
        self.assertEqual(result["normalized_device_records"], 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_records"), 3)
        self.assertEqual(self.scalar("SELECT count(*) FROM core.rds_decisions"), 2)
        timeline = self.timeline()
        self.assertEqual(timeline["matched_licence_no"], 123)
        self.assertEqual(timeline["matching_method"], "exact_licence_number")
        self.assertEqual(timeline["regulatory_elapsed_days"], 31)
        self.assertEqual(timeline["mdall_first_licence_date"], date(2023, 12, 1))
        report = build_report(self.engine)
        self.assertEqual(report["coverage"]["matched_decisions"], 2)
        self.assertEqual(report["coverage"]["matched_mdall_licences"], 1)
        self.assertEqual(report["coverage"]["decisions_with_elapsed_time"], 2)
        self.assertEqual(len(report["regulatory_metrics"]), 2)

    def test_rerun_change_and_reversion_preserve_history(self):
        first = self.run_sync([device()])
        first_seen = self.timeline()["first_seen_at"]
        second = self.run_sync([device()])
        self.assertEqual(second["unchanged_records"], 1)
        self.assertEqual(second["new_raw_versions"], 0)
        changed = self.run_sync([device(manufacturer="Updated")])
        reverted = self.run_sync([device()])
        self.assertEqual(changed["changed_records"], 1)
        self.assertEqual(reverted["changed_records"], 1)
        self.assertEqual(reverted["new_raw_versions"], 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_records"), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_observations"), 4)
        self.assertEqual(self.timeline()["first_seen_at"], first_seen)
        self.assertNotEqual(first["run_id"], second["run_id"])

    def test_identical_duplicates_are_observed_but_not_counted_twice(self):
        result = self.run_sync([device(), device()])
        self.assertEqual(result["identical_duplicate_rows"], 1)
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_records"), 1)
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_observations"), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM core.rds_decisions"), 1)

    def test_conflicting_ids_are_quarantined_and_recover(self):
        result = self.run_sync([device(), device(manufacturer="Other")])
        self.assertEqual(result["conflicting_source_ids"], ["RDS_TEST"])
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_records"), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM core.rds_decisions"), 0)
        self.run_sync([device()])
        self.run_sync([device(), device(manufacturer="Other")])
        self.assertEqual(self.timeline()["match_status"], "conflicting_source_id")
        self.assertIsNone(self.timeline()["regulatory_elapsed_days"])
        self.assertEqual(build_report(self.engine)["regulatory_metrics"], [])
        self.run_sync([device()])
        self.assertEqual(self.timeline()["match_status"], "matched_exact_licence")

    def test_absent_record_is_retained_and_not_cancelled(self):
        self.run_sync([device(), device("RDS_OTHER")])
        result = self.run_sync([device("RDS_OTHER")])
        timeline = self.timeline()
        self.assertEqual(result["previous_records_not_observed"], 1)
        self.assertFalse(timeline["observed_in_latest_run"])
        self.assertEqual(timeline["decision"], "Approved")
        report = build_report(self.engine)
        self.assertEqual(report["coverage"]["not_observed_in_latest_run"], 1)
        self.assertEqual(report["coverage"]["matched_decisions"], 1)

    def test_missing_invalid_and_reversed_dates_stay_null(self):
        self.run_sync([
            device(date_filed=None, licence_num=None),
            device("RDS_INVALID", date_filed="not a date", licence_num="123,456"),
            device("RDS_REVERSED", date_filed="2024-03-01"),
            device("RDS_SAME_DAY", date_filed="2024-02-01"),
            device("RDS_NEGATIVE", decision="Rejected", date_filed="2024-01-01"),
        ])
        missing = self.timeline()
        self.assertEqual(missing["match_status"], "missing_licence_number")
        self.assertEqual(missing["timeline_status"], "missing_filing_date")
        self.assertIsNone(missing["regulatory_elapsed_days"])
        invalid = self.timeline("RDS_INVALID")
        self.assertEqual(invalid["match_status"], "invalid_licence_number")
        self.assertEqual(invalid["timeline_status"], "invalid_source_date")
        self.assertIsNone(invalid["regulatory_elapsed_days"])
        self.assertEqual(self.timeline("RDS_REVERSED")["timeline_status"], "decision_precedes_filing")
        self.assertIsNone(self.timeline("RDS_REVERSED")["regulatory_elapsed_days"])
        self.assertEqual(self.timeline("RDS_SAME_DAY")["regulatory_elapsed_days"], 0)
        self.assertEqual(self.timeline("RDS_NEGATIVE")["decision"], "Rejected")
        self.assertEqual(build_report(self.engine)["coverage"]["decisions_with_elapsed_time"], 2)

    def test_unmatched_licence_is_retained_and_can_match_after_mdall_update(self):
        self.run_sync([device(licence_num="999")])
        self.assertEqual(self.timeline()["match_status"], "licence_not_in_mdall")
        with self.engine.begin() as connection:
            connection.execute(text("INSERT INTO public.mdall_licences (original_licence_no) VALUES (999)"))
        self.assertEqual(self.timeline()["match_status"], "matched_exact_licence")

    def test_source_type_change_does_not_leave_usable_stale_device(self):
        self.run_sync([device()])
        self.run_sync([device(is_md=False)])
        self.assertEqual(self.timeline()["data_quality_status"], "source_type_changed")
        self.assertEqual(build_report(self.engine)["coverage"]["usable_device_decisions"], 0)
        self.run_sync([device(is_md="unknown")])
        self.assertEqual(self.timeline()["match_status"], "source_type_changed")

    def test_failed_fetch_does_not_change_latest_success(self):
        first = self.run_sync([device()])
        client = Mock()
        client.fetch.side_effect = RuntimeError("Fetch failed")
        with self.assertRaises(RuntimeError):
            sync(self.engine, client)
        self.assertEqual(self.scalar("SELECT count(*) FROM core.ingestion_runs WHERE status = 'failed'"), 1)
        self.assertEqual(str(build_report(self.engine)["latest_successful_run"]["run_id"]), first["run_id"])

    def test_failed_transaction_rolls_back_raw_and_core(self):
        self.run_sync([device()])
        with patch("pipelines.rds.sync.normalize_record", side_effect=RuntimeError("Transformation failed")):
            with self.assertRaises(RuntimeError):
                self.run_sync([device(manufacturer="Updated")])
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_records"), 1)
        self.assertEqual(self.scalar("SELECT count(*) FROM raw.rds_observations"), 1)
        self.assertEqual(self.timeline()["manufacturer"], "Example manufacturer")
        self.assertEqual(self.scalar("SELECT count(*) FROM core.ingestion_runs WHERE status = 'failed'"), 1)

    def test_empty_feed_does_not_hide_previous_records(self):
        self.run_sync([device()])
        with self.assertRaises(ValueError):
            self.run_sync([])
        self.assertTrue(self.timeline()["observed_in_latest_run"])

    def test_concurrent_run_is_rejected(self):
        with self.engine.connect() as connection:
            connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": LOCK_ID})
            connection.commit()
            try:
                with self.assertRaisesRegex(RuntimeError, "already running"):
                    self.run_sync([device()])
                self.assertEqual(self.scalar("SELECT count(*) FROM core.ingestion_runs"), 0)
            finally:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_ID})
                connection.commit()


if __name__ == "__main__":
    unittest.main()
