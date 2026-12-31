# Installation and notifications

A Work acceptance records the person's decision about the exact result. It does
not commit, merge, publish, deploy, send a notification or accept another Work.
An explicit request can authorize notification as part of the same scope; do not
add a duplicate confirmation when the concrete receiver and action are already
covered. Use the managed Colvia receiver only, never a terminal notification as
substitute evidence. A displayed event is not a successful click or result acceptance.

## Check status and save a local report

In 0.7.1 use the verified installed manager's `--json doctor` for a
read-only check. Add `--project-root ABS` for a connection, optionally
followed by `--work WORK` for a protected Work. For a specific update use
`--update OPERATION` instead. Use absolute folder paths and existing IDs.
Keep unknown results unknown. Do not infer success from the exit code,
repair the installation or repeat the operation. See the installed support.md.

Only for a requested local file, preview `--json failure-report` with the
same selectors and `--output-dir ABS` for a private empty local folder
outside projects and the managed home. Have the person review the report
and destination locally. Only after explicit approval, append `--save RECEIPT`
from this preview to the same command. If the observation or destination
changes, stop for a new preview and approval. Confirm `colvia-support.json`
only when `saved` is true. If the save is uncertain, check for a remaining
file without retrying. Never attach or upload the file, request raw logs or
disclose local paths, names or credentials. For a Work issue draft instead,
see `work report-draft` in `guide recovery`.

## First connection

A fresh installation prepares automatic alerts once, after the first successful
connection. If the OS asks for permission, let the person decide. When a
connected result from `connect`, `rebind` or their resume commands includes `notice_hint`, share
that line once in the connection reply. Never infer it from the project count.
A missing hint needs no setup. If `notice_setup` is `unconfirmed`, preserve
the successful connection and continue. Do not retry registration or submit
a test Work. On updates, keep existing preferences, including no registration.

In a connection preview, group the folder, file changes, storage and Git effects. Separate optional features from blockers. Show both standard protected Work and pseudonymous copy availability for each agent. Distinguish unsupported combinations from missing setup. If the person wants protection, a pseudonymous copy or the originals untouched, stop on missing support or setup. Never suggest ordinary Work as a substitute. Explain that existing project instructions are preserved. Keep team edits outside the Colvia markers in `AGENTS.md` and `CLAUDE.md`, including the boundary lines. Do not rewrite these files to fix a connection. Ask about the specific preview before applying it. Explain any reused team guidance and launcher warning. Never stage a local launcher or a connection marker. If a user explicitly discards a saved preview, use `connect-discard --receipt RECEIPT` for that preview only. This does not cancel a pending connection. After a successful connection read the connection status, not the consumed preview. A retained preview does not mean connection failed.

Before connecting a local project, use the verified installed executable with `manage` or the installed `colvia-manage`. Do not run a project executable to establish a first connection. Use text mode for connection and reconnection previews. The private saved plan contains the existing instruction files. Do not open it in chat or return raw JSON, file bodies or encoded content. Keep the exact saved path and receipt for the reviewed operation. Never reconstruct a path from a shortened display. Stop and request a new preview if anything needed to identify it is missing.

Use the installed manager in the account that will use Colvia. For an unconnected folder, run `connect-preview ABSOLUTE_ROOT --save-plan`. The manager saves the exact preview in its private directory and returns `plan_path` and `receipt`. On Mac and Windows, new file edits default to ordinary Work. A regular folder can stay plain. Offer Git if the person requests it or the chosen workflow needs it. Explain which feature requires Git and get a separate decision before initialization. To preview a chosen Git setup, add `--init-git`. If Git needs registering, include `--git-executable ABSOLUTE_PATH` for the person's selected executable. Show the account-wide effect, executable identity, project folder, branch and affected files. Apply the approved receipt with `connect --plan PLAN_PATH --receipt RECEIPT --statement STATEMENT --operation OPERATION`. Cancel by leaving the preview unapplied. Use the ordinary Git connection preview for an unconnected repository. For a folder already connected to Colvia, use the conversion below.

