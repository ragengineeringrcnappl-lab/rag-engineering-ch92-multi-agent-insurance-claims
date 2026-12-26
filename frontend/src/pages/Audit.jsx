import React, { useEffect, useState } from "react";
import { control } from "../api.js";

export default function Audit({ session }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!session) return;
    control.audit(session.access_token).then((res) => {
      if (res.ok) setRows(res.data);
      else setError(res.data?.detail || `request failed (${res.status})`);
    });
  }, [session]);

  return (
    <section>
      <header className="page-head">
        <h1>Audit trail</h1>
        <p>Append-only. A database trigger rejects UPDATE and DELETE. Rows hold identifiers and decisions, never claim text.
           Only compliance auditors can read it.</p>
      </header>
      {error && <div className="card error">{error}</div>}
      {rows && (
        <div className="card table-wrap">
          <table className="compact">
            <thead><tr><th>time</th><th>service</th><th>resource</th><th>action</th><th>decision</th><th>run</th><th>subject</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className="fade-in">
                  <td className="mono small">{r.event_time.replace("T", " ").slice(0, 19)}</td>
                  <td>{r.service_identity}</td>
                  <td>{r.resource}</td>
                  <td>{r.action}</td>
                  <td><span className={`chip ${r.decision === "denied" ? "warn" : "ok"}`}>{r.decision}</span></td>
                  <td className="mono small">{r.run_id || "–"}</td>
                  <td className="mono small">{r.subject_id || "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
