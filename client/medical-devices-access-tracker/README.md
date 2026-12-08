# MedAccess React client

React 19, Next.js 16 and TypeScript power the Canadian Medical Device Access
Tracker. The client uses the existing FastAPI/PostgreSQL research data; no
synthetic rows or hard-coded coverage counts are displayed.

## Start locally

First start the API from the repository root:

```sh
uv sync --all-packages
.venv/bin/python server/main.py
```

Then, in this client directory:

```sh
npm install
npm run dev
```

Open **http://localhost:3000**. The Next.js server proxies `/api/*` to
`http://127.0.0.1:8000`, so browser requests stay on the same origin.
To use another API address, copy `.env.example` to `.env.local`, set
`API_ORIGIN`, and restart Next.js. Never put database credentials in a
`NEXT_PUBLIC_*` variable.

## Explore the data

- **Overview:** filtered decision counts, exact licence matches, median elapsed
  days, review counts, annual activity and risk-class comparisons. Click a year
  or class to filter; switch the annual chart between counts and median days.
- **Decision explorer:** search device/manufacturer/licence/decision ID, filter
  by RDS class, submission, quality and decision date; sort and paginate results.
- **Decision details:** open a device name for filing/decision dates, outcomes,
  both source risk classes, exact matching status, licence history, validated
  field provenance, and separate name candidates.
- **Data quality:** review unresolved decisions, inspect all class disagreements,
  and see the full set of quarantined source IDs.
- **Export CSV:** download every decision matching the active filters,
  independent of pagination. Source text that could become a spreadsheet
  formula is escaped.
- **Refresh:** reread the stored database snapshot. Run the Python pipelines
  separately to ingest new source data.

Charts and totals are computed by PostgreSQL over the same filtered decisions.
The wider MDALL totals, risk-class disagreement callout, and quarantined IDs
are explicitly labelled as global. Null elapsed time is displayed as unavailable,
never zero. The median pools the selected submission types; filter new
applications and amendments separately when comparing them.

The layout adapts to mobile, with horizontally scrollable tables, keyboard
focus states, chart labels, a native modal detail panel, loading/error/empty
states and reduced-motion support. Fonts are local system fonts.

## Build

```sh
npm run build
npm run start
```

The build includes TypeScript checks. Keep the Python API running when serving
the production client. This is a local research application; patient-access
and funding milestones are not inferred from regulatory records.
