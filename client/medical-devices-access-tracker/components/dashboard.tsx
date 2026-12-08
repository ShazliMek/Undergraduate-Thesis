"use client";
import { useEffect, useState } from "react";
import { classLabel, date, initialFilters, label, number, queryString, type DashboardData, type Filters } from "@/lib/api";
import { Icon } from "./icon";
import { AnnualChart, ClassChart } from "./charts";
import { DecisionDetail } from "./decision-detail";
import { useResource } from "./use-resource";

type Tab = "overview" | "explorer" | "quality";
const titles: Record<Tab, string> = { overview: "Research overview", explorer: "Decision explorer", quality: "Data quality" };

export default function Dashboard() {
  const [tab, setTab] = useState<Tab>("overview");
  const [filters, setFilters] = useState<Filters>(initialFilters);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState("newest");
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [exportError, setExportError] = useState("");
  const [exporting, setExporting] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => { setFilters(current => ({ ...current, q: search })); setPage(1); }, 300);
    return () => clearTimeout(timer);
  }, [search]);
  const query = queryString(filters);
  const { data, busy, error } = useResource<DashboardData>(`/api/dashboard?${query}&page=${page}&sort=${sort}&refresh=${revision}`);
  const summary = data?.summary;
  const invalidDates = Boolean(filters.start_date && filters.end_date && filters.start_date > filters.end_date);
  const activeFilters = Object.values(filters).some(value => value !== "" && value !== "all");
  function changeFilter(key: keyof Filters, value: string) {
    setFilters(current => ({ ...current, [key]: value }));
    setPage(1);
  }
  function navigate(next: Tab) {
    setTab(next);
    changeFilter("quality", next === "quality" ? "review" : "all");
  }
  function reset() { setFilters(initialFilters); setSearch(""); setPage(1); }
  function selectYear(year: number) { setFilters(current => ({ ...current, start_date: `${year}-01-01`, end_date: `${year}-12-31` })); setPage(1); }
  async function download() {
    setExporting(true); setExportError("");
    try {
      const response = await fetch(`/api/export.csv?${query}`);
      if (!response.ok) throw new Error("The export could not be created. Check the API connection and retry.");
      const url = URL.createObjectURL(await response.blob());
      const anchor = document.createElement("a"); anchor.href = url; anchor.download = "rds-decisions.csv";
      anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) { setExportError(error instanceof Error ? error.message : "Export failed."); }
    finally { setExporting(false); }
  }
  return <div className="app-shell">
    <a className="skip-link" href="#main">Skip to content</a>
    <aside className="sidebar">
      <a className="brand" href="/" aria-label="MedAccess home"><span className="brand-mark"><Icon name="activity" size={27}/></span><span>MedAccess<small>DEVICE RESEARCH</small></span></a>
      <div className="workspace-label">RESEARCH WORKSPACE</div>
      <nav aria-label="Workspace"><button className={tab === "overview" ? "nav-item active" : "nav-item"} onClick={() => navigate("overview")} aria-current={tab === "overview" ? "page" : undefined}><Icon name="grid"/>Overview</button>
        <button className={tab === "explorer" ? "nav-item active" : "nav-item"} onClick={() => navigate("explorer")} aria-current={tab === "explorer" ? "page" : undefined}><Icon name="search"/>Decision explorer</button>
        <button className={tab === "quality" ? "nav-item active" : "nav-item"} onClick={() => navigate("quality")} aria-current={tab === "quality" ? "page" : undefined}><Icon name="shield"/>Data quality{data && <span className="nav-count">{data.conflicts.length > 0 ? data.conflicts.length + " IDs" : ""}</span>}</button>
      </nav>
      <div className="sidebar-sources"><div className="workspace-label">CONNECTED DATA</div><div className="source-item"><Icon name="database" size={17}/><div>MDALL<small>Licences & device records</small></div></div><div className="source-item"><Icon name="file" size={17}/><div>RDS<small>Regulatory decision summaries</small></div></div></div>
      <div className="sidebar-bottom"><span className="canada-mark">+</span><div>Canadian medical devices<small>Regulation & access research</small></div><span className="read-only">Read only</span></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div className="breadcrumb">Workspace <span>/</span> <strong>{titles[tab]}</strong></div><span className="project-tag">THESIS PROJECT</span></header>
      <main id="main">
        <div className="page-heading"><div><div className="eyebrow">CANADIAN MEDICAL DEVICE ACCESS TRACKER</div><h1>{titles[tab]}</h1><p>{tab === "overview" ? "A clearer view of the regulatory evidence behind medical devices." : tab === "explorer" ? "Search decisions, compare timelines, and trace every record to its source." : "Inspect unresolved links, source conflicts, and differences between datasets."}</p></div>
          <div className="heading-actions"><button className="button secondary icon-only" aria-label="Refresh research data" onClick={() => setRevision(value => value + 1)} disabled={busy}><Icon name="refresh"/></button><button className="button primary" onClick={download} disabled={busy || !data || invalidDates || exporting}><Icon name="download" size={18}/>{exporting ? "Exporting…" : "Export CSV"}</button></div>
        </div>
        <div className="dataset-line"><span className={error ? "connection-status offline" : busy ? "connection-status pending" : "connection-status"}><i/>{error ? "Connection unavailable" : busy ? "Connecting to research data" : "Database connected"}</span>{data && <><span>Last successful RDS ingestion: <strong>{date(data.latest_run.finished_at)}</strong></span><span>{number(data.source_totals.decisions)} current decisions</span></>}</div>
        <section className="filter-panel" aria-label="Filter research data">
          <div className="search-input"><Icon name="search" size={19}/><input aria-label="Search device, manufacturer, licence or decision ID" placeholder="Search device, manufacturer, licence or decision ID…" value={search} onChange={event => setSearch(event.target.value)} maxLength={200}/>{search && <button aria-label="Clear search" onClick={() => setSearch("")}><Icon name="close" size={16}/></button>}</div>
          <div className="filter-row">
            <div className="filter-label"><Icon name="filter" size={17}/>Filters</div>
            <label><span className="sr-only">RDS risk class</span><select value={filters.risk_class} onChange={event => changeFilter("risk_class", event.target.value)}><option value="">All risk classes</option><option value="2">Class II</option><option value="3">Class III</option><option value="4">Class IV</option></select></label>
            <label><span className="sr-only">Submission type</span><select value={filters.submission} onChange={event => changeFilter("submission", event.target.value)}><option value="all">All submission types</option><option value="new">New applications</option><option value="amendment">Amendments</option><option value="other">Other submissions</option></select></label>
            <label><span className="sr-only">Data quality filter</span><select value={filters.quality} onChange={event => changeFilter("quality", event.target.value)}><option value="all">All match statuses</option><option value="matched">Exact licence matches</option><option value="review">Needs review</option><option value="class_disagreement">Risk-class disagreements</option></select></label>
            <div className="date-range"><label><span>From</span><input type="date" aria-label="Decision date from" value={filters.start_date} max={filters.end_date || undefined} onChange={event => changeFilter("start_date", event.target.value)}/></label><span className="date-separator">–</span><label><span>To</span><input type="date" aria-label="Decision date to" value={filters.end_date} min={filters.start_date || undefined} onChange={event => changeFilter("end_date", event.target.value)}/></label></div>
            {activeFilters && <button className="text-button reset-button" onClick={reset}>Reset filters</button>}
          </div>{invalidDates && <p className="filter-error" role="alert">The start date must be on or before the end date.</p>}
        </section>
        {(error || exportError) && <div className="error-message" role="alert"><Icon name="info"/><div><strong>{exportError ? "Export unavailable" : "Unable to load research data"}</strong><p>{exportError || error}</p><button className="text-button" onClick={() => { setExportError(""); setRevision(value => value + 1); }}>Retry connection</button></div></div>}
        {!data && busy && <div className="loading-state" role="status"><span className="spinner"/><h2>Loading your research data</h2><p>Reading the latest MDALL and RDS snapshots.</p></div>}
        {data && !error && <div className={busy ? "data-content updating" : "data-content"} aria-busy={busy}>
          <div className="stats-grid">
            <Stat title="Regulatory decisions" value={number(summary?.decisions)} icon="file" note={activeFilters ? "Decisions matching your filters" : "Observed in the latest RDS run"}/>
            <Stat title="Exact licence matches" value={number(summary?.matched_decisions)} icon="link" note={`${number(summary?.matched_licences)} distinct MDALL licences`} accent/>
            <Stat title="Median elapsed time" value={number(summary?.median_days)} unit="days" icon="clock" note={`${number(summary?.timed_decisions)} valid filing-to-decision intervals`}/>
            <Stat title="Decisions to review" value={number(summary?.review_decisions)} icon="shield" note="Unresolved links or validation issues" action={() => { setTab("quality"); changeFilter("quality", "review"); }}/>
          </div>
          {tab === "overview" && <><div className="charts-grid"><AnnualChart data={data.annual} onYear={selectYear}/><ClassChart data={data.classes} active={filters.risk_class} onClass={value => changeFilter("risk_class", value)}/></div>
            <div className="coverage-strip"><div><span className="coverage-icon"><Icon name="database" size={21}/></span><div><h3>The wider MDALL snapshot</h3><p>Dataset totals, independent of the filters above</p></div></div><div><strong>{number(data.source_totals.licences)}</strong><span>Licences</span></div><div><strong>{number(data.source_totals.devices)}</strong><span>Device records</span></div><div><strong>{number(data.source_totals.manufacturers)}</strong><span>Manufacturers</span></div></div>
          </>}
          {tab === "quality" && <><section className="quality-overview"><div className="panel"><div className="panel-heading"><div><h2>Licence matching</h2><p>Current filters · candidates excluded from exact matches</p></div></div><div className="status-list">{data.statuses.length ? data.statuses.map(item => <div key={item.match_status}><span className={item.match_status === "matched_exact_licence" ? "status-swatch good" : "status-swatch"}/><span>{label(item.match_status)}</span><strong>{number(item.decisions)}</strong></div>) : <p className="muted">No decisions match these filters.</p>}</div></div><div className="panel quality-callout"><Icon name="shield" size={28}/><h2>Risk-class disagreements</h2><strong className="large-number">{number(data.source_totals.class_disagreements)}</strong><p>All current linked decisions whose RDS class differs from the MDALL class, independent of the filters above.</p><button className="button secondary" onClick={() => { setFilters({ ...initialFilters, quality: "class_disagreement" }); setSearch(""); setPage(1); }}>Inspect all disagreements</button></div></section></>}
          <section className="panel decisions-panel" aria-label="Regulatory decision records">
            <div className="panel-heading"><div><h2>{tab === "quality" ? "Decision review records" : tab === "overview" ? "Explore the decisions" : "Regulatory decisions"} <span className="count-badge">{number(data.total)}</span></h2><p>{tab === "overview" ? "Open a record to inspect its timeline, licence history and evidence." : "One row per RDS decision. An amendment is a separate decision."}</p></div>
              <label className="sort-label"><span>Sort by</span><select aria-label="Sort decisions" value={sort} onChange={event => { setSort(event.target.value); setPage(1); }}><option value="newest">Newest decision</option><option value="oldest">Oldest decision</option><option value="longest">Longest elapsed time</option><option value="shortest">Shortest elapsed time</option><option value="name">Device name</option></select></label>
            </div>
            <div className="table-scroll"><table><thead><tr><th scope="col">DEVICE / MANUFACTURER</th><th scope="col">LICENCE</th><th scope="col">RDS CLASS</th><th scope="col">SUBMISSION</th><th scope="col">DECISION DATE</th><th scope="col" className="numeric">ELAPSED DAYS</th><th scope="col">MATCH STATUS</th></tr></thead><tbody>
              {data.items.map(item => <tr key={item.link_id}><td className="device-cell"><button onClick={() => setSelected(item.link_id)}>{item.device_name ?? "Unnamed device"}</button><span title={item.manufacturer ?? ""}>{item.manufacturer ?? "Manufacturer unavailable"}</span></td><td><span className="licence-number">{item.licence_no ?? "—"}</span><small className="record-id">{item.link_id}</small></td><td><span className="class-badge">{classLabel(item.rds_device_class)}</span>{item.rds_device_class !== null && item.mdall_risk_class !== null && item.rds_device_class !== item.mdall_risk_class && <span title={`Current MDALL class: ${classLabel(item.mdall_risk_class)}`} className="class-mismatch" aria-label={`MDALL class differs: ${classLabel(item.mdall_risk_class)}`}>*</span>}</td><td><span className={`submission-label ${item.submission_kind}`}>{label(item.submission_kind)}</span></td><td className="nowrap">{date(item.date_decision)}</td><td className="numeric elapsed" title={item.regulatory_elapsed_days === null ? label(item.timeline_status) : "Calendar days, including pauses"}>{number(item.regulatory_elapsed_days)}</td><td><span className={`badge ${item.match_status === "matched_exact_licence" ? "matched" : "review"}`}>{item.match_status === "matched_exact_licence" ? <><Icon name="check" size={13}/>Exact match</> : label(item.match_status)}</span></td></tr>)}
            </tbody></table></div>
            {data.items.length === 0 && <div className="empty-state"><Icon name="search" size={30}/><h3>No decisions found</h3><p>Try a different search or broaden the filters.</p><button className="button secondary" onClick={reset}>Reset filters</button></div>}
            <footer className="table-footer"><span>{data.total ? `${number((data.page - 1) * data.page_size + 1)}–${number(Math.min(data.page * data.page_size, data.total))} of ${number(data.total)} decisions` : "0 decisions"}{busy && " · Updating…"}</span><div className="pagination"><button className="icon-button" aria-label="Previous page" disabled={page <= 1 || busy} onClick={() => setPage(value => value - 1)}><Icon name="chevron" size={16} style={{ transform: "rotate(180deg)" }}/></button><span>Page {page} of {Math.max(1, Math.ceil(data.total / data.page_size))}</span><button className="icon-button" aria-label="Next page" disabled={page >= Math.ceil(data.total / data.page_size) || busy} onClick={() => setPage(value => value + 1)}><Icon name="chevron" size={16}/></button></div></footer>
          </section>
          {tab === "quality" && <section className="panel conflicts-panel"><div className="panel-heading"><div><h2>Quarantined source IDs <span className="count-badge">{data.conflicts.length}</span></h2><p>All conflicts from the latest successful RDS run; independent of the filters above. Excluded from decision metrics.</p></div></div>{data.conflicts.length > 0 ? <div className="table-scroll"><table><thead><tr><th scope="col">SOURCE ID</th><th scope="col">VARIANTS</th><th scope="col">PRODUCT NAMES</th><th scope="col">MANUFACTURERS</th></tr></thead><tbody>{data.conflicts.map(item => <tr key={item.link_id}><td className="licence-number">{item.link_id}</td><td>{item.variant_count}</td><td>{item.product_names.filter(Boolean).join(" / ") || "Unavailable"}</td><td>{item.manufacturers.filter(Boolean).join(" / ") || "Unavailable"}</td></tr>)}</tbody></table></div> : <p className="empty-copy">No conflicting source IDs in the latest run.</p>}</section>}
          <div className="notice methodology"><Icon name="info" size={19}/><div><strong>Reading this evidence</strong><p>Elapsed time is decision date minus filing date in calendar days, including pauses. Missing or invalid dates are excluded from interval statistics. Decisions are not unique devices. RDS coverage is selective; a regulatory decision or licence match does not establish commercial availability, funding, or patient access.</p><details><summary>More about the methodology</summary><p>Current metrics include only decisions observed in the latest successful RDS ingestion. Older records are retained; absence does not imply cancellation. Source detail fields are used only after identity validation. Exact matches require an explicit licence number; name candidates remain separate. New applications and amendments can be filtered independently. Date filters apply to decision dates. The median pools the selected submission types, so use the submission filter when comparing timelines.</p></details></div></div>
          <footer className="page-footer"><span>MedAccess · Canadian medical device research</span><span>Sources: Health Canada MDALL & RDS</span></footer>
        </div>}
      </main>
    </div>
    {selected && <DecisionDetail key={selected} id={selected} onClose={() => setSelected(null)} onSelect={setSelected}/>}
  </div>;
}

function Stat({ title, value, unit, icon, note, accent, action }: { title: string; value: string; unit?: string; icon: Parameters<typeof Icon>[0]["name"]; note: string; accent?: boolean; action?: () => void }) {
  return <div className={`stat-card ${accent ? "accent" : ""}`}><div className="stat-top"><span>{title}</span><Icon name={icon} size={19}/></div><div className="stat-value">{value}{unit && <span>{unit}</span>}</div><div className="stat-note">{action ? <button onClick={action}>{note}<Icon name="chevron" size={13}/></button> : note}</div></div>;
}
