"""HTTP-level research API tests using only the disposable PostgreSQL cluster."""
import csv
from io import StringIO
import os
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

try:
    from fastapi.testclient import TestClient
    from server.app.app import app
except ImportError:
    TestClient = None

from pipelines.rds.sync import migrate, sync
from test_rds import device
from test_rds_details import DetailClient, detail_payload


@unittest.skipUnless(TestClient, "Install the API dependencies with uv sync --all-packages")
class APIValidationTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health_and_removed_media_routes(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        for method, path in (("get", "/feed"), ("post", "/upload"), ("delete", "/delete/example")):
            self.assertEqual(getattr(self.client, method)(path).status_code, 404)

    def test_invalid_filters_are_rejected_before_connecting(self):
        with patch("server.app.db.get_engine", side_effect=AssertionError("Must not connect")):
            for params in ({"risk_class": 5}, {"page": 0}, {"page_size": 101},
                           {"sort": "arbitrary SQL"}, {"submission": "invalid"},
                           {"start_date": "2025-01-01", "end_date": "2024-01-01"}):
                with self.subTest(params=params):
                    self.assertEqual(self.client.get("/api/dashboard", params=params).status_code, 422)

    def test_configuration_errors_are_actionable(self):
        with patch("server.app.db.get_engine", side_effect=KeyError("DATABASE_URL")):
            response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 503)
        self.assertIn("pipelines/.env", response.json()["detail"])


