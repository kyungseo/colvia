# Select release regression checks

Start with a user action and follow it to a durable result. A successful process exit can still leave a wrong revision, an incomplete file or an installation that cannot restart. Use [Maintaining](../MAINTAINING.md#evidence-reuse-and-selection) for required coverage and the [package guide](preview-build-and-release.md) for the exact artifacts.

## Choose the scope

Compare the candidate with the last complete regression baseline. Include intervening fixes, tool updates, default settings, delivery paths, packaged instructions and test assertions. Choose related rows below, including callers on other platforms. Reproduce a failure on its original inputs, then check a neighboring valid case, refusal, interruption and recovery. Keep the original verdict if a harness failed and record the corrected rerun separately.

Ask three questions even when changes look local.

1. Does the fixture resemble a used project? Include a resolved merge, an unrelated staged change, a synced folder, a recently updated CLI or a volume close to full.
2. What happens if a provider changes a version string, emits no progress, moves an executable or updates while a Work is open?
3. Compared with the same task without Colvia, how many extra prompts, approvals, files, screen changes, downloads and seconds does the user encounter? Declining an optional step should not cause repeated prompts.

## Check for the same failure elsewhere

Run the inventory once on a complete snapshot, then compare the next snapshot with the previous one using the same script and Python 3.14. Use trusted local source directories. The scanner reads Python files under `src/colvia` and `distribution`, including shipped modules. It skips bytecode caches and rejects linked subdirectories and linked Python files. It never imports the target. Run from the source root.

~~~sh
python3 -B scripts/release_checks/review_constraints.py .
python3 -B scripts/release_checks/review_constraints.py . --baseline "$PREVIOUS_SOURCE"
python3 -B -m unittest discover -s scripts/release_checks -p 'test_*.py' -v
~~~

Set `PREVIOUS_SOURCE` to a distinct complete checkout or frozen source tree. Findings are review prompts. A successful scan exits zero even with findings. A nonzero exit means the inventory is unavailable. Compare file counts as well as changes. A partial checkout can still parse. Confirm completeness separately against the intended source list.

| Finding | Inspect |
|---|---|
| time-limit | Numeric defaults, deadlines or timeouts. Separate user or model silence from a bounded operation, the outer shell and the test harness. Check cancellation and actual process exit. |
| check-guidance | Literal codes from `require` or `RecordError` without a matching dictionary key or `code` equality/membership in `presentation.py`. Trace the user-facing caller, including local handling and both languages. |
| external-contract | Exact output comparisons and version constants. Test the next tool version and distinguish compatibility from trust requirements. |
| policy-set | Literal membership tests, named collections and compound conditions on named policies. Try a legitimate new input alongside a forbidden one. Keep protection intact. |

The report gives category, relative file, line and status. Removed lines refer to the baseline. Comparison uses file, enclosing scope, category and a structural expression or error code, with duplicate counts. Moving lines within a scope is ignored. A rename may appear as removal and addition. Inspect both sides of a changed rule. With a newly discovered failure, revisit existing matches across all callers even if the diff is empty.

Dynamic codes, constants imported from other modules, localized branches, native programs, shell scripts and provider policies need independent inspection. Reversed comparisons, pattern matching and indirect constants can appear as missing guidance. A dictionary key can be unrelated and a missing key can be handled locally. Never infer a defect, language coverage or release readiness from a count.

## Select related checks

Test names refer to modules under `tests/`. They locate related assertions. Confirm actual installation, login, notification and device behavior independently on the combinations supported for the feature.

| User journey | Exercise and compare | Starting modules |
|---|---|---|
| Install and connect | Empty or existing folders, initial commit, dirty and nested repositories, interrupted setup. Confirm the project boundary and the exact authorized files. | `test_first_git_connection`, `test_foundation_connection_repair` |
| Environment and tools | Standard account, missing or replaced tool, expired login, Unicode and long paths, offline startup and locks. Compare development and bundled runtimes. | `test_environment_guidance`, `test_foundation_long_home_paths`, `test_windows_protected_tool_supply` |
| Work and revision | Plan, approve, add, edit, rename and delete, request changes, resubmit, reject an obsolete revision and accept the selected one. Compare ordinary folder changes with protected isolation before acceptance. | `test_ordinary_work`, `test_foundation_rework_scope`, `test_protected_resume_journey` |
| Git and credentials | Preserve staging and resolve-undo entries across interruption, recovery and the next commit. Test index variants and a synthetic credential refusal. | `test_foundation_git_index`, `test_foundation_git_integration`, `test_git_credential_gate` |
| Protected execution | Trace the actual shell and helpers. Compare permitted actions with attempts outside scope, policy enforcement, exit, sealing and the review version. Silence alone cannot prove refusal. | `test_protected_host_integration`, `test_foundation_windows_job` |
| Long and parallel tasks | Delay one worker, finish another, interrupt the caller, check the original session, resume without duplicate calls and test explicit cancellation. | `test_group_worker_dispatch`, `test_foundation_worker_owned_abort` |
| Pseudonymous copies | Check supported formats, skipped content, repeated locations, manual changes, cancellation, original names and ambiguous aliases. Restore different revisions of two outputs. Compare saved bytes with the choices and preserve irreversible masks. | `test_pseudonym_ingress_contract`, `test_pseudonym_retention_contract` |
| Knowledge | Search from an empty project through a large collection with a match only at the end. Follow a passage, return, revoke access and verify what is shared with chat. Separate local search from model use. | `test_knowledge_scope_limits`, `test_knowledge_long_text`, `test_knowledge_continue` |
| Handoff | Compare current documents, superseded decisions and accepted revisions. Try matching identifiers in another project and conflicting chat settings. Keep uncertain links explicit. | `test_knowledge_work_acceptance`, `test_knowledge_dual_setup`, `test_knowledge_portable` |
| UI and notifications | Switch languages, preserve original text, use keyboard input and paste. Test delayed permission, two conversations, an old revision, a closed window and an exited application. Opening a record must not accept or send anything. | `test_ui_language`, `test_auto_notice`, `test_notice_origin` |
| Remove after mixed use | Compare a clean baseline with ordinary Work, an empty private copy store, approved copies, a portal registration and notifications. Export outside the project. Test app-only removal and reinstall separately. Start complete removal inside the connected project chat. Check permission denial, whether the session can detach its own folder, handoff before closing a lock holder, downloads per step and preparation bytes remaining after each outcome. Preview complete removal, cancel, inject an unknown file, change a proof and retry with the correct inventory. Interrupt, resume, reinstall, restore, reconnect, verify the accepted revision and preview removal again. | Preserve project files, external restorations and exports. Remove verified private files and registration only after consent. Check local profile reset, re-registration, old edit folders and installer leftovers. Verify both export locations, size limits and previous backup preservation. Run on isolated accounts per delivery route. See `test_complete_removal`, `test_foundation_lifecycle_cli` and `test_foundation_restored_setup`. |
| Update and remove | Interrupt download, extraction and activation. Retry on a full disk. Cross the installation routes in the package guide. Compare retained backups, settings, accepted Work and user-owned files after uninstall and reinstall. | `test_update_space`, `test_foundation_update_rollback`, `test_foundation_backup_rotation`, `test_foundation_uninstall` |
| Scale and guidance | Compare identical results before comparing timings. Separate preparation, verification, model, user wait and application. Measure peak and residual storage after repeated runs. Follow both language guides from the installed location. | `test_knowledge_long_project`, `test_foundation_bundle` |

## Combine the features

- Change a decision, request a revision, accept it and edit the current file again. Open an older notification. In a fresh chat, locate the reason, accepted revision and next step without a Work identifier. Repeat with a colleague who has only the project files.
- Revise two documents from a synthetic request. Cancel one restore and retry. Check that the original text, mapping and restored files do not enter search, previews, notifications, errors or chat. Change a selected source before sharing it.
- Finish one worker while another runs silently. Recover their results, then interrupt an update when safe. Verify the previous work, storage cleanup and the next launch after retry.

In the existing result record distinguish checks run on this candidate, inherited evidence with its justification, and unverified or failed cases. Include actual platform, input, selected revision, user-visible result and remaining action. Preserve the smallest useful reproducer when a failure recurs. Update the relevant test or row instead of copying a release log here.
