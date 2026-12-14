<a id="english"></a>
<a id="한국어"></a>

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-hero-dark.svg">
    <img src="assets/brand/logo-hero-light.svg" width="320" alt="Colvia — Human-led AI work">
  </picture>

**Colvia is a local workflow tool for working with AI agents.**

[한국어](README.ko.md) · English

[Install and connect a project](manual/en/install.md) · [Follow along](manual/en/tutorial.md) · [User guide](manual/en/README.md) · [Colvia at a glance](manual/en/overview.md) · [Supported environments](manual/en/reference.md#environments) · [Release notes and downloads](https://github.com/colvia/downloads/releases)

**[↓ Official installation page](https://colvia.github.io/downloads/#en)**

</div>

Approve the scope proposed by Codex or Claude Code, then review the result and decide whether to accept it. Colvia keeps approvals and submissions on your device. Open the same project to pick up the work in a new chat or with another agent.

When you submit work for review, Colvia checks file changes against the scope you approved. If an out-of-scope change blocks submission, your files stay in place so you can see what changed.

You don’t need to know how to code to get started. Once Colvia is installed, you can ask in your usual chat to connect a folder and start a task. For software projects, you can connect your existing Git repository. The agent reads its README and agent instructions, such as `AGENTS.md` or `CLAUDE.md`.

> [!NOTE]
> Colvia combines *col*, a pass between mountain peaks, and *via*, Latin for a path. The name reflects how the purpose and decisions behind your work carry into what you do next.

## Who decides what happens to a task?

<p align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/workflow-en-dark.png"><img src="manual/assets/gallery/workflow-en-light.png" width="760" alt="You approve the scope and review the submission. Colvia stops submission if it finds changes outside the approved scope. It keeps the approved scope, the submission and your decision."></picture>
</p>

A Work is a task you give an agent within a defined scope and review when it’s done. Colvia keeps the plan, approvals, submissions and review decisions together. The first submission is revision 1. Each resubmission gets the next number. To start a Work, tell the agent in your current chat what you want done. Review its plan and decide what it can change. When the result is ready, read the check results and the submission, then decide whether to accept it. Ask the agent for changes if anything needs fixing.

## Install and start your first task

We recommend at least 1 GB of free disk space before you install or update Colvia. Downloading and unpacking the installer files requires temporary space.

First, sign in to the Codex or Claude Code app or command-line tool (CLI) you use.

1. Sign in with the user account on this computer where you’ll use Colvia. On Windows, open regular PowerShell from the Start menu as a standard user. Copy and run the command for your platform from the [official installation page](https://colvia.github.io/downloads/#en). Colvia downloads and verifies the release files and sets up the components it needs to run. When setup completes, [check the installed version](manual/en/install.md#check-installed-version).
2. Start a new task in an empty folder, or connect a folder that already contains your files. You can use Colvia without Git. Open the folder in Codex or Claude Code and ask, “Connect this folder to Colvia.”

   To connect a Git repository, open the repository’s top-level folder. It usually has the repository’s name and contains a hidden `.git` entry. If you haven’t registered the Git executable Colvia will use, the agent will help you register it before showing the connection preview. [Review and approve the registration](manual/en/git.md#git-register), then ask for the connection preview.

   In the connection preview your agent shares in chat, check the folder, the files Colvia will add, and where it will keep the records. Approve the connection if those details look right. If the agent asks whether to use Git when you first connect, you can keep working without Git or start using it. If you start without Git, finish or discard every open Work before you [switch to Git and keep your records](manual/en/git.md#adopt-git).
3. After connecting the folder, use the same chat to describe what you want and how you’ll know it works. For example, you could say, “Please build a to-do app. I want to add tasks, mark them complete, and still see them when I reopen the app.” The agent proposes a plan for the files it will create or change and the checks it will use to confirm that the work is done. In an existing project, it also reads the README and agent instructions, such as `AGENTS.md` or `CLAUDE.md`. Approve the plan if its scope matches what you want done.
4. The agent builds the app and runs the planned checks. If a check reveals a problem, the agent can fix it within the scope you approved and rerun the same check. If it needs another file or a change to the check criteria, it stops, proposes the change, and waits for your approval. When it finishes checking, the agent submits the app for review with the check results. Colvia keeps the scope you approved and the submitted version. Review the submitted version and its check results, then decide whether to accept it or ask for changes. [Delegate and review](manual/en/work.md#review)

You can also assign a report, proposal, or meeting brief in a folder that doesn’t use Git. Review the submitted revision or compare it with the current files.

If you have Colvia 0.6.4, start the first update to 0.7.0 yourself. Once 0.7.0 is available, run the command from the official installation page in your terminal using the account that installed Colvia. After that update, Codex and Claude Code check for updates when you first use Colvia in a new session and ask for approval when a newer release is available.

[Git registration guide](manual/en/git.md#git-register) · [Updates and recovery](manual/en/maintenance.md#update) · [Disconnect a project](manual/en/maintenance.md#disconnect)

<p align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/overview-en-dark.png"><img src="manual/assets/gallery/overview-en-light.png" width="900" alt="Install in your account, then preview and approve each folder connection. For a new task, approve the scope, review the submission and accept it or request changes. Use project status to find and open work that needs review or revision."></picture><br>
<em>Install Colvia once in the account you use, then approve the connection for each folder. In a connected folder, start a new task or open a Work from project status.</em>
</p>

<a id="what-needs-my-attention-today"></a>

## What needs my attention?

Yesterday you asked your agent to add a source for the market estimate in a business proposal. Today, open a new chat in the same folder and ask “What needs my attention?” Your agent checks the project’s Works and puts the ones awaiting your review first among those it finds. You can ask without ranking the Works or keeping a separate list.

Here’s an example of how the agent might reply.

> One item is ready for your review, one needs a change from me, and one is waiting.
>
> **For your review · Business proposal, revision 2.** I added a source for the market estimate and submitted revision 2. Please check that the estimate is properly sourced.
>
> **For me to revise · Price quote.** There’s a request to add the currency next to each amount.
>
> **Waiting · Cover email.** This draft is waiting for the proposal to be accepted. Once you accept revision 2 of the proposal, I can start the email draft when you ask.

In the same chat, say “Show me revision 2 of the proposal.” Your agent opens the revision you just saw in the list. [Open a Work from project status](manual/en/work.md#project-status) · [See what a task depends on](manual/en/work.md#work-dependencies)

## What you can do with Colvia

### Core

- **Ordinary Work.** Work in your usual agent. Colvia compares the files covered by the submission check with the scope you approved.
- **Protected Work.** In a supported environment, Colvia starts a verified CLI in a protected session and limits its direct writes to the approved files. [Protected Work support](manual/en/reference.md#protected-git-environments)
- **Pseudonym copy.** Review the masking locally before the agent receives a copy. To see the restored result and the separately submitted review, check the Work’s status. [Use a pseudonym copy](manual/en/pseudonym-copy.md)
- **Git credential check.** When you prepare a commit through Colvia, it checks the selected changes for protected files and known credential patterns. [Git credential check](manual/en/git.md#git-credential-check)

#### What stays on your device in a pseudonym-copy Work

![Colvia prepares the approved copy. The agent edits it, and you open the V4 review before restoring a selected version on your device.](manual/assets/gallery/pseudonym-flow.en.png)

“Use a pseudonym copy of the proposal request to list the requirements.” Choose the original in Colvia’s window and keep it out of chat. Check for missed details such as company names and internal addresses before approving the copy. Review each revision (V4) and choose which one to restore on your device. Restoration reverses registered pseudonyms and leaves masked values hidden. The original, mapping and restored document stay on your device. [Try a pseudonym copy](manual/en/pseudonym-copy.md)

On Mac, Claude Code’s CLI permissions limit the agent’s file reads to the approved scope. Colvia runs the sealed checker in the macOS sandbox before submission.

<table>
<tr>
<td width="33%" valign="top" align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/switch-en-dark.png"><img src="manual/assets/gallery/switch-en-light.png" width="100%" alt="Pick up the same records with another agent."></picture><br>
<strong><a href="manual/en/work.md#follow-up">Resume in a new chat</a></strong><br>
Pick up the same records with another agent.
</td>
<td width="33%" valign="top" align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/drift-en-dark.png"><img src="manual/assets/gallery/drift-en-light.png" width="100%" alt="Compare the current files with the submission you accepted."></picture><br>
<strong><a href="manual/en/work.md#review">Compare with the accepted version</a></strong><br>
Compare the current files with the submission you accepted.
</td>
<td width="33%" valign="top" align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/credential-en-dark.png"><img src="manual/assets/gallery/credential-en-light.png" width="100%" alt="Colvia checks proposed commits for protected file additions or edits and known key patterns."></picture><br>
<strong><a href="manual/en/git.md#git-credential-check">Check credentials before committing</a></strong><br>
Colvia checks proposed commits for protected file additions or edits and known key patterns.
</td>
</tr>
<tr>
<td width="33%" valign="top" align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/status-en-dark.png"><img src="manual/assets/gallery/status-en-light.png" width="100%" alt="See a proposal for you to review, a price quote for the agent to revise, and an email draft waiting for the proposal."></picture><br>
<strong><a href="manual/en/work.md#project-status">See what needs attention</a></strong><br>
See a proposal for you to review, a price quote for the agent to revise, and an email draft waiting for the proposal.
</td>
<td width="33%" valign="top" align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/split-en-dark.png"><img src="manual/assets/gallery/split-en-light.png" width="100%" alt="Review the parts, then accept the combined result separately."></picture><br>
<strong><a href="manual/en/work.md#child-works">Review a large task as child Works</a></strong><br>
Review the parts, then accept the combined result separately.
</td>
<td width="33%" valign="top" align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/notify-en-dark.png"><img src="manual/assets/gallery/notify-en-light.png" width="100%" alt="Enable notifications to open the task awaiting review."></picture><br>
<a id="open-a-result-from-a-notification"></a><strong><a href="manual/en/maintenance.md#notifications">Open a result from a notification</a></strong><br>
Enable notifications to open the task awaiting review.
</td>
</tr>
</table>

### Review and apply changes in large Git projects on Windows

Before finalizing a submission, ordinary Work checks the project folder for changes outside the approved scope. On Windows, checking files and paths took much longer as the repository grew. In a test that changed one source file in a Git repository with 100,000 tracked files, planning through acceptance took about 5 minutes 36 seconds on macOS ARM64 with 0.6.3 and about 1 hour 45 minutes on Windows x64 with 0.6.4.

Version 0.7.0 adds Git-based protected Work on Windows. The agent edits approved files in a separate working folder, and Colvia applies only the changes you review and accept to the original repository. In a Windows x64 test with Claude Code editing one source file in a repository of the same size, planning, approval, execution, acceptance, and verification of the applied changes took about 5 minutes in total. Repository setup was timed separately. [Work modes and supported environments](https://github.com/kyungseo/colvia/blob/main/manual/en/reference.md#protected-git-environments)

## Assign work and review the result

Here’s what you can ask when you have a file of customer inquiries.

> Summarize the types of customer inquiries and the complaints that come up most often in a report for our meeting. I’ll decide which improvements to prioritize.

1. **Approve the scope.** The agent proposes source material, files to create or change, and checks for the result. Colvia records which plan you approved. As soon as you save a plan, Colvia keeps the existing contents of the files in the plan and includes them in backups, even before you approve the plan. List only the files the work needs.
2. **Review the submission and checks.** The agent submits the report and tells you which checks passed, failed, or could not be run. When the agent submits a result for review, Colvia compares the file changes with the scope you approved. It blocks the submission if it finds a change outside that scope. If Colvia blocks a submission, the changes already made stay in the work folder. Check those changes and resolve the issue before submitting again.
3. **Accept the result or ask for changes.** Colvia records which submission you accepted. If the approval is still valid and the requested changes fit the approved scope, continue in the same Work.
4. **Record the next step when it helps.** For example, record a decision to draft sample replies for common inquiries. You can find that decision with the report in a new chat.

Before the first submission, you can [approve extra files in the same Work](manual/en/work.md#scope-change) when they serve the same goal. For example, approve editing a table and creating an appendix together, then review one submission. You can also approve extra files after a reviewer requests changes.

You can ask short questions and look up files within the access already granted.

Try “Update the list-work example in the README to use the current command.” If there’s one clear correction you can verify right away, the agent can make it within your project rules and granted access. Use a Work if the change needs separate review, a retained result or a handoff. For a change to an existing result, continue in the same Work within its approved scope. [Small corrections and follow-up edits](manual/en/work.md#without-work)

To change one existing text or CSV file in a supported Git project, you can edit a separate copy and review it before applying it. [Choose a managed single-file Work](manual/en/work.md#managed-single-file).

### Pick up a coding task

> “Show me what changed since the file-upload update I accepted and what I need to review again. Did we test resuming an interrupted upload?”

The agent can compare current files with the accepted submission and show which checks passed, failed, or could not be run. If a check was never recorded, the agent can tell you that.

<a id="pick-up-in-a-new-chat"></a>

If a Work stops, reopen it to see the last confirmed file state, available review versions, and what to do next. An ordinary Work can leave edits in the project folder. A protected Work shows edits in the work copy separately from changes applied to the project. A pseudonym-copy Work also shows whether the local restoration was saved and whether a review was created. [Submit, review, and resume Work](manual/en/work.md)

## Keeping track as work adds up

Stepping away before the first submission? Ask the agent to save your progress. In a new chat in the same folder, say “Pick up where we left off” to see the latest note and which files have changed since. [Using progress notes](manual/en/work.md#progress-note)

If something urgent comes up, pause the current Work and switch to another. When you return, you can resume where you left off. [Switch Work, pause and resume](manual/en/work.md#work-lifecycle)

Open the same project and ask, “What do I need to review in the report I assigned earlier?” When the agent can access the project folder and Colvia records, it can find the approved scope, the last submission, differences from the current files, and any recorded next step.

Hit your Codex usage limit in the middle of an urgent task? Open the same Colvia project folder in Claude Code and say, “Let’s pick up where we left off.” If Claude Code can read the project folder and Colvia records and the existing approval is still valid, it can continue the same Work within the approved scope without a separate handoff document. [Pick up in a new chat or with another agent](manual/en/work.md#resume)

### Why did we ask for that change?

Ask “Why did we remove the market estimate from the proposal?” You can find the version the reviewer read, the change they requested, and the version they later accepted. If they recorded a reason, you can read it too. A request to remove the figure on its own only tells you what they wanted changed. [Review the decision history](manual/en/work.md#decision-history)

### Find the records behind a Work

“Why did we cut the retry limit from five to three?” Search your project’s Work records and accepted revisions even if you haven’t written separate documents. Look for reasons recorded in the plan or change request. If a reason exists only in chat, ask the agent to record it in the Work. Include documents in your search to compare a proposal with what you accepted.

**You can search the portal and read source documents and accepted revisions without using AI tokens.** Searches run on your device. If you ask an agent to open the portal or analyze material, that chat uses tokens.

[Try the two-document walkthrough](manual/en/knowledge-portal.md) to choose a folder and add a decision. With the chat tool configured, you can start from your conversation. To open the portal directly, run `./colvia knowledge open` on macOS or `.\colvia.cmd knowledge open` in Windows PowerShell from the connected folder.

[Follow a decision through to the next Work in screenshots](manual/en/portal-tour.md)

Ask “Open this project’s knowledge portal” and search for “payment retries.” Use `Select sentence` on the passages you need from the proposal and accepted revision. Choose `Review text to copy` at the bottom, then `Copy with sources`. Paste it into your chosen chat and ask “Compare the five-attempt proposal with the accepted three-attempt limit.” Colvia checks the sources again when you copy. Closing the portal or changing the search scope cannot recall text already copied or shared in chat.

![A payment retry search opens the decision and accepted revision 2, then previews and copies two sentences with their sources.](manual/assets/gallery/portal-copy-sentences-en.gif)

Public synthetic project. The GIF is edited from captures of the English portal in Chrome on macOS, from search to copying the selected sentences.

<details>
<summary>Windows terminal view from the early sample project</summary>

![Windows terminal output showing a source and its linked accepted Work version](manual/assets/gallery/portal-synthetic-cli.png)

</details>

### What should I tackle next?

Save things you might do later as candidates. Set priorities for the work you’d like to tackle first. After accepting a result, choose what to work on next. If a task depends on another result, link the two Works so the task waits until that result is accepted.

| What to decide | Example question | Example instruction |
| --- | --- | --- |
| Candidate priority | What would I like to tackle first? | Give the colleague trial high priority. |
| Next step after acceptance | What did we decide to do next? | Draft an invitation. |
| A result another task needs | What is the email waiting for? | Link the cover email to acceptance of the proposal. |

You decide when to start the work. If the reviewer reopens the accepted proposal for changes, the email goes back to waiting for acceptance. [Work dependencies](manual/en/work.md#work-dependencies) · [Candidate priority](manual/en/work.md#candidate-priority)

## Break larger tasks into smaller pieces

**Choose whether the work needs to run at the same time.** For one Work, your current chat is enough. Within the approved scope, your agent can edit, run checks and revise the result. If you have several Works to do in order, ask the same agent to take them one at a time, using the approved scope for each.

```mermaid
flowchart LR
    A{"Run in<br/>parallel?"}
    A -->|"Current chat"| B["Approve scope<br/>and run one<br/>Work at a time"]
    B --> C["Review the result<br/>Accept or request edits"]
    A -->|"Two independent Works"| D["You approve<br/>both scopes<br/>Coordinator<br/>starts workers<br/>in separate folders"]
    D --> E["Generate CSV"]
    D --> F["Add download button"]
    E --> G["Colvia runs<br/>integration checks<br/>You review both<br/>submissions and<br/>check results"]
    F --> G
    G -->|"Checks pass<br/>You accept"| H["Colvia applies<br/>both to the<br/>destination folder"]
```

To run two independent Works at once, ask “Run the CSV generation and download button in parallel.” Ask the agent in your current chat to propose two scopes with no overlapping files. Review and approve both scopes before the coordinator starts a worker in each separate working folder.

To follow the grouped example in the diagram, register a working folder for each Work in the same Git repository and prepare a separate destination folder. Start with matching files and Git settings.

**Choose when to check in.** With human in the loop (HITL), the agent waits for you at the stages you agree to. With human on the loop (HOTL), approve the file scope, checks and stop conditions up front, then let the agent continue within those limits until a stop condition or final review. You can choose either approach for one Work or for parallel Works. In a new chat, ask the agent to check later instructions and reuse the approval for each Work whose goal, files, checks and exclusions still apply. Approve a changed scope before that Work continues. Review the exact submissions and check results before deciding whether to accept and apply them. [Example: resume approved Works](manual/en/work.md#resume-approved-work)

On macOS, a coordinator in Claude Code CLI or Codex CLI starts workers from the same CLI in separate, restricted folders and collects their submissions. To start workers, you need to be signed in to the CLI. You may also be asked to approve tool use. In the workflow we verified, one coordinator runs **up to two worker sessions at a time**. The coordinator has a separate session and does not count toward the two workers. For three tasks, it starts two and starts the third after collecting one result.

On a physical Windows 11 x64 device, you can start two workers with one scope approval. For two Claude workers or one Claude and one Codex worker, review the assignments in Claude Code CLI and approve the one-time Bash request. For two Codex workers, ask Codex for the split and approve both scopes in the Colvia console. Each submission returns to its own Work for review with the file-based integration checks.

Claude Code CLI and Codex CLI run the workers. Colvia records their submissions, runs the integration checks, and applies the accepted results.

On macOS and Windows 11 x64, you can accept and apply 2–8 submissions together. On Windows 11 ARM64, you accept and apply submissions individually. Each Work contributes one submission to a group. Colvia records the approved plans and submissions and runs integration checks on a separate copy of the combined files. Review each exact submitted version and its changes, the destination, and the check results. When you accept all submissions, Colvia applies them to the original folder and then records the acceptance. A required check that fails or cannot run keeps acceptance on hold. Git commit and push remain separate decisions.

<p align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/parallel-en-dark.png"><img src="manual/assets/gallery/parallel-en-light.png" width="912" alt="macOS CLI workflow. Describe the goal and approve the proposed split. One coordinator runs up to two worker sessions at a time in separate folders. Review 2–8 submissions and the integration checks, then accept and apply them to the original folder in one decision."></picture>
</p>

This diagram shows the parallel macOS CLI path and a grouped review. For one Work, use the flow above with the agent in your current chat.

Before first using the 2–8-member format, keep a new verified record backup and preserve working files separately, even if you used two-member groups before. Older versions, including those supporting only two-member groups, cannot open the upgraded project or later backups. [Accept and apply 2–8 submissions together](manual/en/work.md#grouped-acceptance)

You can also accept and apply submissions from isolated folders one at a time, or split a large goal into child Works and review the parent result separately. [Existing individual workflow](manual/en/work.md#child-works)

<a id="git-backups-and-moving-folders"></a>

## Working with Git

### Put an accepted result into Git

Review the changes to commit and the current staging area, then approve the integration separately. Colvia preserves changes staged for other files. To protect your staged changes, Colvia stops if the staged content for a selected file matches neither the current commit nor the accepted result. [Put an accepted result into Git](manual/en/git.md#git-integration)

### Git keeps a file history. Why does Colvia keep records too?

Git records the changes you commit. Colvia records the changes you approved for the agent and which version you accepted or asked it to revise. If you accepted an edit yesterday and changed the file again today, you can compare the current file with the version you accepted, even if you didn’t commit it yesterday.

If you later commit that version, Git keeps the same file content too. Colvia stores your approvals and review decisions outside the project folder, so `git push` doesn’t share them. [Working with Git](manual/en/git.md#git-and-colvia-records)

<a id="check-for-credentials-before-a-git-commit--v020"></a>

### Check for credentials before a Git commit

When you prepare a commit through Colvia, it checks the changes on your device. If it recognizes a hardcoded API key or token, or finds a protected file such as `.env` among the additions or edits, it stops before writing Git objects for those changes. The message points to the location without displaying the value.

Supported images and fonts can be included when the filename extension matches the file signature. Colvia lists their paths and formats in the preview and skips credential checks inside those files. If you need to commit other binary files, such as PDFs or archives, review their contents yourself and commit them separately with Git.

If a key is hardcoded, change the code to read an environment variable. Leave protected files out of the proposed changes. After correcting a file, submit and accept the revision, then prepare the commit again. Once the check passes, review the candidate and approve the commit separately. [What Colvia checks and how to resolve a finding](manual/en/git.md#git-credential-check)

<a id="your-project-and-its-records"></a>

## Where are my records kept?

<p align="center">
<picture><source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/system-en-dark.png"><img src="manual/assets/gallery/system-en-light.png" width="760" alt="Your project folder contains current files and an optional Git repository. A Git push sends committed history to the remote. Each project’s approvals, submissions and decisions stay in a SQLite database in your local user data folder."></picture>
</p>

| Who | What they do |
| --- | --- |
| You | Describe the result you want, grant the access needed, and approve the scope your agent proposes. When the agent submits the result, review it and either accept it or ask for changes. |
| Codex and Claude Code | Read the project rules and propose which files to create or change and how to check the result. Once you approve the scope, do the work and submit it with the check results. |
| Colvia | Helps the agent find the project’s Work and keeps plans, approvals, submissions, and decisions on your device. |

Colvia keeps plans, approvals, submissions and decisions in the data folder for your user account on this computer. It puts the launcher, connection information, and guidance in the project folder. To see how the components and record storage fit together, read the [architecture guide](manual/en/architecture.md).

To stop using Colvia in a project, ask your agent, “Show me how Colvia would disconnect this folder.” [Disconnecting the project](manual/en/maintenance.md#disconnect) preserves your files and Work records. If you plan to reconnect and continue the work later, [back up the records](manual/en/records.md#backup) before disconnecting. To remove the installation and keep your records, ask your agent to show a removal preview or follow the [removal and reinstall instructions](manual/en/maintenance.md#uninstall).

In ordinary Work, the app or CLI’s permissions determine what the agent can read, write, or run. Colvia stops a submission if it finds a change outside the approved scope. In protected Work, the protected session limits the agent’s direct writes to approved files within the verified environment. Before recording ordinary Work acceptance, Colvia compares the current files in that Work’s folder with the submission you reviewed. If the files have changed, review the changes and submit again. Review check results and any Git integration separately.

Messages and materials you share with an agent follow the AI service’s data handling settings.

### Backups and moving folders

- **Back up and restore records.** Export Work records, approvals, submitted contents, and settings. Backups include the file contents Colvia kept before changes and at submission, so store them as you would your project data. Back up project files separately. When restoring Colvia records, check both the Work and its retained contents. [Back up and restore records](manual/en/records.md#backup)
- **Move a project folder.** After moving a folder within the same local volume, ask your agent, “I moved this project folder. Help me continue with its existing Colvia records.” Review the old and new paths in the preview. Once Colvia verifies it is the same folder, approve updating the connection. See the guide for verified environments and connection requirements. [Moving a folder and keeping its records](manual/en/records.md#move)

## Preview support

Colvia Preview supports **macOS on Apple Silicon and Windows 11 on x64 and ARM64**, with **the Codex and Claude Code CLI and desktop apps**. Depending on the app, CLI and permission mode, you may need to grant separate access to the project and Colvia record folders. See [supported environments](manual/en/reference.md#environments) for installation, update and access requirements.

Windows protected Work requires Windows 11 build 26300 or later. Check your OS build in Settings → System → About before choosing a download.

Automatic worker launch is available on macOS and physical Windows 11 x64 devices. See the [Work manual for CLI combinations, approvals, and grouped acceptance](manual/en/work.md#grouped-acceptance).

Check the [protected Work support table](manual/en/reference.md#protected-git-environments) for the features, tools and personal subscription sign-in required by your combination. Start ordinary Work in your usual Codex or Claude Code session. Linux and simultaneous team editing are outside the current support range.

<a id="what-we-want-to-improve"></a>

## Where Colvia is headed

You decide what to delegate and which results to accept. Just before finalizing a submission, Colvia checks the files directly and records the result you’ll review. We’re exploring ways to carry those decisions across chats and agents.

- **Less waiting on Windows.** We’re looking at ways to make Work faster to start and submit in large projects while keeping the direct file checks that happen just before a submission is finalized.
- **Fewer interruptions, with the same say in the outcome.** Debugging often reveals another file that needs a change. For that kind of work, and for small edits that are easy to verify, we’re looking for ways to reduce approval round trips while keeping scope approval and result acceptance in your hands.
- **Keep the way your project already works.** We want it to be easier to use your usual checks, documentation conventions and review process, and still find the scope you approved and the result you accepted in Colvia.
- **See the decisions behind one task on a single page.** You can already look up each Work’s decision history and the versions reviewed at the time. We aim to improve the view so you can follow the decisions in order on one screen and distinguish the decision statements recorded at the time from explanations added later.
- **From individual work to teams and organizations.** We want to start by showing how to work in a shared repository while keeping your approval and acceptance records on your device and committing just the work you want to share. We’re exploring how teams could review the results their members have accepted across projects, and how organizations could track who accepted which version and set approval permissions and retention periods. We’re also looking at ways to view approval and execution records from other tools alongside Colvia’s records.

We’re also exploring support for Linux and additional agents. See the [release notes](https://github.com/colvia/downloads/releases) for features that have shipped.

## Help improve Colvia

Did a step leave you guessing? Tell us [where you got stuck](https://github.com/kyungseo/colvia/issues/new/choose), suggest a translation or try a [first contribution](CONTRIBUTING.md). You can [follow a change from review to acceptance](docs/development/first-contribution.md) without an agent account. [Report security issues privately](SECURITY.md#english).

## Project history

- `2026-08-10`: Repository created.
- `2026-11-17`: Source repository made public.

[When something goes wrong](manual/en/reference.md#problems) · [Questions and bug reports](CONTRIBUTING.md#questions-and-bug-reports) · [Report a security issue privately](SECURITY.md#english) · [Contributing](CONTRIBUTING.md) · [Apache License 2.0](LICENSE)
