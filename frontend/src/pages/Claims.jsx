import React, { useEffect, useState } from "react";
import { data } from "../api.js";

export default function Claims({ session, onInvestigate }) {
  const [claims, setClaims] = useState([]);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!session) return;
    data.claims(session.access_token).then((res) => (res.ok ? setClaims(res.data) : setError(res.data?.detail || "failed")));
  }, [session]);

  return (
    <section>
      <header className="page-head">
        <h1>Claims in your scope</h1>
        <p>Synthetic claims only. Analysts see the claims assigned to them. Claims professionals see all claims.</p>
      </header>
      {error && <div className="card error">{error}</div>}
      <div className="claim-grid">
        {claims.map((c, i) => (
          <div key={c.claim_id} className="card claim fade-in" style={{ animationDelay: `${i * 60}ms` }}>
            <div className="claim-head">
              <span className="mono">{c.claim_id}</span>
              <span className={`chip ${c.policy_status === "active" ? "ok" : "warn"}`}>{c.policy_status}</span>
            </div>
            <div className="claim-type">{c.loss_type.replace("_", " ")}</div>
            <div className="muted small">{c.loss_description}</div>
            <div className="claim-meta">
              <span>Loss {c.loss_date}</span>
              <span>Claimed ${c.amount_claimed.toLocaleString()}</span>
              <span>Analyst {c.assigned_analyst}</span>
            </div>
            <button className="primary small-btn" onClick={() => onInvestigate(c.claim_id)}>Investigate</button>
          </div>
        ))}
      </div>
    </section>
  );
}
