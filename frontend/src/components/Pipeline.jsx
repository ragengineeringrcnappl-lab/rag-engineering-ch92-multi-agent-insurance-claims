import React from "react";

// Stepper for the agent pipeline. Steps animate in; `states` maps step key -> done | active | failed | skipped | todo.
const LABEL = {
  planner: "Planner", policy_clause: "Policy clauses", endorsement: "Endorsements",
  document_examiner: "Document examiner", chronology: "Chronology", verifier: "Verifier",
  conflict_detector: "Conflict detector", supervisor: "Supervisor", single_agent: "Single agent",
};

export default function Pipeline({ steps, states }) {
  return (
    <ol className="pipeline">
      {steps.map((key, i) => {
        const state = states[key] || "todo";
        return (
          <li key={key} className={`step ${state}`} style={{ animationDelay: `${i * 90}ms` }}>
            <div className="step-dot">{state === "done" ? "✓" : state === "failed" ? "✕" : state === "skipped" ? "–" : i + 1}</div>
            <div className="step-text">
              <div className="step-title">{LABEL[key] || key}</div>
              <div className="step-sub">{state}</div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export { LABEL };
