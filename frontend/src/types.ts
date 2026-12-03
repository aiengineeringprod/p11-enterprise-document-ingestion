export type Classification = "public" | "internal" | "confidential" | "restricted";
export type Role = "reader" | "contributor" | "steward";
export type JobStatus = "queued" | "running" | "completed" | "failed" | "timed_out" | "cancelled" | "unknown_outcome";
export type StageStatus = "pending" | "running" | "completed" | "skipped" | "failed";

export interface Session {
  tenant_id: string;
  caller_id: string;
  role: Role;
  clearance: Classification;
  provider: "fixture" | "azure";
  embedding_model: string;
  embedding_dimension: number;
}

export interface Stage {
  name: string;
  status: StageStatus;
  duration_ms: number | null;
  detail: string;
}

export interface Job {
  id: string;
  tenant_id: string;
  caller_id: string;
  purpose: string;
  status: JobStatus;
  outcome: "created" | "unchanged" | null;
  filename: string;
  classification: Classification;
  content_hash: string | null;
  document_id: string | null;
  chunk_count: number;
  pii_kinds: string[];
  error_code: string | null;
  stages: Stage[];
  cancel_requested: boolean;
  trace_id: string;
  created_at: string;
  updated_at: string;
  evidence_reference: string;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  classification: Classification;
  content_hash: string;
  chunk_count: number;
  pii_kinds: string[];
  embedding_model: string;
  created_at: string;
}

export interface ChunkPreview {
  chunk_index: number;
  char_count: number;
  classification: Classification;
  pii_kinds: string[];
  preview: string;
}

export interface DocumentDetail extends DocumentSummary {
  chunks: ChunkPreview[];
}

export interface SearchHit {
  document_id: string;
  filename: string;
  chunk_index: number;
  classification: Classification;
  score: number;
  preview: string;
}

export interface SearchResponse {
  clearance: Classification;
  hits: SearchHit[];
}

export interface ApiOperation {
  path: string;
  method: string;
  summary: string;
}

export const isActive = (job: Job) => job.status === "queued" || job.status === "running";
