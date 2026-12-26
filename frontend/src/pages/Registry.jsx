import React, { useEffect, useState } from "react";
import { control } from "../api.js";

// Agent registry: each agent type with the only tools it may call. Shows least privilege at a glance.
const ALL_TOOLS = ["claim.lookup", "index.search", "index.fetch", "state.read", "state.append"];

export default function Registry({ session }) {
  const [agents, setAgents] = useState([]);
  useEffect(() => {
    if (!session) return;
    control.agents(session.access_token).then((res) => res.ok && setAgents(res.data));
  }, [session]);

  return (
    <section>
      <header className="page-head">
        <h1>Agent registry</h1>
        <p>Each agent type has a manifest. A task may be granted a subset of its manifest, never more. The gateway checks both on every call.</p>
      </header>
      <div className="card table-wrap">
        <table className="matrix">
          <thead>
            <tr>
              <th>Agent</th>
              {ALL_TOOLS.map((t) => <th key={t} className="mono small">{t}</th>)}
              <th>Critical</th>
              <th>Document types</th>
            </tr>
          </thead>
          <tbody>
            {agents.map((a, i) => (
              <tr key={a.agent_type} className="fade-in" style={{ animationDelay: `${i * 50}ms` }}>
                <td><b>{a.agent_type}</b><div className="muted small">{a.purpose}</div></td>
                {ALL_TOOLS.map((t) => (
                  <td key={t} className="center">
                    <span className={`dot ${a.tools.includes(t) ? "on" : "off"}`} title={a.tools.includes(t) ? "allowed" : "denied"} />
                  </td>
                ))}
                <td className="center">{a.critical ? "yes" : "no"}</td>
                <td className="small">{a.doc_types.join(", ") || "none"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
