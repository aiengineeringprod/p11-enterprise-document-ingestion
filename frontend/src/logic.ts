import type { Classification, Job, Stage } from "./types";

export const STAGE_ORDER = ["load", "parse", "chunk", "embed", "store"] as const;
export const CLASSIFICATIONS: Classification[] = ["public", "internal", "confidential", "restricted"];
export const ALLOWED_EXTENSIONS = [".txt", ".md", ".markdown", ".html", ".htm"];
export const MAX_TEXT_CHARS = 524288;
export const MAX_FILE_BYTES = 524288;

export const formatStatus = (status: string) => status.replaceAll("_", " ");

/** Share of stages that reached a finished state (completed or skipped by idempotency). */
export function progressFraction(stages: Stage[]): number {
  if (stages.length === 0) return 0;
  const finished = stages.filter((stage) => stage.status === "completed" || stage.status === "skipped").length;
  return finished / stages.length;
}

export function runningStage(stages: Stage[]): string | null {
  return stages.find((stage) => stage.status === "running")?.name ?? null;
}

export function allowedClassifications(clearance: Classification): Classification[] {
  return CLASSIFICATIONS.slice(0, CLASSIFICATIONS.indexOf(clearance) + 1);
}

export function describeOutcome(job: Job): string {
  if (job.status === "completed" && job.outcome === "unchanged") {
    return "Unchanged: identical content already ingested. No chunks or embeddings were written.";
  }
  if (job.status === "completed") {
    return `Created: ${job.chunk_count} chunks committed in one transaction.`;
  }
  if (job.status === "queued" || job.status === "running") {
    return "In progress. Stage results appear as each one finishes.";
  }
  if (job.status === "unknown_outcome") {
    return "Unknown outcome: the write may or may not exist. Re-submit the same content to reconcile.";
  }
  return `${formatStatus(job.status)}${job.error_code ? `: ${job.error_code}` : ""}`;
}

export function validatePaste(text: string, filename: string): string | null {
  if (!text.trim()) return "Paste some text before starting ingestion.";
  if (text.length > MAX_TEXT_CHARS) return `Text must be ${MAX_TEXT_CHARS} characters or fewer.`;
  if (!extensionAllowed(filename)) return `Filename must end in ${ALLOWED_EXTENSIONS.join(", ")}.`;
  return null;
}

export function validateFile(file: File): string | null {
  if (!extensionAllowed(file.name)) return `Choose a file ending in ${ALLOWED_EXTENSIONS.join(", ")}.`;
  if (file.size > MAX_FILE_BYTES) return "Files must be 512 KB or smaller.";
  return null;
}

export function extensionAllowed(name: string): boolean {
  const dot = name.lastIndexOf(".");
  return dot >= 0 && ALLOWED_EXTENSIONS.includes(name.slice(dot).toLowerCase());
}
