import React, { useEffect, useMemo, useState } from "react";
import { control } from "../api.js";

const KIND_CLASS = {
  evidence: "k-evidence", verification: "k-verify", merge: "k-merge", finding: "k-finding", conflict: "k-conflict",
  limitation: "k-limit", task_result: "k-task", tool_denied: "k-deny", sealed: "k-seal",
};

// Run trace viewer: every shared-state event in order, colour-coded by kind, with the writing agent.
export default function Trace({ session }) {
  const [runs, setRuns] = useState([]);
  const [runId, setRunId] = useState("");
  const [trace, setTrace] = useState(null);
  const [filter, setFilter] = useState("all");

  useEffect(() => {
    if (!session) return;
    control.runs(session.access_token).then((res) => {
      if (res.ok) {
        setRuns(res.data);
        if (res.data.length && !runId) setRunId(res.data[0].run_id);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session]);

  useEffect(() => {
    if (!session || !runId) return;
    control.trace(session.access_token, runId).then((res) => res.ok && setTrace(res.data));
  }, [runId, session]);

  const events = useMemo(() => {
    if (!trace) return [];
    return filter === "all" ? trace.events : trace.events.filter((e) => e.kind === filter);
  }, [trace, filter]);

  const kinds = useMemo(() => (trace ? [...new Set(trace.events.map((e) => e.kind))] : []), [trace]);

  return (
    <section>
      <header className="page-head">
        <h1>Run trace</h1>
        <p>Shared state is an append-only event log. Each row names the agent that wrote it. Verification and merge records
           are new events, so earlier observations are never overwritten.</p>
      </header>
      <div className="grid-2 wide-left">
        <div className="card">
          <h3>Runs</h3>
          <div className="run-list">
            {runs.map((r, i) => (
              <button key={r.run_id} className={`run-item fade-in ${runId === r.run_id ? "active" : ""}`} style={{ animationDelay: `${i * 30}ms` }}
                onClick={() => setRunId(r.run_id)}>
                <span className="mono small">{r.run_id}</span>
                <span className="muted small">{r.claim_id} · {r.mode} · {r.requested_by}</span>
                <span className={`chip ${r.status === "completed" ? "ok" : r.status === "running" ? "subtle" : "warn"}`}>{r.status}</span>
              </button>
            ))}
            {runs.length === 0 && <p className="muted">No runs yet. Run an investigation first.</p>}
          </div>
        </div>
        <div className="card">
          {trace ? (
            <>
              <div className="trace-head">
                <h3>{trace.run_id}</h3>
                <span className="chip">{trace.status}</span>
                {trace.stop_reason && <span className="chip warn">{trace.stop_reason}</span>}
              </div>
              <div className="filters">
                <button className={`chip link ${filter === "all" ? "active" : ""}`} onClick={() => setFilter("all")}>all {trace.events.length}</button>
                {kinds.map((k) => (
                  <button key={k} className={`chip link ${filter === k ? "active" : ""}`} onClick={() => setFilter(k)}>{k}</button>
                ))}
              </div>
              <ol className="timeline">
                {events.map((e, i) => (
                  <li key={e.seq} className={`event ${KIND_CLASS[e.kind] || ""} fade-in`} style={{ animationDelay: `${Math.min(i, 30) * 25}ms` }}>
                    <span className="seq">#{e.seq}</span>
                    <span className={`kind ${KIND_CLASS[e.kind] || ""}`}>{e.kind}</span>
                    <span className="mono small muted">{e.agent_id}</span>
                    <EventBody event={e} />
                  </li>
                ))}
              </ol>
            </>
          ) : <p className="muted">Select a run.</p>}
        </div>
      </div>
    </section>
  );
}

function EventBody({ event }) {
  const p = event.payload;
  if (event.kind === "evidence") return <div className="small">{p.source_id} · {p.locator.section} · “{p.quoted_text.slice(0, 120)}{p.quoted_text.length > 120 ? "…" : ""}”</div>;
  if (event.kind === "verification") return <div className="small">{p.evidence_id} → <b>{p.status}</b>{p.reason ? ` (${p.reason})` : ""}</div>;
  if (event.kind === "merge") return <div className="small">{p.canonical_id} absorbs {p.duplicate_ids.length} duplicate(s) · {p.rule}</div>;
  if (event.kind === "finding") return <div className="small">{p.verdict}: {p.statement.slice(0, 140)}</div>;
  if (event.kind === "conflict") return <div className="small">{p.topic}: {p.description}</div>;
  if (event.kind === "task_result") return <div className="small">{p.agent_type} → <b>{p.status}</b>{p.error_code ? ` (${p.error_code})` : ""} · attempts {p.attempts} · cost ${p.cost}</div>;
  if (event.kind === "tool_denied") return <div className="small">blocked call to {p.tool}</div>;
  if (event.kind === "sealed") return <div className="small">state sealed; no further writes accepted</div>;
  return <div className="small">{p.text || ""}</div>;
}
