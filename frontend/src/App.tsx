import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  Activity, BookOpen, Braces, ChevronRight, CircleHelp, Code2, Database, ExternalLink,
  FileText, Layers, LogOut, Search, ShieldCheck, Sparkles, Square, Trash2, Upload, X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import Knowledge from "./Knowledge";
import { Pipeline } from "./Pipeline";
import Quiz from "./Quiz";
import BookLink from "./BookLink";
import {
  allowedClassifications, describeOutcome, formatStatus, runningStage, validateFile, validatePaste,
} from "./logic";
import { isActive } from "./types";
import type {
  ApiOperation, Classification, DocumentDetail, DocumentSummary, Job, SearchHit, SearchResponse, Session,
} from "./types";

const KNOWLEDGE_PAGES = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"];
const WRITER_ROLES = ["contributor", "steward"];

const message = (failure: unknown, fallback: string) => (failure instanceof Error ? failure.message : fallback);

function Badge({ status }: { status: string }) {
  return <span className={`status status-${status}`}><span />{formatStatus(status)}</span>;
}

function ClassBadge({ value }: { value: Classification }) {
  return <span className={`classification cls-${value}`}>{value}</span>;
}

function Bar({ value, max }: { value: number; max: number }) {
  return <span className="mini-bar" aria-hidden="true"><span style={{ width: `${max ? Math.max(4, (value / max) * 100) : 0}%` }} /></span>;
}

