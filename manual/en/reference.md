# Supported environments and reference

[User guide](README.md) · [한국어](../ko/reference.md) · English

Look up supported environments, storage locations, commands, and terms here. The procedures themselves are in each guide.

To see project status and decision history in chat, start with [opening a version from the project summary](work.md#project-status) or [finding the reason for a change request](work.md#decision-history). Use the commands below when you want to inspect the records yourself.

[Supported environments](#environments) · [Files and folders](#locations) · [Command summary](#commands) · [Glossary](#glossary) · [When something goes wrong](#problems)

<a id="environments" name="environments"></a>

## Supported environments

Colvia Preview targets macOS on Apple Silicon and Windows 11 on x64 and ARM64, with the Codex and Claude Code CLI and desktop apps.

| Item | Preview scope |
| --- | --- |
| Operating systems | macOS on Apple Silicon, Windows 11 on x64 and ARM64 |
| Agents | The Codex and Claude Code CLI and desktop apps. On Windows, this covers native Windows apps and CLIs |
| Filesystems | Local APFS on macOS, local NTFS on Windows |
| [Parallel Work](work.md#grouped-acceptance) | On macOS, a supported CLI coordinator starts up to two workers at a time. On Windows 11 (x64 or ARM64), approve two Claude workers or a Claude/Codex pair in Claude Code CLI. For two Codex workers, approve the pair in the Colvia console. Both support grouped acceptance and application of 2–8 submissions. |
| Not qualified | Network shares, synchronized record stores, projects in synchronized folders, and Windows ReFS/Dev Drive |
| Follow-up candidates | Linux and additional agents. We’ll consider WSL as part of Linux support. |

Use the official command for your operating system to install Colvia. For an existing installation, [check for updates](maintenance.md#update) through the installed manager. If setup or an update stops, see [updates and recovery](maintenance.md#update-recovery) for the procedure that matches its state. To resume applying a submission from an isolated folder, first check the preparation record and the destination connection.

In ordinary Work, your agent edits files directly. Files may change before acceptance. Check the location if the app or CLI requests access to your records.

The space and processing time needed for records and backups depend on the number of files and how much changes. Records accumulate over time, so check available space in projects with large files. [Check which old installation files you can safely remove](maintenance.md#update-space)

<a id="protected-git-environments" name="protected-git-environments"></a>

### Protected Work support

When planning protected Git Work, allow up to 4 MiB per file and 32 MiB in total, including check inputs. Basic edits can cover up to 8 paths and expanded plans up to 64. A rename counts as two. Split larger changes across Works and keep the inputs needed for each check. An editing tool may accept smaller changes per step.

Use the combination shown in your installed build’s support table. Sign in to the official CLI with a personal subscription. Protected Work with Claude Code requires an individual Claude Pro or Max subscription. If Colvia asks for dedicated sign-in, use the official sign-in command shown for that combination. Organization-managed accounts and API-key authentication are outside the protected Work scope of this Preview.

On an Apple silicon Mac, use Codex or Claude Code for ordinary Work. Only Claude Code supports protected Work with a pseudonymized copy on Mac. If you use Codex on Mac, see [how to paste a reviewed copy into chat and what to keep outside the project](pseudonym-copy.md#chat-file). Neither agent supports protected Git Work for general document or code edits on Mac.

On Windows, ordinary Work edits project files directly. In protected Git Work on Windows, Colvia runs the agent in a separate copy and applies only accepted changes to your project. You need Git and Windows 11 build 26300 or later. Check Settings → System → About. Use official standalone Codex 0.172.0 or later with its companion files, or Claude Code 2.1.333 or later. The installation must also pass [tool and protection checks](work.md#protected-tool-preparation). If preparation stops, follow the preview to check the required tools and sign-in.

**What Colvia and your operating system provide**

- On Windows x64 and ARM64, Colvia includes Microsoft Execution Containers (MXC) and Node.js for its internal checks. Running your project’s npm checks may require a [separate development environment](work.md#protected-tool-preparation).
- On Mac, macOS supplies the sandbox and Colvia includes the Node.js checker for pseudonymized copies.

**Tools and sign-in you provide**

| Operating system and architecture | Agent | Features to check in the preview | What you need |
| --- | --- | --- | --- |
| Windows 11 x64 | Codex CLI | Protected Git Work | Official standalone Codex CLI 0.172.0 or later with its companion files and a dedicated ChatGPT sign-in |
| Windows 11 ARM64 | Codex CLI | Protected Git Work | Official standalone Codex CLI 0.172.0 or later with its companion files and a dedicated ChatGPT sign-in |
| Windows 11 x64 | Codex CLI | Pseudonymized copies. Check availability in the protected Work preview. [Document formats](work.md#pseudonym-copy) | Official standalone Codex CLI 0.172.0 or later with its companion files and a dedicated ChatGPT sign-in |
| Windows 11 ARM64 | Codex CLI | Pseudonymized copies. Check availability in the protected Work preview. [Document formats](work.md#pseudonym-copy) | Official standalone Codex CLI 0.172.0 or later with its companion files and a dedicated ChatGPT sign-in |
| Windows 11 x64 | Claude Code | Protected Git Work | Claude Code 2.1.333 or later and a dedicated sign-in with a personal Claude subscription |
| Windows 11 ARM64 | Claude Code | Protected Git Work | Claude Code 2.1.333 or later and a dedicated sign-in with a personal Claude subscription |
| Windows 11 x64 and ARM64 | Claude Code | [Pseudonymized copies](pseudonym-copy.md#copy-ready) · Colvia 0.7.1 | Native Claude Code for Windows 2.1.333 or later, a dedicated sign-in with a personal Claude Pro or Max account, and a direct connection without a proxy |
| macOS Apple Silicon | Claude Code | Pseudonymized copies. Check availability in the protected Work preview. [Document formats](work.md#pseudonym-copy) | Claude Code 2.1.340 or later, a personal Claude subscription. [Check readiness](pseudonym-copy.md#copy-ready) |

See [start a protected Work](work.md#protected-git-work) for preparation and recovery. Check the plan for available file operations, resubmission, Prettier reuse and Work-local `localhost` connections before approving. When Colvia shows support for explicit line endings, the submitted files must match the configured `eol=lf` or `eol=crlf` setting. Colvia applies the bytes you reviewed. If a different Git attribute blocks the plan, check the attribute in the message.

<a id="execution-readiness" name="execution-readiness"></a>

<a id="check-document-execution-availability"></a>

### Check Colvia’s document execution settings

The document execution settings belong to a separate feature. Use protected Work’s preview to check protected Git or pseudonym-copy execution. Run the installed launcher’s `execution readiness` to inspect its current configuration. The check leaves project records closed and does not start a model. If the check reports missing or changed files, inspect the reported state.

<a id="locations" name="locations"></a>

## Files and folders

<a id="device--the-colvia-management-folder" name="device--the-colvia-management-folder"></a>

### The account’s Colvia management folder

| Operating system | Location |
| --- | --- |
| macOS | `~/Library/Application Support/Colvia` |
| Windows | `%LOCALAPPDATA%\Colvia` |

| Entry | Contents |
| --- | --- |
| `bin/` | The launcher `colvia` and the manager `colvia-manage` (`.exe` on Windows), and the notification receiver on macOS |
| `notification-tools/` | The notification receiver on Windows |
| `protected-tools/` | Verified private copies of protected Work tools when automatic preparation is available |
| `runtime/` | Runtime slots holding dedicated Python and the Colvia code, and the current selection |
| `authorities/<project ID>/` | Project records and, when used, [owner-only pseudonym-copy files](records.md#pseudonym-retention) |
| `backups/` | Recovery copies of records made before an update |
| `operations/` | Progress records for management operations and installation files retained during removal |
| `trust/` | Trust state used to verify updates |

Do not edit or delete files in this folder yourself. If you need to recover, use the procedures under [updates and recovery](maintenance.md#update-recovery). For an agent to read and write records, you may need to grant access to this folder in the app or CLI. After a completed uninstall, follow the [full removal for this account](maintenance.md#remove-all) if you also want to discard the account’s records.

### The project folder

Connecting adds the following to the project folder. The connection preview shows the same list.

| Entry | Contents |
| --- | --- |
| `colvia` (macOS), `colvia.cmd` (Windows) | The project launcher. It calls the installed launcher for this project path. |
| `AGENTS.md`, `CLAUDE.md` | Keeps team rules and recognized shared guidance. Adds missing guidance and creates missing files. |
| Connection information | `.colvia-link.json` in a plain folder, or `colvia/connection.json` in the common Git directory of a repository. Worktrees of the same repository are each registered under this project connection. |

Connection information is a marker that identifies the project; it is not the record. Copying this file to another folder does not make that folder share the records.

<a id="commands" name="commands"></a>

## Command summary

Your agent normally runs these commands for you. To run one yourself, use `./colvia` on macOS or `.\colvia.cmd` in Windows PowerShell from the project folder. Check exact arguments with `./colvia <command> --help`.

### The project launcher

| Command | What it does |
| --- | --- |
| `guide` | Shows the short startup guide. For a specific step, append a topic such as `guide work` (submission and acceptance) or `guide recovery` (interrupted work). Both forms read verified instructions without opening project records. |
| `project status` | Show current Work, your reviews and each next action. Use `--accepted` for current accepted submissions and Work IDs. Keep the same option when opening another page. |
| `ordinary list` | The current list hides archived and discarded Work. Choose `--list-mode current`, `archived` or `all`. With `--json`, omitting the list mode returns the full list. |
| `ordinary lifecycle-preview` · `ordinary lifecycle-apply` | [Pause, resume, discard or replace a Work](work.md#work-lifecycle) |
| `scoped-git view WORK_ID` | Open a protected or pseudonym Work. Use `--revision N --path PATH` to read a file from the selected review in sections. If application stopped, use the recovery preview to check each affected file. |
| `ordinary view`, `ordinary review`, `ordinary content` | Shows a Work’s state, a submission awaiting review, and retained contents. |
| `ordinary accepted --title "Title"` | Open the currently accepted submission by exact title. When titles match, use the displayed Work ID. Open the selected ordinary or protected version with `ordinary accepted WORK --revision N`. Add `--path PATH` to read a changed file. For a long file, continue with the displayed `--cursor` on the same command. |
| `ordinary progress` | Save a note before the first submission. |
| `ordinary scope-preview` · `ordinary scope-apply` | [Add files before submission or during a requested revision](work.md#scope-change) |
| `ordinary plan`, `plan-review`, `approve`, `start`, `submit`, `accept`, `revise`, `archive` | Moves a Work from a recorded plan through scope approval, submission, acceptance, revision requests and archiving. |
| <a id="decision-history-command" name="decision-history-command"></a> `ordinary history WORK` | Read recorded decisions and their source references, newest first. Follow `next` with `--cursor`. To reopen an entry from JSON, use its `open` cursor with `--limit 1`. [Example](work.md#decision-history) |
| `dependency show WORK`, `dependency history WORK` | See prerequisites, Works depending on this result, or the recorded requests. Follow `next` with `--cursor` for more. [Example](work.md#work-dependencies) |
| `dependency preview WORK --add SOURCE`, `dependency apply` | Preview and record an explicit request. Use `--remove SOURCE` to clear, or both flags to replace. Apply the same flags with `--basis`, `--request`, `--recorder` and a global `--operation` ID. |
| `candidate ranked`, `candidate priority-history`, `candidate priority-preview`, `candidate priority-set` | Read open candidates by priority or inspect their change history. [Example](work.md#candidate-priority) |
| `candidate list`, `candidate save`, `followup` | Shows and records candidates for later work and a Work’s follow-up choice. |
| `composition` | Names direct child Works under a parent Work. |
| `worker` | Applies a submission from an isolated folder to a destination folder. |
| `delivery` | Hands off submission of a prepared result and sends a notification. |
| `git-integration` | Puts an accepted result into Git under a separate approval, and recovers an interrupted integration. |
| `backup status`, `backup export` | Shows backup status and exports records. |
| `execution readiness` | Inspects the document execution configuration. Document execution is disabled in this Preview. |
| `manage` | Calls the manager of the same installation. |

Use the same paths, reason and checks for preview and apply. Supply the receipt and the user’s approval statement only on apply.

```text
ordinary scope-preview WORK_ID --edit table.md --create appendix.md --reason "Appendix" --check "Sources"
ordinary scope-apply WORK_ID --edit table.md --create appendix.md --reason "Appendix" --check "Sources" --receipt RECEIPT --statement "Approved"
```

Before the first submission, use the `progress_receipt` from `--json ordinary view WORK_ID`. `first_project_note: true` indicates that the project has no saved progress note yet. Check the [older-version limit](work.md#progress-note) before saving the first note. Each field is one line of up to 2,048 characters. Up to the first 128 approved paths are compared. Excess paths and unreadable files are reported as unavailable.

```text
ordinary progress WORK_ID --receipt RECEIPT --done "…" --checked "…" --remaining "…" --next-action "…"
```

Output is a human-readable summary by default. Put `--json` before the command group for machine output. Identifiers needed for a related Work or a diagnosis can appear in human output too.

### The manager

Call it as `colvia-manage` or through the project launcher’s `manage`. How you apply a preview depends on the command.

**First connection and reconnection after a restore**

Previews list affected files without showing the contents of existing instruction files. For automation, add `--save-plan` to `--json connect-preview` or `--json rebind-preview`. Redirected JSON is a summary and cannot serve as the plan. After approval, use the file at `plan_path` and its `receipt`. The saved plan can contain existing instructions. Keep it out of chat.

| Command | What it does |
| --- | --- |
| `status` | Shows the installed version and state. |
| `update-check` | Checks the metadata for the installed signed release channel and shows the installed and available versions when an update is available. |
| `update --expected TARGET`, `update-status OPERATION_ID`, `update-resume OPERATION_ID` | Installs the approved target, or checks and resumes the specified interrupted update. On completion, the status command also shows the installed versions and release highlights. |
| `update-rollback-preview`, `update-rollback` | Reverses the installation files changed by an update that stopped before the new runtime was selected. This is not a downgrade command. |
| `--finish-plain-work ordinary list`, `--finish-plain-work backup export` (project launcher) | Read and back up records or finish an existing Work after external Git initialization. [Git guide](git.md#adopt-git) |
| `git-transition-preview ROOT`, `git-transition-apply`, `git-transition-cancel OPERATION`, `git-transition-resume-preview OPERATION`, `git-transition-resume OPERATION` | Preview and approve Git adoption for a connected folder. Resume with the same ID. Review changed working files or staging again before resuming. [Git](git.md#adopt-git) |
| `connect-preview`, `connect`, `connect-resume`, `connect-cancel` | Run `--json connect-preview ABSOLUTE_ROOT --save-plan` to save a first-connection plan in the private Colvia folder. For a new local Git repository, add `--init-git`. If Git is unregistered, add `--git-executable ABSOLUTE_PATH` to preview account registration. After approval, pass the returned `plan_path` and `receipt` to `connect` with the approval statement and an operation ID. Use `connect-resume OPERATION` to resume a started connection. Use `connect-cancel OPERATION` to cancel before connection files are prepared. |
| `detach-preview`, `detach` | Disconnects a project. |
| `move-preview`, `move-apply`, `move-status`, `move-resume` | Carries an existing connection over to a moved folder. |
| `git-register-preview`, `git-register` | Registers the Git executable to use. |
| `notice-enable --mode auto`, `notice-mode`, `notice-disable`, `notice-check` | Enable automatic alerts, read the preference, turn off alerts or check registration. Use `notice-mode requested` for alerts only on request. |
| `restore-prepare`, `restore-apply`, `rebind-preview`, `rebind` | Restores a backup and connects the restored records to a folder. |
| `repair-preview`, `repair-apply` | Recovers to a compatible previous runtime. Available only in the recovery mode started with the `--repair` option (for example `colvia-manage --repair repair-preview`). A recovery target compatible with the current records must exist. |

Ask your agent to remove Colvia. If your 0.7 installation is intact, the agent uses the removal tool on your device first. Use the official installer script for recovery or reinstallation. See [Remove Colvia and keep your records](maintenance.md#uninstall).

<a id="glossary" name="glossary"></a>

## Glossary

| Term | Meaning |
| --- | --- |
| Work | A single task you scope and review. It keeps the goal, file scope, checks, submission, and decisions together. |
| Plan | The goal, file scope, checks and exclusions the agent proposes. Recording it keeps the existing contents of the files in scope. |
| Scope approval | Your decision to entrust the work under that plan |
| Revision | A numbered submission for a Work. For example, revision 2 is its second submission. |
| Submission | The result the agent submits for review. It holds the changed contents and the check results. |
| Acceptance | Your decision to accept the submission you read. It does not mean a Git commit or a deployment. |
| Revision request | A decision to have a submission changed. The work continues in the same Work. |
| Candidate | An item saved as something you might do later. Saving it does not approve or start the work. |
| Follow-up choice | The record of what comes after a Work. It distinguishes a candidate, another Work, no follow-up, and undecided. |
| Child Work | A Work directly under a larger goal. You accept each result and the parent result separately. |
| Isolated folder | A registered Git worktree of the same repository |
| Preview and receipt | The changes shown before a state change, and the value bound to them. The change applies only when the receipt matches. |
| Project launcher | `colvia` or `colvia.cmd` in the project folder |
| Manager | `colvia-manage`, which manages the installation |
| Connection | The link between a project folder and its Colvia records. Disconnecting keeps your files and records. |

<a id="problems" name="problems"></a>

## When something goes wrong

Ask “Can you check Colvia?” The agent checks the installation and connected project first. It can then check the protected tool and storage readiness or notification receiver if relevant. Ask “Are my files OK?” to see what Colvia verified about the original files, which review you can reopen, what remains unknown and what to do next.

To check directly, run the relevant command through the connected folder’s launcher. For example, use `.\colvia.cmd --json manage status` in Windows PowerShell or `./colvia --json manage status` on macOS.

| Check | Command |
| --- | --- |
| Installation and account | `--json manage status` |
| Connected project | `--json project status` |
| Protected Work readiness | `--json manage protected-tools-preview codex` or `claude-code`. Add `--pseudonym` for a pseudonymized copy. |
| Notification receiver | `--json manage notice-check` |

These checks leave your files, settings and installation in place. You decide whether to submit a report.

Ask the agent to reopen the same Work by title, or use the Work ID with `ordinary view WORK_ID` for ordinary Work or `scoped-git view WORK_ID` for protected and pseudonym Work. If a Work stops, the interruption and the Work you reopen show its title, where it stopped, what reached the project files, whether there is a new review and which earlier review you can open, and one next action.

For ordinary Work, check which changes Colvia found in the working folder and which files it could not check. For protected Work, check the edits to the working copy and whether they reached the original project. For pseudonym Work, confirm local masking, deliver the approved copy, then check the review for the result file. To restore the names, open that file’s exact review and choose `Save only this document` in the local confirmation window. A previously saved restored copy and a new review have separate statuses. If any status is unknown, inspect the same Work before starting again. When application stops midway, follow the recovery preview shown by the Work to see the state of each file.

To report a problem, preview a draft with `work report-draft WORK_ID --kind ordinary --channel bug --language en` from the same project. Use `--kind protected` for protected or pseudonym Work, and `--channel security` for a suspected vulnerability. The Work ID looks up the local record, and the draft omits it along with titles, private paths, account details, credentials and project contents. Read the draft first, then submit it yourself through [Colvia Issues for ordinary bugs](https://github.com/kyungseo/colvia/issues) or the [private security reporting route](https://github.com/kyungseo/colvia/security/advisories/new).

| Situation | Where to look |
| --- | --- |
| The launcher won’t start, or a folder or record store can’t be accessed | [If access is blocked](install.md#access) |
| A submission was refused for changes outside the scope | [Delegate and review](work.md#review) · [When files outside the approved scope are needed](work.md#scope-change) |
| A new chat can’t find the earlier work | [Pick up in a new chat or with another agent](work.md#resume) |
| Setup or an update was interrupted | [If setup or an update stops](maintenance.md#update-recovery) |
| macOS asks you to confirm a working folder | [Confirm a working folder](maintenance.md#folder-confirmation) |
| You moved the project folder | [Continue after moving a project folder](records.md#move) |
| A registered Git worktree blocks a command | [Check Git worktree registrations](git.md#git-worktree-registration) |
| A Git integration was interrupted | [Recover an interrupted Git integration](git.md#git-recovery) |
| A notification doesn’t arrive or doesn’t open the result | [Set up notifications](maintenance.md#notifications) |
| Applying several Works together stopped responding | [Check the files and resume](work.md#group-recovery) |
| A file with the same launcher name blocks connection | [Check for a local connection or a copied launcher](architecture.md#connection-entry) |
| Codex might miss the project instructions | [Check the folder and instruction files](architecture.md#connection-entry) |
| Applying a result from an isolated folder was interrupted | [Child Works and results from isolated folders](work.md#child-works) |

Do not delete retained files or records to make an error go away. When a state can’t be established, stopping and asking for diagnosis is the safe choice.

## If you came from the earlier reference

<a id="notifications" name="notifications"></a>

- [Set up notifications and open the result](maintenance.md#notifications)

<a id="resume-details" name="resume-details"></a>

- [Pick up in a new chat](work.md#resume)

<a id="review-details" name="review-details"></a>

- [Review and accept a submission](work.md#review)

---

[Back to the user guide](README.md) · [Architecture](architecture.md)
