# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

## [0.3.0] - unreleased

### Added

- Semantic state stage: `Context.context_vector` (768-4096 dims) or `Context.text`
  with a pluggable `ContextEncoder`; `SemanticStateStore` keeps approved contexts per
  intent and path; cosine similarity threshold 0.92 (`review` on drift, `suspend` on
  mismatch). `HashingEncoder`: deterministic, dependency-free local encoder.
- Resource access stage: `ResourceAccess`, `ResourceGrant`, `ResourcePolicy`
  (resource, action and scope per intent).
- SHA-256 path binding: approved paths are stored and compared by digest;
  `AGEC.register_path()` returns the digest.
- `GovernanceDecision` fields: `semantic_score`, `resource_score`, `failed_stage`,
  `path_hash`, `decision_hash` (identical inputs give the identical hash).
- Lifecycle: `AGECSession` with seven states (`AGECState`), TTL, `monitor()` for
  intent change, semantic drift and resource violations; `InvalidTransition`.
- Hash-chained audit events (`prev_hash`, `event_hash`) and `AuditLog.verify()`.
- `agec-serve`: stdlib HTTP validation service. MCP tool functions:
  `agec.adapters.create_mcp_tools()`.
- Dockerfile for the service.

### Compatibility

- The 0.2 API is unchanged; all new parameters are optional.

## [0.2.0] - 2026-07-11

### Changed

- Standardized the successful governance decision status as `proceed` across
  the SDK, adapters, CLI demo, examples, tests, and documentation.
- Renamed the shared adapter primitive to `require_proceed`.

### Release Notes

- This is a breaking terminology release for consumers that compare
  `GovernanceDecision.status` strings or import adapter guard primitives.

## [0.1.3] - 2026-07-05

### Added

- `agec-demo` console script restored using the current
  `Intent + Context + ExecutionPath` API.

## [0.1.2] - 2026-07-05

### Fixed

- Runtime `agec.__version__` now matches the published package version.

## [0.1.1] - 2026-07-05

### Added

- PyPI installation smoke-test instructions that use `pip install agec` with
  the current `AGEC.validate(...)` API.
- Package maintainer metadata for the `onure` PyPI account.
- Named OpenAI-style adapter helpers: `wrap_openai_tool` and `wrap_openai_call`.
- Named LangGraph-style adapter helper: `wrap_langgraph_node`.
- `AGECExecutionBlocked` exception for adapter-blocked executions.
- Runnable examples for basic validation, blocked context, OpenAI-style guards,
  LangGraph-style guards, audit logging, persisted audit lookup, local automation
  blocking, sales campaign governance, and a CTO demo.

## [0.1.0] - 2026-06-29

### Added

- `AGEC` client for validating `Intent + Context + ExecutionPath` before tool execution.
- `Intent`, `Context`, and `ExecutionPath` data models.
- `GovernanceDecision` result object with `agec_id`, decision `status`, component scores, reason, and `audit_id`.
- `AGECValidator` deterministic MVP decision table for `proceed`, `review`, `suspend`, `halt`, and `reauthorize`.
- `ApprovedPathRegistry` with default approved paths for price-campaign and coding-agent flows.
- `AuditLog` append-only in-memory log with `save_json` / `load_json` JSONL persistence.
- `AGEC.wrap_callable(...)` helper for guarding regular Python callables before execution.
- `validate()` convenience function for one-shot validation.
- `Context.deterministic_hash()` and `ExecutionPath.deterministic_hash()` helpers for replay verification.
- Test suite covering validator decisions, custom approved paths, audit persistence, and adapter blocking behavior.
