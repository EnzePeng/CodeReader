# ADR-003: Project-scoped diagnostic conversation

Status: Accepted · 2026-09-17

## Problem

Chat required a selected file even when the user only knew a symptom or had a
traceback. A large repository cannot be fully loaded into a local 7B model's
working context. Finding matching text also does not prove a bug's root cause.

## Decision

`POST /api/chat` now accepts an omitted/null `relative_path` and an optional
`mode` (`ask`, the backward-compatible default, or `debug`). A selection still
requires a file. Project/session authorization and source validation remain in
the existing pipeline. Conversations remain project-scoped across file changes.

The UI defaults to project scope and diagnostic mode. Users can switch to a
current-file scope or ordinary questions. The project welcome view provides a
direct diagnostic action without opening a file.

Diagnostic preflight maps Python traceback and path:line locations only to
indexed repository paths. Absolute paths from another machine are suffix-matched;
they are never opened directly. It collects exact source spans, expands callers
and callees over three graph frontiers with a 24-symbol cap, and loads up to six
matching test files. Unlocated questions start with up to eight high-inbound
modules. The research planner can then perform bounded additional reads.

The synthesis receives a repository map, evidence and a diagnostic response
contract: locations, cause/trigger, proposed change, verification, unknowns.
The product reports indexed and evidence file counts and never equates indexing
with an exhaustive audit. Tests are read, not run; changes are suggested, not
applied. Python has resolved graph edges; other indexed languages use text.

The shipped configuration uses Qwen2.5-Coder-7B Q4_K_M, a 32,768-token window,
one slot, Q8 KV cache, six research steps, 16 tool calls, 14,000 evidence tokens
and 2,000 output tokens. The shared hard context ledger still takes precedence.
`agent.evidence_tokens` replaces the fixed 6,500-token category ceiling; its
schema default stays 6,500 to preserve older configurations.

## External designs evaluated

- [Aider repository map](https://github.com/Aider-AI/aider/blob/main/aider/website/docs/repomap.md):
  compact repository navigation followed by focused source reads.
- [CodeGraph](https://github.com/colbymchenry/codegraph): persistent code graph,
  cross-file relationships and local retrieval.

We adopt these architectural ideas using the existing SQLite index and validated
evidence contracts. No third-party code was copied and no new graph service or
embedding runtime is bundled. A CodeGraph adapter remains an option when broader
language support justifies its deployment cost. This release does not claim full
CodeGraph integration or equivalent language coverage.

## Validation

- Regression fixture with 120 distractor modules checks failure/caller retrieval.
- Out-of-repository stack paths and stale line numbers are rejected/reported.
- HTTP integration checks project-only debug streaming and invalid selections.
- Real Qwen2.5-Coder 32K browser smoke test locates an empty-list division failure
  across two files, returns suggestions and source links, with no JS page errors.

Loading 32K and passing the smoke test is not a full-window quality benchmark or
proof that all repository defects can be detected. Model-suggested repairs require
human review and project-specific tests.
