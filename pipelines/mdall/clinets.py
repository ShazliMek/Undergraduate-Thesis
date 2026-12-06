
import requests

from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


BASE_URL = "https://health-products.canada.ca/api/medical-devices"


class MDALLClient:

    def __init__(self):
        self.session = requests.Session()

        retry = Retry(
            total=3,
            backoff_factor=2,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"]
        )

        adapter = HTTPAdapter(max_retries=retry)

        self.session.mount("https://", adapter)

        self.session.headers.update({
            "Accept": "application/json"
        })

    def fetch(self, endpoint, **filters):
        url = f"{BASE_URL}/{endpoint}/"

        params = {
            "type": "json",
            **filters
        }

        response = self.session.get(
            url,
            params=params,
            timeout=(15, 180)
        )

        response.raise_for_status()

        data = response.json()

        # The documented API returns objects or lists.
        if isinstance(data, list):
            records = data

        elif isinstance(data, dict):
            if "result" in data:
                records = data["result"]
            else:
                records = data

            if isinstance(records, dict):
                records = [records]

        else:
            raise ValueError("Unexpected API response")

        if not isinstance(records, list):
            raise ValueError("Expected a list of records")

        if not all(isinstance(r, dict) for r in records):
            raise ValueError("Invalid record format")

        print(f"{endpoint}: fetched {len(records)} records")

        return records

    def get_licences(self, state="active"):
        return self.fetch("licence", state=state)

    def get_devices(self, state="active"):
        return self.fetch("device", state=state)

    def get_companies(self):
        return self.fetch("company")

    def get_device_identifiers(self, state="active"):
        return self.fetch("deviceidentifier", state=state)
