# Colvia 0.7 design and verification

This is the maintainer's integration record for the 0.7 Preview candidate. The starting revision was `4db4f41`. The behavior below describes the integration target and the evidence collected so far. Use the [published support instructions](../../manual/en/reference.md) for user-facing conditions and the [package checks](preview-build-and-release.md) to qualify a specific build.

## Environment and recovery regression

Exercise [the product guarantees](product-principles.md) on plain folders and Git projects. Vary the name and format of unrelated data. Require explicit exclusion, unchanged data, target-only results and a readable review after reopening. Change one fact at a time to exercise a scope collision, a peer claim, a protected control, a changed target, a lock and a failed write. Check both languages and the next safe action. Exercise protected, pseudonymized and parallel paths separately. Never apply ordinary exclusions to worker evidence.

For every decision that reads a workspace, identify the exact bytes, file identities and permissions on which the decision depends. Test the same change before start, during work, on revision, after submission and during publication. Reopen with a new process, exercise backup and compare the packaged code. Keep these cases paired.

| Evidence | Expected behavior |
| --- | --- |
| Approved target, instructions, execution policy, Git state, peer claim or structural boundary | Preserve the exact checks at the stage that uses the evidence. A change to unrelated data must never hide a change to a protected input. |
| Mixed settings outside ordinary scope | Compare against the plan. Hold execution and unknown fields fixed and vary a typed presentation field. Then add, change and remove each control. Exercise JSON with comments, workspace settings and XML. Reject ambiguous input on change. |
| Unrelated working files | Separate observed changes at submission. Show paths and change types. Require confirmation before accepting only the approved result. Test ignored paths without forcing a read. |
| Whole-tree worker checks | A changed tree invalidates the original check. Verify cancellation before any files were applied and recovery after partial application. Never repeat an uncertain write. |

For a new group, bind the destination Git basis and comparison fingerprints to the plan. Compare the full candidate before and after checks. An updated pre-application review requires fresh confirmation. A reserved request may replace check evidence only for the original authorization, exact member heads, unchanged scope and original manifest. Verify original and staged identities at each move and at completion. Exercise reservation, evacuation, installation, progress, proof publication and completion, including a second restart. Only the isolated candidate is checked. Ignored files and opaque contents are excluded. Approved commands must not evaluate document text or consult mutable external inputs. Neither application locks nor database comparisons lock out other programs. Recheck state before moving each file and publishing completion, and surface any later edits separately. Earlier plans without destination evidence must not infer it. Parent rebind derives new environment evidence and needs a fresh approval. Scope extensions keep the original baseline.

New ordinary plans with comparable settings use work.plan v3. Bind a local comparison digest to the path and the original file digest. Keep values out of exported plans and diagnostics. Treat digests as sensitive metadata. A reader without v3 must refuse that record. Never reconstruct old evidence from current files. Acceptance rechecks the submitted targets and observed mixed settings. It does not certify newly created, unobserved files or confer permission to execute them.

Verify the installed default path without injected tool locations. Compare current and updated verified tools, a missing tool, an untrusted replacement and a post-approval change. Compare the reviewed source with every candidate archive, including instructions and manuals. Repeat the affected user journey on the installed candidate before claiming device support.

## From a request to an accepted result

A person should be able to describe the outcome in one sentence. The agent uses project context to propose the first useful scope, identify checks and explain the effect of approval. A plan, a submitted revision, an acceptance and a change to the original folder each have their own evidence.

