
from datetime import date

from sqlalchemy.dialects.postgresql import insert

from .client import MDALLClient
from .database import Base, engine, SessionLocal
from .models import Company, Licence, Device


def parse_date(value):
    if not value:
        return None
    return date.fromisoformat(value[:10])


def upsert_records(session, model, records, primary_key):
    if not records:
        return

    table = model.__table__
    valid_columns = {col.name for col in table.columns}

    for start in range(0, len(records), 500):
        batch = records[start:start + 500]

        cleaned = [
            {k: v for k, v in record.items()
             if k in valid_columns}
            for record in batch
        ]

        # Use individual upserts so optional API fields
        # do not need to be identical across records.
        for record in cleaned:
            if record.get(primary_key) is None:
                raise ValueError(
                    f"Missing primary key: {primary_key}"
                )

            stmt = insert(model).values(**record)

            updates = {
                key: stmt.excluded[key]
                for key in record
                if key != primary_key
            }

            stmt = stmt.on_conflict_do_update(
                index_elements=[primary_key],
                set_=updates
            )

            session.execute(stmt)

        session.commit()

    print(f"Saved {len(records)} records to {table.name}")


def sync():
    client = MDALLClient()

    Base.metadata.create_all(engine)

    # Fetch both active and archived records.
    companies = client.get_companies()

    licences = (
        client.get_licences("active")
        + client.get_licences("archived")
    )

    devices = (
        client.get_devices("active")
        + client.get_devices("archived")
    )

    # Convert documented date fields.
    for record in licences:
        for field in (
            "first_licence_status_dt",
            "last_refresh_dt",
            "end_date"
        ):
            if field in record:
                record[field] = parse_date(record[field])

    for record in devices:
        for field in ("first_licence_dt", "end_date"):
            if field in record:
                record[field] = parse_date(record[field])

    with SessionLocal() as session:

        # Order matters because of foreign keys.
        upsert_records(
            session, Company, companies, "company_id"
        )

        upsert_records(
            session, Licence, licences,
            "original_licence_no"
        )

        upsert_records(
            session, Device, devices, "device_id"
        )

    print("MDALL synchronization complete!")


if __name__ == "__main__":
    sync()