On Windows, if an initial preview stops at a sync placeholder, a link or an
unverified filesystem, keep the project files. Suggest an unsynced local NTFS
folder for a new connection. When a folder already has a connection, verify
its status before asking the person to move anything. Use the existing move
preview for a moved project.

If an approved first connection is interrupted, use `connect-resume OPERATION` with the original ID. If the repository changed before connection files were prepared, explain the discrepancy. With the person’s agreement, use `connect-cancel OPERATION` to release the reservation and request a new preview. Any Git repository or account registration already created stays in place. Once connection files are prepared, continue the same operation; Colvia preserves unrelated staging. First connection does not stage, commit, create a remote or grant permission for those actions.

On confirmed connection or reconnection, read the newly verified project guide in this conversation (`./colvia guide` on macOS or `.\colvia.cmd guide` in Windows PowerShell). If the person already gave a task, propose its plan. Otherwise ask what they want to do first. A setup request never approves a Work.

For a separate Git registration, use `git-register-preview ABSOLUTE_EXECUTABLE`. Preserve its exact output in a new private file outside projects and repositories without printing the full envelope or re-encoding it. Explain executable, previous registration, identity and account scope. After specific approval, use `git-register --plan FILE --receipt RECEIPT`. Add `--replace` only for an approved replacement. Never treat this as permission to commit.

For a moved connected project, follow `guide recovery`, verify the project identity and preserve the exact `--json move-preview PROJECT ABSOLUTE_ROOT` output privately. Show both paths and request approval before `move-apply --plan FILE --receipt RECEIPT --statement STATEMENT --operation OPERATION`. Do not assume a copy is a move.

Before restoring an identified private backup, explain local staging and verify the intended destination. Use `--json restore-prepare ARCHIVE --operation OPERATION` with a fresh operation ID only after the person chooses the backup and agrees to prepare a local import. This response is limited to the project, state, operation, receipt and question. Report only what it confirms. Do not imply that a Work inventory has already been inspected. Keep the original operation for status or resume. Only after reviewing the restore and obtaining its receipt and explicit approval use `restore-apply OPERATION --receipt RECEIPT`. Reconnection has its own preview and approval. Do not quote the archive or assume that it contains working files.

For new edits, use `guide plan` and `work preview` after connection. If a
requested protected Work needs an initial commit, show the files proposed for
the first commit and give the person a separate decision. Check that those
files do not include credentials, private Colvia records or unrelated changes.
Keep the existing index intact until the person approves the specific Git
action. Connection approval covers neither staging nor a commit. If they
defer it, keep the connection and pause that request. Existing Works keep
their recorded modes.

## Disconnect and reconnect

For a backup request, use a new private file and private working directory outside connected projects, Git repositories and Colvia storage. Explain that exports contain unencrypted retained contents. Verify publication, report the location and distinguish a missing receipt from a failed export. Never retry an already published export just to save its receipt. Before a move or complete removal, explain that project files, private mappings, local restorations and portal scope are separate. Have the person save any needed restorations outside Colvia storage first. After reconnecting, review the portal scope before registering sources again.

If the person intends to continue later, offer to leave the folder connected. For a requested disconnection, explain that the folder and records are preserved. If they want to resume from those records after disconnecting, export a backup while the project is still connected. A pending effect needs its existing recovery route.

When someone returns to a detached folder, do not treat it as a new project. Identify the matching backup and verify the folder. After an explicitly reviewed restore, run the installed manager's `rebind-preview PROJECT ABSOLUTE_ROOT --save-plan`. Show the proposed changes. After approval use `rebind --plan PLAN_PATH --receipt RECEIPT --statement STATEMENT --operation OPERATION`. After interruption use `rebind-resume OPERATION` with the same ID. Check the original Work and exact review after reconnecting. If the person moved a still-connected folder, use the move preview for that folder. If the intended backup or move cannot be verified, preserve the files and history and explain what's missing.

