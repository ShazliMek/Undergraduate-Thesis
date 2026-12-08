"use client";
import { useState } from "react";
import type { DashboardData } from "@/lib/api";
import { classLabel, number } from "@/lib/api";

export function AnnualChart({ data, onYear }: { data: DashboardData["annual"]; onYear: (year: number) => void }) {
  const [metric, setMetric] = useState<"decisions" | "median_days">("decisions");
  const max = Math.max(1, ...data.map(row => row[metric] ?? 0));
  const ceiling = Math.ceil(max / (metric === "decisions" ? 100 : 50)) * (metric === "decisions" ? 100 : 50);
  return <section className="panel annual-panel" aria-label="Decisions by year">
    <div className="panel-heading"><div><h2>Regulatory activity</h2><p>{metric === "decisions" ? "Decisions by year and submission type" : "Median filing-to-decision interval by decision year"}</p></div>
      <div className="segmented" aria-label="Chart metric">
        <button aria-pressed={metric === "decisions"} onClick={() => setMetric("decisions")}>Decisions</button>
        <button aria-pressed={metric === "median_days"} onClick={() => setMetric("median_days")}>Elapsed days</button>
      </div>
    </div>
    {data.length ? <div className="plot">
      <div className="y-axis"><span>{number(ceiling)}</span><span>{number(ceiling / 2)}</span><span>0</span></div>
      <div className="bars">{data.map(row => {
        const value = row[metric];
        return <button key={row.year} className="bar-column" onClick={() => onYear(row.year)}
          aria-label={`${row.year}: ${number(value)} ${metric === "decisions" ? "decisions" : "median calendar days"}. Filter to this year.`}
          title={`${row.year}: ${number(row.decisions)} decisions · ${number(row.median_days)} median days · ${number(row.timed_decisions)} valid intervals. Click to filter.`}>
          <span className="bar-space"><span className="bar-stack" style={{ height: `${(value ?? 0) / ceiling * 100}%` }}>
            {metric === "decisions" ? <>{row.other > 0 && <span className="bar-other" style={{ flex: row.other }}/>}<span className="bar-amendment" style={{ flex: row.amendment }}/><span className="bar-new" style={{ flex: row.new }}/></> : <span className="bar-new" style={{ flex: 1 }}/>}
          </span>{value === null && <span className="no-interval">—</span>}</span>
          <span className="year-label">{row.year}</span>
        </button>;
      })}</div>
    </div> : <div className="chart-empty">No dated decisions for these filters.</div>}
    <div className="chart-footer">{metric === "decisions" ? <div className="legend"><span><i className="new"/>New application</span><span><i className="amendment"/>Amendment</span><span><i className="other"/>Other</span></div> : <span>Calendar days, including pauses. Missing intervals are excluded.</span>}<span>Click a year to filter</span></div>
  </section>;
}

export function ClassChart({ data, active, onClass }: { data: DashboardData["classes"]; active: string; onClass: (value: string) => void }) {
  const total = data.reduce((sum, row) => sum + row.decisions, 0);
  return <section className="panel class-panel"><div className="panel-heading"><div><h2>Risk class breakdown</h2><p>Class reported in the RDS decision</p></div></div>
    <div className="class-bars">{data.length ? data.map(row => <button key={row.risk_class ?? "unknown"} disabled={row.risk_class === null} className="class-row" aria-pressed={active === String(row.risk_class)} onClick={() => onClass(active === String(row.risk_class) ? "" : String(row.risk_class))}>
      <span className="class-title">Class {classLabel(row.risk_class)}<strong>{number(row.decisions)}<small>{total ? (row.decisions / total * 100).toFixed(1) : 0}%</small></strong></span>
      <span className="class-track"><span style={{ width: `${total ? row.decisions / total * 100 : 0}%` }}/></span>
      <span className="class-caption">{number(row.median_days)} median days · {number(row.timed_decisions)} intervals</span>
    </button>) : <p className="muted">No risk-class data for these filters.</p>}</div>
    <div className="panel-note">RDS class and the current MDALL class are preserved separately.</div>
  </section>;
}
