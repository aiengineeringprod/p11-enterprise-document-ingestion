# ADR 0002: Tenant-keyed content hash, redaction before storage

Status: accepted for P11.

## Context
Re-submitting the same document must not duplicate chunks or embedding cost.
Personal data in documents must not be persisted or leak through previews.

## Decision
- Idempotency key: SHA-256 over `tenant_id`, a NUL separator and the normalized
  text before redaction. A unique constraint on `(tenant_id, content_hash)` is the
  final guard against races.
- Redaction (email, SSN, Luhn-valid card, phone) runs in the parse stage, before
  chunking. Vectors, previews and stored text come only from redacted text.
- Detected PII raises the effective classification (email: confidential; SSN, card:
  restricted). A duplicate with a different effective classification fails with
  `CLASSIFICATION_CONFLICT`, so a second upload cannot silently downgrade or upgrade access.

## Consequences
- Two documents that differ only by an email address have different hashes, even
  though their redacted text is identical. This is deliberate.
- The hash is per tenant, so equal content in two tenants cannot be linked by hash.
- Redaction is pattern-based and will miss unusual formats. It is not a DLP product.
