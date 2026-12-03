import { describe, expect, test } from "vitest";
import {
  allowedClassifications, describeOutcome, extensionAllowed, progressFraction, runningStage, validatePaste,
} from "./logic";
import type { Job, Stage } from "./types";

const stage = (name: string, status: Stage["status"]): Stage => ({ name, status, duration_ms: null, detail: "" });

describe("pipeline progress", () => {
  test("counts completed and skipped stages as finished", () => {
    const stages = [stage("load", "completed"), stage("parse", "completed"), stage("chunk", "skipped"),
      stage("embed", "skipped"), stage("store", "completed")];
    expect(progressFraction(stages)).toBe(1);
  });

  test("reports the running stage and zero progress before any stage starts", () => {
    expect(progressFraction([])).toBe(0);
    const stages = [stage("load", "completed"), stage("parse", "running"), stage("chunk", "pending")];
    expect(runningStage(stages)).toBe("parse");
    expect(runningStage([stage("load", "pending")])).toBeNull();
  });
});

describe("input validation", () => {
  test("rejects empty text, unsupported extensions and text above the limit", () => {
    expect(validatePaste("   ", "a.md")).toMatch(/Paste some text/);
    expect(validatePaste("ok", "malware.exe")).toMatch(/Filename must end in/);
    expect(validatePaste("x".repeat(524289), "a.txt")).toMatch(/524288/);
    expect(validatePaste("ok", "a.md")).toBeNull();
  });

  test("accepts the documented extensions case-insensitively and nothing else", () => {
    expect(extensionAllowed("Report.HTML")).toBe(true);
    expect(extensionAllowed("notes.markdown")).toBe(true);
    expect(extensionAllowed("script.js")).toBe(false);
    expect(extensionAllowed("noextension")).toBe(false);
  });

  test("limits classification choices to the caller's clearance", () => {
    expect(allowedClassifications("internal")).toEqual(["public", "internal"]);
    expect(allowedClassifications("restricted")).toHaveLength(4);
  });
});

describe("outcome wording", () => {
  const base: Job = {
    id: "1", tenant_id: "t", caller_id: "c", purpose: "purpose text", status: "completed", outcome: "created",
    filename: "a.md", classification: "internal", content_hash: null, document_id: null, chunk_count: 3,
    pii_kinds: [], error_code: null, stages: [], cancel_requested: false, trace_id: "0".repeat(32),
    created_at: "", updated_at: "", evidence_reference: "/api/v1/ingestions/1",
  };

  test("distinguishes created, unchanged, unknown outcome and failure", () => {
    expect(describeOutcome(base)).toContain("3 chunks");
    expect(describeOutcome({ ...base, outcome: "unchanged" })).toContain("No chunks or embeddings were written");
    expect(describeOutcome({ ...base, status: "unknown_outcome", outcome: null })).toContain("may or may not exist");
    expect(describeOutcome({ ...base, status: "failed", outcome: null, error_code: "EMBEDDING_REJECTED" }))
      .toBe("failed: EMBEDDING_REJECTED");
  });
});
