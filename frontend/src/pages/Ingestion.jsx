import React, { useEffect, useState } from "react";
import { data } from "../api.js";
import Pipeline from "../components/Pipeline.jsx";
import Counter from "../components/Counter.jsx";

// Ingestion pipeline: validate, scan for injection, chunk, embed, upsert. Idempotent by content hash.
const STEPS = ["validate", "scan", "chunk", "embed", "upsert"];

export default function Ingestion({ session }) {
  const [status, setStatus] = useState(null);
  const [report, setReport] = useState(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [docs, setDocs] = useState([]);

  useEffect(() => {
    data.status().then((res) => res.ok && setStatus(res.data));
    if (session) data.documents(session.access_token).then((res) => res.ok && setDocs(res.data));
  }, [session]);

  async function run() {
    setRunning(true);
    setError("");
    const res = await data.ingest(session.access_token);
    setRunning(false);
    if (res.ok) setReport(res.data);
    else setError(res.data?.detail || `request failed (${res.status})`);
  }

  const states = report ? Object.fromEntries(STEPS.map((s) => [s, "done"])) : {};
  return (
    <section>
      <header className="page-head">
        <h1>Ingestion pipeline</h1>
        <p>Documents are validated, scanned for prompt injection (suspicious chunks are quarantined, not deleted), chunked with
           LangChain's splitter, embedded, and upserted per document. Unchanged documents are skipped.</p>
      </header>
      <div className="stats">
        <div className="stat card"><div className="stat-value"><Counter value={status?.documents || 0} /></div><div className="muted">documents</div></div>
        <div className="stat card"><div className="stat-value"><Counter value={status?.chunks || 0} /></div><div className="muted">chunks</div></div>
        <div className="stat card"><div className="stat-value"><Counter value={status?.quarantined_chunks || 0} /></div><div className="muted">quarantined</div></div>
        <div className="stat card"><div className="stat-value small-text">{status?.embedding_model || "…"}</div><div className="muted">embedding model</div></div>
      </div>
      <div className="grid-2">
        <div className="card">
          <h3>Pipeline</h3>
          <Pipeline steps={STEPS} states={states} />
          <button className="primary" onClick={run} disabled={running || !session?.roles?.includes("platform_operator")}>
            {running ? "Running…" : "Run ingestion"}
          </button>
          {!session?.roles?.includes("platform_operator") && <p className="muted small">Operators only. Sign in as Jordan Chen.</p>}
          {error && <div className="card error">{error}</div>}
          {report && (
            <div className="fade-in">
              <p>Written {report.documents_written}, skipped {report.documents_skipped} unchanged, {report.chunks_quarantined} chunk(s) quarantined.</p>
            </div>
          )}
        </div>
        <div className="card table-wrap">
          <h3>Documents</h3>
          <table className="compact">
            <thead><tr><th>doc</th><th>type</th><th>claim</th><th>chunks</th><th>quarantined</th></tr></thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.doc_id}><td className="mono small">{d.doc_id}</td><td>{d.doc_type}</td><td>{d.claim_id || "policy"}</td><td>{d.chunk_count}</td>
                  <td>{d.quarantined_count ? <span className="chip warn">{d.quarantined_count}</span> : "0"}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
