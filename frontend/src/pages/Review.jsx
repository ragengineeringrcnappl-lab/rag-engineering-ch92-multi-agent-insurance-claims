import React, { useEffect, useState } from "react";
import { control } from "../api.js";

// Human review queue. Only a claims professional can decide, and never on a run they requested.
export default function Review({ session }) {
  const [items, setItems] = useState([]);
  const [message, setMessage] = useState("");
  const [notes, setNotes] = useState({});
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!session) return;
    control.reviews(session.access_token, "pending").then((res) => {
      if (res.ok) setItems(res.data);
      else setItems([]);
    });
  }, [session, tick]);

  async function decide(runId, decision) {
    const res = await control.decide(session.access_token, runId, decision, notes[runId] || "");
    if (res.ok) {
      setMessage(`Recorded ${decision} for ${runId}. Signature ${res.data.signature.slice(0, 12)}…`);
      setTick((t) => t + 1);
    } else {
      setMessage(`Not recorded: ${res.data?.detail || res.status}`);
    }
  }

  const canDecide = session?.roles?.includes("claims_professional");
  return (
    <section>
      <header className="page-head">
        <h1>Human review</h1>
        <p>The supervisor recommends; a claims professional decides. Decisions are HMAC-signed, stored append-only, and
           blocked for the analyst who requested the run.</p>
      </header>
      {!canDecide && <div className="card warn-box">Signed in as {session?.display_name}. Switch to Dr Ada Okafor to record decisions.</div>}
      {message && <div className="card info fade-in">{message}</div>}
      <div className="review-grid">
        {items.map((r, i) => (
          <div key={r.run_id} className="card review fade-in" style={{ animationDelay: `${i * 70}ms` }}>
            <div className="review-head">
              <span className="mono">{r.claim_id}</span>
              <span className={`chip ${r.verdict}`}>{(r.verdict || "").replace("_", " ")}</span>
            </div>
            <div className="small">{r.summary}</div>
            <div className="muted small">run {r.run_id} · requested by {r.requested_by}</div>
            <textarea placeholder="Reviewer note" aria-label="reviewer note" value={notes[r.run_id] || ""}
              onChange={(e) => setNotes({ ...notes, [r.run_id]: e.target.value })} />
            <div className="btn-row">
              <button className="primary small-btn" disabled={!canDecide} onClick={() => decide(r.run_id, "accept_brief")}>Accept brief</button>
              <button className="ghost-btn small-btn" disabled={!canDecide} onClick={() => decide(r.run_id, "request_more_evidence")}>Request more evidence</button>
              <button className="danger small-btn" disabled={!canDecide} onClick={() => decide(r.run_id, "reject_brief")}>Reject</button>
            </div>
          </div>
        ))}
      </div>
      {items.length === 0 && <p className="muted">No pending reviews.</p>}
    </section>
  );
}
