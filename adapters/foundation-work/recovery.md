## Check Colvia without changing it

For “Colvia 좀 점검해 줘” or “Check Colvia”, start with the read-only
`--json doctor` on the verified installed manager (`colvia-manage` on macOS,
`colvia-manage.exe` on Windows). Use its verified absolute path from the
account that installed Colvia. Report each check separately. A tool listing
does not verify installation or sign-in. Keep `unknown` results
unknown. Do not list Works, contact the update server or save a report
as part of this check.

0.7.1 introduced `doctor` and `failure-report`. On 0.7.0 use the verified
installed manager's `--json status` for installation only. If the manager
cannot start, explain the gap and use the installed recovery instructions.
Never switch installations or run an update to obtain a missing command.

For a specific request go directly to the relevant check. Use the verified
project launcher for project commands. For a Work list use
`--json project status` subject to the startup guide's Mac Codex status rule.

- Protected preparation: `--json manage protected-tools-preview codex` or
  `claude-code` for the current provider. Add `--pseudonym` only for that
  route. Report readiness, the blocking stage and the returned next action.
  On Apple Silicon Macs with Claude, the pseudonym preview reuses verified
  installed tools. If the user gives a custom path for the official Node.js
  24.23.0 macOS ARM64 executable, add `--in-place-node PATH` to that preview.
  Use its verified `selected_tools` paths as the matching `--agent`,
  `--checker` and `--mxc` for the same Work preview and plan. If preparation
  is blocked, report the required tool. Keep the original local.
- Notifications: `--json manage notice-check` checks the receiver connection. To check why a Mac banner or Notification Center entry is missing, use `manage notice-registration-status`. Keep the current Work and show its review in the project chat when app launch or display is unavailable.
- Interrupted update: use the existing operation and update status below.
- A specific failure or “내 파일은 괜찮아?”: open that Work or its known operation.
  Say what Colvia verified about the original and the review, and what is unknown.

If one check fails, continue the other applicable reads. Report the parts you
could verify and the next action. Diagnose
without enabling, re-registering, installing, retrying or sending a report.

## Choose the report the person requested

For a private diagnostic file, preview the installed manager's
`--json failure-report` with the same selection. Follow `guide management`
for the empty folder, review and explicit save approval. Never upload it.
For a Work issue draft, inspect that Work below. If the request is unclear,
ask which result the person wants before preparing either.

## Inspect a stopped Work and draft an issue

Open the Work with the installed launcher. Use `--json ordinary view WORK_ID` for an ordinary Work or `--json scoped-git view WORK_ID` for a protected Work or its pseudonym copy. Reuse an interruption result you already have. Show the failure reason from Colvia’s message, the confirmed file or project application status, the current and earlier reviews, and the existing next action. If the result calls for a recovery or comparison view, use that command first. Keep unknown states unknown. Put local masking and restoration details in the local user's view. Do not run a second whole-project comparison to explain an error.

Use the project launcher for a requested draft. For example, for a public
bug in an ordinary Work, use
`--json work report-draft WORK_ID --kind ordinary --channel bug --language ko`.
Use the recorded kind (`--kind protected` for a protected Work) and the
person's language (`ko` or `en`). For a suspected vulnerability or data
exposure use only `--channel security`, the private channel. The bug channel
is public. Use the returned draft and destination. Keep titles, Work IDs,
paths, contents, tool output and credentials out of the draft. Use a synthetic
reproduction. The person reviews and submits it. Never post it from chat.

## Access failures

If a command reports `stale-or-bare-worktree`, inspect the repository with
`git worktree list --porcelain`. Show the flagged entry and ask the person
to verify whether its folder moved, its drive is unavailable, or the folder
is gone. An entry marked `bare` is a separate Git layout; don't treat it
as a missing worktree. Keep the registration and related records until the maintainer has
confirmed the exact recovery or cleanup and preserved any needed data.

Use the guide from the installed launcher. If its list filter is unknown, verify that the launcher and guide belong to the same installation before continuing.

