# Large first ordinary Work plan

Owner authorized implementation and focused checks after conditional R0 on 2026-11-26. Basis: `d913079b316574367b31304c4653ee2b1be8831c`. Status: implementation and focused checks complete; full candidate qualification pending.

Goal: preserve a single exact planned Work in a Git workspace with 100,000 regular files and about 20,000 directories. The first observation may read all managed files. Keep scope approval, exact-head publication, current policy checks, generation fences and original bytes. Subsequent Work performance and Windows worker orchestration have separate owners.

R0 dispositions: recompute interrupted observations, bind attempts to the same request and baseline, exclude live concurrent reuse, stage only canonical v1 tree records, and resolve a lost reply against recorded history. Keep ongoing preparations out of published backups. Measure bounded staging and final writer contention before selecting a release candidate. A changed backup format or an incompatible writer requirement requires a separate Owner decision.

Use small real Git fixtures, forced staging thresholds, interrupted requests, conflict and restore controls first. Follow the source validation rules for the final candidate; reserve native x64 qualification separately. Source acceptance and Git decisions remain with the Owner.

## Implementation and evidence

The ordinary plan path observes the workspace again before publication. Tree objects over the direct metadata budget are prepared in batches under request-specific claims. The final transaction verifies the claim owner, exact heads and dependencies and publishes the Work once. A retry after an interrupted preparation takes a fresh observation. A retry after publication resolves the historical transition and returns the approval receipt only while the same plan is current. Stored tree and backup representations remain v1-compatible.

On macOS, the focused selections covered the ordinary Work, store, backup, generation, submission and group paths in normal and parent-optimized modes. Independent child processes exited after the first staged tree object, after all staging and after publication. The committed plan counts were zero, zero and one. Tests covered competing requests, closed claims, backup restoration on either side of publication, and automatic request discovery from a new CLI process. A prior client produced identical published bytes for the same fixture and remained able to work on a separate Work. A reused manual operation ID could not substitute that Work's result.

With 100,000 synthetic observation entries, the actual Work publisher produced one planned Work and returned all entries and the original receipt on reread. A separate store-only fixture prepared 51,521 objects (42,009,884 bytes) in 806 data batches and one capacity check. On one Mac run, preparation took 4.21 s, validation plus publication took 20.16 s, and a simultaneous writer acquired its turn after 0.94 s. The final write transaction body took 0.89 s before its commit completed. These measurements exclude physical file observation, launcher startup and Windows execution.

The first result review identified an over-reservation after process death and a retry problem after a known refusal. The original Mac suite had no normal-mode failures and one optimized legacy delivery failure that passed in isolation. The Owner authorized both bounded corrections, a fresh static review, both full Mac modes and real-file checks. Capacity now observes process absence only when capacity would otherwise be refused, outside the writer lock, then rechecks the SQLite revision. An unobservable owner remains reserved. A repeat CLI plan can advance through up to 16 matching, conclusively abandoned automatic attempts. A published, active, conflicting or uncertain attempt always retains its identity. Explicit operation IDs preserve their previous behavior.

Next qualification requires regression and result review on the corrected candidate, followed by a dedicated native x64 run with 100,000 actual regular files, separately scheduled from Windows worker validation. The plan-specific traversal budget does not qualify start or submit at this size; those paths need their own implementation or evidence. No support or release decision is recorded here.

## Owner acceptance, 2026-11-27

The Owner accepted first-plan storage and recovery. The corrected candidate completed both Mac regression modes, focused recovery checks and a native Windows x64 ordinary first plan in a fresh repository with 100,000 tracked files. The final file inventory and Git index matched their initial values. An exact retry retained the receipt and history; both platforms produced the expected canonical tree. Qualification covers the first plan and exact retry on the tested shape. [First plan observation cost](PATCH-20261127-001-first-plan-observation.md) owns the remaining performance work.
