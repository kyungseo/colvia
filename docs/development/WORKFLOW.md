# Source Project Rules And Development Workflow

Independent contributors and their agents can use [Contributing](../../CONTRIBUTING.md) or [기여 안내](../../CONTRIBUTING.ko.md) through PR submission and discussion. They choose their tools. A contributor’s authorization governs their own fork and agent. An issue, PR or discussion alone grants no official repository access. Use only synthetic examples in public reports. Never request private review transcripts, operational logs or credentials in a PR.

This workflow governs the Owner, maintainers and agents acting on assigned work, shared integration checkouts and official operations such as merging, releasing or changing repository settings. Assignment follows the task even in a fork. Do not assume maintenance privileges from a checkout, PR or review. When the role is unclear, restrict work to inspection until clarified.

Reorganization and effective-state record: [DR-0006](../decisions/DR-0006-source-contributor-document-structure.md). Until the Owner accepts and activates its exact amendment, use the [retained accepted source procedures](../DECISION-GUIDE.md#retained-source-procedures). After that recorded activation, the identified version of this workflow owns the relocated task rules. Consult DR-0006 for the actual state; this entry does not activate them or install a runtime.

[Maintaining](../MAINTAINING.md) remains the technical-validation authority. [Decision Guide](../DECISION-GUIDE.md) owns decision identities, states and exact acceptance. One selected task keeps one progress record; the Development Index locates it rather than duplicating progress.

## Purpose, Ownership And Basis

The human Owner decides the project's rules and their accepted changes. The Driver maintains the authorized documents and evidence; the Reviewer reports findings. The responsibilities in [Roles And Authorization](#roles-and-authorization) govern those actions.

The relocated rules come from CONTRIBUTING at source revision `d86bd1fd7754144e5c8538712724ae78571941bf`, including the decision procedure accepted on 2026-10-07 and the development procedure activated by [DR-0003](../decisions/DR-0003-source-development-procedure-and-bounded-intake.md). [DR-0006](../decisions/DR-0006-source-contributor-document-structure.md) identifies the proposed destination clauses and exact acceptance boundary; [retained source procedures](../DECISION-GUIDE.md#retained-source-procedures) preserve their historical identity.

The document organization follows [Repository-Owned Rules](../REFERENCE.md#repository-owned-rules) at that same source revision. Purpose, owner, basis and reading pointers describe the existing rules; they create no new approval condition or exception. Maintaining remains the technical-verification owner. The Decision Guide owns document identity, decision states and acceptance history.

## Source And Installed Project Entry

For assigned Colvia maintenance, the explicitly supplied [CONTRIBUTING entry](../../CONTRIBUTING.md) or [Development Index](README.md) leads here. Source tasks use the plain development procedure below; runtime installation and typed Work creation are not prerequisites.

For a connected Colvia Preview project, follow its own rules and the [Preview project entry](../../AGENTS.md#work-in-a-connected-project). For an earlier profile, follow the entry documented for that release. This source-only workflow is not installed or required by that entry. The original protections for external contributors and adopter roles in this procedure remain applicable; this reorganization does not decide a licensing or public contribution policy.

At the DR-0006 source-only relocation, the unchanged AGENTS/CLAUDE entry had no verified automatic route to these source rules. The separately accepted entry amendment identified in PATCH-20261018-002 adds a conditional route through source-only CONTRIBUTING when the agent is explicitly asked to develop Colvia itself in its trusted source checkout. The earlier-profile entry described in that record uses its project rules and the verified manual or adapter from `./colvia view`. Presence inside a managed manual never selects source development. This route does not require runtime installation or typed Work creation, and adds no task-selection or execution authority. DR-0006's other relocated obligations and historical identities remain unchanged.

## Find Rules For The Task

This table helps locate rules. It does not narrow their applicability, waive a required read or replace any instruction below. In particular, [Start And Select](#start-and-select) still requires reading the Development Index and the existing owning record before selection. Follow every applicable rule, including duties outside the row that first led you here.

| Situation | Relevant Rule Or Canonical Guide |
| --- | --- |
| Select or plan source work | [Roles And Authorization](#roles-and-authorization), [Start And Select](#start-and-select), existing owning record |
| Propose or amend a decision | [Decision Guide](../DECISION-GUIDE.md#document-identity-and-state), [exact acceptance](../DECISION-GUIDE.md#acceptance-records) |
| Review or execute approved work | [Review And Evidence](#review-and-evidence), [Execute Within The Approved Boundary](#execute-within-the-approved-boundary), [Maintaining](../MAINTAINING.md#validation-frequency-and-native-timeouts) |
| Invoke an agent or reviewer CLI | Common review rules and [Agent Collaboration](#agent-collaboration) |
| Resume, hand off or close work | [Resume And Handoff](#resume-and-handoff), [Close And Assess Adopter Impact](#close-and-assess-adopter-impact) |
| Prepare a GitHub release | [GitHub Release Procedure](#github-release-procedure) |
| Publish, apply to an adopter or change rules | [Publication And Adopter Authorization](#publication-and-adopter-authorization), [Rule Changes And Retirement](#rule-changes-and-retirement) |

## Roles And Authorization

The human Owner decides material scope, policy acceptance and result acceptance. The Driver proposes and performs authorized work, records evidence and limits, and dispositions review findings. A Reviewer reports findings; a review verdict or passing check does not authorize edits or replace Owner acceptance.

A decision's acceptance does not start or transfer a task. The [Decision Guide's scope boundary](../DECISION-GUIDE.md#acceptance-records) remains effective: it does not establish a task tracker. The separately accepted source-development procedure below defines task selection and its single record. That approved record fulfills Maintaining's existing Work-narrative reference; no typed runtime Work is created.

## Start And Select

When planning a change that affects guidance, use the [development record and documentation checkpoints](#development-record-and-documentation-checkpoints) to identify the affected surfaces in the owning record.

Use the [Documentation Index](../README.md) for the product overview and the [Decision Guide](../DECISION-GUIDE.md#decision-catalog) for the exact current technical activation records. Read the [Development Index](README.md) and any existing record that owns the requested work. Explain the observed state and remaining authorization before selecting another task. A recommendation, candidate entry, ambiguous request to continue, or contract Draft does not authorize implementation. Do not infer an unrecorded choice from an empty list or a closed task.

Keep an unselected candidate as a title with purpose, reason for deferral and a concrete reconsideration condition when known. Do not allocate a development record ID or publish a runtime intent merely to store an idea. After the Owner selects a bounded task and approves its plan, create one source-owned record under `docs/development/<record-ID>-<topic>.md`. Use `{FEAT|PATCH|HOTFIX|CHORE}-YYYYMMDD-NNN`, with the start date and next unused three-digit sequence shared across all four prefixes for that date. FEAT denotes a new capability, PATCH a bounded correction, HOTFIX an urgent correction, and CHORE maintenance or documentation work; a decision-review task defaults to CHORE. Check current files and retained history before allocation; never reuse an ID. This check is not an atomic reservation. If a collision appears, stop allocation and confirm one unused ID and one owning record before continuing. These are plain development document IDs, not runtime Work IDs. Creating the document creates no runtime Work, intent, authority home or lifecycle state.

Here plan approval means the Owner authorizes execution of the named scope; it does not authorize Git/adopter actions or accept the resulting work. The approved development record fulfills Maintaining's reference to an existing Work narrative; the preliminary review note does not. Runtime installation is not required.

A development record states its purpose, owner, scope/exclusions, completion criteria, exact starting inputs, authorized plan, verification and time/attempt limits, current disposition, remaining work and next decision. Record proposal, execution evidence, review disposition and actual Owner acceptance distinctly. Keep detailed progress in that one record. The index locates candidates and records and holds unselected candidates' criteria; it does not mirror task progress. On selection, the task references the exact intake/criteria revision and any explicitly linked prior closeout/disposition, and owns progress only for criteria within its authorized scope. At closeout record each affected criterion's result and residual work; the next task reads those explicit links, never a timestamp-derived latest result. The index links closeouts without mirroring their progress. A decision's open points remain contract choices; the task records their review and resolution without creating a second technical decision owner.

### Candidate And Navigation Changes

Record a new unselected source-originated idea in the Development Index's New Source Candidates section, with its title, purpose, deferral/reconsideration condition when known and a link to the dated, revision-identified Owner planning authorization. Keep that authorization in the subject Draft or a source-only planning/review note as described below, not as selection/review prose in the index. A new self-contained, public-safe request, including a new anonymized adopter issue, uses this route regardless of its origin; an existing external legacy candidate still needs the handoff amendment. Record the idea entry's resulting revision and bounded diff in that authorizing record. Later edits or dropped notices use the same kind of dated Owner planning record while preserving the earlier snapshot meaning. This authorization permits adding the new idea's purpose and conditions in that designated section; it is distinct from navigation maintenance and does not require an amendment per idea. Do not copy or relabel an accepted legacy candidate there to evade its criteria or amendment boundary. A directly selected new task may go straight to its approved-plan development record and an index task link. Changing that task's agreed scope requires the relevant Owner plan decision; changing a technical contract still needs its named accepted amendment. Bringing in another legacy external candidate, changing this procedure or changing accepted intake criteria/scope requires an Owner-accepted amendment to DR-0003. Within the accepted intake, navigation means task/closeout links and candidate selected/closed/dropped notices backed by the relevant Owner record. It does not include criteria, purpose or execution boundaries. Record the changed revision and bounded diff in the authorizing task, subject Draft or source-only planning/review note described here. A navigation edit grants no wider scope. Keep dated intake observations as snapshots instead of updating them as progress. Do not create separate STATUS/backlog/receipt registries or automatically mirror progress elsewhere.

### Preliminary Review Location

Before a task record exists, use the Draft decision document that is itself the subject of the proposed review. Do not append selection or review material to an Accepted decision, a shipped or normative document, or the Development Index. If no such Draft is suitable, use one plainly named, source-only review note under `docs/development/` without a serial task ID. Follow the [Disclosure](#disclosure) rules and record the Owner's selection decision and the preliminary review in that same location. After plan approval creates the development record, link the retained review or transfer its exact contents and leave a dated historical pointer; designate one owner for subsequent progress. A preliminary review record does not itself select or start a task.

## Review And Evidence

For an incoming PR, even a merge without edits is integration work. Review the integration plan before execution approval. Reuse relevant PR tests and CI results as evidence for R1. They never replace the required reviews. Review remaining risk, complete affected documentation and host checks, and record the exact candidate before acceptance. The contributor need not reconstruct internal reviews or provide private evidence. Apply the review rules below to the integration work.

R0 reviews a plan before execution approval; R1 reviews the resulting change before result acceptance. Their separate boundaries apply by default to all assigned and integration changes, including tests, runners, safety oracles and behavior-preserving refactors. The only default exception is a pure typo or navigation correction. A pure typo correction does not change executable behavior, assertions, criteria or authority. HOTFIX is not an automatic waiver. For a pure typo or navigation correction, the approved plan may state bounded document checks instead. Any waiver or combination of an otherwise applicable R0/R1 requires the Owner's explicit recorded decision identifying the scope and reason; a Driver or Reviewer cannot silently supply it.

Keep the exact request, input identity, verbatim final reviewer response, Driver dispositions and actual Owner decisions distinct in the designated record. Protect private material in its controlled record. The public decision or task must contain only a self-contained summary safe to share. Use `accept`, `revise`, `defend` or `needs-user` for each finding. Record reviewer and model/session identity where applicable and any limits on independence. Distinguish static readings, executed checks and reproduced counterexamples.

Use the task record, subject Draft or [Preliminary Review Location](#preliminary-review-location) as appropriate. Keep the verbatim response in the controlled review record whenever it cannot be disclosed. For uncommitted inputs record the base and diff digest plus relevant inputs outside the diff. Detect drift before and after; an unexplained change invalidates the affected evidence. Preserve the records and exact bytes needed to support acceptance or closeout through an authorized commit or recoverable retention; a digest alone cannot restore them. Retain additional raw evidence only for a named recovery, qualification, reuse or delivery consumer, with its end condition. Never present a static inference as an executed test or a passing suite as Owner acceptance.

The Reviewer reports findings; the Driver records accept, revise, defend or needs-user and performs only authorized changes.

For agent or CLI reviews, follow [Agent Collaboration](#agent-collaboration) before invocation. A fixed packet and a fresh session limit shared context; they do not by themselves establish an independent or exhaustive review.

## Execute Within The Approved Boundary

When a scope change, failure or new finding changes the next action, update the owning record under the [development record and documentation checkpoints](#development-record-and-documentation-checkpoints).

For changed source, use Maintaining to choose checks and report actual results, inherited evidence and unverified limits separately. Preserve extra raw evidence only for an identified failure, qualification, reuse or delivery need and record its end condition. Avoid copying a whole source tree or adding a validation archive for every check.

Execute the approved scope and checks under [Maintaining](../MAINTAINING.md). Stop the affected action for a safety discrepancy, unknown state, missing recovery input, exhausted bound or required scope/contract change. Preserve the state and essential failure facts, explain the next bounded recovery proposal and obtain any authorization it needs. Do not silently add new commands or retries, delete history, weaken a test, or raise a timeout to manufacture success.

[Maintaining: Evidence Reuse And Selection](../MAINTAINING.md#evidence-reuse-and-selection) owns the cumulative-risk assessment and distinguishes new checks, inherited evidence and unavailable evidence.

## Resume And Handoff

For an operator handoff on a host test, use the [development record and documentation checkpoints](#development-record-and-documentation-checkpoints).

On resume, identify the exact checkout/branch, current changes, designated progress record, accepted scope and remaining time/attempt limits. Compare current inputs with the recorded checkpoint before acting. An approval restricted to different exact bytes does not authorize a changed result. A recorded scope authorization that explicitly covers bounded corrections remains applicable within those limits; verify its conditions rather than inferring or silently expanding them. Continue the existing record when it owns the task; do not duplicate it because the conversation or checkout changed. A suspended task states why it stopped, what remains and the concrete resumption condition. These are readable dispositions in a plain document, not a new runtime lifecycle enum.

An exceptional task handoff identifies the remaining prospective scope, previous record and exact revision, new owner/record, preserved completed evidence, unmet criteria, checks and stop conditions. Activate the new owner only with the Owner's acceptance of that exact handoff and verification of both sides. Update the old location to a dated historical pointer in the same cutover; never keep two live progress owners. Sensitive provenance may remain private, but the new record must explain the remaining task without requiring private history. A candidate with no active development task needs candidate intake, not an invented task transfer.

## Close And Assess Adopter Impact

At closeout, use the [development record and documentation checkpoints](#development-record-and-documentation-checkpoints) to record the checks for affected guidance and any remaining decisions.

Close as completed only after the agreed completion criteria and required Owner acceptance are met. Report executed, inherited and unverified evidence separately, disposition review findings, preserve required inputs/results, and state any deferred work with its reason and reconsideration condition. A passing check, published release or merged PR alone does not close a task. Dropping work after it has started requires an explicit Owner decision: preserve the reason, unfinished criteria and required evidence, retire its ID, and do not report it as completed. Later work does not rewrite a closed result; create a separately authorized follow-up when needed. Update navigation under [Candidate And Navigation Changes](#candidate-and-navigation-changes), without a second progress ledger.

Contributors assess generic product impact from source evidence. The Owner or a designated maintainer checks known private adopters and records application decisions in private operations records; external contributors need not access that inventory. Unknown installation state remains unverified. Follow [Adopter Impact At Development Closeout](../MAINTAINING.md#adopter-impact-at-development-closeout) without treating source acceptance as permission to update an adopter.

Assess generic adopter impact using Maintaining and report update recommended, no update currently needed, or installation state unverified. Private target observations and exact application approvals remain with the Owner or designated maintainer. An adopter issue becomes a minimal anonymous or synthetic source candidate/task, followed by the qualified source change, separately approved exact application and recheck of the original case. An unsafe or unsupported application stops and preserves truth. This procedure does not authorize detach to bypass an unsupported update. Portfolio coordination (priorities and resources across separate products) is a separate action, not a prerequisite to source result acceptance unless explicitly included in that task's criteria.

At checkpoints, review closeout, handoff and task completion, follow the active working agreements for worktree preservation and cleanup. See the owning task record for any retained worktree’s purpose, consumer and condition for removal.

## Publication And Adopter Authorization

For assigned work and official operations, obtain explicit Owner authorization for commit, push, PR creation, merge, public release and actual adopter application when those actions are not already authorized for the named target and scope. Review or result acceptance alone authorizes none of these actions. Do not infer execution authority from a candidate, recommendation or old task, and do not ask again for work already covered by an applicable authorization.

Commit, push, PR creation, merge, public release and actual adopter application retain the explicit authorization boundaries in this section. This procedure installs no runtime, grants no new command, changes no technical contract and launches no background scheduler or cross-repository synchronization.

### GitHub Release Procedure

At the existing release preparation and archive review points, use the [documentation and package checks](user-documentation.md#check-affected-guidance) for the affected guidance.

- Compare the direction sections in both READMEs with the release contents and remove goals that have already shipped.

Before a GitHub release, inspect the current repository and distribution state without changing it. Distinguish first publication from an update. Reuse evidence for the same candidate, show the exact target and effect, obtain the Owner’s explicit approval for each specific action, recheck preconditions and verify each outcome. Keep visibility, settings, Git refs and release objects separately authorized. No particular local skill is required.

Use Colvia's existing release plan for signing, Pages deployment and installation checks. Approval for a Pages deployment covers the specified installation files at the public URL. A GitHub Release or a change to source visibility requires its own approval.

For each new public version, add the Owner’s daily-use installation to the release closeout checklist. After verifying the official distribution, the Owner applies the approved release to that installation and runs `colvia-manage status`. Record the installed version alongside the published version and close this check only when they match. If local application is pending, carry the check forward in the release record.

## Agent Collaboration

These requirements apply at least to agent review or execution invocations; they narrow no common review duty and do not prescribe an external contributor's tools or an adopter's runtime roles.

Record the actual Driver, Reviewer, Owner decision and limits on independence for each assigned task. Maintainers may keep individual tool preferences and operator instructions in private settings. Those settings cannot authorize actions, replace review or change the accepted procedure. No named model or paid service is a prerequisite for contributing.

Use a fresh reviewer session where practical and identify the actual model/session, supplied context and limits on independence. Use the review channel explicitly authorized for the task. An explicitly authorized CLI review may transmit and collect a fixed packet; it creates no standing orchestration or permission beyond the authorization's named scope. An explicit authorization may cover bounded follow-up rounds and payload changes; preserve input identity, disclosure checks and authentication checks for every round without asking again solely because those bytes changed. Before invocation verify the expected non-secret authentication/billing path and authorized data disclosure. A mismatch stops invocation. Use no tools for a static review. If execution is authorized, fix commands, arguments, runtime, working directory, timeout and output/write boundary; deny unneeded network and credentials. A worktree alone is not an execution sandbox.

Keep the single record required by [Review And Evidence](#review-and-evidence).

## Disclosure

Keep private repository/owner names, paths, revisions, branches and identifiable comparison provenance out of public-intent source documents, frontmatter and Git history. Preserve required legal attribution. A public technical rationale must stand on its own even when sensitive historical correspondence stays private.

The [Agent Collaboration](#agent-collaboration) authorization check applies to the actual data transmission. Private material may be sent only when that transmission is explicitly authorized; authorization to send it to a reviewer does not authorize public disclosure. Preserve the public-intent rule above for source, records and Git history.

## Rule Changes And Retirement

The existing amendment route applies to these rules: [Candidate And Navigation Changes](#candidate-and-navigation-changes) requires an Owner-accepted amendment to DR-0003 for a development-procedure change. A change to the decision procedure accepted on 2026-10-07 likewise requires an Owner-accepted named amendment. [Decision Guide](../DECISION-GUIDE.md#document-identity-and-state) defines named amended/replaced clauses, preserved unaffected meaning and the decision states. Retirement follows that same applicable route; a heading change, newer source version or runtime update does not retire an accepted obligation.

Compare the retained source basis, proposed change and local requirements, using the clause mapping in the named amendment. Preserve required historical bytes and identify the changed pointers, verification and unresolved policy choices in the existing task/decision record. These are pointers to the existing amendment, preservation and evidence duties, not a new rule lifecycle, acceptance mechanism or maintenance registry.

## Development Record And Documentation Checkpoints

[DR-0008 acceptance and activation](../decisions/DR-0008-development-record-and-documentation-checkpoints.md#acceptance-and-activation) records the accepted scope and effective date of these checkpoints. Follow the existing scope, review and publication authorization for each action.

- **When selecting and planning.** Use the owning development record under [Start And Select](#start-and-select) for the scope, criteria and baseline. When the change reaches agent, user or installed guidance, identify the affected surfaces using the [guide checks](user-documentation.md#check-affected-guidance) and update that same entry at closeout.
- **During execution and resumption.** Update that record at a checkpoint when scope, a material failure or a new finding changes the next action. Record the first relevant observation, its input and the condition for continuing. Keep the recoverable inputs and the applicable authorization linked. When a retry is authorized, identify the changed condition and affected check. Preserve original failures in the existing evidence location.
- **During review and closeout.** In the same record, state how the affected guidance and each completion criterion were checked. Identify what ran for this candidate, what evidence was inherited, and what remains unverified. Record the Owner decision and the next check condition for any deferred item. The Development Index links to that record.
- **When handing off a host test.** The maintainer or designated operator uses the applicable runbook and keeps the exact host procedure and original log with the test evidence. Contributors can use the shared source guidance and report which environment or evidence they can verify. Give the operator a consolidated instruction for the current stage in the designated channel, with the expected result, stop condition and when to report or hand back control. Keep public examples usable by contributors in equivalent environments.
- **When preparing a release.** Use the [documentation and package checks](user-documentation.md#check-affected-guidance) at the existing freeze and archive inspection points. Verify the package against the source and manifest, then record observed publication and installed state in the release record when those stages are authorized and executed. Use the existing release and installation procedure for those actions.