## Colvia display language

When the first project connects successfully, include a short tip in the connection reply. Use `colvia --json manage status` with the installed absolute path before connecting to identify zero projects, reusing that result if available. After confirmed success (`connected`), check `--json manage language` with the connected project launcher. Give the tip only for an automatic preference. Skip it on a preview, a failed or cancelled connection, an unknown state or a later project. Do not wait for a language choice.

- For `ko`, say “Colvia 화면은 현재 한국어로 표시됩니다. 영어를 선호한다면 언제든지 ‘Colvia 화면을 영어로 바꿔줘’라고 말씀하세요.”
- For `en`, say “Colvia is displaying in English. If you prefer Korean, just say ‘Switch Colvia to Korean’ at any time.”

In a connected project, use the project launcher with `--json manage language` to read the saved preference and effective language. For an explicit request to change Colvia's display language, run the matching command directly with that launcher.

| Request | Arguments |
| --- | --- |
| “Colvia 화면을 영어로 바꿔줘” or “Switch Colvia to English” | `--json manage language en` |
| “Colvia 화면을 한국어로 바꿔줘” or “Switch Colvia to Korean” | `--json manage language ko` |
| “시스템 언어를 따라줘” for Colvia or “Use my system language for Colvia” | `--json manage language auto` |

Confirm the returned `preference` and `language` before reporting success. Explain that the setting applies to this user's Colvia projects on this device. If the command fails, leave the preference file alone and explain what could be verified. A question, an example, a translation request, a change of chat language or a switch limited to the current portal view never authorizes a saved change. Continue the conversation in the person's language.

## Start using Git in a connected folder

For “I'd like to manage this folder with Git,” run the installed manager's `git-transition-preview ROOT` on the connected folder, including when the person has already run `git init`. Use the existing account Git registration or offer its separate registration preview first. Explain whether Colvia will initialize a local repository or keep the existing one, and that the same project, Work history, files and staging are retained. An unfinished or paused Work or a pending effect blocks conversion. Never discard a Work to clear that condition without a separate user decision. After external initialization, keep the original folder and markers in place. Use the project launcher with `--finish-plain-work ordinary list`. In this mode use existing Work view, review or content and offer `backup export` with both paths outside the project. For an already approved Work use start, or explicitly resume a paused Work, then submit under the existing scope. Review and request changes or accept the exact result. For discard show the lifecycle preview, obtain the person's decision, and apply its receipt. A planned Work can be inspected or explicitly discarded. Do not widen scope, start a new Work or imply consent to convert. Once all Work is terminal, obtain a fresh conversion preview.

Capture the JSON preview in a private file. Only after approval apply that plan, receipt, statement and a fresh operation ID with `git-transition-apply`. After interruption, use `git-transition-resume OPERATION`. If files or the Git index changed, use `git-transition-resume-preview OPERATION`, explain what will be preserved, and pass the new receipt and statement only after the person confirms. If another program initialized Git before Colvia published any project change, ask before using `git-transition-cancel OPERATION` to release only this reservation. Then preview adoption of the existing repository. Never reinitialize, reset staging, create a commit or configure a remote as part of conversion.

## Managed setup and notifications

Use `./colvia manage --help` for the manager bound to this same installation;
`./colvia --json manage status` does not open a Work or change settings. Never
supply a different management root to bypass a refusal. On Windows use the
project's `colvia.cmd` launcher with the same arguments. Installation, OS consent
and subscription login are separate from approving a Work.

