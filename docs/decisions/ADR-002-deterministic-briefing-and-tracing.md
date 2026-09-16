# ADR-002: Deterministic-first project briefing and feature tracing

## Status

Accepted

## Date

2026-08-30

## Context

v2.1 delivers per-file explanations and evidence-grounded cross-file Q&A
(ADR-001), but a developer taking over a new project still starts from zero:
nothing tells them what the project is, how it is organized, which files are
load-bearing, or in which order to read it. Tracing one feature across files
also requires manual, per-hop Q&A. Both gaps directly serve the product goal —
helping a user *understand* a new project — without adding write ability.

The production baseline is unchanged: a local 7B-class model, a 16K window,
no network, no embeddings, no writable tools, no LSP. Industry references
(DeepWiki's auto-generated repo wiki, Aider's importance-ranked repo map,
GraphRAG/RAPTOR-style layered summaries, Copilot Workspace's plan view) all
assume more model capacity or cloud context than we have.

## Decision

Add two project-level features built on one shared red line: **the model never
makes architectural judgments, and the worst case output is "ugly but true",
never "pretty but fabricated".**

1. `briefing.py` builds a deterministic project skeleton from `CodeIndex`
   alone: entry points (pattern scan over indexed text chunks plus filename
   conventions), directory aggregation, a directory-level import graph, and a
   core-file ranking weighted by resolved call in-degree plus distinct
   importers (an Aider-style importance proxy). Mermaid diagram edges come
   only from real `imports`/`calls` rows; ranking is pure SQL/Python.
2. The model performs exactly three bounded summarization tasks — one
   sentence per core file, one per module, one project positioning — fed only
   with index facts (signatures, counts, upstream summaries), constrained by
   `structured_complete` JSON Schema, retried once, then degraded to a
   deterministic outline text derived from the same index rows.
3. Summaries cache per file keyed by content hash, model, thinking flag, and
   a briefing prompt version; the project layer caches under a project
   signature (all file hashes). Generation is streamed per file so the
   skeleton renders instantly and the model layer fills in progressively;
   client disconnect stops further model calls.
4. `tracer.py` walks the call graph as a deterministic BFS over *resolved*
   edges with `confidence >= trace.min_confidence` (default 0.9). Ambiguous
   bindings are reported as "possible branches" and never become exact steps.
   Depth/width/node budgets are config-bounded; cycles dedupe by symbol id.
   One batched `structured_complete` call narrates all collected edges in at
   most ~80 characters each; failure degrades to a deterministic template.
   Both the narration and the Mermaid sequence diagram are cacheable, keyed by
   start symbol hash, direction and trace settings.
5. Both features expose SSE endpoints (`/briefing/generate`, `/trace`)
   reusing the ADR-001 envelope contract; briefing export and trace export are
   deterministic Markdown with no additional model calls.

## Alternatives Considered

### Let the model write the architecture overview from source

One big "read the repo and describe it" prompt matches DeepWiki's cloud model
but not ours: a 7B model with a 16K window cannot hold a repository and will
present hallucinated structure with full confidence. Splitting the work keeps
every architectural claim machine-checkable.

### Embeddings / vector database for retrieval and tracing

Rejected again for the same reasons as ADR-001: a second model, extra
operational state, and it does not fix same-name binding correctness. The
resolved-edge requirement (`confidence >= 0.9`) is a stronger guarantee for
"explain this chain" than semantic similarity.

### Reuse the ResearchAgent loop for tracing

The research loop optimizes *answering one question* under hard step/token
limits. Tracing needs exhaustive-when-bounded graph coverage, per-edge
narration, and caching per start symbol — a different shape that is simpler
and more predictable as a dedicated traversal.

### Full multi-language semantic briefing/tracing

Deferred until a separate `SemanticNavigator` lands (see ADR-001); for
non-Python projects the skeleton degrades to text-level facts (files,
directories, entry-point scans) and tracing returns an explicit
"start symbol not found" instead of pretending precision.

## Consequences

- New config sections `briefing.*` (top_files, max_modules, summary token
  budgets) and `trace.*` (depth, branch_width, max_nodes, min_confidence,
  narration_max_tokens) with validated defaults.
- The briefing skeleton is instantaneous; model work is optional, incremental
  and per-file cached, so switching models or editing files only regenerates
  what changed.
- Trace steps are always backed by a call-site file:line from the index;
  ambiguous call sites surface as explicit branches, preserving the ADR-001
  rule that ambiguity never becomes a false exact edge.
- Briefing/tracing quality is bounded by Python AST semantics; non-Python
  files contribute text-level signals only.
- Coverage gate raised 67 → 72 to absorb the new modules (briefing 92%,
  tracer 94% at acceptance).

## Verification

- `backend/test_briefing.py` — skeleton determinism (entry points, module
  edges, core ranking, reading order), generation stream, caching, model
  failure degradation, Markdown export.
- `backend/test_tracer.py` — BFS ordering, cycle termination, ambiguous-edge
  isolation, cache hit without model, Markdown export.
- `backend/test_briefing_api.py` — HTTP contract: SSE envelope validity,
  generate→cache→export flow, trace endpoint steps and branch reporting.
- Existing suites stay green, including `test_gold_context.py`
  (Recall@1 = 100%, no false exact targets).
