// Knowledge Base content: about, glossary, tools and frameworks, code walkthrough, and quizzes.
// Every file path below exists in this project. Claims, policies and documents are synthetic.

export const ABOUT = {
  title: "Multi-Agent Insurance Claims",
  summary:
    "A claims investigation assistant for property and casualty insurance. A planner splits one coverage question into bounded tasks. " +
    "Specialist agents read the policy wording, endorsements, adjuster reports and correspondence. A verifier re-reads every source. " +
    "A supervisor publishes only verified findings and flags conflicts. A claims professional makes the decision. Based on Chapter 92 of Complete RAG Engineering.",
  goals: [
    "Compare a planner with specialist workers against a single-agent baseline and a deterministic rule, on the same claims.",
    "Give every agent a typed contract, a tool allowlist, a deadline, a retry ceiling and a cost budget.",
    "Keep shared state schema-validated and append-only, so no agent silently overwrites another agent's evidence.",
    "Reject fabricated or inaccessible source locators, and surface contradictions instead of resolving them silently.",
    "Keep the final decision with an authorised human, with a signed record.",
  ],
  personas: [
    ["Claims analyst", "Asks coverage questions on the claims assigned to them and reads the brief."],
    ["Coverage specialist", "Reviews the cited clauses and endorsements behind a recommendation."],
    ["Claims professional", "Accepts, rejects or requests more evidence for a brief. Cannot decide their own run."],
    ["Platform operator", "Runs ingestion and can cancel runs. Does not see claim decisions."],
    ["Compliance auditor", "Reads the append-only audit trail and the agent manifest."],
  ],
  acceptance: [
    ["Contract", "Every agent result validates against its schema.", "backend/app/orchestration/state.py, tests/test_orchestration_units.py"],
    ["Budget", "No task exceeds its deadline or action or cost budget.", "backend/app/orchestration/context.py, task_runner.py"],
    ["Dedup", "Duplicate evidence is merged without losing provenance.", "backend/app/agents/verifier_agent.py find_duplicate_groups"],
    ["Locator", "A fabricated or inaccessible source locator is rejected.", "backend/app/agents/verifier_agent.py verify_one"],
    ["Conflict", "Conflicting policy evidence is surfaced, not silently resolved.", "backend/app/agents/conflict_detector_agent.py"],
    ["Cancel", "Cancellation stops outstanding work and prevents late writes.", "live test: test_cancellation_stops_a_running_investigation"],
    ["Supervisor", "The supervisor cannot publish unsupported findings.", "backend/app/agents/supervisor_agent.py"],
    ["Evaluation", "Quality, latency and cost are reported against both baselines.", "docs/evaluation.md"],
  ],
  architecture: [
    "Data plane (FastAPI, :8103): LangGraph workflow, specialist agents, verifier, pgvector retrieval, shared state.",
    "Control plane (FastAPI, :8102): identity, agent manifest, run traces, cancellation, signed review, audit reads.",
    "PostgreSQL 17 with pgvector: claims, runs, state events (append-only), approvals (append-only) and audit (append-only).",
    "Frontend (React, nginx, :8201): the workspace and this Knowledge Base. It calls both services through nginx prefixes.",
  ],
  limitations: [
    "Synthetic corpus of 7 claims and 24 documents. Results are for teaching, not for claims handling.",
    "The offline hashing embedder is lexical. Azure text-embedding-3-large is wired behind a flag and was not run here.",
    "Demo sign-in has no passwords. Production needs Microsoft Entra ID (OIDC).",
    "Bicep in deploy/azure is not validated: no Azure CLI was available when this was built.",
    "Verdict rules are deterministic and small. They show the pattern; a real coverage engine needs far more wording.",
  ],
};

