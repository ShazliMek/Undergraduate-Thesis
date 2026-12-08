"""Research API. All database transactions are read-only; ingestion stays in pipelines."""
import csv
from datetime import date
from io import StringIO
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .db import read_connection

app = FastAPI(title="Canadian Medical Device Access Tracker", version="1.0.0")


@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    # Do not expose connection strings, SQL, or database credentials.
    return JSONResponse(status_code=503, content={"detail": (
        "The research database is unavailable or its analytics views are missing. "
        "Check DATABASE_URL in pipelines/.env and run the MDALL and RDS pipelines."
    )})


@app.exception_handler(KeyError)
async def configuration_error(request, exc):
    return JSONResponse(status_code=503, content={"detail":
        "Set DATABASE_URL in pipelines/.env to connect the research database."})


def filters(
    q: Annotated[str, Query(max_length=200)] = "",
    risk_class: Annotated[int | None, Query(ge=2, le=4)] = None,
    submission: Literal["all", "new", "amendment", "other"] = "all",
    quality: Literal["all", "matched", "review", "class_disagreement"] = "all",
    start_date: date | None = None,
    end_date: date | None = None,
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "The start date must be on or before the end date.")
    clauses, params = ["observed_in_latest_run"], {}
    if q.strip():
        params["q"] = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        clauses.append("(device_name ILIKE :q OR manufacturer ILIKE :q OR link_id ILIKE :q OR licence_no::text ILIKE :q)")
    if risk_class is not None:
        clauses.append("rds_device_class = :risk_class")
        params["risk_class"] = risk_class
    if submission != "all":
        clauses.append("submission_kind = :submission")
        params["submission"] = submission
    if quality == "matched":
        clauses.append("match_status = 'matched_exact_licence'")
    elif quality == "review":
        clauses.append("(match_status <> 'matched_exact_licence' OR detail_status <> 'accepted' OR validation_issues <> '{}'::jsonb)")
    elif quality == "class_disagreement":
        clauses.append("(match_status = 'matched_exact_licence' AND rds_device_class <> mdall_risk_class)")
    for key, value, operator in (("start_date", start_date, ">="), ("end_date", end_date, "<=")):
        if value:
            clauses.append(f"date_decision {operator} :{key}")
            params[key] = value
    return " AND ".join(clauses), params


Filters = Annotated[tuple, Depends(filters)]


def rows(connection, sql, params=None):
    return [dict(row) for row in connection.execute(text(sql), params or {}).mappings()]


DECISION_COLUMNS = """link_id, device_name, manufacturer, licence_no, matched_licence_no,
    rds_device_class, mdall_risk_class, submission_kind, date_filed, date_decision,
    decision, regulatory_elapsed_days, match_status, timeline_status, detail_status"""


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "medical-device-access-tracker"}