| Situation | Design choice and reason | What to exercise |
| --- | --- | --- |
| Empty or existing folder | Start from the user's goal or the existing brief. Keep the current milestone, completion criteria and first Work in a reachable project plan. Reuse existing rules. | Change a milestone in a later chat. Preserve earlier decisions. Show the affected Work, unchanged approvals, outstanding dependencies and next action. Approve any new file scope before editing the plan. |
| A project already contains edits | Preview the connection and explain Git requirements before initialization or a first commit. Protect the current index and unrelated content. | Try a fresh folder and a repository with staged and unstaged edits. Cancel, reconnect and inspect the original file and index. |
| Ordinary Work on macOS | Editing occurs in the selected folder. A stopped operation can leave edits there. Show actual file state and the last available review. | Interrupt before submission, request a correction and reopen the exact submitted version in a new session. Compare it with the current file. |
| Git-based protected Work on Windows | Isolate editing from the original. Bind the approved paths, dependencies, checks and reviewed content. Recheck the original before applying an accepted change. | Review, request a correction, submit again and accept the selected version. Test conflicting edits, a locked file and recovery after interruption. Check the index and unrelated files before and after. |
| A dependent Work is waiting | Use the recorded relationship and exact acceptance. A keyword match does not satisfy a prerequisite. | Leave a second prerequisite unresolved. Only the Work whose requirements are met should become ready. |
| Start, edit or delivery stops | Distinguish this attempt from overall Work status. Show whether the original changed, whether a new review exists and what the user can safely do. | Cover no review, an earlier review, an unknown write outcome and failed recovery. Read the recorded outcome before another effectful action. |

The [planning guide](../../adapters/foundation-work/plan.md) describes long-project continuity through project documents and Work. It does not promise a separate milestone database. See [protected resume checks](../../tests/test_protected_resume_journey.py), [scope tests](../../tests/test_scoped_git_candidate.py) and [interface guidelines](interface-guidelines.md).

## Pseudonymous copies

The product integrates local preparation with a reviewed Work so the author can use evidence from a document without supplying its original to the agent. Keep a visible distinction between a reversible substitution and a permanent mask. An unrecognized value can remain in extracted text. Explain unsupported or unreadable content before sharing.

1. Select the original locally. Check the extraction for each advertised input format, including text and scanned PDF examples. A file extension or a successful import alone cannot establish completeness.
2. Review repeated values together, expand individual occurrences, edit the choices and inspect the resulting text. Check that a generated pseudonym remains reversible. A changed preview needs a new confirmation. Cancel without transferring any copy.
3. Give the agent only the authorized copy and approved scope. Verify the denied reads of the original, mapping and restored output on the actual execution path. An unrelated ordinary Work test cannot establish this boundary.
4. Exercise a large synthetic request, two output documents and at least one revision. Open the submitted revisions before restoration. Select each final result separately, confirm the local restoration and verify that permanent masks remain. Return only the permitted status and identifiers to the agent.