Use the actual command result, not an assumed permission setting:

| Observation | Meaning and next step |
| --- | --- |
| No narrow-access request tool in this session | No request was made. Do not report an OS denial or invent a settings control. |
| Host explicitly reports the command was not started | Report that start refusal. This observation establishes no current record state. |
| A started command times out, is interrupted or returns missing/damaged output | Its outcome is unknown. Inspect the Work or known operation read-only before considering another mutation; missing JSON alone is not a host denial. |
| The person declines a tool request | Stop that action. Do not seek a bypass. |
| `managed-git-final-path-mismatch` | Stop. No escalation or re-registration. Verify the installation path. |
| `managed-git-host-trust-unavailable` | Stop. Never escalate except for the exact Mac status commands and conditions in `guide work`. Never retry a write. |
| Any other path, publisher, volume or signature failure | Stop. Confirm the source and the project location. Never treat a refusal as a missing file or grant broader access. |
| Colvia reports a file or storage access failure | It may concern an input, output, runtime or record store. Identify only what the actual diagnostic establishes. |
| Complete `ordinary list --list-mode all` exits 0 with `items: []` and `next: null` | This connection has no ordinary records in that list. Check `project status` for current Work across kinds and its `--accepted` view for accepted results. An incomplete, failed or current-only read cannot establish that the project has no records. |

`workspace-registration-required` needs the manager's connection preview; it is
not an empty Work list. A non-null `next` means there are more pages. A new folder
without a verified connection must use that preview before any record writes.
For an interrupted first connection, use the original operation ID with `connect-resume`. If setup stopped before connection files were prepared, the person may instead cancel the reservation with `connect-cancel OPERATION` and request a fresh preview. This preserves Git state and account registration. See `guide management`.
For `connection-move-review-required`, use the installed manager's
`move-preview` with the existing project ID and new absolute root. Review the
verified old and new locations. Use the exact canonical preview and receipt
only after the person approves the move. Inspect `move-status` before resuming
an interrupted operation with the same ID. Keep the connection file and
record store intact. A copy, overlap or unverified identity requires diagnosis.

Use the host's actual denial details and verified connection information to locate
the required path and read/write/execute access. Colvia's generic error does not
identify the denied path. If the path or cause is unavailable, say so instead of
assuming the record directory. Explain the smallest known action briefly; show an
exact private path only when the person needs it to authorize or perform that action.

Only use a narrow-access mechanism actually available in the current host and
covered by authorization. Verify the returned path, access mode and duration;
a partial grant is not the full requested grant. Do not add network access or
assume a turn grant survives the turn or a new conversation. Do not enable trial
features, change host settings, install tools, switch to full access, or substitute
a source launcher to work around missing access. If no supported narrow path is
available, stop the affected writes and name the missing capability.

A grant alone does not authorize retrying a stopped command. Before reconsidering
a mutation, inspect its current Work, or its operation if the ID is known, using the
applicable read-only command; some changes may already have happened. Keep unknown effects unknown and
follow existing recovery and retry authorization. Do not create an untracked
fallback result or claim that chat text was recorded or submitted. Successful
reads alone do not establish write access. Another host's successful run does not
establish this host's permissions.

For a stopped update, use `manage --json update-status OPERATION_ID` to inspect
the prepared release and receipt before an explicitly authorized resume. A
missing preparation or expired verification needs diagnosis, not a new download
loop. Preserve interrupted Git integration locks; do not remove `index.lock` or
make another commit while recovery is pending.

If the same folder gained a Git repository, follow the connected-folder transition in `guide management`. A location change and a change of repository kind have different previews.


## An agent or its installed CLI changed before submission

Start with the exact Work view, including any earlier review. For an unsubmitted protected execution, follow its specific recovery action if the approved Codex installation was replaced. The same verified official bundle may need to be restored at the recorded path before submitting. An existing independently sealed review can still be opened and checked. If a fresh run is necessary, use the normal plan and approval for the installed version. Keep any earlier review and the original files while resolving the change.