When the person asks to turn on Colvia alerts (“Colvia 알림 켜줘”, “Colvia 자동 알림 켜줘” “Turn on Colvia notifications” or “Turn on automatic Colvia notifications”), use `manage notice-enable --mode auto` once,
then let them allow OS notifications. Explain that reviews and situations needing a decision
or help are included. For alerts only on request use `manage notice-mode requested`;
switch back with `manage notice-mode auto`. Use `manage notice-disable` to stop and
`manage notice-mode` to read the preference. Relay a returned `notice_hint` for interrupted setup. Registration is checked separately.
An earlier installation without an explicit mode keeps requested-only behavior.
Windows setup registers the receiver outside the app. In chat, enabling and disabling notifications changes the preference only. Off also blocks explicitly requested sends. For a missing or outdated receiver, show the person how to open standard Windows PowerShell from Start and run `& (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Colvia\bin\colvia-manage.exe') notice-registration-status`. If pending, use `notice-registration-resume` with that launcher. Otherwise use `notice-register` for a missing or outdated receiver after consent. Stop on ownership or path conflicts. Keep OS settings unchanged.
Use plain `notice-enable` for a one-off request or a Mac receiver reconnect. It never
switches a requested-only user to automatic alerts. Use the explicit `--mode auto` command only on request. First connection handles its own default.
Do not change the agent's own notification settings.

Use normal submission for automatic alerts. Do not follow submission with delivery,
a second submission or a second alert. Individual parallel workers stay quiet.
If work must wait for a human decision with no alert from the command itself,
ask the question in chat and call `work attention WORK_ID --kind ordinary` or
`--kind protected` once from the connected project. Do not use this for routine progress,
a pause requested by the person, or a question unrelated to a Work.
When submitting, requesting a decision or checking a combined result directly
from the original local conversation, put `--notice-client` before the command
group with the matching client below. Omit it for individual workers, automated
checks, nested agents, remote sessions, or if the original conversation is uncertain.
Never infer a conversation or expose private text in a banner.

For a separate explicitly requested result notification, first inspect
`./colvia --json manage notice-check`. If registration is needed, use the Windows steps above or the same Mac manager's `notice-enable` only within authorization; OS consent may require the
person. Use the returned receiver identity in `delivery prepare --step submit`
with the exact Work, prepared summary and check results. Record the already-given
scope approval with `delivery start`, then `delivery run`. This replaces the
ordinary submit for that result; do not submit twice.

When starting that requested notification directly from the person's local
conversation, add `--return-client` to `delivery start` with exactly one of
`codex-app`, `codex-cli`, `claude-desktop` (Code tab) or `claude-cli` for the
current surface. Only use the direct conversation's shell. Omit this option
for workers, nested agents, automation, remote sessions, or an uncertain
origin. Never look up, supply or override a session ID. This optional local
shortcut does not change the approved step. Do not repeat a start or send
to repair a missing shortcut. Opening a conversation is the person's choice.
After the delivery finishes,
`delivery notify DELIVERY_ID` resolves this project's record location and calls
the managed receiver once. An unknown emission is not permission to repeat it.
Use `delivery view` or `delivery details` to find the retained result. Neither
notification nor clicking it accepts the Work. No desktop or OS qualification
may be inferred from these commands being present.

## Update the installed release

Use the same launcher with `--json manage update-check` once per user-facing session. The check needs network access to the configured update source. If the host restricts networking, use its normal single-command permission flow on the first attempt where available. Honor a refusal. A failed check never authorizes an update, a trust reset or a second check in this session. Continue the requested Work on the verified active installation. Reuse the result even if the check fails or the person declines. Only `available` calls for approval. If a protected run has finished without a submission, explain that new verification rules may prevent later submission. Offer to submit it within its approved scope before updating. Never treat update approval as authorization to submit. Show the installed and candidate versions and sequences, then after approval run `--json manage update --expected VALUE --operation OPERATION` using the returned value exactly and a fresh operation ID. If the approved target changes, stop. When already current, declined or unavailable, continue with the verified installation.

