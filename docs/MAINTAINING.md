# Maintaining

In the source repository, development of the current SQLite-based Colvia Preview starts at `CONTRIBUTING.md` and the “Developing Colvia” section of `docs/README.md`; its code is under `src/colvia/`. The Source Layout below describes the earlier `continuation-1` profile. The [evidence reuse and selection rules](#evidence-reuse-and-selection) on this page also apply to current source work. See [post-release maintenance](#post-release-maintenance) for current Preview operations.

## Post-Release Maintenance

Use these checks to keep official installs and updates available, preserve Work records, and keep protection claims backed by evidence. The operating cadence and upgrade support window are proposed defaults from the [maintenance draft](development/CHORE-20261204-001-post-release-maintenance.md). Apply the existing release and incident procedures within their approved scope. See [building and verifying Preview packages](development/preview-build-and-release.md) for the current build inputs and checks.

Start with [regression selection](development/regression-testing.md) to trace an issue across features and compare release inputs. For package managers, hosted checks and publication recovery, follow the [build and distribution guide](development/preview-build-and-release.md#distribution-and-recovery). Keep the candidate results in the release record.

### Operating Calendar

| When | Check | If action is needed |
| --- | --- | --- |
| Weekly | Check the last successful public timestamp refresh, the expiry on each published platform, and whether the next scheduled run is enabled. Check official provider releases and security advisories for changes that affect Colvia, and confirm supported upstream installation and any explicitly offered fixed packages are still available. | Route a failed or missed refresh to the release operator. Check provider security fixes, withdrawn artifacts and login failures promptly. Reuse the existing login and initialization check when a failure signal or a candidate change calls for it. |
| About six weeks after a release or an offline renewal, if no new release is planned | Follow the [six-week check in the distribution runbook](https://github.com/colvia/downloads#refresh-the-signed-timestamps). | Use the runbook's warning lead time to decide whether the next release can refresh the metadata in time. Prepare an approved renewal for the current release if needed. |
| At release, runtime or tool replacement, or a change in user behavior | Use the applicable checklist below. Group ordinary upstream changes with release preparation, and review whether the supported provider version floor, publisher identity and tool interfaces still serve users. Revisit fixed fallback packages on the same proposed four-to-six-week review interval when those packages are offered. | Address security, authentication and protection regressions ahead of routine changes. Record the impact, the next decision and when to revisit any deferral. |
| When an incident is reported | Identify the affected version, platform, provider and first failing step. | Follow [incident response and handoff](#incident-response-and-handoff). |

Track provider changes that affect installation, sign-in, tool execution, permissions, cancellation or organization-managed settings. Consider new AI tools, models and capabilities in the existing product follow-up record when they address a specific user need.

### Distribution Health And Recovery

- The [distribution repository's timestamp workflow](https://github.com/colvia/downloads/actions/workflows/refresh-preview-timestamp.yml) refreshes `timestamp`. Confirm the existing failed-run notifications reach the responsible operator. Independently check for missed runs and expiry at the public URLs, including when the refresh workflow is disabled. Add an alert if those checks leave a gap. Check the workflow and live metadata directly, including the inactivity limit in the linked schedule rules. [GitHub schedule rules](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)
- For a failed or missed refresh, inspect the failure stage and the live publication. If `targets` and `snapshot` remain valid, use the existing manual timestamp workflow. Verify the public result for each platform before recording recovery and preserve the prior successful run in the record.
- When a release gap would outlast `targets` or `snapshot`, prepare offline renewal over the approved package bytes. Qualify the same-version publication path before using it and follow the existing approval procedure. Preserve signed metadata version progression and use the separate root renewal or rotation procedure when needed. [TUF metadata roles](https://theupdateframework.io/docs/metadata/)
- The Owner decides adoption of qualified runtimes and tools, changes in support, signing and publication. A designated operator or agent can monitor, report changes, prepare candidates and run checks within existing authorization. Keep key custody, recovery locations and private evidence in the private operations record. Use repository-relative links and public sources in this guide.

### Runtime And Tool Maintenance

Use the released manifest, runtime inventory and existing dependency locks as the version record. In the release or operations record, link the official source, supported platform and architecture, qualified version and artifact identity, last successful check and replacement trigger. Record the version actually published when closing out each release.

| Dependency | What to track |
| --- | --- |
| Colvia's dedicated Python runtime | Track the platform package, its provenance and hash, Python and SQLite versions, bundled TLS libraries, and applicable advisories and support dates. Review the package inventory, verifier compatibility and both native and Python slot admission rules when replacing it. [Native admission](../distribution/foundation-launcher/main.go) · [Python slot admission](../src/colvia/updates/slots.py) · [Python support dates](https://devguide.python.org/versions/) |
| Qualified provider and protection tools | Track provider CLI availability, sign-in, command interface, macOS Seatbelt policy, Windows isolation runtime, and managed settings that can change effective protection. For an existing official CLI, compare the admitted version, publisher and actual executable used for the Work. Track explicitly selected fixed packages and sealed bundled tools by exact identity. Follow [protected tool replacement](#protected-tool-replacement). |
| Registered tools and optional checks | Track the user-registered Git and any approved Node/npm or other checker used by protected Work. For Git, check whether the same registered official supply can be verified again after an update. When provenance changes or cannot be established, use the replacement registration path. Treat a different registered checker as a change to the affected workflow. [Git registration](../manual/en/git.md#git-register) |
| Build, publication and update verification | Track the native launcher and notification receiver when shipped, the build environment, pinned CI actions, signing utilities, and the verifier's TUF, cryptography and TLS dependencies. Preserve platform-specific locks, artifact identity and applicable third-party notices. [Source verifier lock](../distribution/update-verifier-lock.json) |

Follow [evidence reuse and selection](#evidence-reuse-and-selection). Check every supported combination for impact, and test the behavior whose risk changed. Reuse applicable evidence when its runtime, inputs and protection assumptions still hold. Widen the checks when a shared boundary changed or the impact cannot be bounded. Preserve exact user-facing claims for supported combinations.

### Release And Maintenance Publication Checklist

- [ ] Confirm the version, commit, approved packages, hashes and support table refer to the same release. For a metadata-only renewal, verify the approved package bytes remain the same and check metadata version progression and expiry.
- [ ] Check affected official install and update paths. For a runtime, record format or recovery change, open an existing project after upgrading, read an existing approval and submission, and resume an in-progress Work. Check interrupted recovery where the changed path can be resumed or repaired. The proposed ongoing support default is to fix the latest public Preview and verify upgrades from its immediate public predecessor. The 0.7 release checks include the documented update from 0.6.4. Review older upgrade paths when an affected user needs them.
- [ ] For changes likely to affect wait time, compare a representative Work from start through review and acceptance against the same baseline. Preserve the environment and what timing includes.
- [ ] Apply the [existing guidance and package checks](development/user-documentation.md#check-affected-guidance) to affected instructions, examples and limits. Keep the English and Korean readmes and manuals aligned with the published release notes and the packaged guidance.
- [ ] After authorized publication, verify the official URLs, signatures, expiry and package identity. Record the last known-good publication and the next check. Complete the existing [release closeout checks](development/WORKFLOW.md#github-release-procedure), including the Owner's daily-use installation when authorized.

### Runtime And Tool Replacement Checklist

- [ ] Identify why the change is needed and verify the source, platform, architecture, version, hash and any required signature or license. Check installed dependencies and the part of the workflow that enters them.
- [ ] Compare changed interfaces and protection inputs. For a provider CLI, check sign-in, initialization, effective management settings, admitted tools, file and network protection, and cancellation or cleanup as applicable. Check whether an in-progress Work can resume and whether the dedicated sign-in carries forward. Test a persisted sealed review and the first execution with the replaced CLI separately. Confirm how the installed entry responds when the user's usual CLI updates.
- [ ] For a Python replacement, align the native launcher, slot admission and release manifest. Verify the actual Python, SQLite and TLS components, then check representative record access, transaction and recovery paths, and any protected worker that runs through the packaged Python.
- [ ] For a publication or verifier change, check the signed candidate and a supported previous install's official update path. For registered Git or checker changes, check the affected connection, edit, review or acceptance path.
- [ ] Record synthetic results, actual authentication observations and installed Work results at their respective levels. Record the adoption or deferral decision, the supported fallback and the checks that remain.

### Incident Response And Handoff

1. Collect the release, OS, CLI version, first failing step, error and a synthetic reproduction where feasible. Use [public bug reporting](../CONTRIBUTING.md#questions-and-bug-reports) for ordinary issues and [private reporting](../SECURITY.md#english) for protection failures or vulnerabilities. Keep credentials, private paths and project data out of reports.
2. Prioritize unauthorized changes, loss of access to Work records, and failure of official installation or update. Identify affected combinations and have the Owner decide whether to pause publishing, advise users to pause the affected feature, or issue a verified correction.
3. Verify recovery on the affected path. For records, open and resume the affected Work. For distribution, check official installation or update using the released trust chain. Record the result and any remaining limits.
4. Keep the current release, last known-good install and refresh, upcoming expiry, responsible operator, recovery references and pending decision in the existing release or operations record. Verify that the required recovery material can be opened. Close the immediate incident and track any durable fix in its existing work record.


### Download connectivity

Installation, updates and protected tool provisioning require direct HTTPS to the configured official endpoints. A proxy-only environment needs an approved direct route for these operations. Track explicit proxy support as a follow-up, including authenticated proxies, platform behavior and signed download verification.

## Earlier Continuation-1 Profile

Continuation-1 profile; see [authorization and qualification](README.md#continuation-1).

Current document authority is indexed in [README.md](README.md). These instructions describe the single-home `continuation-1` profile. For source development, consult the exact decision records for Owner acceptance and activation of the successor under DR-0001. The decision records establish source-contract activation; installation verification checks the installed product.

## Source Layout

- `colvia`: isolated installed launcher and explicit trusted source entry.
- `src/hv2ref/cli.py`: source/installed commands and exit codes.
- `workspace.py`: root format, target classification, cooperating writer guard.
- `work.py`: content observations, Work graph, publication and decisions.
- `intent.py`: guided intent validation, graph and publication.
- `candidates.py`: bounded planning history, guarded writes and read-only candidate view; no execution authority.
- `umbrella.py`: direct-child composition, captured references and history/current predicates; no scheduler.
- `continuation.py`: bounded Work-local follow-up graph, Owner selection, exact retry/cancellation and shared pending guard.
- `product.py`: exact inventory, binding, lifecycle and recovery.
- `view.py`: read-only GFM projection and bounded document observations.
- `adapters/colvia-work/SKILL.md`: manual natural-language entry guidance.
- `jsonio.py`, `errors.py`: canonical JSON, durability primitives and errors.
- `tests/`: stdlib contract tests, installed CLI fixtures and bounded independent auditor.
- `receipts/`: immutable historical evidence; presence is not current qualification.

Use [Records And Retention](REFERENCE.md#records-and-retention) for the common recording default. Routine development keeps its plan, selected checks, result and limits in the existing Work narrative; a new receipt, source copy or validation archive is not required for each run. Add exact raw evidence only for an identified failure, qualification, reuse or delivery consumer, with its end condition. This does not remove any existing authority, historical evidence or recovery prerequisite.

Generation modules and old stores/commands are removed. Source-only generation contracts remain as historical records; their operations are unsupported. Bounded N4 evidence covers parallel-process, interruption and unavailable-evidence checks; removing the legacy tests did not by itself discharge those obligations.

## Validation

For a fixed candidate and each OS/runtime/build combination being qualified, run in an isolated environment. The version allowlist does not mean that every combination is qualified; see [Security and Support](SECURITY-AND-SUPPORT.md). The uncalibrated suite commands are:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -B -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -B -O -m unittest discover -s tests -v
git diff --check
```

Child interpreters require the environment bytecode setting as well as `-B`. Check for unexpected source artifacts after testing. Lifecycle changes require actual fresh Git/non-Git targets, init/update/rollback round trips, repair/detach, interrupted prefixes, drift, unsafe-path refusal, secret-sentinel invariance, and plain-reader evidence. Run potentially mutating tests without real credentials or network in a constrained runner. Test worktrees alone are not sandboxes.

## Validation Frequency And Native Timeouts

Ordinary adopter intent/Work use does not require the product development suite. During development, choose checks by the changed behavior:

- Non-shipped prose: links, rendering and claim consistency.
- Local view/help changes: focused tests and shared-boundary regression. Shipped documents/adapters also require managed-inventory and consumer-path checks.
- Record, acceptance, writer, lifecycle or recovery changes: positive/refusal/interruption/recovery cases and complete normal/parent-optimized regression.
- Tests or runner changes: verify the altered assertions, collection, fixture, isolation and execution semantics. A safety-oracle change belongs to safety validation; preserve the previous complete-run evidence separately from focused evidence for the new test source.
- Runtime/platform additions: fixed focused and complete runs on the new combination, plus relevant existing-environment regression.
- Work feature parity: run the same applicable request on ordinary, protected and pseudonym Work, including Windows protected-first entry and each shipped pseudonym provider path. Check discovery, the actual command, repeat reads, revision requests, resubmission, exact accepted text, refusal, interruption and new-chat resume. Check downstream history, knowledge, follow-up, Git preview, backup and restore. Include mixed links and an older reader when records change. For pseudonym Work, verify that only the sealed pseudonym result is exposed through review and accepted-result routes. Exercise the selected local restoration separately and check that the original, name map and restored copy stay protected. Record evidence for each applicable path. A justified difference needs its invariant, safe alternative, user guidance and a refusal test. A missing implementation or untested path remains open. Repeat affected flows from the packaged candidate.
- Release candidate: a complete regression anchor plus justified checks for every cumulative change, and exact-artifact lifecycle smoke. Run a new complete matrix when the anchor cannot support the changed behavior or environment; candidate naming or a whole-source digest change alone is not a reason to repeat it.

Use focused checks during iteration; finish related corrections and documentation before freezing the candidate. Repeat a complete matrix for changed risk, an invalidated oracle, a failure or a concrete unresolved concern, not for each small edit. Source/control/runtime digests still detect input drift within a run; they do not automatically determine the next run's scope.

### Evidence Reuse And Selection

Reuse is an explicit Driver assessment in the existing verification plan/result, not an automatic pass or a new registry. Compare the candidate cumulatively against the complete-run anchor, not merely against the last commit. When preserving a complete-run anchor for qualification or planned reuse, retain its original receipt, exact source/artifact identities, ordered discovered and executed test IDs, both mode results, runtime/build, environment, runner/policy, budgets and known failures. Keep that evidence once at its existing location; do not duplicate it for each later check. A narrative can serve as the original receipt only if it contains all applicable anchor information listed here and its exact version is fixed and recoverable through a Git commit or equivalent immutable retained bytes; a mutable working summary is insufficient. This requirement does not make every routine run a future anchor. Missing or unverifiable evidence cannot support the reuse that needs it.

Classify by behavior, not filename extension. Unchanged executable bytes are necessary for an unchanged-code claim but not sufficient to waive verification: shared fixtures, imports, discovery/order, assertions, runner isolation, packaging, dependencies and agent instructions can change behavior. For test-only changes, check changed tests and affected consumers; retain a separate result for new assertions. For shipped prose-only changes, check claims, links/rendering, exact inventory and installed/update/repair/detach consumption. Entry/adapter instructions additionally need affected entry/resume behavior checks. Acceptance, record or recovery semantics and new runtime/platform combinations still require the complete matrix described above. If interaction or isolation effects cannot be bounded, run the affected complete matrix.

Cover four points briefly in the existing plan before execution, without requiring a separate file or fixed fields: (1) cumulative change and risk, (2) evidence reused and missing, (3) new checks and why narrower checks suffice or do not, (4) exact IDs/modes and expected duration/budget. The Owner's existing scope and execution authorization still applies; this adds no repeated acceptance gate. A full-rerun proposal explains which risk the inherited results do not cover.

Report three separate categories: executed on this candidate, inherited from an identified anchor, and unverified/unresolved. For a selected run, identify the selected/executed tests and collection scope; preserve full ordered discovery when the qualification or reuse claim needs it. A focused run cannot be reported as a complete run even if every selected test passes. Retain skip, expected failure, interruption and unexplained-failure limits. Non-recurrence is not a fix. The new artifact must have its own inventory and lifecycle evidence because changed shipped bytes change release identity. Never relabel an old PASS as a fresh execution or as proof for a new OS/build. General usability and adopter acceptance remain separate.

The following native runner observations are historical. Their full source/runtime/runner inputs are not bundled here, and the old-generation `receipts/` are not their qualification anchor. [Security and Support](SECURITY-AND-SUPPORT.md#historical-observations) identifies that availability limit. Do not use these summaries alone to select a reused PASS or claim a reproduced run.

Earlier native qualification used a calibrated runner that replaced only explicitly supplied 45-second subprocess timeouts with 240 seconds; the original budgets and observations remain historical evidence. Later isolated A/B work identified repeated process-spawn overhead when Seatbelt denied listing `/dev/fd`. The earlier worker-integration qualification (called N4 in historical records) used a new runner policy allowing only `file-read-data` on literal `/dev/fd`, with network denial and write boundaries retained. It ran 424 unique test IDs in each of normal and parent-optimized modes without timeout substitution; both passed with no skips or expected failures. The two modes together took about 38 minutes for that source/runtime, not a future duration guarantee.

Keep source, test IDs, controller and policy bytes unchanged during each qualification run and retain the exact recoverable inputs needed by its named consumer. A Git revision or existing durable artifact can preserve them; freezing a run is not an instruction to copy every source tree into a permanent archive. Use the recorded final GIL-enabled Homebrew CPython 3.14.7 identity for reproducing that qualification; check executable digest and child interpreter identity before and after, canary failures outside the write boundary, and network denial. Do not reuse the old calibrated timeout requirement as a current default or reduce file-descriptor limits to conceal runner cost. Preserve both historical and new runner evidence separately. No portable native sandbox runner is shipped with this candidate.
Set the next runner's total budget from measured duration plus an explicit margin before starting. Record current test/phase and completed IDs; a quiet log alone is not a hang. Budget exhaustion is incomplete execution, not an assertion failure or a pass. Observe natural process completion separately from process-group absence after cleanup. Parent `-O` does not propagate to installed launcher or auditor children.

For unexplained failures, preserve the original run and capture failing synthetic state before fixture cleanup. Non-reproduction does not establish a root-cause fix. An explicit bounded owner risk decision can remove a progress blocker while retaining the failure and a recurrence trigger; it does not authorize known integrity defects or turn that run into a pass.

## Release Inventory

`CONTINUATION_MANAGED_PATHS` in `product.py` defines the candidate's 30 shipped files; `DELEGATION_MANAGED_PATHS` preserves the literal historical 29; `ENTRY_MANAGED_PATHS` and `SERIAL_MANAGED_PATHS` retain their literal historical 29-path sets; `UMBRELLA_MANAGED_PATHS` retains 28 paths; `LEGACY_MANAGED_PATHS` retains the exact 27-path old history set. Canonical inventory names, byte counts and SHA-256 determine release identity. Exact membership includes directories; missing, extra, linked, reordered, or mismatched bytes fail. The launcher validates all twelve importable modules before executing them. Tests, historical generation contracts and receipts are not shipped.

Keep inventory, bootstrap module allowlist, docs and detach tests aligned. Do not add project truth, configuration or secrets to the managed set. Updating launcher bytes requires the existing receipt-bound switch and independent-source recovery path. Release compatibility requires qualification; a valid digest is not compatibility proof.

For protected Work, link the exact signed release manifest, its tool-supply inventory and the corresponding verification record for each platform, architecture and provider. The tool inventory carries the supplier distribution, package and file identities, signing requirement and any OS component condition. Maintain user-facing support in the [English reference](../manual/en/reference.md#protected-git-environments) and [Korean reference](../manual/ko/reference.md#protected-git-environments).

<a id="protected-tool-replacement"></a>

### Protected Tool Replacement

1. Identify the affected combinations when a supplier asset is unavailable or signing, login or OS verification changes. Preserve the previous exact release evidence and working private copies.
2. At adoption, verify the supplier signature or a signed supplier distribution manifest. Record verified package and file SHA-256 values in the tool inventory covered by the signed Colvia release manifest.
3. At download and at use, apply the existing signature, hash and execution-environment checks that govern the path. For macOS, reverify the OS-provided sandbox executable against the release conditions after an affected OS update.
4. On Windows, check the minimum version and publisher pin used to discover an existing agent. Bind the exact verified executable and runtime version at start and preserve its identity for the Work. For an installed Codex, check the verified provider package and the admitted search helper. Qualify a rotated publisher certificate before reuse. Keep the release-pinned download available as an explicit choice. Compare the bundled MXC and Node with the manifest, including their notices. The internal checker uses the bundled Node. Project npm uses the user's verified Node when the approved check supports npm.
5. Test the affected first setup, login, protected execution, cleanup and review. For a pseudonym-copy combination, include local restoration and V4 review. Use a standard account with a different ordinary Node, an ordinary CLI already signed in and used, and no private tool copies. Record actual downloaded and locally copied bytes separately. Check the pre-download space prompt, retry, reuse, ordinary environment and, on Windows, Defender. Link the last passing evidence before changing the released support table.

## Reading Budget And Claims

Keep the maintainer entry short. Limit the mandatory entry set to the three files `AGENTS.md`, `README.md` and `docs/GETTING-STARTED.md`. The limit for `AGENTS.md` is 2,000 tokens. Record the other two counts and the sum for comparison only. The combined count has no pass or fail threshold. See [DR-0011](decisions/DR-0011-entry-reading-budget.md) for the change in scope.

After relevant edits, measure the exact files with `tiktoken==0.13.0` and `o200k_base`. Record hashes, tool and cache identity, counts and any unavailable measurements. Keep the fresh-reader exercise, including finding the right starting point, action and recovery guidance. These checks belong to maintainers. Contributors and installed projects need no tokenizer.

Commands and current docs change together. Public identity, license, version, distribution, native runtime admission and real adoption require their own evidence. Historical receipts are never rewritten to match a new source.

Dedicated Python runtime qualification uses an explicit patch allowlist. The installed provider CLI policy in [Protected Tool Replacement](#protected-tool-replacement) has its own minimum-version and verification checks. Later 3.14 patches, 3.15, prereleases and free-threaded builds require separate qualification. Optimized parent tests do not make installed launcher children optimized. Historical receipts retain their original runtime identity.

## Inventory Window Compatibility

New candidates declare `WORKSPACE_INVENTORY_ID = "continuation-1"` once as a literal in the existing managed launcher. Packaging reads that declaration without importing candidate code. A declaration is not a trust credential; source identity and qualification remain necessary. The current managed set is 30 paths with `colvia` and `adapters/colvia-work/SKILL.md`. The reader retains the literal old 29-path delegation-1 and entry-1 and planning-1/checkout-1 inventories, exact 28-path umbrella-1 and original 27-path human-1/worker-1 history, and rejects serial-1 or unknown windows. Do not derive old memberships by renaming the new set.

Releases in the same inventory window must read each other's records and preserve their meaning in both directions. An incompatible semantic change requires a new inventory_id, an explicit transition design and human approval. After the first durable schema-5 continuation-1 switch receipt, downgrade to delegation-1 or any older window is refused even before any continuation record exists. Historical entry-1 transitions retain their original one-way schema-2 boundary. Test Q-created local and worker records after rollback to P; a matching window name alone does not establish compatibility.

The recorded N4 source completed bounded worker execution, complete 424-ID regression in both modes and exact-artifact checks. A later documentation or source change has a different release identity. Assess which earlier regression results remain valid and perform the exact-artifact checks described above. To establish the candidate’s qualification, use its separately identified immutable evidence and artifact digest. An equivalently complete, fixed narrative can serve as the original receipt under [Evidence Reuse And Selection](#evidence-reuse-and-selection); a routine summary is insufficient. Previous human-1 evidence does not qualify worker-1.

### Windows-2 Qualification Boundary

Windows-2 uses the exact Windows membership and record-pair contract, distinct from the common continuation-1 candidate declaration. Explicitly prepare/identify the Windows literal and payload before candidate creation without importing candidate code. Profile/OS selection does not rewrite payload bytes. Fix the prepared Windows source identity and verify exact source/artifact/published/refetched bytes under the existing equality rules. Identify any common-source preparation before that comparison; do not hide a transformation in packaging or runtime selection. Preserve historical memberships and current macOS defaults. A matching window, profile, schema or payload digest is not qualification. For windows-2 only, its explicit window/pairs qualify the current-writer and schema-3 statements in Checkout Proof And Detach Versions and Entry-1 Candidate Validation Boundary; those statements retain their entry-1 and historical meanings.

Fix each source/installed/retained writer and artifact identity for the selected compatibility matrix before execution. Verify new-window old-writer refusal before authority/content publication, including fresh targets and local/intent/worker/parent/planning/lifecycle paths; cover incomplete init, same-window switches and detach6 prefixes. For an exposed known cooperating old writer, both an observed publication and an unverified/unavailable refusal check block completion of candidate qualification and activation. Fix the actual exposure set and paths; unknown exposure cannot be claimed as non-exposure. Require verified refusal or an evidenced non-exposure boundary removing that access path; a warning or residual-risk label is insufficient. Any changed persisted semantics, support scope or trust boundary returns to exact contract acceptance. Do not claim every historical writer was checked from one unknown-window test, and do not require recovery of all historical writers when the bounded exposure analysis establishes that they cannot reach the candidate.

Qualify current-format integrity using the common worker condition and existing guards, including stable tracked modes, eligible untracked cases, index-only tracked additions, deletion absence, mixed unsupported results and prepare-to-apply drift. Keep original pending/replay/cancellation behavior, independent whole-result observation, original record bytes and macOS successful mode-change expectations. Verify same-window bidirectional reading, Q-created records on P, Windows Exact Repair Observation and its independent completion checks, detach6's complete post-removal inventory/internal-link/suffix/preservation validation, and the inability to initialize detached authority.

Verify native local NTFS admission for existing/absent target paths, staging, guard scratch, external backups and existing files with mandatory write-capable flushes; include non-NTFS/remote/unknown refusals, volume identity drift and same-volume replacement without imposing a fixed-drive-type or same-volume-backup rule. Verify new-file read-only-clear observations and whole-operation rejection before first durable publication for existing read-only replacement/removal or mandatory-write-capable-flush files. Distinguish pure preserved/read-only files from required reflushes in an admitted recovery prefix; retain required sync duties. Cover post-check drift, actual flush failure and interrupted prefixes in init/switch/repair/detach and authority/worker publication as applicable. For repair, cover completed-replay bound-attribute drift, exact retry eligibility after external attribute restoration, fresh-preview refusal while a read-only replacement target remains, and a separately admissible fresh preview with preserved old evidence, new identity/backup and existing authorization. Prove actual pending barriers still refuse the latter. These cases are part of the selected qualification scope, not extra mandatory full matrices.

Use a compatible qualified reader for detach6 evidence, including its embedded complete plan and post-removal state. Do not assume older readers were changed by this contract: an unsupported or unknown reader's output, including a false PASS, is not detach6 validation evidence. If such output was required for the qualification decision, the corresponding proof is non-pass until valid evidence is supplied. This read-only evidence disposition is distinct from the exposed old-writer publication/refusal gate.

Run the complete normal and parent-optimized regression plus focused lifecycle and macOS regression/reuse assessment under the existing evidence-selection rules. Use the representative native UTM full run and focused x64/physical follow-up allocation specified for Windows admission; add full runs only with a concrete mechanism and justification. Fix runner boundary, discovery/executed ID ledger, budgets and actual runtime tuple. Unavailable execution, skipped cases or unexpected failures are not passes. Historical probe timing or source inspection does not establish those product budgets or results.

### Windows Verification Amendment 02 — Accepted 2026-10-28

For the Windows-2 candidate covered by this amendment, the Owner accepted a bounded replacement for the complete parent-optimized repetition above. It applies only to the designated Windows ARM64 UTM environment, GIL-enabled CPython 3.14.7, ordinary-user local-NTFS execution and the named candidate with its authorized limited corrections. Other candidates retain the general rule. This changes verification allocation, not the runtime, writer, recovery, support or admission contract.

Reconcile complete applicable normal coverage from fixed, recoverable, source-aware evidence. Distinguish newly executed results, inherited results, platform exclusions, separately accepted portable dispositions and unresolved cases. Replace the parent-optimized full repetition with the fixed 133-ID selection, guest normal/optimized compilation and import/dependency comparison, explicit optimized source and installed entry publication/refusal checks, observed child interpreter modes, and optimized qualified-auditor success/corruption checks. Keep controllers and independent result oracles unoptimized. Parent optimization does not automatically optimize launcher or auditor children. Static code equality alone cannot discharge native checks.

Reuse requires cumulative comparison of source, shared fixtures, assertions, discovery, dependencies, isolation and runner behavior. Cover affected consumers with actual focused checks, including the retained macOS matrix and subsequent changes. Bind the six selected P/Q compatibility cases to the exact final prepared artifact; one execution may satisfy both obligations only for the same frozen inputs. Preserve exposed-old-writer refusal, pending/interruption/concurrency, plain-reader integrity, exact inventory and all other existing safety criteria.

A runtime/dependency/flag change, optimization-sensitive branch, unexplained mode/import difference, disabled essential oracle, broad shared change or unavailable recovery evidence invalidates the affected reuse. Run the necessary complete affected coverage or report incomplete; do not silently start an unfunded full run or claim a focused pass as a complete optimized run. This amendment grants neither future exemptions nor source-result acceptance, activation, publication, adopter application, Windows admission, additional architecture qualification or power-loss guarantees.

## Umbrella Candidate Boundary

The umbrella-1 development result has recorded review, Driver disposition and Owner acceptance with limitations. The earlier fixed source passed complete normal/parent-optimized regression; the later test-source follow-up has focused evidence. Keep those identities separate. The exact release candidate still requires the complete regression anchor and cumulative change coverage described above, plus exact-artifact transition and recovery qualification; do not describe development acceptance as release qualification. Do not promote earlier worker-1 receipts or a focused pass to qualification of this checkout. Include schema2 intent/Work round trips, ordinary schema1 behavior, mixed old/new inventory history, old-artifact refusal, Q-created records on P, and detach/plain reading.

The internal runtime seam returns `binding_ref`, `launcher_sha256`, and `inventory_id`. Current installed writes require continuation-1; the internal schema2 seam retains umbrella-1, planning-1, checkout-1 and entry-1 fixture support alongside delegation-1 and continuation-1; older two-field fixture doubles remain usable only for ordinary schema1 tests. Parent record schema2 does not change identity, selection, current, ticket, decision or manifest versions.

## Adopter Impact At Development Closeout

After completing and validating a Harness source change, the agent assesses its effect on known adopters and proactively reports one outcome: update recommended, no update currently needed, or installation state unverified. Assess once for the completed change, not after every source edit; use existing Work, release and adopter evidence rather than creating a registry or an extra mandatory document.

For a recommended update, report the target, observed installed release identity, exact candidate source/artifact identity and qualification state, expected effect, verification method, and rollback/recovery limits. Do not equate a source commit with an installed release digest. If the candidate is not fixed or the installed state cannot be verified, state that explicitly and identify the next check. Reconfirm state before applying; a snapshot is not permanent authority. A target without a current installation needs an adoption proposal, not an update claim.

Apply only after explicit Owner approval for that target and candidate, through the existing preview/confirmation procedure in [Operations](OPERATIONS.md). Verify the resulting binding, project-state preservation and relevant changed behavior, and link the result to the original change. Approval of source work, its completion or a merge is not adopter-update approval. A deferred update records the reason and re-evaluation trigger in the existing completion report; it does not force source work to remain open unless its agreed completion criteria require actual application.

Do not add automatic monitoring, bulk updates, Core management state or an additional acceptance gate. Keep target identifiers and installation observations in the private task report; the shipped instructions remain generic.

## Checkout Proof And Detach Versions

Only a verified active checkout-1, entry-1, delegation-1 or continuation-1 inventory enables the unchanged CRLF exception. Publication, same-intent rebind, acceptance/resume and view inspection use that verified value; absent, older or unknown windows keep exact-blob proof. Raw manifests and changed-path recovery are unchanged. Git must support `check-attr --source`; no minimum Git version is inferred. Live attributes/capability changes can refuse pending recovery until the original conditions are restored. Existing cancellation rules remain applicable; completed decision replay preserves recorded meaning while view reports fresh observations separately.

New continuation-1 detach plans and their enclosing receipts both use schema 5. Keys and null candidate release remain; removal validates `colvia`, each retained release's exact inventory, and retired-entry collision preservation. Readers retain paired schema 1/2/3/4 and reject mixed/unknown/non-integer versions; current writers and recovery require schema 5. Historical entry-1 schema-3 detach prefixes and all earlier pending operations need their matching retained source. Preserve old bytes; legacy detach recovery requires the exact retained old source. The independent stdlib auditor checks paired versions and preserved inventory/bytes, not full Work/candidate semantics.

## Entry-1 Candidate Validation Boundary

The retained entry-1 source uses schema 1 for init/repair and paired schema 2 for update/rollback, with `remove` containing exact old `hv2` only for the allowlisted checkout-1 transition and empty for same-entry switches. Validate both the ordinary lifecycle and [transition-specific admission/publication/replay](WORKSPACE-CONTRACT.md#entry-1-admission-and-publication), including captured-child references, OLD writer refusal, collisions and synchronization. A production runtime result without a valid `inventory_id` refuses; injected verifier doubles remain test-only seams.

The historical P3 alignment did not issue an exact-artifact qualification receipt. Preserve earlier measurements and decisions under the rule in force at that time. Apply [Reading Budget And Claims](#reading-budget-and-claims) to the current bytes. Line counts, byte counts and readability judgments cannot establish compliance with a token ceiling.

## Delegation-1 Implementation Candidate

This section retains verification requirements for the delegation behavior inherited by continuation-1; its heading is retained for existing links. Check the identified source or installed release and keep historical evidence within its recorded scope. Document presence and verification results do not prove human authentication, activate the source contract or authorize an adopter update.

Qualify the Core policy and every reader/installed path together. The source-only implementation plan requires current-candidate ordinary tests plus its explicit C01-C16 factory, and a separate retained exact-predecessor lane with the risk-selected compatibility cases under the changed controls. The retained whole suite is not required by the approved continuation; omitted cases remain unverified. Retained factory/observer bytes remain unchanged and that lane does not qualify new product behavior. Reject missing/duplicate discovery, skipped/unstarted tests, source/import drift and incomplete process cleanup. Keep structured subtest identity and actual timings.

The M1/M2 campaign's initial 10,800-second pair, 5,400-second retained and 28,800-second cumulative limits are historical preparation values. Its later explicit Owner continuation authorization removed automatic elapsed-time/correction-count stop caps for that campaign while retaining input identity, isolation, resource thresholds, process cleanup, failure accounting and scope boundaries. That exception is not a default for later tasks. Each later task states its own authorized commands, limits including cleanup, reuse assessment and failure disposition. An unmeasured kind remains unknown, never zero.

The identified M1/M2 candidate completed 656 tests in each normal/parent-O mode and 16 exact-artifact cases, with selected retained 17 in each mode inherited from their exact earlier inputs. Its development result was accepted on 2026-10-18. Those observations retain their original source/runtime/control identities. A later prose candidate reuses only justified unaffected assertions and supplies its own consumer and exact-artifact evidence under [Evidence Reuse And Selection](#evidence-reuse-and-selection). Contract activation, Git publication, real adoption, host enforcement and general usability remain separate.

## Continuation Qualification

The cumulative change affects record readers/writers, shared pending guards, installed admission, lifecycle schema and recovery. Use focused core/interface/process checks while iterating, then one complete normal and parent-optimized regression for the consolidated candidate; preserve required existing coverage. Record actual discovery IDs, subcases, runtime, input identities, duration and cleanup in the single owning development record. Prior passes remain inherited only where their behavior and controls are unaffected.

Fix the exact admitted delegation-1 artifact and the two continuation-1 artifacts P/Q before compatibility execution. Verify old readers/writers refuse after the first schema5 receipt, including a waiting old writer, before continuation exists. Check P→Q→P with Q-created continuation and preserved full truth. Process interruption and competing exact/stale tickets must use real processes and the actual guard/publication helpers; exception injection alone is not process-death evidence. Clone and independent auditor checks establish only their named read scope. Do not rerun complete suites solely because a document digest changes; assess the changed consumer and uncovered risk first. Passing synthetic checks do not satisfy real non-sensitive use, fresh-reader comprehension or Owner result acceptance.

## Official Execution Candidate Validation

The explicit macOS `official-execution-1` window uses 44 fixed payload paths, conditional flat-module bootstrap, and lifecycle schema7. Qualification requires fresh Git/non-Git installation, its exact admitted continuation predecessor, same-window P/Q round trips, preserved execution/Work/continuation history, repair/detach and actual interruption/contention. Old readers/writers, including a writer already waiting at the guard, must refuse after the first new receipt. Test execution grant binding, cancellation request versus confirmed stop, unknown process/effect resolution and no Core acceptance. Apply the complete normal/parent-optimized evidence-selection rules above; source-only runtime observations do not qualify the installed path.

## Official Execution V2 Storage Candidate

The explicit macOS `official-execution-2` window uses 48 fixed payload paths and lifecycle schema8. It adds metadata-only execution schema2, a versioned reader preserving v1 semantics, and an operator-provisioned private host control store outside Git and runtime read scopes. Only its exact admitted v1 predecessor may cross into this window; after the first schema8 receipt, old readers/writers and old-window rollback must refuse. Same-window lifecycle keeps its existing bidirectional read requirement. Do not qualify a moving source label or infer installation authorization from preparation.

Apply the preceding official lifecycle requirements to the exact v2 artifact, including Git/non-Git init, interrupted transition and recovery, a waiting old writer, Q-created execution history through P/Q rollback, repair/detach and independent plain-record reading. Check v1 preservation, strict v2 fields and transitions, before-reservation payload refusal, bounded diagnostics, external-original availability, unknown spawn/process identity, actual offline process closure, and unchanged-byte write failures. Include positive controls before scanning the complete truth and Git index for payload markers. Distinguish injected IO exceptions, real process death, actual worker observations and native sandbox qualification; one does not establish another. Complete normal/parent-optimized regression follows the cumulative-risk rules above. Owner result acceptance, native support, real-material protection, provider/model execution and actual adopter installation remain separate.
