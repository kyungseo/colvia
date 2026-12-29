# Assign and review work

[User guide](README.md) · [한국어](../ko/work.md) · English

How to assign work in a connected project, review a submission and accept it or ask for changes, and pick the work up in a new chat. Colvia keeps the goal, file scope, checks, submission, and decisions together in a **Work**, a single recorded task.

[Start](#start) · [What needs my attention?](#project-status) · [Delegate and review](#review) · [Pick up in a new chat](#resume) · [Revise an earlier result](#revise) · [Find a recorded next step](#follow-up) · [Child Works and isolated folders](#child-works)

```mermaid
flowchart TD
    A["Describe the work<br/>Agent proposes scope and checks"] --> B{"You approve<br/>each scope"}
    B -->|"One Work or one at a time"| C["Current chat<br/>Edit, check and revise"]
    C --> D["Submit for review"]
    D --> E{"You review<br/>the submission"}
    E -->|ask for changes| C
    E -->|accept| F["Accepted"]
    B -->|"Two independent Works at once"| G["Coordinator<br/>assigns separate workers"]
    G --> H["Workers edit and check<br/>Coordinator collects submissions"]
    H --> I{"You review results<br/>Individually or as a group"}
    H -->|stop condition| J["Coordinator reports which Work needs your decision"]
    I -->|request changes| K["Revise the affected Work and recheck"]
    K --> I
    I -->|"accept individually or accept the whole group"| F
```

**One Work or several in order.** Stay in the current chat. Once you approve the scope, the agent in that chat can edit, check and revise within it. You can ask it to work through several Works one at a time, each under its own approval. Review each submission and accept that version or ask for changes.

**Two independent Works at once.** On macOS and Windows 11 (x64 or ARM64), the coordinator can start up to two workers at a time. Ask the agent in your current chat to assign each Work to a worker in a separate working folder. Review and approve both scopes before the workers start. Give each worker a separate set of files. If a stop condition applies, ask the coordinator to tell you which Work needs a decision and why. You can review submissions individually. If you [review them as a group](#grouped-acceptance), you decide whether to accept and apply the entire set after the required checks pass.

Choose when to check in, whether you assign one Work or several in parallel.

- **Review at agreed steps.** “Wait for me to review the first draft before continuing.” The agent pauses at those steps for your decision.
- **Continue within an approved scope.** “Follow the plan. Stop and tell me if another file needs changing.” Approve the scope, checks and stop conditions up front. The agent continues until it reaches a stop condition or the result is ready for review.

In either case, you approve the scope and decide which submission to accept.

<a id="start" name="start"></a>

## Start with the work you want to do

Once the folder is connected, tell the agent what you want to do here in the current chat. A sentence or two is enough. The agent may ask:

> The folder is connected. Tell me briefly what you’d like to work on here.

> I’d like to set up a small project to track action items from our team meetings.

In a folder without project material, the agent can explain what it sees and help turn an idea into a goal and a first task. You might say, “I’d like to summarize the meeting in one page.” If you have already shared a goal or task, the agent can use that request and any existing brief, README, or project rules to propose a plan.

For a document, ask for an outline and a way to check it. For a new app, ask for a first version, a recommended stack and a way to run and test it. For example, a personal to-do list that runs in one browser can start with a small web page and browser storage. For a team list, review the proposed way to share the data and control access as part of the first version.

On Mac and Windows, **ordinary Work is the default for new edits.** Your agent edits project files directly before you accept the result. Edits remain if submission fails or you decline the result. Existing Works keep their original mode. The agent can answer questions or inspect files within the access you already allowed.

To keep the originals unchanged, say “Work on a copy and leave the originals untouched” before editing starts. On Windows, you can request [protected Git Work](#protected-git-work). For sensitive documents, use a [pseudonymized copy](pseudonym-copy.md). On Apple silicon Macs, protected Work is available only for pseudonymized copies with Claude Code. If the requested protection is unavailable, the agent stops and explains why. Only you can choose a different way to proceed.

You can discuss project goals and rules later, or include them when you review the proposed scope. Check the file names and changes before approving the scope. Before recording the plan, review [what Colvia keeps](records.md#retained-contents).

**Projects with more than 10,000 files.** Recording an ordinary Work plan can take several minutes or longer. Times vary by project and device. If protected Git Work is ready, you can ask to work on a separate copy before recording the plan. If Colvia is already recording a plan or submitting a result, wait for it to finish. [How Colvia checks large projects on Windows](#windows-ordinary-checks)

In one Windows x64 run with 10,000 small files, five steps took 146.6 seconds in total. This excludes setup and time spent by people or the model.

| Record plan | Approve | Start | Submit | Accept |
| ---: | ---: | ---: | ---: | ---: |
| 51.49 s | 2.555 s | 26.184 s | 57.179 s | 9.235 s |

### Record decisions and reasons where your team can find them

When you compare important options or change direction, your agent can offer to record why and what it affects. You can decline or leave it for later and keep working. Try “Record why we chose batch delivery over sending each item separately, using our team’s usual format.” If your team uses a brief to compare options and a decision record to explain what it chose and why, the agent follows that convention. If the record and its index both need edits, the agent proposes both files in one plan. If the team is still deciding, the agent records the alternatives and open question in a draft. If a decision changes, the record can keep the earlier reason and show what the new choice affects and which Work follows. You can accept a draft’s wording while policy adoption, publication and search access each remain separate decisions.

Once the record is in the shared repository, colleagues can sync their checkout and follow the usual index to find the decision’s status and rationale. You can reopen the version you accepted in Colvia on your device.

Colleagues need wiki access to read a decision kept only in the team wiki. If the repository has no link, syncing alone won’t help them find it. Where team sharing rules allow, the agent can propose adding a link to the existing index. If the agent lacks write access, it can prepare wording for someone who can post it. In a folder without a shared format, an existing note suitable for the intended readers can be enough.

<a id="project-handoff" name="project-handoff"></a>

### Leave a handoff your team can read in the project

Try “Let's start a three-month project,” “This came up last time too,” or “Write down where we are so someone else can take over.” The agent looks for the team's existing plan, decisions, issue notes, and relevant Work. In an empty folder it may offer to start with a single plan. Add a separate status or handoff only when it helps someone find the next step.

For a handoff, include the current goal and milestone, the decision and its reason, changed files, what you checked, what is still open, and the first action to take. If a review changed the direction, keep the important comments and why they were adopted, adjusted, declined, or deferred. For a recurring issue, add the symptom, what fixed it, how you checked the fix, and when to try again. A short note can link to the existing details.

Ask for project-relative links and enough context to read the handoff without your device or private Work history. Keep proposed, accepted, and applied results distinct. Write only within approved file scope and leave private sources, credentials, pseudonym mappings, chat transcripts, and large logs out of the project notes. You can simply say goodbye and pick up later without writing a document.

Project documents stay in your folder when you [disconnect](maintenance.md#disconnect), [remove Colvia and keep its records](maintenance.md#uninstall), or [remove its records](maintenance.md#remove-all). If you remove records, keep a separate backup first to preserve any Colvia approvals, submissions, or notes you still need. A new connection can read the files you choose. Open any linked review only after verifying its original acceptance record.

<a id="without-work" name="without-work"></a>

### What you can do without a Work

Ask for a small correction without opening a Work when there’s one clear answer you can verify right away and you don’t need a separate review, retained result or handoff. For example, say “Update the list-work example in the README to use the current command.” The agent checks the current version’s command help, makes the correction within your project rules and granted access, and reports what changed and how it checked it. The same applies to a typo that leaves the meaning intact.

To refine a result, ask “Could you also fix the last example in the guide I just accepted?” If the goal and approved scope still fit, your agent continues in the same Work. You can request a change while reviewing a version or after accepting it. Earlier versions and decisions stay on record, and you can review and accept the next version.

Use a Work when you need to choose between disconnecting a folder and deleting its data, or when an error in deletion or permissions guidance could cause harm. Also use a Work if your project requires review or you want a record of the submission and your decision. If another file needs to change, the agent explains why and proposes the extra scope before editing it. You decide separately whether to apply changes to Git.

<a id="review" name="review"></a>

## Delegate and review

> Summarize the types of customer inquiries and the complaints that come up most often in a report for our meeting. I’ll decide which improvements to prioritize.

1. **Approve the scope.** The agent proposes files to work on and how to check the result. If you agree with the scope, tell it to proceed. Colvia records which plan you approved.
2. **The agent drafts, checks, and revises.** For example, if the counts by inquiry type don’t add up to the total in the source, the agent can correct the report within the scope you approved and check the total again. If it needs another file or different check criteria, it proposes the change and waits for your approval.
3. **Review the submission and checks.** Ask “Which files changed and which checks finished?” If submission stops, check how the agent was editing the files before you retry.
4. **Accept the result or ask for changes.** Read the submission and decide whether to accept it or ask for changes. Colvia records which submission you accepted.

The agent can use a goal you have already shared in the Work plan and keep a reason you gave with the corresponding approval, change request or acceptance. For example, “Remove the figure because the source is unreliable” preserves both the request and the reason. “Accept this version” is enough on its own. The agent’s checks are recorded with the submission. In a new chat about the same project, ask why a version changed to read the recorded request and its reason when available.

The agent reuses a check result when it covers the same change under the same conditions. It briefly explains a project rule when the rule changes what you can expect. For instance, if committing a document automatically publishes it and you only authorized a draft, the agent prepares the draft and stops before committing to explain the publication step.

The app or CLI’s permission prompts control which files the agent can read or write and which tools it can run. Review the Work scope and its submission separately.

<a id="outside-changes"></a>

### When other files change or submission stops

> Did anything reach my project folder? Show me the latest revision I can review.

- **Ordinary Work** · The agent edits project files directly. If Colvia blocks a submission because changes fall outside the approved scope, those edits remain in the folder. Inspect the changes and preserve what you need. If the files differ from the submission at acceptance, review the differences and submit again. [How Windows checks changes](#windows-ordinary-checks)

  When several tools share a folder, avoid editing the same file at the same time. The last save may combine or overwrite edits. Compare the result with the original before submitting. For independent work in one Git project, use separate worktrees and connect each folder.

  You can keep working when Colvia can separate your approved files from other edits in the folder. Check the exclusions in the review. Revisit the scope if a file you wanted is missing. To leave the other edits in place, say “Exclude the listed changes and accept only the report.”

  You can edit files accepted by an earlier Work. When two Works edit different files, check the exclusions for each revision. If a pending review blocks submission, review that Work first. Accept it or request changes, then retry the blocked submission.

  If the exclusions list a folder or link change, check the path before accepting. Colvia compares recorded paths without following links. On a Mac, different names for the same volume can make a link appear to point outside the project even when it leads to an approved file or its parent folder.

  Check the destination in the file information without opening the link. Hold off on acceptance if the link may affect an approved file or you are unsure where it leads. If submission stops, keep your edits and restore the original layout before retrying. To keep the new layout, plan a new Work with a different name.

  The list shows paths and change types at submission. “Unclassified” means Colvia could not identify a file’s purpose. Make sure the list contains nothing you wanted to submit. Acceptance leaves excluded files in place and grants no permission to run their contents. Untracked files ignored by Git may be absent if they are outside the approved scope.

  Review how changes to instructions or permissions affected the result. Colvia asks separately whether to exclude them. Repeat checks if their inputs changed. You can commit or stage other files on the same branch if the approved files still match their Git baseline. Review a fresh preview before committing.

  If you moved an approved file or switched branches, check the current location and contents. Work can also stop if a managed Colvia section is damaged or an older plan cannot separate your changes. Keep your edits and settings and review a plan based on the current files.

  If a save interrupted a check, wait for it to finish and ask “Is there a revision ready for review?” Check for an existing submission before continuing. Keep your folders and ignore rules intact.

- **Protected Git Work** · The agent edits a separate copy. Colvia only applies those changes to your project after you accept a revision. Check the last review and the current status. If application stopped after acceptance, check which changes reached the project before overwriting anything. [Revisions and application](#protected-git-work)
- **Pseudonymized copies** · Sending the copy, preparing a review, restoring names locally and applying changes are separate steps. [Find where the task stopped](pseudonym-copy.md#copy-help)

### If progress goes quiet

During protected Work or grouped execution, the agent may spend several minutes thinking without output. Colvia can show when it last verified progress. You can keep waiting or cancel. Separate startup, approved checks, and process cleanup still have limits. On Windows, keep the original journal if background execution stops. The agent can recover recorded reviews from it and tell you what still needs a decision.

<a id="archive" name="archive"></a>

### Archive an accepted Work

You can archive a Work once it is accepted. Archiving does not delete records or free storage. Its submitted contents, decisions and follow-up links remain available afterward.

<a id="windows-ordinary-checks" name="windows-ordinary-checks"></a>

### How ordinary Work checks run on Windows

Just before finalizing a submission for review, Colvia rereads the contents of every file covered by the workspace check. The submission you review and accept has passed this final check.

Checking a large project can take time. If many files change together, the change records may be too large to save a revision. Keep your files and ask “Is there a revision ready for review?” If there is no new revision, you can gather the relevant files in a smaller separate folder and plan a new Work there.

On Windows, Colvia reads every covered file when it first establishes a plan. To reduce waiting in large projects, it directly checks files in scope, files that appear to have changed, and files it needs to reopen when it saves the plan, starts the Work, or prepares a submission. The final check still covers every file in the workspace check. In projects with roughly 100,000 files and folders or more, starting and submitting may take as long as before. Long paths or paths containing many multibyte characters can have the same effect in smaller projects.

If another program keeps an out-of-scope file open while writing to it, the Windows directory listing may not show the change immediately. The plan can be saved and work can start, and the change might not be detected until Colvia finalizes the submission. If the file returns to its original state before the final check, Colvia may miss the temporary change. Before planning the Work, close any programs that may keep writing to files outside its scope. If someone else has changed a file, preserve their edits and check the scope and working folder before continuing.

On Windows, another program might lock an out-of-scope file, or you might lose read access to it, while Colvia is preparing a plan. Planning can still finish. If Colvia cannot open that file when it finalizes the submission, it refuses the submission. The Work stays active, your edits stay in place, and no new submission is created. If the lock clears or read access returns before then, that event alone will not block submission. If Colvia detects a change earlier, for example when you start the Work, it can refuse at that point. All other checks still apply.

A brief lock on any checked file can produce a message asking you to check permissions. Try submitting again once the other program releases the file. If the message persists, ask your agent to check for a lock and confirm that you have read access. Each attempt can take time in a large project.

On macOS, Colvia continues to read the files directly when checking the work folder of an ordinary Work.

<a id="protected-git-work" name="protected-git-work"></a>

## Start a protected Work in a Git project

When protected Work is available in your [environment](reference.md#protected-git-environments), ask your agent to start a new protected Work. Before you approve the plan, check which file operations are available in your setup, then review the files and checks in the plan. If an approved file needs a new parent folder, the plan shows the file and the folders it requires.

On Windows, prepare the dedicated protected Work sign-in for your tool before planning. The Work preview does not check sign-in. For each tool, pseudonym and other protected Works share a sign-in within one installation. Skip this step if that sign-in is current. Otherwise run the command from this preview in PowerShell in the connected folder, including `--pseudonym` when shown. Sign in yourself and confirm success before starting. If a sign-in failure closes the Work, you will need a new plan and approval.

Approve the plan, then start the Work. Colvia launches the verified CLI in a protected session. The agent edits the approved files in a separate folder, where the session limits direct writes to the approved scope. Colvia runs the approved checks on the inputs and the exact revision it submits. If resubmission is available in your setup, you can ask the agent to revise and resubmit within the same scope. Earlier revisions and their check results remain available. If you cannot resubmit or need to change the scope, keep the existing revision and ask for a new plan.

On Windows x64 and ARM64, an individual Claude Code protected Work uses the prepared Claude subscription. After you approve and start it, the agent edits the approved copy and runs the checks, then submits a review without a folder-trust prompt or a console exit. If it stops, check the Work to see whether a review was submitted and how to continue. Any earlier review remains available.

A Windows Codex review may show “Codex final decision unconfirmed.” Codex did not provide a verifiable final decision for that turn. Colvia verified its protection checks and sealed the changes for review. Inspect the changes before deciding whether to accept the review.

When you accept, Colvia applies the changes in the revision you reviewed. Unrelated files and existing Git staging stay in place. If someone has edited the same target, Colvia stops before overwriting it. If you need to check how other changes work together with yours, run that check after applying the submission. Applying approved files may create folders in the original project. If application stops, a folder already created can remain empty. Check the Work status before continuing.

### Network access and development tools

The default network mode limits permitted connections to the Work. If a test needs `localhost`, check the [supported environments](reference.md#protected-git-environments) for the connection types verified in your setup. If a test needs another service, approve the connection for the project only if your environment offers that option. The agent’s file writes still follow the approved file scope. A database or other connected service acts with its own permissions. Check what the service can access before approving the connection.

If a macOS test picks a free port automatically, check whether your setup supports that option. If your setup supports specific ports, use one if the test lets you set it and the project has approved the connection. A service on the same Mac can also respond on an allowed address and port.

Set up the tools and dependencies your project needs in your usual development environment. Where Prettier reuse is supported, the check uses the Prettier files named in the plan as read-only inputs. Check whether the protected session can use any other tools or dependencies you need. If the session cannot run a tool, check the path shown by the agent. Stop if a required tool or connection is unavailable. The agent will not switch to ordinary Work automatically. Before choosing a different mode, check which files will change and what protection it offers.
For a supported protected PowerShell npm check, install Node.js and npm in the standard Windows location. Colvia checks that local Node before the command and runs its own sealed check with the bundled Node.

<a id="protected-tool-preparation" name="protected-tool-preparation"></a>

### If a protected Work cannot start

After a Claude Code or Codex update, reopen the same Work. If the protected edit finished successfully, submit using the recorded run. If Colvia also updated, submission requires a verified previous recovery release, the original approved checker and matching check policies in both releases. If a review exists, open that revision. You do not need to roll back the CLI or rerun the edit.

For a new run or revision, Colvia verifies the signature and isolation within the approved installation scope. The version must meet the supported minimum and be at least as recent as the known approved and last used versions. On Windows, if Codex updated its search tool (rg), approve tool preparation to verify its origin, then retry the start in the same Work. Review a new plan before replacing a pinned executable or one whose selection method is missing from an older record. If closure or checker evidence cannot be verified, keep the editing copy and check the interruption in that Work.

- **First-time tool setup.** On Windows, Colvia checks your existing official CLI and runs the verified files from their installed location. For protected Work, use the official standalone Codex 0.172.0 or later, with the companion files shown in the preview. Some npm installations lack `codex-exec-server.exe`. Follow the official standalone installation link in the preview if a component is missing. Colvia verifies the installed package, including the tools it can launch, and checks startup protection before sending the Work. If `rg.exe` has no matching verification record, approve preparation to fetch its official ripgrep ZIP and compare the bytes. If verification fails, Colvia stops protected Work. Claude Code 2.1.333 or later also runs in place after publisher, architecture and startup verification. Colvia uses the MXC and internal-check Node from its verified installation. The preparation preview shows download, copy and space requirements. A usable installed CLI is neither copied nor downloaded again. The Work can still need disk space for its working copy.
- **Interrupted download or low disk space.** Open the preparation preview again. After restoring the connection or freeing the space shown, use the displayed preparation command. A verified private copy can be reused.
- **Dedicated sign-in.** When Colvia asks you to sign in, use the displayed command in your own terminal. Use the official personal subscription sign-in. The protected session uses its dedicated configuration.
- **A Work stopped.** Reopen the same Work by title or use the status command it showed. Check work-copy edits, original-project application and any review still available. If application stopped, the recovery preview shows each affected file. Use a recovery command only when the Work view offers it. On macOS, a system-tool verification message means the installed `sandbox-exec` must be checked for this combination.

If Colvia reports a Git attribute error, check the named attribute and the [line-ending requirements](reference.md#protected-git-environments). For a path error, check the connected project and [where Colvia is installed](reference.md#locations). If you requested protection or a pseudonymized copy, pause editing until setup is complete and preview the same protected request again. If Windows blocks installation, see [Windows security software](install.md#windows-install-security). If an update stops, see [update recovery](maintenance.md#update-recovery).

On Windows, blocking has not been verified for actions carried out through WMI, Windows Task Scheduler, or Windows Shell COM.

<a id="pseudonym-copy"></a>

<a id="work-with-a-pseudonym-copy"></a>

## Work with a pseudonymized copy

Choose the original in Colvia. Keep the file, its path and real names out of chat. Check what Colvia masked automatically. Assign aliases to names you want to restore later. Mask details that should stay hidden. [Review the copy and restore names in two documents](pseudonym-copy.md)

> Use a pseudonymized copy of the RFP to draft requirements.md.

| Format | What the copy contains |
| --- | --- |
| PPTX | Review slide text and locations. Check speaker notes and images in the original. |
| Text-layer PDF | Review readable text and tables with page locations. Check scans and image-only pages in the original. |
| DOCX | Review readable body text, tables and linked footnotes. Review tracked changes on your device and choose the version you intend to use. |
| XLSX | Review displayed values and saved formula results. Check hidden ranges in the original. If Colvia cannot read the layout, export the values you need as UTF-8 CSV. |
| MD, TXT, CSV | Choose UTF-8 files. Markdown appears as plain text, including link labels, destinations and comments. The preview does not open links or load remote images. For CSV, review the column headings and cells. |

The approved copy and each result can contain up to 512 KiB. Each edit request can contain up to 20 KiB, so use sections for longer edits. If a limit is reached, check the local notice or Work status and split the input or result as needed. Check the installed protected Work preview for your supported setup. See what happens to [mappings and restored files](records.md#pseudonym-retention) when you remove or reinstall Colvia.

The original, mapping, and restored file stay on your device. Select a separate approved copy for any material you want to share through the knowledge portal. [Removing only the app](maintenance.md#uninstall) keeps Work records and the mapping for reinstallation under the same account. Before [full removal](maintenance.md#remove-all), save the restored files you need outside Colvia’s managed folders. Version 0.7 has no dedicated mapping list or individual deletion control.

<a id="work-lifecycle" name="work-lifecycle"></a>

## Switch to another Work or take a break

Say “Leave A as it is and open B.” Opening B’s plan or submission leaves A in its current state. You can work on C and then return to A. If you still need an older launcher, stop before recording the first pause, resume, discard or replacement decision. After you record one, older launchers cannot open this project or later backups.

To mark where you want to return, say “Pause A. Next time I’ll check the sources for the table.” Confirm the Work and review the edits that will stay in the folder.

Ask to resume A. Active work returns to its approved scope. A submission awaiting review returns to the same review. Check changed paths and any files Colvia could not compare. When a Work pauses, Colvia checks up to 128 approved files in path order and marks the rest as unverified. Other Work can change files in the same folder. Resuming keeps the files as they are. If a submitted file has changed, review the changes before accepting a result.

To end A, ask to discard it and confirm the reason. Files, approvals, notes and submissions remain available. If the goal has changed, ask to replace A with B. Select an existing B or record a plan for a new B first. The decision records both the end of A and its successor. B keeps its own scope and approval.

The current list hides archived and discarded Work. Open the full list or look up a Work by ID to see it again. Restoring an archived Work returns it to the completed list.

<a id="progress-note" name="progress-note"></a>

## Step away before submitting

For protected Work, try “Leave a note to check the shipping fee tomorrow.” In the next chat, ask “Where did we leave off?” Check the note’s stage against the current record. Saving it does not pause execution. Only ordinary progress notes compare files. Handoff notes are unavailable for pseudonymous copies. Notes and links to protected Work enter backups. Leave out private details. Older versions without these record types cannot open the project or later backups. Back up before the first save if you may need to roll back.

| Goal | Ordinary Work | Protected Work |
| --- | --- | --- |
| Choose what comes next, link a candidate or commit after acceptance | Supported. A Git commit needs separate approval | Supported. A Git commit needs separate approval |
| Add files during editing | Check eligibility and approve the added scope | Keep the original scope and approve a new plan for the change |
| Revise a submission | Request changes and resubmit | Check whether the review supports same-scope revision. Otherwise approve a new plan |
| Pause, archive, discard or separate a colleague’s edits | Available at eligible stages | Resume from history and notes. Resolve original file conflicts before applying changes |
| Parallel workers and grouped acceptance | Available under supported conditions | Review and accept each submission separately |

On an active ordinary Work, say “Save our progress for tomorrow.” The agent records what it did, what it checked, what remains and what to do next. If you just say “Let's wrap up,” it asks whether to save. Saving leaves the Work active.

In a new chat, say “Pick up where we left off.” The agent reads the note and approved scope, then compares the files with their state when the note was saved. If the note says to check a source and the report has since changed, inspect the report first. Unavailable comparisons are shown separately. Checks mentioned in a note do not count as a submission's check report. If you requested changes to a submission, resume from that request. A Work that returns to the same approved plan can use its earlier note. After a file addition, the note still compares the paths it observed. Newly approved files have no comparison until you save another note.

Once the first note is saved, this project's records and subsequent backups require a version that supports notes. If you might return to v0.2.0, keep a separate [backup](records.md#backup) before saving that first note.

<a id="project-status" name="project-status"></a>

<a id="what-needs-my-attention-today"></a>

## What needs my attention?

Ask “What needs my attention?” in a connected folder. For one Work you get its title and next action on one line. When several are shown, the ones awaiting your review appear first among those checked. You can see what needs your review, where a reviewer requested changes, where a progress note left off, and why a Work is paused. You can start without entering priorities or dependencies.

Try “Show me revision 2 of the proposal.” If the overview you just saw showed a submission awaiting review, this opens that version. If it showed a change request, you can see the version the reviewer read and what they asked the agent to change. Ask “Has a new revision arrived?” to check again. If titles match, use the file name to tell them apart.

A partial overview suggests what to look at among the records checked. Ask “Show the next page” to see just that page. Ask “What needs my review across the whole project?” to include the remaining pages. To see ideas for future Work, ask “Show the candidates by priority too.” Candidate ranks appear separately. Giving a candidate a high rank does not approve or start it.

<a id="resume" name="resume"></a>

## Pick up in a new chat or with another agent

Ask “Show me open Work and accepted results together” to get both lists in one request.

### Check Work status in Codex on Mac

Ask “Summarize Work status for this project.” You get counts by status and accepted revision numbers. Titles and file contents stay out of chat. Partial counts cover only the records checked. Revision numbers alone do not identify the most recently accepted Work.

1. In a terminal at the root of a trusted project, run `./colvia project status-setup`. The preview leaves your settings unchanged.
2. To allow status lookup for this project, run the confirmation command shown. This choice is separate from portal access. Keep `.codex/config.toml` out of commits and shared files because it contains local installation paths.
3. Open a new Codex chat in this project and ask for a summary. Codex approval policies still apply. If verification fails, current status is unknown.

To turn it off, run `./colvia project status-setup --remove` and confirm with the command shown. Do this before disconnecting the project. If lookup stops after a restore, repeat setup. If you disconnected the project or moved the installation and the command cannot remove the entry, inspect `.codex/config.toml` and remove only the old `[mcp_servers.colvia_status]` section.

### Checking status from the command line

On Mac, Colvia stops when signature checks fail for both Git and a built-in system tool. On the first check of current Work or accepted results (`--json project status` alone or with just `--accepted` or `--resume`), the agent may ask to repeat the same status check once. Check the project and command before allowing just that invocation. Colvia checks the path, publisher and signature again. Stop if the app cannot limit approval to one run or the check fails again.

If a Windows app opens Git from a different path, or any other signature check fails, do not grant more access or register Git again. Check the installation path and publisher. On any system, if a write stopped, check what changed before considering another attempt.

To check just the saved revision numbers, ask “For Work ID report, look up the submitted and accepted revision numbers in the saved record.” Use the Work ID in the main folder of the connected Git project. This lookup leaves current Git and file state unchecked. Use the normal project check before opening or accepting a result.

In a new conversation, open the same project and ask, “Show me only what I need to review in the report I assigned earlier.” If the agent can access the project folder and Colvia records, it starts with the project overview. It can distinguish an ordinary or protected review, a requested revision, paused ordinary Work and an already accepted result. If only some records are available, the agent tells you what it could check.

For example, request edits to a report in the Codex app, then open the same project in the Claude Code CLI on the same device under the same user account. You can also start in a CLI and review the result in a desktop app.

> Compare the new report with my change request. Did the revision address it?

The new agent needs to read both the connected project and its Colvia records. If it asks for access to the records, check the folder location before granting access. [If you can’t open the records](install.md#access) If the app created a Git worktree, check that it belongs to the connected project. Colvia gives the agent the recorded plan, revision requests, submissions and decisions. Private chat messages and running sessions don’t move between tools automatically.

You can pick up a coding task the same way.

> Show me what changed since the file-upload update I accepted and what I need to review again. Did we test resuming an interrupted upload?

The agent can compare current files with the accepted submission and show which checks passed, failed, or could not be run. If a check was never recorded, the agent can tell you that.

<a id="resume-approved-work" name="resume-approved-work"></a>

### Example · Resume approved Works

**Approve both scopes up front.** Split CSV generation and a download button into two Works that change different files. Agree on the CSV columns and totals, and how the button receives the CSV. Approve each Work's files, checks, exclusions and stop conditions. If you plan to review and apply them as a group, agree on the check for the combined result and meet the [group's workspace and check requirements](#grouped-acceptance).

**Pick up both Works in a new chat.** Ask “Check the recorded approvals, follow the project README’s links to the team records, and check for later instructions. Continue each Work that can proceed and collect the results for review.” When the goal, files, checks and exclusions still apply, the agent can use the existing approvals. Agree on any new scope before work proceeds, and keep the checkpoints you agreed to.

**Find which Work a later hold applies to.** This example uses separate working folders and Works outside a group. If you approved only the CSV Work, the button waits for an approval decision. If the team puts the button on hold after both were approved, check which approved button file that decision applies to.

- **If the team record identifies the file,** hold only the Work whose scope includes it. For example, a decision about `ui/button-b.md` leaves any other same-title Work untouched.
- **If two Works have the same name and the target is unclear,** the agent can ask, “Which approved file does this hold apply to?” Both candidates stay untouched while you answer.

If the CSV scope and interface still apply and the CSV can be checked independently, ask the agent to continue it. If you ask what to do next, the agent reports the CSV’s next step and the decision still needed for the button.

Colvia can still show an unstarted Work as approved after a hold instruction in the team records. Make sure the next chat sees that instruction. The [pause and resume procedure](#work-lifecycle) applies to active work or to a submission awaiting review. Before starting the held button Work later, confirm that the hold has been lifted and that its scope still applies. Approve any change in scope before editing.

**Review the two submissions and the group check.** When both Works have submissions in the group, use `group check` on those versions and review the output with both exact submissions. For example, check that the button passes the expected CSV contents to the save handler. You decide whether to accept and apply the two results together. If a required check failed or could not run, leave that decision open. When only the CSV has a submission, review its individual checks. Wait for the button submission before running the combined check.

The example of continuing one Work under a later hold covers separate Works. If a hold affects a member of an existing group, keep joint acceptance open and follow the [group review and dissolution rules](#grouped-acceptance) before switching to individual decisions.

<a id="revise" name="revise"></a>

## Revise an earlier result

To revise an earlier result after working on something else, tell the agent what to change. The agent checks the recorded request, approved scope, and changes since the last submission. If the approval is still valid and the requested changes fit the scope, continue in the same Work. Colvia can attribute a file to the other Work that added and submitted it when its current contents match that Work’s retained submission. The agent reports the affected files for unattributed changes and outside-scope edits or deletions. Your draft is preserved; you decide whether to accept the result after review.

You can review and accept such a revision in the workspace where you made it. Applying it to a different workspace is outside the current scope.

<a id="managed-single-file" name="managed-single-file"></a>

<a id="edit-a-single-file-in-a-separate-folder"></a>

### Managed single-file Work

Use this option when a change depends on just two files, such as `quote.csv` and its format definition `schema.txt`. Ordinary Work remains available without converting the project. Read the project notice before you enable managed Work. After conversion, older launchers cannot open even existing Works in this project. Other projects keep their current settings.

1. Use the primary Git checkout. Name one existing tracked file to edit and one distinct tracked file it depends on, both directly under the project root. Each must be a plain, non-executable file of at most 4 MiB, with a lowercase `.txt` or `.csv` extension. Use a short ASCII filename such as the examples above. A linked worktree or a project with a root `.gitignore` or `.gitattributes` is outside this flow. Use ordinary Work if your project needs those settings.
2. Ask your agent to show the target, dependency and check. Once you approve, edit only the file in the folder that Colvia provides. Submit from the same Work and inspect the submitted content. Accept the exact submission you reviewed to apply it to the original project. Unrelated edits stay in place. If a declared input has changed, check the new state before approving another attempt.
3. On Windows, if the file is present after an interruption but the permission change has an unknown outcome, ask for the permission preview for that Work. Choosing to keep it keeps the current file and its permissions at the time you choose, and ends the Work without accepting anything. Choosing again gives the same result. Automatic restoration of the original permissions in this case is unsupported. If the file is missing, follow the separate recovery prompt when offered. An external deletion can leave the path empty and the Work pending.

<a id="scope-change" name="scope-change"></a>

### When files outside the approved scope are needed

Before editing, tell the agent “Show me what it would take to update the table and add an appendix to this proposal.” Before the first submission, or once you have asked for changes to a submission in the same ordinary Work, the agent shows the files to edit or create, the reason and any extra checks. Approve that proposal to add both files. The original approval, edits and progress note stay with the Work. Review and accept the proposal and appendix in one submission.

An existing file must still match the original observation. Colvia saves its original contents on approval, including in subsequent backups. A new file must have an exact unused path in an existing folder, both at preview and when the approval is recorded. If it was already created, approval cannot be backdated. Use the primary work folder for this operation. If the path is occupied, protected, ignored or ambiguous, review the indicated path before continuing. Use a follow-up Work for a different goal.

For example, if you sent back revision 1 to ask for sources, ask to see the scope change before editing the source table. Check the revision number, your request and the proposed files. Accepting the scope change lets the agent submit revision 2 with the table. You can still open revision 1 with its original scope and wording.

If another Work submits changes to an added path, or Colvia cannot compare the relevant records, submission stops. Keep both drafts and review the affected path. If the changes cannot be separated, pause or explicitly discard this Work and continue in a new Work. A scope approval does not lock the file. If this Work submits first and another separately approved Work submits the same file later, both submissions remain available for review. Colvia can compare recorded submissions but cannot identify who made an unrecorded edit.

After you approve an addition during revision for the first time, opening these records or restoring a new backup requires a version that supports additions during revision. Additions before the first submission also require a version that supports those additions. If you need to return to an earlier version, keep a [backup](records.md#backup) before approval.

<a id="follow-up" name="follow-up"></a>

## Find a recorded next step

Ask “What did we decide to do after the meeting report?” The agent finds the Work in `project status` or under accepted results. For either ordinary or protected Work, `followup WORK_ID` shows the recorded choice. If it is missing, check the history, plan or handoff. `dependency show WORK_ID` shows which results it waits for and which Works depend on it. `candidate list` shows saved ideas and any Work already linked to them. These commands only read.

For both modes, the record distinguishes a choice you have never made, a decision to leave no follow-up, and a decision deferred until later. A selected candidate or Work appears with its name and status. If a plan or candidate has changed, the display tells you the choice was about the earlier record. Check that follow-up Work's own approval before starting it. Reuse a recorded approval that still covers the scope.

### Try it · Pick up a meeting report in a new chat

If you’ve submitted a meeting report in the same connected project, open a new chat and ask:

> Find the meeting report Work and show me its latest submission status and any recorded follow-up decision. Just look it up.

If the record says “No follow-up,” you recorded a decision to leave it without a follow-up. If there’s no recorded choice or you deferred the decision, the next step is still open. If you see a candidate or a Work, check whether the work you would continue already has an approved scope.

<a id="decision-history" name="decision-history"></a>

## Find out why you asked for a change

Ask “Why did we remove the market-size figure from the proposal?” In the same Work you can find the version you reviewed, what the revision request said, and whether you accepted a later version. Ask to see that earlier version if you need to check the wording in the file.

If the request said “Remove the figure because the source is unreliable,” the reason is in that record. If it said only “Remove the figure,” the request is recorded and the reason may be missing. A suggestion in a progress note is shown as a note. If you explain your reason today, the agent can distinguish that later explanation in the conversation. You can keep approving work or asking for changes without supplying a reason.

The [decision history command](reference.md#decision-history-command) shows the newest entries first. If one entry cannot be opened, you can still see earlier decisions that can be read. If the chain of records breaks, the history shows where the lookup stopped.

<a id="work-dependencies" name="work-dependencies"></a>

## See which result another Work needs

A candidate’s priority says what you would like to tackle first. Recording “Let’s write instructions next” after accepting a result preserves a follow-up decision. A dependency identifies the result another Work is waiting for.

Tell your agent, “Wait for me to accept the installation guide before inviting colleagues.” If both tasks already have a Work, the project overview will show why the invitations are waiting. Open the guide’s Work to see who needs its result. You can ask “Why are the invitations waiting?” or “Show all the results we need.” A priority, a suggested next task or two tasks mentioned together leaves this list unchanged.

You can name several prerequisites. For each one, look for the accepted revision, a pending review or revision request, or a paused Work. Archiving an accepted result keeps it available. Reopening the result puts the prerequisite back on the waiting list. If the Work was discarded or replaced, choose whether to remove or replace that prerequisite. If Colvia cannot check a record, it shows that the result is unknown. A short overview can show just the first few relationships.

To change a relationship, say “The invitation no longer needs the guide” or “Have the invitation wait for the checklist instead of the guide.” You can ask who recorded the change and what was requested. The link explains the wait. It neither blocks starting a Work nor grants permission to start it. Each Work keeps its own approvals, submissions and acceptance. A parent Work’s existing child submission requirements still apply. If a child changes after the parent result was accepted, you can see the accepted revision and the need to recheck the child. When selecting new children, a duplicate or circular prerequisite must be resolved first.

Preparing a trial with a colleague? Ask which revision of the instructions was accepted and what the invitation is waiting for. For a release, ask whether the notes need review and which results publication depends on. The summary draws on the work and relationships you recorded. Check for tasks you have not recorded before calling the entire trial or release ready.

The first time you save a dependency in a project, older versions without this feature can no longer open the project or its later backups. Removing all relationships keeps that format. If you need the earlier state, keep a [backup](records.md#backup) before you agree to the first change.

<a id="candidate-priority" name="candidate-priority"></a>

## Set or check a candidate’s priority

Say “Set the colleague trial candidate to high.” Choose high, normal or low, or ask to clear the priority. An unset priority is distinct from low. Asking to see a candidate only reads its record.

Ask “Why did we change the trial’s priority?” to see when it changed, the old and new levels, the request and any reason you gave. Changes requested in chat are recorded as a user request reported by the agent. Changing a rank leaves the linked Work’s approvals and state intact.

Once you save the first priority in this project, older versions without priority support cannot open the project or subsequent backups. Clearing every priority does not restore compatibility. The agent explains this and waits for your agreement before saving the first change. If you still need to work in the older version, stop before saving. To keep the option of returning to the pre-change state, make a [backup](records.md#backup) first.

<a id="child-works" name="child-works"></a>

## Child Works and results from isolated folders

### Give two agents separate tasks

In a Git project, if the two tasks change different files, tell the first agent who should do each one.

> **You**　“Fix the login bug here. I’d like Claude Code to update the installation guide at the same time.”

The first agent takes the login bug in the current folder. Following the project’s rules, it prepares or reuses a separate folder for the installation guide. Once it verifies that the folder is registered with the same repository and can be used with the same Colvia project, it gives you both of these in one message.

- **Folder to open** — the actual path to the installation guide’s working folder
- **First request to paste** — “Update the installation guide in this folder to match the current install steps. Use Colvia and first propose which files to change and how you’ll check them.”

Open that folder yourself in Claude Code and paste the request into a new chat. Approve the proposed scope in each chat and review each submission. If the first agent can’t prepare the second folder, it explains why. You can finish one task before starting the other.

<a id="grouped-acceptance" name="grouped-acceptance"></a>

### Accept and apply 2–8 submissions together

When you have two or three independent tasks, you can choose to keep their plans and final review together, including when you run the Works in parallel. For example: “Split the CSV server and download button between two agents. Let me review the results and their integration checks, then accept and apply them together.” Grouped acceptance of 2–8 submissions is available on macOS and Windows 11 (x64 or ARM64). If your tools cannot start both workers, run [individual Works](#start).

Run group commands in the connected destination folder using its launcher. Before planning, compare the destination and each working folder. Even at the same Git commit, the connection may have changed `AGENTS.md` or `CLAUDE.md`, or added a device-specific launcher. [Check launchers and guides](git.md#group-launcher). If different starting states prevent grouping, preserve local edits, resolve the differences and plan again.

Use a separate registered working folder per Work and a separate destination in the same Git repository. At the start, the observed file paths and contents, file modes where supported, and Git observation settings must match across the folders. The tasks must change different regular files. Nested groups and overlapping changes need a different plan.

1. Just before switching this project to grouped acceptance for 2–8 submissions, make and verify a new [record backup](records.md#backup) and keep working files separately. You need a fresh backup even if you used two-member groups before. Older versions, including those that support only two-member groups, cannot open the project or later backups after the switch. Until then, you can continue existing two-member records in their original format. A record backup alone does not restore working files. Then review all file scopes and exclusions, the destination and the commands that will check the combined result before approving the plans together.
2. On macOS, the coordinator in Claude Code CLI or Codex CLI starts restricted workers in the approved Work folders and collects their results. Prepare account sign-in, required tool permissions and first-use folder trust first. The coordinator runs up to two workers at a time and starts further work after collecting an earlier result. Workers edit only their assigned files, and the coordinator confirms successful completion before recording submissions and checks.

   Keep your team rules when running parallel Codex tasks on Windows. If a Work folder’s `AGENTS.md` includes team rules, Colvia uses the Codex login for protected Work. The worker receives the approved task and file paths. It cannot read the project’s instruction file.

   On Windows 11, open a project on a local NTFS drive with a standard account. Use tools that match your PC’s architecture (x64 or ARM64). For two Claude workers or one Claude and one Codex worker, check the two Work names, providers and assigned files in Claude Code CLI, then allow the Bash request once. For two Codex workers, ask Codex to prepare the group, open PowerShell in the destination project and run `.\colvia.cmd parallel`. Select the group and enter the displayed `START-…` code to approve both scopes. Later, enter the separate `APPLY-…` code only after reviewing both submissions and the file check results. You can leave either decision open by pressing Enter without a code.

   On Windows, parallel Codex workers use your verified official standalone installation of Codex 0.172.0 or later. Colvia runs the installed files in place. Claude workers use verified Claude Code 2.1.333 or later from its existing location. Sign in with your personal Claude subscription or ChatGPT account, as appropriate. If the worker’s installed CLI does not qualify, use the [separate-folder workflow](#child-works).
3. Review every exact submitted version and its changes alongside the required integration check results. Colvia runs checks on a separate copy of the combined files and protects the original folder. On Windows, use a file-based check, such as comparing the generated CSV with the expected contents. Windows grouped checks do not support browser execution. On macOS, approved checks can read files your account can read and use local loopback connections. Ordinary writes outside the test copy are blocked. Use trusted check commands, since these checks are scoped to ordinary file effects and do not contain untrusted code or operating-system services. Ignored, non-regular and opaque entries are not copied. Agree on the runtime and environment before approval, and keep secrets out of check output because it is retained in records and backups.
4. Decide once whether to accept all results and apply them to the original folder. Colvia verifies the applied files before recording every acceptance together. Failed or unavailable required checks block this step. Commit and push remain separate decisions.

The project overview shows one group; open it to inspect every member. If a result needs changes, request a revision of that member and have the agent rebuild and recheck the combined candidate. Changed submissions or check evidence require a fresh review. Before any file is applied, or after an all-pre cancellation, you can explicitly dissolve the group and return to individual decisions. Dissolution releases the group from records even if a workspace connection changed; it does not repair the project connection. Changing the agreed file scopes requires a new plan; the group does not silently expand them. After grouped acceptance, further changes use a new ordinary Work or a new group name. Completed group members cannot be reopened.

<a id="group-recovery"></a>

#### If applying a group stops halfway

If you added notes to the destination or changed only display preferences, leave those files in place. When Colvia can verify the change, it reruns the checks on a copy combining the latest data with the same submissions. Before application starts, review the new results and confirm again. You can keep the existing submissions. The check copy excludes Git-ignored files and link targets. Verify any checks that depend on those inputs separately.

If application has started, ask “Check what was applied and resume the same request.” In the Windows parallel console, review the file states and enter the displayed `RESUME-…` code. Colvia reruns any necessary checks and continues the remaining steps. It stops if a target, a saved original, an execution setting or the Git baseline changed, or if earlier records cannot establish safety.

Colvia removes a temporary check copy only after it confirms that the check process has ended and the copy is unchanged. On Mac, a check that starts another process can leave a copy even when it succeeds. If Colvia reports that it kept a copy, check the result first. A child process may still be using the copy, so leave it in place. Automatic cleanup excludes applied files and the originals saved for recovery.

> Before writing any files again, check which changes were applied and whether acceptance finished.

For [grouped acceptance in a Git repository with separate worktrees](#grouped-acceptance), keep the preparation files. Some files may have changed even though acceptance has yet to finish. Ask the agent to compare the original files, approved submissions, current files and completion record.

| What you find | What to do next |
| --- | --- |
| Preparation stopped before approval was recorded | Preserve the earlier preparation and review a fresh attempt. |
| All files still match their original state | Choose whether to continue the same request or cancel. Cancellation requires every file to be in its original state. |
| Some files match the submission and the rest are unchanged | Keep those changes and resume the same request for the remaining steps. |
| All files match the submissions but the completion response is missing | Resume the same request. If completion was recorded, you get the existing result. |
| A destination or staging file changed unexpectedly, or its state is unknown | Preserve the changes. Resolve the discrepancy or access problem before proceeding. Do not overwrite files. |

Releasing the reservation and keeping the current state won’t restore earlier files. Only you can accept a group. You cannot delegate that decision.

The review lists every member’s title, retained source folder, revision and changed files. Log previews identify any truncation. For large or binary contents, use a suitable viewer only after the file matches the retained submission’s bytes and mode; if you cannot inspect that exact result, resolve the gap before acceptance.

The number of Works accepted together is separate from the number of concurrent workers. Eight is the current joint-acceptance limit, not an optimal task size or concurrency recommendation. If you need nine or more members, or exceed the record metadata limit, the agent proposes a meaningful plan with at most eight members. Approve the changed scope before it runs. Accepting several groups separately gives up whole-set atomic acceptance, so agree on that decision boundary first.

Keep the coordinating session open until its workers have been collected. If the coordinator process exits during execution and a successful result cannot be established, submission stays blocked. A new session can recover confirmed completed results; it must not automatically relaunch an unknown run. If submission finished but its response was lost, it checks and reuses that same submission and revision. For unknown or blocked work, the agent first shows the last confirmed state and current file changes. You decide whether to prepare a fresh attempt under the same approved scope after confirming no writer remains, or dissolve before application and approve a new plan.

### Review and apply individual submissions

If you split a larger goal into direct child Works in the same folder, review and accept each submission. For an isolated folder (a registered Git worktree of the same repository), check the exact submission and destination.

- If the submission is still under review, use the preview to approve both applying and accepting it. Colvia records acceptance after applying the files and checking the destination.
- If you already accepted the submission, approve the application alone.

Check the destination before applying. Colvia blocks the application if any other Work in that folder is approved, in progress, or under review. Apply one submission at a time, then review the combined result and checks before accepting the parent Work separately.

If applying an approved submission is interrupted, check whether Colvia recorded its preparation. When that record is available, resume the application with the approved submission. The destination connection and common Git directory must remain valid. If you can’t verify the preparation record or the destination connection, pause and ask for help diagnosing the issue.

To delegate applying and accepting a specific isolated Work, check the source, destination, file scope, named delegate, and a valid grant. The grant applies to the specified isolated Work. You decide whether to accept other Work and the final parent result.

If a missing worktree blocks a command, [check its Git registration](git.md#git-worktree-registration) before continuing. For ordinary Work acceptance, Colvia still checks the current files in that Work’s own folder.

<a id="limits" name="limits"></a>

<a id="what-to-know-in-the-first-preview"></a>

## What to know in the current Preview

- Use separate working folders for independent edits. If both agents need to change the same file, or an interrupted operation has an unknown outcome, pause and check the current state before continuing.
- Start ordinary Work in your usual Codex or Claude Code session. Use the [protected Work preview](#protected-git-work) to see whether Colvia can start a verified CLI for a protected session.
- Messages and materials you share with an agent follow the AI service’s data handling settings.

---

Next · [Working with Git](git.md) · [Records, backups, and moving folders](records.md)