export const GLOSSARY = [
  ["Agent", "A component with one job, a tool allowlist and a typed output. Here: planner, eight specialists and the baseline."],
  ["Planner", "Turns one claim question into bounded AgentTask objects. It reads the claim only (claim.lookup)."],
  ["Specialist", "A worker that retrieves one slice of evidence, such as policy clauses or endorsements, and returns evidence objects."],
  ["Supervisor", "The only agent that publishes findings. It publishes only findings that cite verified evidence."],
  ["Verifier", "Re-reads every evidence locator in the source and rejects anything fabricated, inaccessible or mismatched."],
  ["Shared state", "The blackboard for one run. An append-only event log that every agent writes through the gateway."],
  ["Evidence object", "A sentence-level observation with source ID, version, locator, quote, method, confidence and access scope."],
  ["Locator", "Where a quote lives: a section and a page in one document version. The verifier re-fetches it."],
  ["Provenance", "The chain from a finding to its evidence, to the document version and locator. Kept when duplicates merge."],
  ["Quarantine", "Holding back a chunk that matches a prompt-injection pattern. It is stored for audit but never retrieved."],
  ["Prompt injection", "Instructions hidden in untrusted text, such as a photo log, that try to change the agent's behaviour."],
  ["Least privilege", "Each agent type has a manifest of tools. A task can be granted a subset, never more."],
  ["Tool gateway", "The single place that checks permissions, cancellation, deadline, budgets and fault injection before each call."],
  ["Task contract", "AgentTask: objective, allowed tools, deadline, retry budget, cost cap and action cap."],
  ["Retry budget", "How many times a transient failure may be retried. Only transient errors are retried."],
  ["Cost and action budget", "Caps on money-like tool cost and on the number of tool calls for one task, plus a run-level cap."],
  ["Cancellation and sealing", "A cancel flag stops work. Sealing closes the state so a late write is refused."],
  ["Conflict", "Two verified facts that disagree, such as two limits for the same peril. It is flagged, not resolved."],
  ["Peril", "The cause of loss the policy covers or excludes, such as water discharge, flood, sewer backup or theft."],
  ["Endorsement", "A policy amendment that can add coverage or change a limit. It can reconcile an exclusion."],
  ["Policy period", "The dates a policy is in force. A loss outside it is excluded."],
  ["Adjuster report", "The field report that records cause of loss and inspection. Its absence routes a claim to review."],
  ["Ablation", "Removing one component to measure what it contributes, such as the verifier or the endorsement agent."],
  ["Baseline", "A simpler comparison system: single agent (A) or deterministic rule (B)."],
  ["Unsupported conclusion rate", "Share of published verdicts with no cited quote that is really in the source."],
  ["pgvector", "A PostgreSQL extension that stores vectors and searches them by distance."],
  ["HNSW index", "A graph index for approximate nearest-neighbour search. Used on the chunk embeddings."],
  ["Embedding", "A vector that places text in a space where similar text is close. Here 1536 dimensions."],
  ["Chunk", "A piece of a document section that is embedded and retrieved as one unit."],
  ["Separation of duties", "The analyst who requested a run cannot approve its brief."],
  ["Signed approval", "A reviewer decision with an HMAC over the record. Changing the record breaks the signature."],
  ["Append-only", "A table where a database trigger rejects UPDATE and DELETE."],
  ["LangGraph", "A library for stateful workflows as graphs with conditional edges. It drives the investigation."],
];

