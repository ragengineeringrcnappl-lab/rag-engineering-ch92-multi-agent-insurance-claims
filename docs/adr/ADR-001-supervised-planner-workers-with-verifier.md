# ADR-001: Supervised planner and specialist workers with a verifier, on shared state

Status: accepted for this project. Numbers come from `docs/evaluation_results.json` (10 synthetic cases, one run each).

## Context

The PRD (Chapter 92, sections 6 and 11) asks for a planner, specialist workers, an evidence verifier and a supervisor,
compared against two baselines: one RAG agent with sequential tools, and a deterministic rule. It also names a
blackboard pattern with event-driven workers as an alternative. The system must reject fabricated locators, surface
contradictions, keep shared state append-only, and never let a specialist escalate its permissions.

## Decision

Use a LangGraph `StateGraph` that runs:

`plan -> policy_clause -> endorsement -> document_examiner -> chronology -> verifier -> conflict_detector -> supervisor -> finalize`

* Each specialist returns **evidence objects** (sentence, locator, version, facts), never free-form conclusions.
* All reads and writes go through a **ToolGateway** that checks the agent manifest, the task grant, cancellation,
  deadline, action count, task cost and run cost, and applies dev-only fault injection.
* Shared state is a **blackboard** that is an append-only event log with schema validation, no overwrites, no
  impersonation, redaction on write, and sealing at the end of the run. It is persisted to `runs.state_events`.
* The **verifier** re-fetches every locator. The **supervisor** cannot publish a finding unless every cited id is
  verified (the guard is in `supervisor_agent.execute`).
* Critical tasks (policy clauses, verifier, supervisor) stop the run on failure. Non-critical tasks leave a limitation.

The control plane publishes the manifest, shows traces, records signed human decisions, and cancels runs.

## Alternatives considered

| Option | What it is | Result here |
|---|---|---|
| Baseline A | One agent, all read tools, top-k = 4, no verifier | Built and measured (`single_agent`). |
| Baseline B | Deterministic rule on the claim record | Built and measured (`deterministic`). |
| Blackboard with event-driven workers | Workers subscribe to state changes | Not built. The chosen design already uses a blackboard, but workers are scheduled by the graph so that deadlines and budgets stay deterministic and easy to test. |
| Debate between specialists | Agents argue until they agree | Not built. The PRD allows it only when disagreement resolution is measurably worth its cost. The conflict detector surfaces conflicts for a human instead. |

## Measured trade-offs (10 cases)

| Variant | Task success | Evidence precision | Conflict recall | Mean tool calls | Mean tool cost (units) |
|---|---|---|---|---|---|
| multi_agent | 1.0 | 1.0 | 1.0 | 31.4 | 0.0226 |
| multi_agent without verifier | 0.9 | 1.0 | 0.0 | 17.0 | 0.0165 |
| multi_agent without endorsement agent | 0.7 | 0.8 | 0.0 | 29.2 | 0.0183 |
| single_agent (baseline A) | 0.8 | 0.9 | 0.0 | 3.8 | 0.0040 |
| deterministic (baseline B) | 0.7 | n/a | 0.0 | 0 | 0 |

The multi-agent pattern makes about 8 times the tool calls of the single agent and spends about 5.6 times the tool cost units in this setting. It buys the
contradiction and boundary cases and the endorsement reasoning. The verifier is also the only component that feeds the
conflict detector, so removing it removes conflict detection.

## When to prefer a single agent

Use one agent with sequential tools when the question touches one document type, when latency and cost matter more than
coverage, or when there are no endorsements or competing sources. Add specialists only when a measured gap remains.

## Consequences

* Every finding is traceable to a quote, a locator and a document version, and to the agents that produced it.
* Adding a specialist means adding one file under `app/agents/`, one manifest entry and one graph node.
* The verifier and the conflict detector are coupled through verified status. This is intentional, and the ablation
  shows it.
* The verdict rules are deterministic and small. They are a teaching model, not a coverage engine.

## Production notes

* Replace HMAC signing of approvals with an asymmetric key in Azure Key Vault, so verifiers cannot mint approvals.
* Replace the demo identity provider with Microsoft Entra ID (OIDC) and keep the claim names.
* Azure text-embedding-3-large (1536 dimensions) and a chat deployment are behind feature flags; they were not run here.