@app.get("/api/dashboard")
def dashboard(
    selected: Filters,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 15,
    sort: Literal["newest", "oldest", "longest", "shortest", "name"] = "newest",
):
    where, params = selected
    ordering = {
        "newest": "date_decision DESC NULLS LAST", "oldest": "date_decision ASC NULLS LAST",
        "longest": "regulatory_elapsed_days DESC NULLS LAST",
        "shortest": "regulatory_elapsed_days ASC NULLS LAST", "name": "device_name ASC NULLS LAST",
    }[sort]
    with read_connection() as c:
        latest = rows(c, """SELECT run_id, started_at, finished_at, summary FROM core.ingestion_runs
            WHERE source_name = 'rds' AND status = 'succeeded'
            ORDER BY finished_at DESC, started_at DESC LIMIT 1""")
        if not latest:
            raise HTTPException(503, "No successful RDS ingestion is available. Run python -m pipelines.rds.sync first.")
        summary = rows(c, f"""SELECT count(*) AS decisions,
            count(*) FILTER (WHERE match_status = 'matched_exact_licence') AS matched_decisions,
            count(DISTINCT matched_licence_no) FILTER (WHERE match_status = 'matched_exact_licence') AS matched_licences,
            count(regulatory_elapsed_days) AS timed_decisions,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY regulatory_elapsed_days) AS median_days,
            count(*) FILTER (WHERE match_status <> 'matched_exact_licence' OR detail_status <> 'accepted'
                OR validation_issues <> '{{}}'::jsonb) AS review_decisions,
            count(*) FILTER (WHERE match_status = 'matched_exact_licence' AND rds_device_class <> mdall_risk_class) AS class_disagreements,
            min(date_decision) AS first_decision, max(date_decision) AS last_decision
            FROM analytics.rds_regulatory_timelines WHERE {where}""", params)[0]
        annual = rows(c, f"""SELECT extract(year FROM date_decision)::int AS year, count(*) AS decisions,
            count(*) FILTER (WHERE submission_kind = 'new') AS new,
            count(*) FILTER (WHERE submission_kind = 'amendment') AS amendment,
            count(*) FILTER (WHERE submission_kind = 'other') AS other,
            count(regulatory_elapsed_days) AS timed_decisions,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY regulatory_elapsed_days) AS median_days
            FROM analytics.rds_regulatory_timelines WHERE {where} AND date_decision IS NOT NULL
            GROUP BY 1 ORDER BY 1""", params)
        classes = rows(c, f"""SELECT rds_device_class AS risk_class, count(*) AS decisions,
            count(regulatory_elapsed_days) AS timed_decisions,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY regulatory_elapsed_days) AS median_days
            FROM analytics.rds_regulatory_timelines WHERE {where} GROUP BY 1 ORDER BY 1 NULLS LAST""", params)
        statuses = rows(c, f"""SELECT match_status, count(*) AS decisions
            FROM analytics.rds_regulatory_timelines WHERE {where} GROUP BY 1 ORDER BY 2 DESC""", params)
        items = rows(c, f"""SELECT {DECISION_COLUMNS} FROM analytics.rds_regulatory_timelines
            WHERE {where} ORDER BY {ordering}, link_id LIMIT :limit OFFSET :offset""",
            {**params, "limit": page_size, "offset": (page - 1) * page_size})
        totals = rows(c, """SELECT (SELECT count(*) FROM public.mdall_licences) AS licences,
            (SELECT count(*) FROM public.mdall_devices) AS devices,
            (SELECT count(*) FROM public.mdall_companies) AS manufacturers,
            (SELECT count(*) FROM analytics.rds_regulatory_timelines WHERE observed_in_latest_run
                AND match_status = 'matched_exact_licence' AND rds_device_class <> mdall_risk_class) AS class_disagreements,
            (SELECT count(*) FROM analytics.rds_regulatory_timelines WHERE observed_in_latest_run) AS decisions""")[0]
        conflicts = rows(c, "SELECT * FROM analytics.rds_source_conflicts ORDER BY link_id")
    return {"latest_run": latest[0], "source_totals": totals, "summary": summary,
            "annual": annual, "classes": classes, "statuses": statuses, "conflicts": conflicts,
            "items": items, "page": page, "page_size": page_size, "total": summary["decisions"]}


@app.get("/api/decisions/{link_id}")
def decision_detail(link_id: str):
    with read_connection() as c:
        items = rows(c, "SELECT * FROM analytics.rds_regulatory_timelines WHERE link_id = :id", {"id": link_id})
        if not items:
            raise HTTPException(404, "Decision not found.")
        item = items[0]
        history = rows(c, """SELECT link_id, device_name, date_filed, date_decision, decision,
            submission_kind, regulatory_elapsed_days, observed_in_latest_run
            FROM analytics.rds_licence_history WHERE licence_no = :licence
            ORDER BY date_decision DESC NULLS LAST, link_id""", {"licence": item["licence_no"]}) if item["licence_no"] else []
        candidates = rows(c, """SELECT candidate_licence_no, licence_name, review_status, evidence
            FROM analytics.rds_link_candidates WHERE link_id = :id ORDER BY candidate_licence_no""", {"id": link_id})
    return {"decision": item, "history": history, "candidates": candidates}


@app.get("/api/export.csv")
def export_csv(selected: Filters):
    where, params = selected
    with read_connection() as c:
        result = rows(c, f"""SELECT {DECISION_COLUMNS} FROM analytics.rds_regulatory_timelines
            WHERE {where} ORDER BY date_decision DESC NULLS LAST, link_id""", params)
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=[column.strip() for column in DECISION_COLUMNS.split(",")])
    writer.writeheader()
    for record in result:
        # Prevent spreadsheet formulas from being evaluated from source text.
        writer.writerow({key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                         else value for key, value in record.items()})
    return Response(content=output.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="rds-decisions.csv"'})