export const TOOLS = [
  {
    group: "Agent orchestration",
    items: [
      ["LangGraph", "Runs the investigation as a StateGraph with conditional edges and stop routing.", "backend/app/workflows/investigation_graph.py"],
      ["LangChain core", "The Embeddings interface that both the offline and the Azure embedder implement.", "backend/app/llm/embeddings.py"],
      ["LangChain text splitters", "RecursiveCharacterTextSplitter for chunking sections at paragraph and sentence boundaries.", "backend/app/ingestion/chunking.py"],
      ["LangChain OpenAI", "AzureOpenAIEmbeddings and AzureChatOpenAI, behind feature flags.", "backend/app/llm/embeddings.py, backend/app/llm/answerer.py"],
    ],
  },
  {
    group: "Backend services",
    items: [
      ["Python 3.12", "Runtime for both services, the agents and the tests.", "backend/Dockerfile"],
      ["FastAPI", "Two services with summaries, tags, response models and error responses on every operation.", "backend/app/data_plane/api.py, backend/app/control_plane/api.py"],
      ["Pydantic v2", "Typed contracts: AgentTask, EvidenceObject, AgentResult, Finding, Conflict.", "backend/app/models.py"],
      ["Uvicorn", "ASGI server for both services.", "docker-compose.yml"],
    ],
  },
  {
    group: "Data",
    items: [
      ["PostgreSQL 17", "Claims, documents, chunks, runs, state events, approvals and audit in four schemas.", "backend/app/db/schema.sql"],
      ["pgvector (HNSW)", "Cosine search over 1536-dimension chunk embeddings, filtered by scope before ranking.", "backend/app/retrieval/index.py PgIndex"],
      ["psycopg 3 and psycopg-pool", "Database driver and connection pool.", "backend/app/data_plane/api.py"],
      ["Append-only triggers", "Reject UPDATE and DELETE on state events, approvals and audit.", "backend/app/db/schema.sql"],
    ],
  },
  {
    group: "Security",
    items: [
      ["HMAC-SHA256 tokens", "Signed bearer tokens for sign-in, and signed approval records.", "backend/app/security/tokens.py, signing.py"],
      ["Tool manifest", "Least-privilege allowlist per agent. Grants may only narrow it.", "backend/app/security/permissions.py"],
      ["Injection scanner", "Regex patterns that quarantine suspicious chunks at ingestion.", "backend/app/security/injection.py"],
      ["Redaction", "Masks SSNs and account numbers before text enters shared state.", "backend/app/security/redaction.py"],
    ],
  },
  {
    group: "Frontend",
    items: [
      ["React 18", "The workspace, Knowledge Base and quizzes.", "frontend/src/App.jsx"],
      ["Vite 5", "Build and dev server.", "frontend/vite.config.js"],
      ["Plain CSS and SVG", "Animations, the architecture diagram and the stepper. No chart library.", "frontend/src/styles.css, components/Architecture.jsx"],
      ["nginx 1.27", "Serves the built UI and proxies /api/control and /api/data.", "frontend/nginx.conf"],
    ],
  },
  {
    group: "Testing, delivery and cloud",
    items: [
      ["pytest and httpx", "Unit tests with no network, and live end-to-end tests when LIVE_STACK=1.", "backend/tests"],
      ["Docker and Compose", "One command: docker compose up --build.", "docker-compose.yml"],
      ["Playwright (Python)", "Captures the screenshots in docs/screenshots.", "scripts/take_screenshots.py"],
      ["Azure Container Apps, PostgreSQL Flexible Server, Azure OpenAI, Key Vault", "Target deployment. Written, not validated.", "deploy/azure/main.bicep"],
    ],
  },
];

export const CODE_GUIDE = [
  { title: "1. The browser asks a question", file: "frontend/src/pages/Investigate.jsx run() -> frontend/src/api.js data.investigate", text: "The form posts claim_id, question, mode, ablations and the optional fault hook to POST /api/data/v1/investigations." },
  { title: "2. Authenticate and check scope", file: "backend/app/security/auth.py, backend/app/data_plane/api.py start_investigation", text: "The bearer token is verified with HMAC. Only analysts or claims professionals may start a run, and an analyst only for claims in their scope. Otherwise the answer is 404." },
  { title: "3. Create the run row", file: "backend/app/data_plane/service.py create_run, load_claim", text: "A run ID is created and the request configuration is stored, without the question text. Only its SHA-256 is kept." },
  { title: "4. The planner delegates", file: "backend/app/workflows/investigation_graph.py _plan_node -> backend/app/agents/planner_agent.py build_tasks", text: "The planner reads the claim through its gateway and builds one AgentTask per specialist. Each task's grant is validated against that agent's manifest, so nothing is escalated." },
  { title: "5. Each task runs under a contract", file: "backend/app/orchestration/task_runner.py run_task", text: "The task runner checks cancellation and the deadline, runs the agent, retries only transient errors within the retry budget, and records a task_result event whatever the outcome." },
  { title: "6. Every tool call goes through the gateway", file: "backend/app/orchestration/context.py ToolGateway.call and backend/app/security/permissions.py authorize", text: "Each call is checked for permission, cancellation, deadline, action count, task cost and run cost. Fault injection and simulated latency are applied here too." },
  { title: "7. A specialist retrieves and extracts", file: "backend/app/agents/policy_clause_agent.py and backend/app/agents/toolkit.py evidence_from_hits", text: "The specialist searches its document types and splits chunks into sentences. Rules in ingestion/facts.py turn each sentence into facts such as clause, peril, limit or date. No model writes the facts." },
  { title: "8. Retrieval is scoped before ranking", file: "backend/app/retrieval/index.py PgIndex.search", text: "The pgvector query filters by policy, claim, document type, embedding model and the quarantine flag, then ranks by cosine distance over the HNSW index." },
  { title: "9. Evidence enters shared state", file: "backend/app/orchestration/state.py SharedState.append and PgSink", text: "The state validates the payload, refuses overwrites and writes under another agent's ID, redacts quotes, refuses writes after cancellation or sealing, and appends one row to runs.state_events." },
  { title: "10. The verifier re-reads the source", file: "backend/app/agents/verifier_agent.py execute, verify_one", text: "Duplicates are merged with provenance. Each remaining evidence object is re-fetched at its locator and checked for existence, quarantine, claim scope, scope type, version and quote." },
  { title: "11. Conflicts are surfaced", file: "backend/app/agents/conflict_detector_agent.py detect", text: "Two verified limits for the same peril from different sources, a grant and an exclusion without an endorsement, or a loss date mismatch become conflict events for a human." },
  { title: "12. The supervisor decides and publishes", file: "backend/app/agents/supervisor_agent.py decide and execute", text: "decide() applies the rules: outside period, exclusion, endorsement reconciliation, missing grant, conflicts, missing adjuster report, then covered with its limit. A finding is published only if every cited id is verified." },
  { title: "13. Seal, persist and queue for review", file: "backend/app/data_plane/service.py _summarise and persist", text: "The state is sealed, the result and metrics are stored, the run is marked completed, stopped or cancelled, and a pending review row and an audit row are written." },
  { title: "14. A claims professional decides", file: "backend/app/control_plane/api.py decide_review and backend/app/control_plane/store.py decide_review", text: "The control plane refuses the requester, signs the decision with HMAC, appends it to runs.approvals and updates the review status. The audit trail records it." },
];

