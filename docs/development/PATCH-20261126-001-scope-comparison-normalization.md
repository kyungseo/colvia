# PATCH-20261126-001 · Reuse normalized scope comparisons

Status: completed. The Owner accepted the reviewed source result on 2026-11-26.
Baseline: public v0.6.0 main `d913079b316574367b31304c4653ee2b1be8831c`. This merge has identical files to the measured source basis `abf1acc549ec9b344c7ff791b0dff73243f19ba0`.

The Owner authorized one static R0 and R1 and the bounded implementation and verification after R0 on 2026-11-26. Keep the separate Owner decision for accepting the result and any later Git operation.

## Scope and checks

When both `verify_scope` inputs are ordinary lists or tuples, use the two already validated path maps to compare entries. Keep the independent `changed_paths` helper's validation and the legacy repeat iteration for other iterable types. Product callers build operation-local entries from snapshots, decoders, or normalization and do not access mutable caller objects concurrently. Keep changed path ordering, refusal priority, approval, exact tree roots, capture and publication. No file observation, record version, storage, or scope policy changes.

Use focused normal and optimized regression in the ordinary Work, scope, observation, rework, composition, delivery and worker state lanes. Check matching roots and differing canonicalization counts on the same Mac with a synthetic 10,000-entry submit and 100,000-entry scope comparison. These checks exercise the changed expression and its normal consumers. Release-wide qualification remains a separate decision. Revert the source change without migration if needed.

## R0 disposition

Claude Opus 5.5, fresh subscription session, static review with tools disabled. Verdict: accept. The dispositions below summarize the bounded proposal and its review.

- F1 accept. Preserve existing one-shot iterable behavior and confirm the product callers use sequences. Passing two already-consumed iterators leaves the second comparison empty in the old code. Any change to that input contract needs a separate scope decision.
- F2 revise. The excerpt omitted the final line. The exact baseline and candidate both return the sorted tuple of changed paths.
- F3 accept. Exact built-in type check, including mixed sequence pairs. Exercise a subclass with changing iteration and a one-shot pair against the baseline.
- F4 accept. The fast path assumes stable operation-local, validated inputs. External files continue to be checked at the existing observation checkpoints.
- F5 accept. `codec.require` explicitly raises `RecordError`. Run each mode against its matching baseline with checks active.
- F6 accept. Include empty, shared same-list, order of invalid/opaque/outside failures, case/ancestor and both canonicalization limits in the focused equivalence check.
- F7 accept. Interleave bounded direct samples on the same host and record interpreter, SQLite, harness/source identity, and variation. Measure scope CPU and WorkService submit independently.

## Result and R1

The candidate changed only scope comparison and its development record. The baseline and candidate returned identical responses in 26 direct cases per mode. Focused regression covered 146 unique tests in normal mode and 146 in optimized mode. In normal mode, 124 passed initially, 21 of the 22 Git cases passed after adding a task-owned XDG config path, and the remaining case passed when the established exact read-only OS process observer allowance was applied. The retries changed the test environment only. The product diff and source test assertions stayed fixed.

On one Mac in the same synthetic A/B/B/A run, median CPU for a one-file scope comparison at 100,000 entries was 3.748 → 1.880 seconds, with canonical calls 4 → 2. Median CPU/wall for the 10,000-entry WorkService submit with actual SQLite and injected file observations was 4.159 → 3.616 / 4.185 → 3.628 seconds. The baseline/after tree references, final Work state, sequence, two observations, six whole-tree reads and seven builds matched. The three scope calls removed six normalizations. This supports the local change, within the selected fixture and Mac source lane.

Claude Opus 5.5 gave R1 accept with no blocking findings, using a fresh tool-free subscription session. The exact packet and verbatim response are retained separately.

- R1-1 accept. Existing benchmark counts show two normalizations in the exact tuple scope call and six fewer across the three submit calls. Direct paired controls retain ordinary mixed list/tuple behavior and the one-shot iterable result.
- R1-2 accept. The unchanged code diff hash was checked before R1 and after the reruns. The only test recovery changes were the isolated runner's shell variable, XDG path and exact read-only process observer allowance.
- R1-3 accept. Two direct samples per side and one separate instrumented run bound the performance claim to the observed Mac.
- R1-4 defend. Keep the current concise compatibility comment and the exact reviewed code.
- Driver corrections. Mixed exact list/tuple pairs take the fast path. Duplicate and case-folding alias paths are rejected during canonicalization before maps are built. All six Work samples ended in the review state at generation sequence 5.

The Owner accepted the result on 2026-11-26 after R1. The accepted source diff against the stated baseline has SHA-256 17cee5e23fce13b690844efc9f45780e615c2385d8bde754b4286a533151732d. The acceptance covers the scope comparison change and the focused evidence above. Package qualification, Git integration and any change to the legacy iterable contract remain separate. Retain this checkout and the reviewed source and test evidence through integration or an explicit disposition.
