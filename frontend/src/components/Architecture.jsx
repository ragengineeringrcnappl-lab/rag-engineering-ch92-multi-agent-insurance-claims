import React from "react";

// Animated architecture diagram. Packets travel along the delegation path; the verifier sits between
// the specialists and the supervisor, and the control plane only governs runs and reviews.
export default function Architecture() {
  return (
    <svg className="arch" viewBox="0 0 960 360" role="img" aria-label="Planner, specialist agents, verifier, supervisor and control plane">
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" fill="#64748b" />
        </marker>
        <linearGradient id="g1" x1="0" x2="1"><stop offset="0" stopColor="#0ea5e9" /><stop offset="1" stopColor="#6366f1" /></linearGradient>
        <linearGradient id="g2" x1="0" x2="1"><stop offset="0" stopColor="#f59e0b" /><stop offset="1" stopColor="#ef4444" /></linearGradient>
        <linearGradient id="g3" x1="0" x2="1"><stop offset="0" stopColor="#10b981" /><stop offset="1" stopColor="#14b8a6" /></linearGradient>
      </defs>

      <rect x="16" y="16" width="620" height="200" rx="18" className="zone" />
      <text x="36" y="44" className="zone-label">DATA PLANE · LangGraph workflow · :8103</text>
      <rect x="16" y="236" width="928" height="110" rx="18" className="zone" />
      <text x="36" y="264" className="zone-label">CONTROL PLANE · manifest, traces, review, audit · :8102</text>

      <g className="node"><rect x="36" y="70" width="120" height="54" rx="12" fill="url(#g1)" /><text x="96" y="94" textAnchor="middle">Planner</text><text x="96" y="111" textAnchor="middle" className="sub">claim.lookup</text></g>
      <g className="node"><rect x="186" y="54" width="170" height="36" rx="10" fill="url(#g1)" /><text x="271" y="77" textAnchor="middle">Policy clauses</text></g>
      <g className="node"><rect x="186" y="98" width="170" height="36" rx="10" fill="url(#g1)" /><text x="271" y="121" textAnchor="middle">Endorsements</text></g>
      <g className="node"><rect x="186" y="142" width="170" height="36" rx="10" fill="url(#g1)" /><text x="271" y="165" textAnchor="middle">Doc examiner · Chronology</text></g>
      <g className="node"><rect x="380" y="98" width="110" height="54" rx="12" fill="url(#g2)" /><text x="435" y="122" textAnchor="middle">Verifier</text><text x="435" y="139" textAnchor="middle" className="sub">re-reads locators</text></g>
      <g className="node"><rect x="514" y="98" width="110" height="54" rx="12" fill="url(#g3)" /><text x="569" y="122" textAnchor="middle">Supervisor</text><text x="569" y="139" textAnchor="middle" className="sub">verified only</text></g>
      <g className="node"><rect x="36" y="154" width="120" height="46" rx="12" fill="#334155" /><text x="96" y="176" textAnchor="middle">pgvector</text><text x="96" y="191" textAnchor="middle" className="sub">scoped search</text></g>

      <g className="node"><rect x="60" y="270" width="200" height="54" rx="12" fill="#6366f1" /><text x="160" y="294" textAnchor="middle">Agent manifest</text><text x="160" y="311" textAnchor="middle" className="sub">least privilege per agent</text></g>
      <g className="node"><rect x="290" y="270" width="200" height="54" rx="12" fill="#6366f1" /><text x="390" y="294" textAnchor="middle">Run trace</text><text x="390" y="311" textAnchor="middle" className="sub">append-only state events</text></g>
      <g className="node"><rect x="520" y="270" width="200" height="54" rx="12" fill="#6366f1" /><text x="620" y="294" textAnchor="middle">Human review</text><text x="620" y="311" textAnchor="middle" className="sub">signed, separated duties</text></g>
      <g className="node"><rect x="750" y="270" width="170" height="54" rx="12" fill="#6366f1" /><text x="835" y="294" textAnchor="middle">Audit</text><text x="835" y="311" textAnchor="middle" className="sub">auditors only</text></g>

      <path id="p1" d="M156 97 L186 72" className="edge" markerEnd="url(#arrow)" />
      <path id="p2" d="M156 97 L186 116" className="edge" markerEnd="url(#arrow)" />
      <path id="p3" d="M156 97 L186 160" className="edge" markerEnd="url(#arrow)" />
      <path id="p4" d="M356 72 L380 116" className="edge" markerEnd="url(#arrow)" />
      <path id="p5" d="M356 116 L380 116" className="edge" markerEnd="url(#arrow)" />
      <path id="p6" d="M356 160 L380 124" className="edge" markerEnd="url(#arrow)" />
      <path id="p7" d="M490 125 L514 125" className="edge" markerEnd="url(#arrow)" />
      <path id="p8" d="M569 152 L569 200 L620 236" className="edge cross" markerEnd="url(#arrow)" />

      <circle r="5" className="packet"><animateMotion dur="3.6s" repeatCount="indefinite"><mpath href="#p1" /></animateMotion></circle>
      <circle r="5" className="packet alt"><animateMotion dur="3.6s" begin="1.2s" repeatCount="indefinite"><mpath href="#p4" /></animateMotion></circle>
      <circle r="5" className="packet"><animateMotion dur="3.6s" begin="2.4s" repeatCount="indefinite"><mpath href="#p7" /></animateMotion></circle>

      <text x="480" y="354" textAnchor="middle" className="caption">Agents return evidence objects, never conclusions. Only the supervisor publishes, and only what the verifier accepted.</text>
    </svg>
  );
}