See the [user flow](../../manual/en/pseudonym-copy.md), [review session](../../src/colvia/pseudonym_review_session.py), [restoration](../../src/colvia/pseudonym_review_restore.py) and [later review improvements](pseudonym-review-followup.md). Opening a saved restored result from chat is a [separate candidate](README.md#new-source-candidates).

## Korean and English screens

Before release, verify the [display language rules](interface-guidelines.md#display-language) on macOS ARM64 and both Windows architectures. Cover automatic selection, an explicit choice different from the system language, reopening after an update, and returning to automatic. Compare each guide with the controls in the packaged build.

Use a Korean project title and query in English and the same inputs in Korean. Verify the same search result and return position, the same masking choices and the same approval state. For an interrupted Work, check that each language distinguishes an unknown effect on the original from a confirmed unchanged file and explains whether a review exists. Include placeholders, cancellation, recovery and long button labels. Record which checks exercised a renderer and which exercised an installed window.

## Knowledge, updates and recovery

[Local knowledge search](FEAT-20261207-001-local-knowledge-portal.md) connects source passages to decisions and reviewed Work. A browser lookup needs no model call. Asking an agent to open the portal or analyze evidence can consume tokens. A grant to share excerpts is separate from selecting local sources.

Use the [maintenance checklist](../MAINTAINING.md#protected-tool-replacement) to distinguish the installed provider CLI from the bundled runtime. Test a compatible update between Work sessions and a change during execution separately. Verify the actual executable and applicable protection policy at startup. When the agent cannot start, show what to update, which files changed and whether a review is available. The recorded test version identifies that run. Use the platform's admission rules to determine support.

For each platform, exercise a fresh install and an upgrade from the public 0.6.4 release. Interrupt installation and update separately. Check retry, the previous usable installation, connection, open Work and accepted content. Check removal with retained records separately from explicit data deletion. At the first user-facing request of a session, verify update discovery, the decision to install, cancellation and a summary of the activated version. See [agent management guidance](../../adapters/foundation-work/management.md) and [support diagnostics follow-up](support-diagnostics-followup.md).

### Release maintenance after an environment change

Exercise update, resume, refresh and both rollback commands with an unavailable Git installation. Release management must not open a project or start Git. Test a newly signed Git at the registered path, a different publisher, a downgrade relative to registration and replacement after connection preview. Re-read registration bytes after observation. Keep explicit replacement approval and existing Work evidence separate.

On macOS, vary the mount device number between completed cleanups. Cross-check each historical plan against the release ledger, both seals, private journal contents and absence of retired sources. A completed record can explain an absence only. Recompute present targets under current locks, protect active and recovery slots and test interrupted cleanup without rewriting its receipt. Keep strict Windows identities. Include more old installations than one cleanup plan can hold and a current download that sorts last. Check ZIP removal, recovery, backup rotation and uninstall separately.

### Restart and tool update checks

Before restarting a Mac, select a document directly, approve a separate folder, save a Work for review and record the current installation and recovery versions. After the restart, check search results and sources, resume that Work, then verify cleanup and update. Record whether the device number actually changed. Run the simulated remount test even when it did not. In a disposable account, interrupt a multi-file application and a complete removal, check a second interruption and verify that replacement files and another volume are refused. Keep live file checks enabled.

On one Windows test device, record the registered Git for Windows path, publisher, version and digest. Update Git through its normal channel. Check Colvia update and existing project Work. Restart the device and verify that a directly selected document is still searchable without selecting it again. Record the architecture and distinguish the device result from common dispatch tests.

## What the large-repository measurement covers

On Windows x64, use a synthetic repository with 100,000 tracked files and edit one source file. Record setup, planning, approval, execution, submission, review, acceptance and verification separately. Check that the accepted content reached the original and that unrelated content and the Git index stayed intact. Keep repository preparation time separate.

| Observed path | Interval | One observation |
| --- | --- | ---: |
| 0.6.4 ordinary Work | Start of planning to return from acceptance | 6,271.67 s |
| 0.7 protected Work candidate with Claude Code | Protected session start after approval through verification of application | 288.901 s |
| Same run including planning and approval | Sum of planning (12.318 s), approval (7.523 s) and the protected interval above | 308.742 s |
| Initial source copy for the protected trial | Separate preparation step | 130.379 s |

The ordinary path spent 3,312.06 seconds in submission alone. The protected path limits the editable projection and verifies the accepted change against the original. These trials have different timing boundaries. They establish neither typical user latency nor a speed guarantee for other providers, architectures or repository shapes. Recheck affected intervals when the copy, observation, checking or application path changes.

## Connecting a folder that already has team rules

A local connection owns its recorded additions only. A recognized section from a clone stays outside the write and detach manifests. Check that a change after preview invalidates approval. Exercise a different restore location, current and older sections, CRLF, an editor removing the final newline, duplicate markers, links, file size boundaries and a changed home. Verify that team text stays out of preview output and survives disconnection.

Exercise both interactive and unattended installation. Check the optional Skill command, first connection without a Skill, overrides and a copied launcher. Check Git staging before a manual commit. A private preview can be discarded by its exact receipt. After successful connection verify cleanup without losing pending operations, other previews or recovery data. On each Windows architecture verify the native file identity and permissions, and test actual worker admission separately from fixture results.

## Evidence and remaining qualification

- Candidate assembly on macOS ARM64, Windows ARM64 and Windows x64 included review, notification and portal regressions. The preceding builds passed seven masking checks and thirty notice and portal checks per archive. The subsequent image-only update changed one manual image and its manifest. This evidence covers the unchanged programs and the tested fixtures.
- Keep standard-account results separate for Codex and Claude Code on each platform. Verify sign-in, startup, an actual Work, correction, review, acceptance and the effect on the original. Record protected copy qualification separately for each supported combination and format.
- Retain the signed artifact identity, OS build, agent identity and observed outcome in the release evidence. Reconcile both manuals, installed help and release claims with the observed matrix. An unsigned archive, a simulated response or a model-free launch leaves the relevant live step open.