@unittest.skipUnless(TestClient and os.environ.get("TEST_DATABASE_URL"), "Requires API dependencies and disposable PostgreSQL")
class APIReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine(os.environ["TEST_DATABASE_URL"])
        if not (cls.engine.url.database or "").startswith("thesis_rds_test_"):
            raise RuntimeError("Isolated test database required")
        with cls.engine.begin() as c:
            c.execute(text("CREATE TABLE IF NOT EXISTS public.mdall_companies (company_id INTEGER PRIMARY KEY, company_name TEXT)"))
            c.execute(text("""CREATE TABLE IF NOT EXISTS public.mdall_licences (
                original_licence_no INTEGER PRIMARY KEY, licence_name TEXT,
                licence_status TEXT, appl_risk_class INTEGER, first_licence_status_dt DATE)"""))
            c.execute(text("CREATE TABLE IF NOT EXISTS public.mdall_devices (device_id INTEGER PRIMARY KEY, original_licence_no INTEGER, trade_name TEXT)"))
            migrate(c)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        with self.engine.begin() as c:
            c.execute(text("TRUNCATE core.ingestion_runs CASCADE"))
            c.execute(text("TRUNCATE public.mdall_licences, public.mdall_companies, public.mdall_devices"))
            c.execute(text("INSERT INTO public.mdall_licences (original_licence_no, licence_name, appl_risk_class) VALUES (123, 'Example device', 4)"))
            c.execute(text("INSERT INTO public.mdall_companies VALUES (1, 'Example manufacturer')"))
            c.execute(text("INSERT INTO public.mdall_devices VALUES (1, 123, 'Example device')"))
        self.records = [
            device("RDS_A", control_number="42", type_submission="New licence"),
            device("RDS_B", control_number="42", type_submission="Amendment", date_decision="2024-03-01", drug_name="=Unsafe spreadsheet name"),
            device("RDS_MISSING", control_number="42", licence_num="999", device_class="III"),
            device("RDS_UNTIMED", control_number="42", date_filed=None),
            device("RDS_DIFFERENT_CLASS", control_number="42", device_class="III"),
        ]
        payloads = {
            row["link_id"]: detail_payload(
                row["link_id"], drug_name=row["drug_name"], manufacturer=row["manufacturer"],
                licence_num_issued=row["licence_num"], device_class=row["device_class"],
                date_filed=row["date_filed"], date_decision=row["date_decision"],
                type_application=row.get("type_submission", "Other"),
            ) for row in self.records
        }
        sync(self.engine, DetailClient(self.records, payloads))
        self.engine_patch = patch("server.app.db.get_engine", return_value=self.engine)
        self.engine_patch.start()
        self.addCleanup(self.engine_patch.stop)
        self.client = TestClient(app)

    def test_summary_and_pagination_do_not_multiply_licences(self):
        response = self.client.get("/api/dashboard", params={"page_size": 2, "sort": "oldest"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["summary"]["decisions"], 5)
        self.assertEqual(body["summary"]["matched_decisions"], 4)
        self.assertEqual(body["summary"]["matched_licences"], 1)
        self.assertEqual(body["summary"]["timed_decisions"], 4)
        self.assertEqual(body["summary"]["median_days"], 31)
        self.assertEqual(len(body["items"]), 2)
        self.assertEqual(body["items"][0]["link_id"], "RDS_A")
        next_page = self.client.get("/api/dashboard", params={"page_size": 2, "page": 2, "sort": "oldest"}).json()
        self.assertFalse(set(row["link_id"] for row in body["items"]) & set(row["link_id"] for row in next_page["items"]))

    def test_filters_apply_to_rows_charts_counts_and_export(self):
        for params, expected in (
            ({"quality": "review"}, {"RDS_MISSING"}),
            ({"quality": "class_disagreement"}, {"RDS_DIFFERENT_CLASS"}),
            ({"risk_class": 3}, {"RDS_MISSING", "RDS_DIFFERENT_CLASS"}),
            ({"submission": "amendment"}, {"RDS_B"}),
            ({"start_date": "2024-03-01", "end_date": "2024-03-01"}, {"RDS_B"}),
        ):
            with self.subTest(params=params):
                body = self.client.get("/api/dashboard", params=params).json()
                self.assertEqual({row["link_id"] for row in body["items"]}, expected)
                self.assertEqual(body["summary"]["decisions"], len(expected))
                self.assertEqual(sum(row["decisions"] for row in body["annual"]), len(expected))
                self.assertEqual(sum(row["decisions"] for row in body["classes"]), len(expected))
                exported = list(csv.DictReader(StringIO(self.client.get("/api/export.csv", params=params).text)))
                self.assertEqual({row["link_id"] for row in exported}, expected)

    def test_search_is_literal_and_parameterized_and_empty_median_is_null(self):
        for q in ("' OR 1=1 --", "%", "RDS_"):
            body = self.client.get("/api/dashboard", params={"q": q}).json()
            expected = 5 if q == "RDS_" else 0
            self.assertEqual(body["total"], expected)
            if not expected:
                self.assertIsNone(body["summary"]["median_days"])
        body = self.client.get("/api/dashboard", params={"q": "RDS_UNTIMED"}).json()
        self.assertIsNone(body["summary"]["median_days"])
        self.assertIsNone(body["items"][0]["regulatory_elapsed_days"])

    def test_detail_history_and_csv_formula_escape(self):
        response = self.client.get("/api/decisions/RDS_A")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["history"]), 4)
        self.assertEqual(response.json()["decision"]["detail_status"], "accepted")
        self.assertIn("licence_num", response.json()["decision"]["field_sources"])
        self.assertEqual(self.client.get("/api/decisions/NOT_FOUND").status_code, 404)
        exported = self.client.get("/api/export.csv", params={"q": "RDS_B"})
        self.assertIn("attachment", exported.headers["content-disposition"])
        record = next(csv.DictReader(StringIO(exported.text)))
        self.assertEqual(record["device_name"], "'=Unsafe spreadsheet name")

    def test_database_transactions_reject_writes(self):
        from server.app.db import read_connection
        with self.assertRaises(DBAPIError):
            with read_connection() as c:
                c.execute(text("DELETE FROM core.rds_decisions"))
        self.assertEqual(self.client.get("/api/dashboard").json()["total"], 5)
