"use client";
import { useEffect, useRef } from "react";
import { classLabel, date, label, number, type DetailData } from "@/lib/api";
import { useResource } from "./use-resource";
import { Icon } from "./icon";

export function DecisionDetail({ id, onClose, onSelect }: { id: string; onClose: () => void; onSelect: (id: string) => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const { data, error, busy } = useResource<DetailData>(`/api/decisions/${encodeURIComponent(id)}`);
  useEffect(() => { ref.current?.showModal(); }, []);
  const d = data?.decision;
  const source = d?.detail_source_url ?? d?.source_url;
  const safeSource = source?.startsWith("https://health-products.canada.ca/") ? source : undefined;
  return <dialog ref={ref} className="detail-dialog" onClose={onClose} onClick={event => { if (event.target === event.currentTarget) ref.current?.close(); }} aria-labelledby="detail-title">
    <div className="detail-shell">
      <header className="detail-header"><span className="eyebrow">DECISION RECORD · {id}</span><button className="icon-button" aria-label="Close decision details" onClick={() => ref.current?.close()}><Icon name="close"/></button></header>
      {busy ? <div className="detail-loading" role="status">Loading decision and licence history…</div> : error ? <div className="error-message" role="alert">{error}</div> : d && <>
        <h2 id="detail-title">{d.device_name ?? "Unnamed device"}</h2><p className="detail-manufacturer">{d.manufacturer ?? "Manufacturer unavailable"}</p>
        <div className="detail-badges"><span className={`badge ${d.match_status === "matched_exact_licence" ? "matched" : "review"}`}>{label(d.match_status)}</span><span className="badge">{label(d.submission_kind)}</span>{!d.observed_in_latest_run && <span className="badge review">Not observed in latest run</span>}</div>
        <div className="interval-card"><Icon name="clock" size={26}/><div><strong>{number(d.regulatory_elapsed_days)}<span> calendar days</span></strong><p>{d.regulatory_elapsed_days === null ? label(d.timeline_status) : "Filing-to-decision interval, including any pauses"}</p></div></div>
        <dl className="detail-fields">
          <div><dt>Filed</dt><dd>{date(d.date_filed)}</dd></div><div><dt>Decision</dt><dd>{date(d.date_decision)}</dd></div>
          <div><dt>Source licence number</dt><dd>{d.licence_no ?? "Unavailable"}</dd></div><div><dt>Matched MDALL licence</dt><dd>{d.matched_licence_no ?? "No exact match"}</dd></div>
          <div><dt>RDS risk class</dt><dd>Class {classLabel(d.rds_device_class)}</dd></div><div><dt>Current MDALL risk class</dt><dd>{d.mdall_risk_class ? `Class ${classLabel(d.mdall_risk_class)}` : "Unavailable"}</dd></div>
          <div><dt>Decision outcome</dt><dd>{d.decision ?? "Unavailable"}</dd></div><div><dt>Detail validation</dt><dd>{label(d.detail_status)}</dd></div>
          <div><dt>Application number</dt><dd>{d.application_number ?? "Unavailable"}</dd></div><div><dt>Control number</dt><dd>{d.control_number ?? "Unavailable"}</dd></div>
          <div className="span-two"><dt>MDALL licence name</dt><dd>{d.licence_name ?? "Unavailable"}</dd></div>
        </dl>
        {d.rds_device_class !== null && d.mdall_risk_class !== null && d.rds_device_class !== d.mdall_risk_class && <div className="notice warning"><Icon name="info"/><p>The RDS and current MDALL risk classes disagree. Both source values are retained.</p></div>}
        <section className="history"><h3>Licence decision history <span>{data.history.length}</span></h3><p className="muted">All stored decisions with the same source-declared licence number.</p>
          {data.history.length ? <ol>{data.history.map(item => <li key={item.link_id} className={item.link_id === id ? "selected" : ""}>
            <div className="history-date">{date(item.date_decision)}</div><button onClick={() => onSelect(item.link_id)} aria-current={item.link_id === id ? "true" : undefined}>{item.device_name ?? item.link_id}<span>{label(item.submission_kind)} · {number(item.regulatory_elapsed_days)} days{!item.observed_in_latest_run ? " · Not in latest run" : ""}</span></button>
          </li>)}</ol> : <p className="empty-copy">No licence history is available.</p>}
        </section>
        {data.candidates.length > 0 && <section className="candidate-section"><h3>Name candidates for review</h3><p className="muted">Name similarity does not establish an exact licence match.</p>{data.candidates.map(item => <div className="candidate" key={item.candidate_licence_no}><strong>#{item.candidate_licence_no} · {item.licence_name ?? "Unnamed licence"}</strong><span className="badge review">{item.review_status}</span><details><summary>Matching evidence</summary><pre>{JSON.stringify(item.evidence, null, 2)}</pre></details></div>)}</section>}
        <details className="provenance"><summary>Source provenance and validation</summary><dl><dt>Detail fetched</dt><dd>{date(d.detail_fetched_at)}</dd></dl><h4>Field sources</h4><pre>{JSON.stringify(d.field_sources, null, 2)}</pre><h4>Validation issues</h4><pre>{JSON.stringify({ source: d.validation_issues, detail_identity: d.detail_identity_issues ?? {} }, null, 2)}</pre></details>
        <footer className="detail-footer">{safeSource && <a href={safeSource} target="_blank" rel="noreferrer"><Icon name="file" size={17}/>View Health Canada source</a>}<span>Regulatory evidence does not establish patient access.</span></footer>
      </>}
    </div>
  </dialog>;
}
