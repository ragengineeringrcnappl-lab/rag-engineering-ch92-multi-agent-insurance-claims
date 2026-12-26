import React, { useEffect, useMemo, useState } from "react";
import { data } from "../api.js";
import Pipeline from "../components/Pipeline.jsx";
import Counter from "../components/Counter.jsx";

const MODES = [
  { value: "multi_agent", label: "Multi-agent (planner, specialists, verifier, supervisor)" },
  { value: "single_agent", label: "Baseline A: single agent, sequential tools" },
  { value: "deterministic", label: "Baseline B: deterministic rule, no retrieval" },
];
const ABLATIONS = ["verifier", "endorsement", "chronology", "document_examiner"];
const QUESTIONS = [
  "Is this loss within the policy coverage?",
  "What limit applies and which clauses decide it?",
  "Is there any conflict that a claims professional must resolve?",
];

export default function Investigate({ session, preselect, onConsumed }) {
  const [claims, setClaims] = useState([]);
  const [claimId, setClaimId] = useState("");
  const [question, setQuestion] = useState(QUESTIONS[0]);
  const [mode, setMode] = useState("multi_agent");
  const [ablate, setAblate] = useState([]);
  const [injectFault, setInjectFault] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [openEvidence, setOpenEvidence] = useState(null);

  useEffect(() => {
    if (!session) return;
    data.claims(session.access_token).then((res) => {
      if (res.ok) {
        setClaims(res.data);
        if (!claimId && res.data.length) setClaimId(res.data[0].claim_id);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session]);

  useEffect(() => {
    if (preselect) {
      setClaimId(preselect);
      onConsumed && onConsumed();
    }
  }, [preselect]);

  const steps = useMemo(() => {
    if (mode === "single_agent") return ["single_agent"];
    if (mode === "deterministic") return [];
    return ["planner", "policy_clause", "endorsement", "document_examiner", "chronology", "verifier", "conflict_detector", "supervisor"];
  }, [mode]);

  const states = useMemo(() => {
    if (!result) return {};
    const out = {};
    for (const t of result.tasks) {
      const key = t.agent_type;
      if (t.status === "succeeded") out[key] = "done";
      else if (t.status === "skipped") out[key] = "skipped";
      else out[key] = "failed";
    }
    return out;
  }, [result]);

  async function run() {
    setBusy(true);
    setError("");
    setResult(null);
    const body = {
      claim_id: claimId,
      question,
      mode,
      ablate: mode === "multi_agent" ? ablate : [],
      wait: true,
      inject_transient_faults: injectFault && mode === "multi_agent" ? { policy_clause: 1 } : {},
    };
    const res = await data.investigate(session.access_token, body);
    setBusy(false);
    if (res.ok) setResult(res.data);
    else setError(res.data?.detail || `request failed (${res.status})`);
  }

  function toggleAblation(name) {
    setAblate((cur) => (cur.includes(name) ? cur.filter((x) => x !== name) : [...cur, name]));
  }

  const evidenceById = useMemo(() => Object.fromEntries((result?.evidence || []).map((e) => [e.evidence_id, e])), [result]);
  const selectedClaim = claims.find((c) => c.claim_id === claimId);

  return (
    <section>
      <header className="page-head">
        <h1>Investigate a claim</h1>
        <p>The planner delegates bounded tasks. Each specialist returns evidence with a locator. The verifier re-reads every
           locator, and the supervisor publishes only what survived. A claims professional makes the decision.</p>
      </header>

      <div className="grid-2">
        <div className="card form">
          <label>Claim
            <select value={claimId} onChange={(e) => setClaimId(e.target.value)} aria-label="claim">
              {claims.map((c) => <option key={c.claim_id} value={c.claim_id}>{c.claim_id} · {c.loss_type.replace("_", " ")} · {c.loss_date}</option>)}
            </select>
          </label>
          {selectedClaim && (
            <div className="claim-mini fade-in">
              <span className={`chip ${selectedClaim.policy_status === "active" ? "ok" : "warn"}`}>policy {selectedClaim.policy_status}</span>
              <span className="chip subtle">claimed ${selectedClaim.amount_claimed.toLocaleString()}</span>
              <span className="muted small">{selectedClaim.loss_description}</span>
            </div>
          )}
          <label>Question
            <select value={question} onChange={(e) => setQuestion(e.target.value)} aria-label="question">
              {QUESTIONS.map((q) => <option key={q} value={q}>{q}</option>)}
            </select>
          </label>
          <label>Mode
            <select value={mode} onChange={(e) => setMode(e.target.value)} aria-label="mode">
              {MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </label>
          {mode === "multi_agent" && (
            <fieldset className="ablate">
              <legend>Ablation (turn one component off)</legend>
              {ABLATIONS.map((name) => (
                <label key={name} className="check">
                  <input type="checkbox" checked={ablate.includes(name)} onChange={() => toggleAblation(name)} />
                  {name.replace("_", " ")}
                </label>
              ))}
              <label className="check">
                <input type="checkbox" checked={injectFault} onChange={(e) => setInjectFault(e.target.checked)} />
                inject one transient fault into the policy clause agent (dev hook, watch the retry)
              </label>
            </fieldset>
          )}
          <button className="primary" onClick={run} disabled={busy || !claimId}>
            {busy ? "Investigating…" : "Run investigation"}
          </button>
          {error && <div className="card error">{error}</div>}
        </div>

        <div className="card">
          <h3>Pipeline</h3>
          {mode === "deterministic" ? (
            <p className="muted">Baseline B reads only the claim record. It has no agents and no evidence.</p>
          ) : (
            <Pipeline steps={steps} states={busy ? {} : states} />
          )}
          {busy && <div className="shimmer" aria-hidden="true" />}
        </div>
      </div>

      {result && (
        <div className="results fade-in">
          <div className={`verdict card ${result.verdict}`}>
            <div className="verdict-label">Recommendation</div>
            <div className="verdict-value">{result.verdict.replace("_", " ")}</div>
            <div className="verdict-summary">{result.summary}</div>
            <div className="chips">
              <span className="chip">{result.mode}</span>
              <span className={`chip ${result.status === "completed" ? "ok" : "warn"}`}>{result.status}</span>
              {result.stop_reason && <span className="chip warn">stop: {result.stop_reason}</span>}
              <span className="chip subtle">review: {result.review_status}</span>
            </div>
          </div>

          <div className="stats">
            <div className="stat card"><div className="stat-value"><Counter value={result.metrics.evidence_count} /></div><div className="muted">evidence objects</div></div>
            <div className="stat card"><div className="stat-value"><Counter value={result.metrics.tool_calls} /></div><div className="muted">tool calls</div></div>
            <div className="stat card"><div className="stat-value"><Counter value={result.metrics.rejected_evidence} /></div><div className="muted">rejected by verifier</div></div>
            <div className="stat card"><div className="stat-value"><Counter value={result.metrics.duplicates_merged} /></div><div className="muted">duplicates merged</div></div>
            <div className="stat card"><div className="stat-value"><Counter value={result.metrics.quarantined_chunks} /></div><div className="muted">chunks quarantined</div></div>
            <div className="stat card"><div className="stat-value">$<Counter value={result.metrics.total_cost} decimals={4} /></div><div className="muted">tool cost</div></div>
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>Findings and the evidence behind them</h3>
              {result.findings.length === 0 && <p className="muted">No finding was published.</p>}
              <ul className="findings">
                {result.findings.map((f, i) => (
                  <li key={f.finding_id} className={`finding fade-in ${f.verdict}`} style={{ animationDelay: `${i * 80}ms` }}>
                    <div className="finding-head"><span className={`chip ${f.verdict}`}>{f.verdict.replace("_", " ")}</span>
                      {f.unverified && <span className="chip warn">unverified</span>}
                      <span className="mono small muted">{f.finding_id}</span></div>
                    <div>{f.statement}</div>
                    <div className="chips">
                      {f.evidence_ids.map((id) => (
                        <button key={id} className="chip link" onClick={() => setOpenEvidence(id)}>{id}</button>
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
              {openEvidence && evidenceById[openEvidence] && (
                <div className="quote fade-in">
                  <div className="mono small">{evidenceById[openEvidence].source_id} · {evidenceById[openEvidence].locator.section} · p.{evidenceById[openEvidence].locator.page} · v{evidenceById[openEvidence].source_version}</div>
                  <blockquote>“{evidenceById[openEvidence].quoted_text}”</blockquote>
                  <div className="muted small">method {evidenceById[openEvidence].extraction_method} · confidence {evidenceById[openEvidence].confidence} · agent {evidenceById[openEvidence].agent_id}</div>
                </div>
              )}
            </div>

            <div className="card">
              <h3>Conflicts and open questions</h3>
              {result.conflicts.length === 0 && <p className="muted">No conflicts between verified sources.</p>}
              {result.conflicts.map((c) => (
                <div key={c.conflict_id} className="conflict fade-in">
                  <span className="chip warn">{c.topic}</span> {c.description}
                  <div className="muted small">flagged for human review · {c.evidence_ids.length} evidence objects</div>
                </div>
              ))}
              {result.unresolved.length > 0 && <h4>Unresolved</h4>}
              <ul className="bullets">{result.unresolved.map((u) => <li key={u}>{u}</li>)}</ul>
              <h4>Agent tasks</h4>
              <table className="compact">
                <thead><tr><th>agent</th><th>status</th><th>attempts</th><th>error</th></tr></thead>
                <tbody>
                  {result.tasks.map((t) => (
                    <tr key={t.task_id + t.agent_type}>
                      <td>{t.agent_type}</td>
                      <td><span className={`chip ${t.status === "succeeded" ? "ok" : t.status === "skipped" ? "subtle" : "warn"}`}>{t.status}</span></td>
                      <td>{t.attempts}</td>
                      <td className="mono small">{t.error_code || "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <p className="muted small">Run <span className="mono">{result.run_id}</span>. Open Run trace to see every shared-state event. Open Human review to decide.</p>
        </div>
      )}
    </section>
  );
}