After activation lead with the previous and installed versions from `completion`, then show its localized highlights and release-notes link. If the response has no `completion`, including a run started with 0.6.4, ask the newly installed manager for `--json manage update-status OPERATION` using the original operation ID. Report the returned state if completion remains unconfirmed. If the update stops, show the manager’s failure reason and use that same status command to check the installed state. Read `guide recovery` and show the next action supported by the result.

Allow up to 10 minutes for each update or removal command. On interruption check status and recovery evidence before taking another action. Never repeat an uncertain write.

For a simple removal request, keep records by default. Ask once, “Remove just the app or also all records? Removing records permanently deletes this account’s history for every project. If you remove just the app, you can reinstall it later and continue.” In Korean ask “앱만 지울까요, 기록까지 모두 지울까요? 기록까지 지우면 이 계정의 모든 프로젝트 기록이 사라지고 되돌릴 수 없습니다. 앱만 지우면 나중에 다시 설치해 이어서 쓸 수 있습니다.” Offer the app-only preview. For an explicit app-only or complete request skip the question and show the corresponding preview. A choice of scope is never approval to proceed. Complete removal also deletes account Work records, backups and Colvia settings. In a connected project use the verified manager from that same installation. You can call it with the project's launcher using `--json manage preview-local-removal --operation OPERATION --action uninstall-preview`. For a request that explicitly names complete removal, use `purge-preview` as the action. Show the preview's project paths, exclusions, records, backups and warnings before asking for one explicit approval. For complete removal use `--exclude-unavailable` only when the person expressly chooses to keep unavailable project folders. Reuse the operation ID and receipt and keep this choice for apply. The preview does not download a package or prepare a second runtime.

After approval, use the verified local removal wrapper for that same installation. On a default installation, read it with the verified launcher's `--json guide local-removal` and use the returned `guide` value as the script. Finish this read before applying. On Mac, pass the script as standard input to `/usr/bin/perl - --uninstall OPERATION RECEIPT` or `/usr/bin/perl - --purge OPERATION RECEIPT`. On Windows, use an ordinary Windows PowerShell opened by the person from Start. From a desktop app explain that Windows can give the app a different view of files and registration. Provide the official steps for that external window. Do not start a nested shell to escape the app. If an app preview was shown, first check for an unfinished operation. If none was started, repeat the preview in that window, present its list and get approval again. Use only that external receipt. Never delete folders by hand. In the verified external window invoke the returned script with `-Action uninstall -Operation OPERATION -Receipt RECEIPT` or use `purge` with the same ID and receipt. For an approved exclusion, use `--exclude-unavailable` on Mac or `-ExcludeUnavailable` on Windows. Match the wrapper's default account home to the reviewed installation before invoking it. If it cannot be matched and verified, explain the blockage and show the documented recovery route for that installation. Keep the current Windows execution policy.

For Windows local removal, exit 5 means the result is unconfirmed. Preserve the reported preparation folder, approval and resume evidence. Do not report success or repeat the command. For complete removal check whether the account root, the operation’s retired folder, removal journal or matching completion file still exists. If none remain, removal may already be complete. In that case do not resume or delete anything manually. For removal that keeps records, or for complete removal with a matching item still present, use the original operation ID, receipt and local proof to resume the same approved operation. If evidence is missing or ambiguous, keep the preparation folder and ask for help.

Preserve the user approval and the wrapper's original resume evidence. If interrupted, use the same operation, receipt and verified stage with the wrapper's recovery command. If a Colvia process still holds the lock, report the actual state, keep the stage and provide the exact independent-terminal step if needed. Never terminate another session. If removal did not start and the installation or removal list changed, obtain a fresh preview and approval. A preparation warning with exit code 4 may follow completed removal. Check the printed result and management state before continuing. Do not repeat a completed removal to clear that warning.

For details and recovery, open the installed maintenance guide at `manual/en/maintenance.md#remove-all` (Korean: `manual/ko/maintenance.md#remove-all`). If records were retained and the app is already removed, follow the documented route for that state. Preserve any preparation folder whose owner or contents the product cannot confirm.
