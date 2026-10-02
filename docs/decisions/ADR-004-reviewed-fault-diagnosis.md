# ADR-004: Source investigation and repair review for fault diagnosis

Status: Accepted · 2026-10-03

Amends the diagnostic preflight and synthesis decisions in ADR-003.

## Problem

The shipped model is Qwen2.5-Coder-7B-Instruct Q4_K_M. It can reason about
source, but a matching definition is not evidence of a root cause. The original
planner saw locators rather than initial source bodies, and used ordinary code
question coverage to stop diagnostic research. Diagnostic instructions were
embedded in source context instead of the system message. Test assertions were
retrieved but repairs could still contradict them. An unknown receiver could be
incorrectly identified with a same-name function.

The [Qwen model card](https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct)
describes training for code generation, reasoning and fixing. The
[official family announcement](https://qwenlm.github.io/blog/qwen2.5-coder-family/)
discusses 7B code reasoning, but its Aider repair score of 73.7 belongs to 32B.
Neither establishes repository debugging reliability for this 7B Q4 deployment.
We retain the user's local model and evaluate the actual configured model.

## Decision

- Prioritize the deepest traceback frame, retaining middle windows of long
  functions and typed caller/callee evidence. Keep traceback windows distinct
  from symbol definitions so deduplication does not discard symbol ids.
- Find tests through production symbol uses, including differently named test
  files and assertions beyond their first 150 lines.
- Before accepting a model stop decision, perform bounded caller, callee,
  call-site and symbol-use checks for at most three diagnostic seeds. Empty
  successful reads count as completed checks; errors, invalid source hashes and
  outstanding result pages remain incomplete. Existing step, call and time
  limits still apply.
- Show actual source bodies, line numbers and symbol ids to the planner. Retain
  a compact source snapshot, attempted-tool ledger and the latest complete tool
  transaction. Count native tool schemas with the active tokenizer and reserve
  planner output before issuing a request.
- Use `diagnostic_review_complete` to report completed source checks, rather
  than claiming that a root cause has been proved. Recheck static ambiguity at
  every diagnostic exit and produce a deterministic unresolved response when
  the binding is unknown.
- Put the causal-chain, alternative-hypothesis and behavior-contract rules in
  the system message. Repeat exact source assertions near the repair request.
- Parse simple Python equality assertions with literal expected values without
  running the project. Require the reviewer to predict the changed expression's
  actual output and compare it with the independently extracted expected value
  in code. A positive verdict cannot override a mismatch or a missing prediction.
- Hold diagnostic prose until a separate structured model review checks the
  proposed behavior against the supplied source and test assertions. Allow one
  revision and a second review. If review remains negative, invalid, unavailable
  or over budget, withhold the draft patch and return source locators with the
  limitation. Ordinary question answers retain streaming generation.

Both synthesis and review use the same configured local model. No remote
provider, model download, shell tool or project-code execution is introduced.
All review/revision requests are bounded by the context ledger and a shared
synthesis wall-clock limit.

## Consequences

Diagnosis takes extra generation passes. The UI reports a `reviewing` status
while the draft is checked and shows the reviewed answer afterward. A failed
review can produce a useful refusal to suggest a patch rather than a confident
but contradictory recommendation.

Model review is still fallible, particularly when the same model writes and
checks a repair. Even an output prediction can be wrong: only expected values
are extracted deterministically, not the program's runtime result. It is not a
substitute for executing project tests or knowing
business requirements. Python has semantic call graphs; other indexed languages
mainly have text retrieval. A larger model may improve reasoning, but the actual
deployment must be evaluated; switching models alone does not repair these
orchestration defects.

## Validation

Automated regressions cover early model stops, repeated but successful checks,
failed/stale reads, native call/result pairing, bounded context compaction,
mid-function error windows, late test contracts, a conflicting repair that is
revised, and a conflicting repair that is withheld.

`scripts/eval_debug_agent.py` runs the actual local HTTP/model pipeline on a
fixture with four production files, a late test contract, a same-name distractor,
100 unrelated files, and an unresolved dynamic receiver. Saved answers must be
inspected alongside its marker checks: these three examples are acceptance
cases, not an estimate of arbitrary repository repair accuracy.
