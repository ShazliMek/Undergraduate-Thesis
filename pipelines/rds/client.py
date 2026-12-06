"""Fetch the complete English RDS feed; filtering happens after raw storage."""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from dataclasses import dataclass
from datetime import datetime, timezone
import threading
import time
from urllib.parse import urlencode


BASE_URL = "https://health-products.canada.ca/api/summary-report/api/regulatorydecision/"
SOURCE_URL = f"{BASE_URL}?lang=en&type=json"
DETAIL_URL = "https://health-products.canada.ca/api/dhpr/controller/dhprController.ashx"


def detail_url(link_id):
    return f"{DETAIL_URL}?{urlencode({'linkID': link_id, 'pType': 'rdsmd', 'lang': 'en'})}"


@dataclass
class DetailResult:
    link_id: str
    payload: object
    fetched_at: datetime
    fetch_status: str = "fetched"
    error_type: str | None = None
    http_status: int | None = 200
    cached: bool = False

    @property
    def source_url(self):
        return detail_url(self.link_id)

def extract_records(payload):
    if isinstance(payload, dict) and "result" in payload:
        payload = payload["result"]
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list) or not all(isinstance(r, dict) for r in payload):
        raise ValueError("RDS response must contain objects or a list of objects")
    if not payload or any(not isinstance(r.get("link_id"), str) or not r["link_id"].strip() for r in payload):
        raise ValueError("Empty or malformed RDS feed: every record needs a link_id")
    return payload


class RDSClient:
    def __init__(self, session=None, detail_delay=0.1):
        self.session = session or requests.Session()
        self._provided_session = session
        self._local = threading.local()
        self._sessions = []
        self._lock = threading.Lock()
        self._next_request = 0.0
        self.detail_delay = detail_delay
        self._configure(self.session)

    @staticmethod
    def _configure(session):
        retry = Retry(
            total=3,
            backoff_factor=2,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"],
        )
        session.mount("https://", HTTPAdapter(max_retries=retry))
        session.headers.update({"Accept": "application/json"})

    def fetch(self):
        response = self.session.get(
            BASE_URL, params={"lang": "en", "type": "json"}, timeout=(15, 180)
        )
        response.raise_for_status()
        return extract_records(response.json())

    def fetch_detail(self, link_id):
        # Each worker owns its HTTP session; only the rate limiter is shared.
        if self._provided_session is not None:
            session = self._provided_session
        else:
            if not hasattr(self._local, "session"):
                self._local.session = requests.Session()
                self._configure(self._local.session)
                with self._lock:
                    self._sessions.append(self._local.session)
            session = self._local.session
        with self._lock:
            scheduled = max(time.monotonic(), self._next_request)
            self._next_request = scheduled + self.detail_delay
        time.sleep(max(0, scheduled - time.monotonic()))
        response = None
        payload = None
        try:
            response = session.get(
                DETAIL_URL, params={"linkID": link_id, "pType": "rdsmd", "lang": "en"},
                timeout=(15, 45),
            )
            try:
                payload = response.json()
            except ValueError:
                # Preserve non-JSON source responses too, without using them as data.
                payload = {"response_text": response.text}
                response.raise_for_status()
                raise ValueError("Detail response was not JSON")
            response.raise_for_status()
            return DetailResult(link_id, payload, datetime.now(timezone.utc), http_status=response.status_code)
        except (requests.RequestException, ValueError) as exc:
            return DetailResult(
                link_id, payload, datetime.now(timezone.utc), "unavailable",
                type(exc).__name__, response.status_code if response is not None else None,
            )

    def close(self):
        self.session.close()
        for session in self._sessions:
            session.close()
