import { ArrowRight, BookOpen, CheckCircle2, Code2, Layers, ShieldCheck } from "lucide-react";
import { glossary, tools } from "./knowledge-data";

export const CODE_TABS: [string, string][] = [
  ["pipeline", "Orchestration and stage progress"],
  ["load", "Stage 1: load and checks"],
  ["parse", "Stage 2: parse and PII"],
  ["chunk", "Stage 3: chunking"],
  ["embed", "Stage 4: embeddings"],
  ["store", "Stage 5: pgvector store"],
  ["jobs", "Job state and idempotency"],
  ["api", "HTTP routes and roles"],
];

/** Inline SVG: five stage boxes with a dot that travels the path (static under reduced motion). */
export function PipelineInfographic() {
  const stages = ["Load", "Parse + redact", "Chunk", "Embed", "Store in pgvector"];
  return <figure className="infographic" aria-label="Ingestion pipeline: load, parse and redact, chunk, embed, store">
    <svg viewBox="0 0 900 170" role="img" aria-labelledby="pipeline-title">
      <title id="pipeline-title">Five-stage ingestion pipeline</title>
      {stages.map((label, index) => {
        const x = 10 + index * 178;
        return <g key={label} className="infographic-node" style={{ animationDelay: `${index * 0.12}s` }}>
          <rect x={x} y={50} width={150} height={64} rx={12} />
          <text x={x + 75} y={80} textAnchor="middle">{label}</text>
          <text x={x + 75} y={100} textAnchor="middle" className="infographic-caption">
            {["size, UTF-8, NUL", "hash, PII floor", "chars + overlap", "384-d vectors", "one transaction"][index]}</text>
          {index < stages.length - 1 && <line x1={x + 150} y1={82} x2={x + 178} y2={82} className="infographic-link" />}
        </g>;
      })}
      <circle r={6} className="infographic-dot"><animateMotion dur="5s" repeatCount="indefinite"
        path="M 85 82 L 813 82" /></circle>
      <text x={450} y={150} textAnchor="middle" className="infographic-caption">
        A failed or cancelled stage stops the run. Only the store stage writes, in one transaction.</text>
    </svg>
  </figure>;
}

/** Inline SVG: how an overlap tail is carried into the next chunk. */
export function OverlapInfographic() {
  return <figure className="infographic" aria-label="Chunk overlap: the tail of one chunk starts the next">
    <svg viewBox="0 0 900 190" role="img" aria-labelledby="overlap-title">
      <title id="overlap-title">Chunks share an overlap tail</title>
      <rect x={20} y={20} width={560} height={46} rx={8} className="chunk-box" />
      <text x={30} y={48} className="infographic-caption">Chunk 1: paragraph A, then paragraph B ...</text>
      <rect x={380} y={20} width={60} height={46} rx={8} className="overlap-box" />
      <rect x={20} y={100} width={560} height={46} rx={8} className="chunk-box" />
      <rect x={20} y={100} width={120} height={46} rx={8} className="overlap-box" />
      <text x={30} y={128} className="infographic-caption">overlap tail</text>
      <text x={160} y={128} className="infographic-caption">... then the next unit, if it fits</text>
      <text x={610} y={48} className="infographic-caption">Overlap repeats text, not</text>
      <text x={610} y={68} className="infographic-caption">whole chunks. Cost: storage and</text>
      <text x={610} y={88} className="infographic-caption">embedding calls; benefit: recall.</text>
    </svg>
  </figure>;
}

export function Architecture() {
  return <div className="architecture" aria-label="Authenticate, validate, process, store with evidence">
    {[["01", "Authenticate", "Tenant and role from the key"], ["02", "Validate", "Type, size, clearance"],
      ["03", "Process", "Five recorded stages"], ["04", "Store & search", "pgvector, filtered by tenant"]].map(
      ([number, title, caption], index) => <div className="arch-pair" key={number}>
        <div className={`arch-node node-${index}`}><span>{number}</span><strong>{title}</strong><small>{caption}</small></div>
        {index < 3 && <ArrowRight className="flow-arrow" size={18} />}
      </div>)}
  </div>;
}

export default function Knowledge({ page, module, setModule, source }: {
  page: string; module: string; setModule: (module: string) => void; source: string;
}) {
  return <section className="fade-in">
    <div className="section-heading"><span className="eyebrow">KNOWLEDGE BASE / P11</span>
      <h1>{page}</h1><p>Ingestion design, the trade-offs behind it, and what is deliberately out of scope.</p></div>
    {page === "About this Project" && <>
      <article className="hero knowledge-hero"><div><span className="pill">THEME / RAG</span>
        <h2>Governed in, searchable out.<br />Nothing unredacted is stored.</h2>
        <p>Load, parse, chunk, embed and store enterprise documents in pgvector. Re-ingesting identical content is a no-op, and every chunk carries tenant and classification metadata.</p></div>
        <ShieldCheck size={100} strokeWidth={1} /></article>
      <PipelineInfographic />
      <div className="knowledge-grid">
        <article className="card"><BookOpen className="teal" /><h2>Idempotency by content</h2>
          <p>The content hash is keyed by tenant. A second identical upload returns the existing document with chunk and embed stages skipped, so it costs nothing.</p></article>
        <article className="card"><Layers className="teal" /><h2>Chunking trade-offs</h2>
          <p>Paragraphs are kept whole when they fit. Overlap protects facts at boundaries but duplicates storage. The limit is in characters, not model tokens.</p></article>
        <article className="card"><ShieldCheck className="teal" /><h2>PII and classification</h2>
          <p>Emails, SSNs, Luhn-valid card numbers and phone numbers are redacted before storage. Detected PII raises the effective classification, and no role can exceed its clearance.</p></article>
        <article className="card"><CheckCircle2 className="teal" /><h2>Honest limits</h2>
          <p>The fixture embedder is deterministic, not semantic. Azure embeddings were not called in this verification. Single replica; no reranking, OCR or ACL sync.</p></article>
      </div>
      <OverlapInfographic />
      <Architecture />
    </>}
    {page === "Term Glossary" && <div className="glossary-grid">{glossary.map(([term, definition], index) =>
      <article className="card" key={term}><span className="term-number">{String(index + 1).padStart(2, "0")}</span>
        <h2>{term}</h2><p>{definition}</p></article>)}</div>}
    {page === "Tools & Frameworks" && <div className="tools-grid">{tools.map(([name, description, tag]) =>
      <article className="card tool-card" key={name}><span className="tag">{tag}</span><Layers size={24} className="teal" />
        <h2>{name}</h2><p>{description}</p></article>)}</div>}
    {page === "Code Explained" && <>
      <div className="card code-intro"><Code2 className="teal" /><div><h2>Read the code that is actually running</h2>
        <p>These are allowlisted backend source files, read from the API container. Configuration and secrets are never exposed.</p></div></div>
      <div className="tabs" role="tablist">{CODE_TABS.map(([name]) =>
        <button key={name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}.py</button>)}</div>
      <div className="code-caption">{CODE_TABS.find(([name]) => name === module)?.[1]}</div>
      <pre className="source-code"><code>{source || "Connect to the API to load source."}</code></pre>
    </>}
  </section>;
}
