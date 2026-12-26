import React, { useState } from "react";
import { control } from "./api.js";
import Investigate from "./pages/Investigate.jsx";
import Claims from "./pages/Claims.jsx";
import Trace from "./pages/Trace.jsx";
import Review from "./pages/Review.jsx";
import Registry from "./pages/Registry.jsx";
import Audit from "./pages/Audit.jsx";
import Ingestion from "./pages/Ingestion.jsx";
import ApiReference from "./pages/ApiReference.jsx";
import KnowledgeBase from "./pages/KnowledgeBase.jsx";
import CheckUnderstanding from "./pages/CheckUnderstanding.jsx";

export const DEMO_USERS = [
  { id: "an-patel", label: "Asha Patel · Claims analyst (CLM-2601–2604)" },
  { id: "an-brooks", label: "Leo Brooks · Claims analyst (CLM-2501, 2605, 2606)" },
  { id: "cp-okafor", label: "Dr Ada Okafor · Claims professional (reviewer)" },
  { id: "op-chen", label: "Jordan Chen · Platform operator" },
  { id: "aud-lin", label: "Mei Lin · Compliance auditor" },
];

const MENU = [
  { key: "investigate", label: "Investigate a claim", icon: "◎" },
  { key: "claims", label: "Claims", icon: "▤" },
  { key: "trace", label: "Run trace", icon: "⇢" },
  { key: "review", label: "Human review", icon: "✎" },
  { key: "registry", label: "Agent registry", icon: "⛨" },
  { key: "audit", label: "Audit trail", icon: "☰" },
  { key: "ingest", label: "Ingestion pipeline", icon: "⇊" },
  { key: "api", label: "API reference", icon: "</>" },
];

const KB_MENU = [
  { key: "kb-about", label: "About this Project", icon: "ⓘ" },
  { key: "kb-glossary", label: "Term Glossary", icon: "Aa" },
  { key: "kb-tools", label: "Tools & Frameworks", icon: "⚙" },
  { key: "kb-code", label: "Explain the Code", icon: "{ }" },
];

export default function App() {
  const [view, setView] = useState("investigate");
  const [userId, setUserId] = useState("an-patel");
  const [session, setSession] = useState(null);
  const [loginError, setLoginError] = useState("");
  const [menuOpen, setMenuOpen] = useState(true);
  const [preselect, setPreselect] = useState(null);

  async function signIn(id) {
    setUserId(id);
    const res = await control.login(id);
    if (res.ok) {
      setSession(res.data);
      setLoginError("");
    } else {
      setSession(null);
      setLoginError(res.data?.detail || "sign-in failed");
    }
  }

  // Sign in once on load, so the first screen is never empty.
  React.useEffect(() => { signIn("an-patel"); }, []);

  const roles = session?.roles || [];

  function openInvestigation(claimId) {
    setPreselect(claimId);
    setView("investigate");
  }

  function Item({ item }) {
    const active = view === item.key;
    return (
      <button className={`nav-item ${active ? "active" : ""}`} onClick={() => setView(item.key)}>
        <span className="nav-icon">{item.icon}</span>
        <span>{item.label}</span>
      </button>
    );
  }

  const kbActive = KB_MENU.some((k) => k.key === view);

  return (
    <div className={`shell ${menuOpen ? "" : "collapsed"}`}>
      <aside className="sidebar">
        <div className="brand">
          <div className="logo">MAC</div>
          <div>
            <div className="brand-title">Multi-Agent Claims</div>
            <div className="brand-sub">Chapter 92 · Insurance claims</div>
          </div>
        </div>

        <nav className="menu">
          <div className="menu-label">Workspace</div>
          {MENU.map((item) => <Item key={item.key} item={item} />)}

          <div className="menu-label">Knowledge Base</div>
          <div className={`kb-group ${kbActive ? "open" : ""}`}>
            {KB_MENU.map((item) => <Item key={item.key} item={item} />)}
          </div>
        </nav>

        <div className="menu-bottom">
          <button className={`nav-item ${view === "check" ? "active" : ""}`} onClick={() => setView("check")}>
            <span className="nav-icon">✓</span>
            <span>Check My Understanding</span>
          </button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button className="ghost" onClick={() => setMenuOpen(!menuOpen)} aria-label="toggle menu">☰</button>
          <div className="signin">
            <select value={userId} onChange={(e) => signIn(e.target.value)} aria-label="demo identity">
              {DEMO_USERS.map((u) => <option key={u.id} value={u.id}>{u.label}</option>)}
            </select>
            {session ? (
              <span className="chip">{session.display_name} · {roles.join(", ")}</span>
            ) : (
              <span className="chip warn">{loginError || "signing in…"}</span>
            )}
            <span className="chip subtle"><a href="http://localhost:8102/docs" target="_blank" rel="noreferrer">Control Swagger</a></span>
            <span className="chip subtle"><a href="http://localhost:8103/docs" target="_blank" rel="noreferrer">Data Swagger</a></span>
          </div>
        </header>

        <main className="content" key={view}>
          {view === "investigate" && <Investigate session={session} preselect={preselect} onConsumed={() => setPreselect(null)} />}
          {view === "claims" && <Claims session={session} onInvestigate={openInvestigation} />}
          {view === "trace" && <Trace session={session} />}
          {view === "review" && <Review session={session} />}
          {view === "registry" && <Registry session={session} />}
          {view === "audit" && <Audit session={session} />}
          {view === "ingest" && <Ingestion session={session} />}
          {view === "api" && <ApiReference />}
          {view.startsWith("kb-") && <KnowledgeBase section={view} />}
          {view === "check" && <CheckUnderstanding />}
        </main>
      </div>
    </div>
  );
}