export const QUIZZES = {
  about: {
    title: "About this project",
    questions: [
      { question: "Which component decides whether a finding may be published?", options: ["The planner", "The supervisor, and only when every cited evidence id is verified", "The chronology agent", "The browser"], answer: 1, explain: "The supervisor publishes findings; its guard refuses any finding that cites an unverified or unknown evidence id." },
      { question: "Who makes the final claim decision?", options: ["The supervisor agent", "A claims professional who is not the requester", "The embedding model", "The analyst who started the run"], answer: 1, explain: "The brief is advice. A claims professional decides, and the separation-of-duties rule blocks the requester." },
      { question: "What does the single-agent baseline lack?", options: ["Retrieval", "A verifier and a conflict detector", "A database", "A UI"], answer: 1, explain: "Baseline A retrieves and decides alone. Without a verifier its findings are published unverified." },
      { question: "Why are the planner's tools limited to claim.lookup?", options: ["It is faster", "Least privilege: planning needs only the claim record", "pgvector requires it", "It reduces cost to zero"], answer: 1, explain: "Each agent type gets the tools its job needs. The planner needs the claim, not the index." },
      { question: "What is the purpose of the endorsement specialist?", options: ["To change the claim amount", "To review endorsements that can add coverage or change limits", "To approve payments", "To write the UI"], answer: 1, explain: "Endorsements can reconcile exclusions and change limits, so they are reviewed separately." },
      { question: "Which PRD criterion is tested by a fabricated locator?", options: ["Duplicate merge", "Source locator rejection", "Cancellation", "Ingestion idempotency"], answer: 1, explain: "The verifier rejects any locator that does not exist or whose quote is not in the source." },
      { question: "What is out of scope for this project?", options: ["Evidence discovery", "Autonomous approval, denial or payment", "Conflict detection", "Chronology extraction"], answer: 1, explain: "The PRD excludes autonomous claim decisions and payments. The system only recommends." },
    ],
  },
  glossary: {
    title: "Term glossary",
    questions: [
      { question: "What is a quarantined chunk?", options: ["A deleted document", "A chunk kept for audit but never retrieved, because it looks like prompt injection", "An embedding with zero length", "A verified citation"], answer: 1, explain: "Quarantine holds suspicious text back from retrieval while keeping it for audit." },
      { question: "What does 'append-only' mean for shared state?", options: ["Events can be edited later", "A new event is added; earlier observations are never updated or deleted", "Events are deleted after the run", "Only the UI can write"], answer: 1, explain: "A database trigger rejects UPDATE and DELETE on the event log." },
      { question: "What is a locator?", options: ["A GPS position", "A section and page that identify where a quote lives in one document version", "A vector index", "A token"], answer: 1, explain: "The verifier uses the locator to re-read the source." },
      { question: "What is an ablation run?", options: ["A run with the verifier removed to measure its contribution", "A deleted run", "A run with no claim", "A backup"], answer: 0, explain: "Ablation removes one component so you can see what it adds." },
      { question: "What does 'exclusion' mean in a policy?", options: ["A clause that says the peril is not covered", "A grant of extra money", "A test case", "A user role"], answer: 0, explain: "An exclusion removes coverage for a peril, unless an endorsement reconciles it." },
      { question: "What is the cost cap on an AgentTask?", options: ["The model's price per token", "The maximum tool cost one task may spend", "The claim amount", "The number of users"], answer: 1, explain: "The gateway refuses a tool call that would exceed the task's max_cost." },
      { question: "What is a conflict in this system?", options: ["A failed login", "Verified facts that disagree, flagged for a human rather than resolved", "A Git merge error", "A duplicate run"], answer: 1, explain: "Conflicts are surfaced, never silently resolved." },
    ],
  },
  tools: {
    title: "Tools and frameworks",
    questions: [
      { question: "Which framework drives the investigation as a graph with conditional edges?", options: ["Vite", "LangGraph", "nginx", "pytest"], answer: 1, explain: "LangGraph's StateGraph routes each node and stops on critical failures." },
      { question: "Which index type does the chunk table use for approximate nearest-neighbour search?", options: ["B-tree", "GIN", "HNSW", "Hash"], answer: 2, explain: "The chunks table uses an HNSW index with cosine operators." },
      { question: "Which library splits sections into chunks?", options: ["LangChain text splitters", "Vite", "psycopg", "Playwright"], answer: 0, explain: "RecursiveCharacterTextSplitter in ingestion/chunking.py." },
      { question: "How are approval records protected against change?", options: ["Encryption with a password", "An HMAC-SHA256 signature over the record", "A CAPTCHA", "They are not protected"], answer: 1, explain: "Any change to the record breaks the signature." },
      { question: "What does nginx do in this stack?", options: ["Trains embeddings", "Serves the UI and proxies /api/control and /api/data", "Runs the planner", "Stores claims"], answer: 1, explain: "frontend/nginx.conf maps the API prefixes to the two services." },
      { question: "Which Azure service is the target for the embedding model?", options: ["Azure Blob Storage", "Azure OpenAI with text-embedding-3-large", "Azure DNS", "Azure Monitor only"], answer: 1, explain: "The embedding model is text-embedding-3-large at 1536 dimensions, behind FF_AZURE_EMBEDDINGS_ENABLED." },
      { question: "Which tool captures the screenshots in docs/screenshots?", options: ["Playwright via scripts/take_screenshots.py", "pytest", "Docker", "Bicep"], answer: 0, explain: "The script drives Chromium against the running UI." },
    ],
  },
  code: {
    title: "Explain the code",
    questions: [
      { question: "Which function refuses a tool call outside the agent's manifest?", options: ["ToolGateway.call via security/permissions.py authorize", "render_chart", "ingest", "decide_review"], answer: 0, explain: "authorize() checks the manifest and the task grant before any dispatch." },
      { question: "Where are retries decided?", options: ["In the browser", "In orchestration/task_runner.py, only for transient errors within the retry budget", "In nginx", "In the verifier"], answer: 1, explain: "run_task retries TransientToolError only while attempts and deadline allow." },
      { question: "Which step re-reads each source before a finding can be published?", options: ["The planner", "The verifier (verify_one)", "The ingestion pipeline", "The UI"], answer: 1, explain: "verify_one re-fetches the locator and compares the quote with the source." },
      { question: "Where is the decision rule 'outside policy period' implemented?", options: ["agents/supervisor_agent.py decide()", "frontend/src/App.jsx", "docker-compose.yml", "schema.sql"], answer: 0, explain: "decide() checks the verified policy period first." },
      { question: "What stops a cancelled run from writing evidence later?", options: ["The browser closing", "SharedState.append asks the cancel guard before every write", "A cron job", "pgvector"], answer: 1, explain: "The guard reads runs.investigation_runs.cancel_requested before each agent write." },
      { question: "Which file holds the ingestion rules that create clause facts?", options: ["ingestion/facts.py", "frontend/src/content/kb.js", "deploy/azure/main.bicep", "nginx.conf"], answer: 0, explain: "extract_facts() maps sentences to clause, peril, limit, date and topic." },
      { question: "Where is the signed review written?", options: ["The browser's local storage", "control_plane/store.py decide_review, appended to runs.approvals", "claims.chunks", "scripts/take_screenshots.py"], answer: 1, explain: "The decision is signed and inserted into the append-only approvals table." },
    ],
  },
};