export default function App() {
  const [page, setPage] = useState("Ingest Lab");
  const [key, setKey] = useState("");
  const [keyDraft, setKeyDraft] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selectedJobId, setSelectedJobId] = useState("");
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [selectedDocId, setSelectedDocId] = useState("");
  const [docDetail, setDocDetail] = useState<DocumentDetail | null>(null);
  const [mode, setMode] = useState<"paste" | "upload">("paste");
  const [filename, setFilename] = useState("leave-policy.md");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [classification, setClassification] = useState<Classification>("internal");
  const [purpose, setPurpose] = useState("Load reference material for retrieval");
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(3);
  const [results, setResults] = useState<SearchHit[] | null>(null);
  const [module, setModule] = useState("pipeline");
  const [source, setSource] = useState("");
  const [operations, setOperations] = useState<ApiOperation[]>([]);
  const [swagger, setSwagger] = useState(false);

  const api = useCallback(async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const isForm = init?.body instanceof FormData;
    const response = await fetch(path, {
      ...init,
      headers: { ...(isForm ? {} : { "Content-Type": "application/json" }), "X-API-Key": key, ...init?.headers },
    });
    const data = response.status === 204 ? null : await response.json();
    if (!response.ok) throw new Error(`${data?.error?.code || response.status}: ${data?.error?.message || "Request failed"}`);
    return data as T;
  }, [key]);

  const refreshDocuments = useCallback(async () => {
    try {
      setDocuments(await api<DocumentSummary[]>("/api/v1/documents"));
    } catch (failure) {
      setError(message(failure, "Document refresh failed"));
    }
  }, [api]);

  useEffect(() => {
    if (!session) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      let active = false;
      try {
        const result = await api<Job[]>("/api/v1/ingestions");
        if (!disposed) { setJobs(result); active = result.some(isActive); }
      } catch (failure) {
        if (!disposed) setError(message(failure, "Job refresh failed"));
      }
      if (!disposed) timer = setTimeout(() => { void refresh(); }, active ? 400 : 3000);
    };
    void refresh();
    return () => { disposed = true; clearTimeout(timer); };
  }, [api, session]);

  const completedCount = jobs.filter((job) => job.status === "completed").length;
  useEffect(() => {
    if (session) void refreshDocuments();
  }, [session, page, completedCount, refreshDocuments]);

  useEffect(() => {
    if (!selectedDocId || !session) { setDocDetail(null); return; }
    let disposed = false;
    api<DocumentDetail>(`/api/v1/documents/${selectedDocId}`).then((detail) => {
      if (!disposed) setDocDetail(detail);
    }).catch((failure: unknown) => {
      if (!disposed) setError(message(failure, "Document detail failed"));
    });
    return () => { disposed = true; };
  }, [api, selectedDocId, session]);

  useEffect(() => {
    if (page !== "Code Explained" || !session) return;
    let disposed = false;
    setSource("");
    api<{ source: string }>(`/api/v1/code/${module}`).then((result) => {
      if (!disposed) setSource(result.source);
    }).catch((failure: unknown) => {
      if (!disposed) setError(message(failure, "Source loading failed"));
    });
    return () => { disposed = true; };
  }, [api, module, page, session]);

  useEffect(() => {
    if (page !== "API Explorer") return;
    let disposed = false;
    api<{ paths: Record<string, Record<string, { summary?: string }>> }>("/openapi.json").then((schema) => {
      if (!disposed) setOperations(Object.entries(schema.paths).flatMap(([path, methods]) =>
        Object.entries(methods).filter(([method]) => ["get", "post", "delete"].includes(method))
          .map(([method, operation]) => ({ path, method, summary: operation.summary || path }))));
    }).catch((failure: unknown) => {
      if (!disposed) setError(message(failure, "OpenAPI loading failed"));
    });
    return () => { disposed = true; };
  }, [api, page]);

  const connect = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch("/api/v1/session", { headers: { "X-API-Key": keyDraft } });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || "Connection failed");
      setKey(keyDraft); setKeyDraft(""); setSession(result); setClassification("internal");
    } catch (failure) { setError(message(failure, "Connection failed")); }
    finally { setBusy(false); }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!session) return;
    const problem = mode === "paste" ? validatePaste(text, filename) : file ? validateFile(file) : "Choose a file first.";
    if (problem) { setError(problem); return; }
    setBusy(true); setError("");
    try {
      const common = { tenant_id: session.tenant_id, caller_id: session.caller_id, purpose, classification };
      const job = mode === "paste"
        ? await api<Job>("/api/v1/documents", {
          method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() },
          body: JSON.stringify({ ...common, filename, text }),
        })
        : await (async () => {
          const form = new FormData();
          Object.entries(common).forEach(([field, value]) => form.append(field, value));
          form.append("file", file as File, (file as File).name);
          return api<Job>("/api/v1/documents/upload", { method: "POST", body: form, headers: { "Idempotency-Key": crypto.randomUUID() } });
        })();
      setSelectedJobId(job.id);
      setJobs((previous) => [job, ...previous.filter((item) => item.id !== job.id)]);
    } catch (failure) { setError(message(failure, "Submission failed")); }
    finally { setBusy(false); }
  };

  const cancel = async (id: string) => {
    try {
      await api<Job>(`/api/v1/ingestions/${id}/cancel`, { method: "POST" });
      setJobs(await api<Job[]>("/api/v1/ingestions"));
    } catch (failure) { setError(message(failure, "Cancellation failed")); }
  };

  const remove = async (id: string) => {
    try {
      await api<null>(`/api/v1/documents/${id}`, { method: "DELETE" });
      setSelectedDocId(""); await refreshDocuments();
    } catch (failure) { setError(message(failure, "Deletion failed")); }
  };

  const search = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const result = await api<SearchResponse>("/api/v1/search", {
        method: "POST", body: JSON.stringify({ query, top_k: topK }),
      });
      setResults(result.hits);
    } catch (failure) { setError(message(failure, "Search failed")); }
    finally { setBusy(false); }
  };

  const selectedJob = jobs.find((job) => job.id === selectedJobId) ?? jobs[0];
  const storedChunks = documents.reduce((total, doc) => total + doc.chunk_count, 0);
  const maxChunks = Math.max(0, ...documents.map((doc) => doc.chunk_count));
  const writer = session ? WRITER_ROLES.includes(session.role) : false;
  const allowed = session ? allowedClassifications(session.clearance) : ["public"];
  const nav = (label: string, Icon: LucideIcon, sub = false) => <button key={label}
    className={`nav-item ${page === label ? "active" : ""} ${sub ? "sub" : ""}`}
    aria-current={page === label ? "page" : undefined} onClick={() => setPage(label)}>
    <Icon size={17} /><span>{label}</span>{page === label && <span className="nav-indicator" />}</button>;
  const knowledgeIcons: LucideIcon[] = [FileText, BookOpen, Code2, Layers, BookOpen, Braces];

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-icon"><Database size={23} /></div><div>AGENT<span>ENGINEERING LABS</span></div></div>
      <div className="project-switch"><span className="project-icon">11</span><div>Document Ingestion<small>Volume 05 / Project 11</small></div><ChevronRight size={15} /></div>
      <nav aria-label="Main navigation">
        <span className="nav-label">WORKSPACE</span>
        {nav("Ingest Lab", Upload)}{nav("Documents", FileText)}{nav("Semantic Search", Search)}
        <span className="nav-label knowledge-label"><BookOpen size={13} /> KNOWLEDGE BASE</span>
        {KNOWLEDGE_PAGES.map((label, index) => nav(label, knowledgeIcons[index], true))}
      </nav>
      <div className="sidebar-bottom">
        {nav("Check My Understanding", CircleHelp)}
        <div className="environment"><span className={`connection-dot ${session ? "online" : ""}`} />
          <div>{session ? "Connected workspace" : "Workspace disconnected"}<small>{session ? `${session.tenant_id} / ${session.role}` : "Connect with your API key"}</small></div>
          {session && <button className="icon-button" aria-label="Disconnect" onClick={() => {
            setKey(""); setSession(null); setJobs([]); setDocuments([]); setSelectedJobId(""); setSelectedDocId(""); setDocDetail(null); setResults(null);
          }}><LogOut size={15} /></button>}</div>
      </div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div>Projects <ChevronRight size={13} /> <span>P11</span><ChevronRight size={13} /><strong>{page}</strong></div>
        <span className="top-label"><ShieldCheck size={14} /> Tenant-scoped by design</span></header>
      <main>
        {error && <div className="error-banner" role="alert">{error}<button aria-label="Dismiss error" onClick={() => setError("")}><X size={16} /></button></div>}
        {!session && <form className="connection-card card" onSubmit={(event) => { void connect(event); }}>
          <div><strong>Connect to your learning workspace</strong><p>Use P11_API_KEY from your local .env. The key stays in memory and is cleared on refresh.</p></div>
          <label className="sr-only" htmlFor="api-key">API key</label>
          <input id="api-key" type="password" autoComplete="off" placeholder="Enter your API key" value={keyDraft} onChange={(event) => setKeyDraft(event.target.value)} required />
          <button className="primary" disabled={busy}>{busy ? "Connecting..." : "Connect"}</button>
        </form>}

        {page === "Ingest Lab" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">PROJECT 11 / RETRIEVAL FOUNDATIONS</span><h1>Ingest a document. Watch every stage.</h1>
            <p>Paste text or upload a file. Each stage reports its own result, and identical content is recognised instead of stored twice.</p></div>
            <span className="chapter-tag"><Database size={14} /> pgvector</span></div>
          <div className="stat-grid">
            {[["DOCUMENTS", String(documents.length).padStart(2, "0"), "Visible at your clearance", FileText],
              ["CHUNKS STORED", String(storedChunks), "Across visible documents", Layers],
              ["CLEARANCE", session?.clearance ?? "-", `Role ${session?.role ?? "-"}`, ShieldCheck],
              ["EMBEDDINGS", session ? `${session.embedding_dimension}-d` : "-", session?.provider === "azure" ? "Azure OpenAI" : "Fixture, deterministic", Sparkles]].map(([label, value, caption, Icon]) => {
              const MetricIcon = Icon as LucideIcon;
              return <article className="stat-card" key={String(label)}><span>{String(label)}<MetricIcon size={16} /></span><strong>{String(value)}</strong><small>{String(caption)}</small></article>;
            })}
          </div>
          <div className="lab-grid">
            <article className="card configuration">
              <div className="card-heading"><div><span className="eyebrow">01 / ADD CONTENT</span><h2>Paste or upload</h2></div><Upload size={20} className="teal" /></div>
              {!writer && session && <div className="notice">Your role ({session.role}) can search but not ingest. Use a contributor or steward key.</div>}
              <div className="tabs" role="tablist" aria-label="Input mode">
                <button className={mode === "paste" ? "selected" : ""} onClick={() => setMode("paste")}>Paste text</button>
                <button className={mode === "upload" ? "selected" : ""} onClick={() => setMode("upload")}>Upload file</button>
              </div>
              <form onSubmit={(event) => { void submit(event); }} className="ingest-form">
                {mode === "paste" ? <>
                  <label>Filename<input aria-label="Filename" value={filename} maxLength={255} onChange={(event) => setFilename(event.target.value)} /></label>
                  <label>Content<textarea aria-label="Document text" rows={8} value={text} onChange={(event) => setText(event.target.value)}
                    placeholder="Paste policy text, notes or HTML-free prose here." /></label>
                </> : <label className="dropzone">Document file
                  <input aria-label="Document file" type="file" accept=".txt,.md,.markdown,.html,.htm"
                    onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
                  <small>{file ? `${file.name} (${Math.ceil(file.size / 1024)} KB)` : "Accepts .txt, .md, .markdown, .html, .htm up to 512 KB"}</small>
                </label>}
                <div className="form-grid">
                  <label>Classification<select aria-label="Classification" value={classification}
                    onChange={(event) => setClassification(event.target.value as Classification)}>
                    {(["public", "internal", "confidential", "restricted"] as Classification[]).map((value) =>
                      <option key={value} value={value} disabled={!allowed.includes(value)}>{value}{allowed.includes(value) ? "" : " (above clearance)"}</option>)}
                  </select></label>
                  <label>Purpose<input aria-label="Purpose" value={purpose} minLength={5} maxLength={200} onChange={(event) => setPurpose(event.target.value)} /></label>
                </div>
                <button className="primary" disabled={!session || busy || !writer}><Upload size={14} /> {busy ? "Submitting..." : "Start ingestion"}</button>
              </form>
              <div className="boundary-note"><ShieldCheck size={15} /><p>PII is redacted before storage. Raw text is not kept after the job. Re-submitting identical content is a no-op.</p></div>
            </article>
            <article className="card evidence-panel">
              <div className="card-heading"><div><span className="eyebrow">PIPELINE</span><h2>{selectedJob ? selectedJob.filename : "No job selected"}</h2></div>
                {selectedJob ? <Badge status={selectedJob.status} /> : <span className="tag">Idle</span>}</div>
              <Pipeline job={selectedJob} />
              {selectedJob && <>
                <p className="outcome-line" role="status">{describeOutcome(selectedJob)}</p>
                <div className="mini-metrics">
                  <div><strong>{selectedJob.chunk_count}</strong><span>chunks</span></div>
                  <div><strong><ClassBadge value={selectedJob.classification} /></strong><span>effective class</span></div>
                  <div><strong>{selectedJob.pii_kinds.length ? selectedJob.pii_kinds.join(", ") : "none"}</strong><span>PII redacted</span></div>
                </div>
                <div className="receipt-footer"><span>Trace / {selectedJob.trace_id.slice(0, 16)}{runningStage(selectedJob.stages) ? ` / now: ${runningStage(selectedJob.stages)}` : ""}</span>
                  {isActive(selectedJob) && <button className="danger small" onClick={() => { void cancel(selectedJob.id); }}><Square size={12} /> Cancel</button>}</div>
              </>}
            </article>
          </div>
          <div className="section-subheading"><div><span className="eyebrow">RECENT JOBS</span><h2>Ingestion history</h2></div></div>
          <div className="card history-table">{jobs.length === 0 ? <div className="empty"><Activity /><h3>No jobs yet</h3><p>Add a document to see the pipeline run.</p></div> :
            <table><thead><tr><th>Filename</th><th>Status</th><th>Chunks</th><th>Started</th></tr></thead><tbody>
              {jobs.map((job) => <tr key={job.id} className={job.id === selectedJob?.id ? "selected-row" : ""}>
                <td><button className="text-button" onClick={() => setSelectedJobId(job.id)}>{job.filename}</button><small>{job.id.slice(0, 8)}</small></td>
                <td><Badge status={job.status} />{job.outcome && <small>{job.outcome}</small>}</td>
                <td>{job.chunk_count}</td><td>{new Date(job.created_at).toLocaleTimeString()}</td>
              </tr>)}</tbody></table>}</div>
        </section>}

        {page === "Documents" && <section className="fade-in">
          <div className="section-heading"><span className="eyebrow">STORED / TENANT-SCOPED / CLEARANCE-FILTERED</span><h1>Documents</h1>
            <p>Every ingested document with its chunk count. Only documents at or below your clearance are listed.</p></div>
          <div className="history-layout">
            <div className="card history-table">{documents.length === 0 ? <div className="empty"><FileText /><h3>No documents</h3><p>Ingest one in Ingest Lab.</p></div> :
              <table><thead><tr><th>Document</th><th>Class</th><th>Chunks</th><th>PII</th></tr></thead><tbody>
                {documents.map((doc) => <tr key={doc.id} className={doc.id === selectedDocId ? "selected-row" : ""}>
                  <td><button className="text-button" onClick={() => setSelectedDocId(doc.id)}>{doc.filename}</button><small>{doc.content_hash.slice(0, 12)}</small></td>
                  <td><ClassBadge value={doc.classification} /></td>
                  <td><strong>{doc.chunk_count}</strong><Bar value={doc.chunk_count} max={maxChunks} /></td>
                  <td>{doc.pii_kinds.length ? doc.pii_kinds.map((kind) => <span className="pii-tag" key={kind}>{kind}</span>) : <small>none</small>}</td>
                </tr>)}</tbody></table>}</div>
            <article className="card evidence-panel">
              {!docDetail ? <div className="empty"><Layers size={36} strokeWidth={1.2} /><h3>Select a document</h3><p>Chunk previews show the redacted text that was stored.</p></div> : <>
                <div className="card-heading"><div><span className="eyebrow">{docDetail.embedding_model}</span><h2>{docDetail.filename}</h2></div><ClassBadge value={docDetail.classification} /></div>
                <p className="muted">{docDetail.chunk_count} chunks / hash {docDetail.content_hash.slice(0, 16)}</p>
                <ol className="chunk-list">{docDetail.chunks.map((chunk) => <li key={chunk.chunk_index}>
                  <span className="chunk-index">#{chunk.chunk_index}</span><div><small>{chunk.char_count} chars{chunk.pii_kinds.length ? ` / ${chunk.pii_kinds.join(", ")} redacted` : ""}</small><p>{chunk.preview}</p></div>
                </li>)}</ol>
                {writer && <button className="danger small" onClick={() => { void remove(docDetail.id); }}><Trash2 size={12} /> Delete document and chunks</button>}
              </>}
            </article>
          </div>
        </section>}

        {page === "Semantic Search" && <section className="fade-in">
          <div className="section-heading"><span className="eyebrow">PGVECTOR / HNSW / COSINE</span><h1>Semantic Search</h1>
            <p>Your query is embedded with the same adapter, then compared with stored chunks inside your tenant and clearance.</p></div>
          <form className="card search-form" onSubmit={(event) => { void search(event); }}>
            <label>Question<input aria-label="Search query" value={query} minLength={3} maxLength={500} onChange={(event) => setQuery(event.target.value)} placeholder="How is annual leave accrued?" /></label>
            <label>Results<select aria-label="Top results" value={topK} onChange={(event) => setTopK(Number(event.target.value))}>
              {[1, 3, 5, 10].map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
            <button className="primary" disabled={!session || busy || query.trim().length < 3}><Search size={14} /> Search</button>
          </form>
          {results && (results.length === 0 ? <div className="empty card"><Search /><h3>No readable matches</h3><p>Nothing at or below your clearance matched in this tenant.</p></div> :
            <div className="hit-list">{results.map((hit) => <article className="card hit-card" key={`${hit.document_id}-${hit.chunk_index}`}>
              <div className="card-heading"><div><span className="eyebrow">CHUNK {hit.chunk_index}</span><h2>{hit.filename}</h2></div><ClassBadge value={hit.classification} /></div>
              <div className="score-row"><span className="score-bar"><span style={{ width: `${Math.max(0, hit.score) * 100}%` }} /></span><strong>{hit.score.toFixed(3)}</strong></div>
              <p>{hit.preview}</p>
            </article>)}</div>)}
        </section>}

        {page === "API Explorer" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">VERSIONED CONTRACTS / OPENAPI 3.1</span><h1>API Explorer</h1><p>Every operation below is loaded from the running backend's OpenAPI schema.</p></div>
            <a className="secondary" href="/docs" target="_blank" rel="noreferrer">Open Swagger <ExternalLink size={14} /></a></div>
          <div className="notice">Send X-API-Key on protected routes. Uploads need multipart form data. Swagger authorization is separate and is not persisted.</div>
          <div className="api-list">{operations.map((operation) => <article className="card api-row" key={`${operation.method}${operation.path}`}>
            <span className={`http-method ${operation.method}`}>{operation.method.toUpperCase()}</span><div><code>{operation.path}</code><p>{operation.summary}</p></div><Braces size={18} className="muted" />
          </article>)}</div>
          <button className="primary" onClick={() => setSwagger(!swagger)}>{swagger ? "Hide" : "Show"} interactive Swagger</button>
          {swagger && <iframe className="swagger-frame" title="Interactive Swagger API documentation" src="/docs" />}
          <div className="knowledge-grid api-examples"><article className="card"><h2>Submit pasted text</h2><pre>{JSON.stringify({
            tenant_id: session?.tenant_id || "learning-lab", caller_id: session?.caller_id || "local-engineer",
            purpose: "Load the leave policy", classification: "internal", filename: "leave-policy.md",
            text: "Employees accrue 1.5 days of annual leave per month.",
          }, null, 2)}</pre></article><article className="card"><h2>Actionable failure codes</h2>
            <p><b>401</b> AUTHENTICATION_REQUIRED</p><p><b>403</b> ROLE_REQUIRED / CLASSIFICATION_NOT_PERMITTED / IDENTITY_MISMATCH</p>
            <p><b>404</b> INGESTION_NOT_FOUND / DOCUMENT_NOT_FOUND</p><p><b>409</b> IDEMPOTENCY_CONFLICT / JOB_TERMINAL</p>
            <p><b>413</b> DOCUMENT_TOO_LARGE</p><p><b>422</b> VALIDATION_FAILED / UNSUPPORTED_FILE_TYPE</p>
            <p><b>429</b> CAPACITY_EXHAUSTED</p><p><b>503</b> DATABASE_UNAVAILABLE / DEPENDENCY_UNAVAILABLE</p></article></div>
        </section>}

        {KNOWLEDGE_PAGES.includes(page) && page !== "API Explorer" && <Knowledge page={page} module={module} setModule={setModule} source={source} />}
        {page === "From the Book" && <BookLink />}
        {page === "Check My Understanding" && <Quiz />}
        <footer><span>P11 / Enterprise Document Ingestion</span><span>Learning project. Fixture embeddings by default. No production certification.</span></footer>
      </main>
    </div>
  </div>;
}

