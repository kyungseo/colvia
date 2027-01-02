<a id="english"></a>
<a id="한국어"></a>

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-hero-dark.svg">
    <img src="assets/brand/logo-hero-light.svg" width="320" alt="Colvia — Human-led AI work">
  </picture>

**Pick up where you left off, even in a new chat or with a different agent.**

[한국어](README.ko.md) · English

[Quick install](#install) · [First task](manual/en/tutorial.md) · [Architecture](#architecture) · [User guide](manual/en/README.md)

</div>

Start a task in Codex today and pick it up in Claude Code tomorrow. Even if the old chat is gone, you can reopen the connected project on the same device and account to see the plan, the reasons you recorded for changes and the revision you accepted.

**You decide what the agent may change and which revision to accept.**

Give your agent a [pseudonymized copy](#privacy) of a sensitive document, then restore real names in the result and save it on your device. Find past decisions and their sources in the [local knowledge portal](#portal).

**You don’t need to memorize commands.** Once you’ve connected a project, ask for what you need in your usual chat.

> **In the Codex app**　“Summarize this week’s customer inquiries on one page. Put refund questions in a separate table because another team handles them.”
>
> **The next day in the Claude Code CLI**　“Show me what I still need to review in yesterday’s report.”

- **What if the agent needs to edit the source data, too?** The agent explains which files need to change and why, then asks you to approve the wider scope.
- **What if other files in the same folder change too?** In an ordinary Work, Colvia excludes changes outside the approved scope when it can separate them from the result. If Colvia shows a [list of exclusions](manual/en/work.md#review), you must confirm that those changes should stay out before you can accept the result. Colvia stops submission if it cannot separate the changes or detects signs that a file moved across the approved boundary. Untracked files ignored by Git may be missing from the list.
- **The report is ready. Do the totals match the original inquiries?** Review the checks the agent reported with the submission. If there’s no record of a comparison, ask “Can you check the counts against the source data?” before accepting the report.
- **Do you have to explain the separate refund table again in a new chat?** Open a new chat in the same project and ask, “Why did we separate refund requests?” Your agent can look up the reasons you recorded in the plan, revision requests and accepted revision in Colvia. These records stay on your device even if you turn off or clear agent memory.

One agent is enough. Open the same project on the same device and user account to use those records across Codex and Claude Code, whether you work in a desktop app or a command-line interface (CLI).

[Switch agents](#switch-agents) · [Workflow](#core) · [Sensitive documents and Git checks](#privacy) · [Knowledge portal](#portal) · [Long projects](#continuity) · [Product principles](#principles) · [Roadmap](#roadmap) · [Updates and backups](#manage)

[Privacy notice](https://colvia.github.io/downloads/privacy/#en)

<a id="install"></a>

## Quick install and first connection

**1. Install Colvia.** Sign in to the computer account you use for Codex or Claude Code. Copy and run the command for your system from the [official installation page](https://colvia.github.io/downloads/#en) or expand it below. On Windows, open Windows PowerShell from the Start menu and run the command as a regular user. You don’t need administrator rights. You can ask your agent to install Colvia. If a desktop app such as Claude asks you to open PowerShell, run the command once in that window. We recommend at least 1 GB of free space for installation and updates.

Installation and updates take a few minutes and can take more than five minutes on Windows. Keep the window open even if no new output appears. Respond to any prompts.

<details>
<summary>Mac · Apple silicon · Terminal</summary>

```sh
(
  installer=$(/usr/bin/mktemp -t colvia-install) || exit 1
  trap '/bin/rm -f "$installer"' EXIT
  status=$(/usr/bin/curl -q -fsS --proto '=https' --tlsv1.2 --max-time 120 \
    --output "$installer" --write-out '%{http_code}' 'https://colvia.github.io/downloads/preview/macos-arm64/install.sh') || exit 1
  if [ "$status" != 200 ]; then
    printf '%s\n' "Colvia installer download failed (HTTP $status)." >&2
    exit 1
  fi
  /bin/sh "$installer"
)
```

</details>

<details>
<summary>Mac · Apple Silicon · Homebrew</summary>

If you already use Homebrew, run these commands in order instead of the Terminal command above. `brew install` adds the setup helper. `colvia-setup` installs Colvia for your macOS account.

```sh
brew tap colvia/tap
brew install colvia/tap/colvia-setup
colvia-setup
```

`brew upgrade` and `brew uninstall` manage only the setup helper. [Update Colvia](https://github.com/colvia/homebrew-tap#update) · [Remove Colvia](https://github.com/colvia/homebrew-tap#remove)

</details>

<details>
<summary>Windows 11 · x64 · PowerShell</summary>

```powershell
powershell.exe -NoProfile -Command @'
  $url = 'https://colvia.github.io/downloads/preview/windows-x64/install.ps1'
  $installer = Invoke-WebRequest -Uri $url -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 120 -ErrorAction Stop
  if ($installer.StatusCode -ne 200) { throw 'Colvia installer download failed.' }
  $source = [System.Text.UTF8Encoding]::new($false, $true).GetString($installer.RawContentStream.ToArray()).TrimStart([char]0xFEFF)
  & ([ScriptBlock]::Create($source))
'@
```

</details>

<details>
<summary>Windows 11 · ARM64 · PowerShell</summary>

```powershell
powershell.exe -NoProfile -Command @'
  $url = 'https://colvia.github.io/downloads/preview/windows-arm64/install.ps1'
  $installer = Invoke-WebRequest -Uri $url -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 120 -ErrorAction Stop
  if ($installer.StatusCode -ne 200) { throw 'Colvia installer download failed.' }
  $source = [System.Text.UTF8Encoding]::new($false, $true).GetString($installer.RawContentStream.ToArray()).TrimStart([char]0xFEFF)
  & ([ScriptBlock]::Create($source))
'@
```

</details>

<details><summary>If Windows shows question marks in the notification message</summary><p>If PowerShell shows <code>Colvia notification registration confirmed.</code>, notification registration succeeded. You don’t need to rerun the installer just because question marks appear in the Korean text that follows.</p></details>

**2. Connect a folder.** Open an empty folder or an existing project in Codex or Claude Code and ask in chat.

> Connect this folder to Colvia.

We recommend choosing **Connect from chat** during setup. Set it up once to start with the same request in each new local folder without having to tell your agent where Colvia is installed. If your agent can’t find Colvia, see [Set up chat or connect without a skill](manual/en/install.md#chat-setup).

If setup on Windows didn’t offer to register the Skill, run this once in PowerShell. Review the files before deciding whether to register the Skill.

~~~powershell
& (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "Colvia\bin\colvia-manage.exe") agent-skills offer
~~~

You can make a copy for ordinary chat without Git. Protected Work with a pseudonymized copy requires a Git project with at least one commit. You can [start Git when you connect](manual/en/install.md#first-git). Check the `Pseudonymous copy` row for your tool under `Protected Work readiness` in the connection preview. Requirements differ from those for `Standard protected Work`. Check the folder and the files Colvia will add, then approve the connection.

Colvia calls each assignment a Work. On Mac and Windows, the agent first suggests ordinary Work for new file edits. Project files change before acceptance, and edits remain if you decline the result.

[Create your first report](manual/en/tutorial.md) · [Supported environments and accounts](manual/en/reference.md#environments) · [Troubleshoot installation](manual/en/install.md#windows-install-security)

<details>
<summary>Work and pseudonymized copy requirements by operating system</summary>

Colvia includes its own Python runtime. Use the Codex or Claude Code installation you already have. You don’t need both agents.

You can [make a copy for ordinary chat](manual/en/pseudonym-copy.md#local-copy) in a connected plain folder. Creating a copy and restoring a reply require no AI sign-in.

| Environment | Project work | Protected Work with a pseudonymized copy |
| --- | --- | --- |
| Apple silicon Mac · local APFS | Ordinary Work with Codex or Claude Code | Use Claude Code 2.1.340 or later. Colvia includes Node.js for checking pseudonymized copies. |
| Windows 11 x64 or ARM64 · local NTFS | Ordinary Work with Codex or Claude Code. Protected Git Work requires Git, build 26300 or later and Codex CLI or Claude Code. | On build 26300 or later, check [copy readiness for your agent](manual/en/pseudonym-copy.md#copy-ready). Use the official standalone Codex CLI 0.172.0 or later, or native Claude Code for Windows 2.1.333 or later. |

We have not verified folders synced by services such as OneDrive or iCloud. Desktop and Documents may also be synced. For your first project, choose a local folder outside these locations.

**On Windows**, Colvia includes Microsoft Execution Containers (MXC) and Node.js for its internal checks. You don’t need to install either separately.

**On Mac**, you don’t need to install Node.js or change your existing version. Colvia uses its bundled Node.js to check pseudonymized copies. macOS provides the sandbox.

Colvia checks the tools and sign-in before starting protected work. [Check readiness for pseudonymized copies](manual/en/pseudonym-copy.md#copy-ready) · [Tools and accounts](manual/en/reference.md#protected-git-environments)

On Windows, find your system type and build under Settings → System → About.

</details>

<a id="core"></a>

## How you, your agent and Colvia work together

When you ask for a report, your agent proposes which sources to read and which file to create. Approve the scope if it looks right. If the report makes it hard to see why customers asked for refunds, say so.

> Update the table so I can see how many requests we received for each refund reason.

Compare the new revision with the previous one. Ask for further changes as needed, then accept the result you want.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/guide-work-en-dark.png">
  <img src="manual/assets/gallery/guide-work-en.png" width="960" alt="The agent proposes a plan. You approve the scope, review the submission and request changes or accept it.">
</picture>

| Workflow | When files change | What to review |
| --- | --- | --- |
| Ordinary Work | Your agent edits project files directly. They can change before acceptance. | Compare the submission with the current files. Acceptance records your decision. |
| Protected Git Work on Windows | The agent edits a separate copy. Only accepted changes can be applied to the original project. | Check the submitted revision and the changes to apply. Approve a Git commit separately. |

**What if I save a file again after submission?** Before you accept an ordinary Work, Colvia compares the current file with the revision you reviewed. It blocks acceptance if it detects that a file moved into or out of the approved scope. Colvia cannot trace a file that existed only between checks. If a previously unseen file takes its place, as when an editor saves through a temporary file, Colvia must verify that the contents and recorded executable mode match the reviewed revision and that the Work still meets the approved conditions.

On Windows, ask for protected Git Work to keep original files unchanged until acceptance. If the folder has no repository, decide whether to initialize Git and what to include in the first commit. [Prepare protected Work](manual/en/work.md#protected-git-work) · [Request a revision](manual/en/work.md#revise)

### What do Git and Colvia each record?

Suppose you accept a change from five retries to three. Before anyone commits it, someone edits the file back to five. Open the accepted revision in the [knowledge portal](#portal) to see the three retries you approved. If you recorded the reason with the change request, you can find it there too.

Git keeps committed changes and a pull request can capture the team’s review. You can commit each revision if you like. Even for a single Work, Colvia links the approved scope, submissions, checks and acceptance before you commit. Accepting a result and committing it are separate decisions. If your team commits every revision and records each decision in a pull request, a separate acceptance record may add little. [Commit an accepted result](manual/en/git.md#git-integration)

**Project records survive the end of an AI session or a reset of its context.** Colvia stores each project’s status, approvals, submissions, checks and acceptance decisions in SQLite on your device. It saves a decision and the link to the exact revision you accepted in a single transaction, so you can identify that revision later.

You can work without Git or a separate database server. The records use local disk space and cover what was recorded in Colvia. They don’t restore the entire chat. To prepare for loss or replacement of your device, [back up the Colvia records](manual/en/records.md#backup) as well as the project files. [How and why records are stored](manual/en/architecture.md#why-local-records)

<a id="privacy"></a>

## Sensitive documents and credentials

<a id="work-with-a-request-for-proposals-without-attaching-the-original-to-chat"></a>

- **Hide names, ask your question, then restore the names in the reply.** Ask your agent for a pseudonymized copy for chat. Review it in Colvia, paste it into your usual chat and ask the agent to keep the alias markers intact. Open the same copy in Colvia, select `Restore names in a reply` and paste the reply. Colvia replaces matching markers with the original names. Masked values stay hidden.
- **You can also ask for a finished document.** Your agent writes from the copy you approve. Compare revisions, restore names in the one you want, and save it separately.
- **Keep Korean particles and titles.** Once Colvia identifies 한나래 as a name, it replaces just the name in 한나래에게도, 한나래씨가, and 한나래팀장님은. When restoring names, it also adjusts particles. For example, 기관 A는 becomes 푸른섬상점은.
- **Review ambiguous matches.** When a name might be part of another word, Colvia may leave it visible and flag it for review. Choose which occurrences to replace together. You can undo the whole change in one step.

### What do you need?

Use your own words. If you ask to hide information and the result you want is unclear, the agent asks whether you need an answer in chat or a file in your project.

Keep the original and its path out of chat. Save the original outside your project and choose it in the Colvia window. If you leave out the request to hide information, the agent may read the original directly using your account permissions.

#### I only need an answer → Paste into chat

> Hide the names in this contract and give me text I can paste into a chat.

You can create a copy in a plain folder connected to Colvia. Creating a copy and restoring a reply require neither Git nor an AI sign-in. Review the copy, paste it into the chat you want to use, and ask your question. [Create a chat copy and restore a reply](manual/en/pseudonym-copy.md#local-copy)

#### I need a result file → Ask an agent to write the document

> This contract is sensitive. Hide the names and summarize the requirements in requirements.md.

This route uses protected Work. Connect a Git project with at least one commit and sign in to a supported tool with a personal subscription. Use Claude Code on Apple silicon Macs. On Windows 11 x64 or ARM64 with build 26300 or later, use the official standalone Codex CLI or native Claude Code for Windows. Check your tool’s “Pseudonymous copy” row in the connection preview. Once you approve the copy and scope, the agent submits a revision for review. Accept the revision to apply it to `requirements.md`. [Check tools and sign-in requirements](manual/en/pseudonym-copy.md#copy-ready)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/guide-copy-routes-en-dark.png">
  <img src="manual/assets/gallery/guide-copy-routes-en.png" width="960" alt="For an answer, paste the reviewed copy into chat. For a result file, have an agent write it from the approved copy.">
</picture>

The original and name mapping stay on your device. Colvia supplies the approved copy to the agent preparing the revision. Review the copy before sharing, since names, internal addresses or credentials can remain visible. Use the aliases shown in the copy in chat and follow-up questions. [User guide](manual/en/pseudonym-copy.md) · [What gets masked](manual/en/pseudonym-copy.md#mask-coverage) · [Storage and removal of originals, mappings and restored files](manual/en/records.md#pseudonym-retention)

<a id="check-for-credentials-before-a-git-commit--v020"></a>

### Check for credentials before committing to Git

[→ Manual](manual/en/git.md#git-credential-help) · [Files and credentials checked](manual/en/git.md#credential-coverage)

> Commit this.

If you accepted more than one result, tell your agent which one to commit. Colvia checks the files and commit message. It stops the commit if you add or edit `.env` or a file under `secrets/`, or if it detects a key or token written directly into code. It points to the location without displaying the suspected secret.

If the check cannot finish, Colvia also stops the commit. Fix the problem, review the new preview and approve it. Git commands you run outside Colvia do not trigger this check.

<a id="portal"></a>

## Knowledge portal

**Months ago, you decided to cut retries from five to three. Did the code you accepted actually make that change?**

Colvia stores project records on this device, separately from your agent’s memory. Even if you clear that memory or switch agents, you can search the portal for “retries” to find plans, revision requests, submissions and acceptance records that mention it. The portal can’t find details that stayed in chat and never made it into Colvia or a document you included in the search.

> Open this project’s knowledge portal.

```mermaid
flowchart TD
    A["Plans and revision requests"] --> P["Knowledge portal on your device"]
    B["Submissions and acceptance records"] --> P
    C["Documents and meeting notes you added"] --> P
    P --> D["Compare the decision with the accepted revision"]
    D --> E["Select passages and their sources"]
    E -->|Copy, paste and send in chat| F["Request a follow-up"]
    F -->|Start a new Work| A
```

The plan proposed **five retries**. The decision records why the team chose **three** to reduce customer wait times. Check the heading, nearby sentences and any later changes. Follow a linked Work to read the code you accepted. If the current file says five again, look at revision requests made after acceptance. The decision alone cannot establish implementation.

**Searching and reading directly in the browser uses no AI tokens.** You can include project documents and folders of meeting notes outside the project. Copy just the passages you need with their sources, review them in chat and ask “Where does the current code differ from this decision?” Asking an agent to open the portal or analyze the evidence can use tokens.

[→ Manual](manual/en/knowledge-portal.md) · [Try it with two documents](manual/en/portal-tour.md) · [Compare an accepted revision with today’s file](manual/en/knowledge-portal.md#compare-revisions)

<details>
<summary>Example of bringing two passages into chat</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/guide-portal-en-dark.png">
  <img src="manual/assets/gallery/guide-portal-en.png" width="960" alt="Compare a proposal for five retries with a decision to allow three, then copy the passages with sources and review before sending.">
</picture>

</details>

<a id="continuity"></a>

## Keep a long project moving

<a id="switch-agents"></a>
<a id="pick-up-in-a-new-chat"></a>

### Switch chats or agents

> Compare the last report I accepted with the current file. Why did we separate the refund questions?

Review a Claude Code assignment in the Codex app, or request changes in the app and check the new revision in the CLI. Open the connected project. If the agent asks to read your Colvia records, check the folder location before granting access. [If you can’t open the records](manual/en/install.md#access)

Your agent can compare the accepted revision with the current file and look up the reasons you recorded. Anything you discussed only in chat doesn’t carry over automatically. [Resume in a new chat](manual/en/work.md#resume) · [Find a decision](manual/en/work.md#decision-history)

<a id="what-needs-my-attention-today"></a>

### See what needs your attention

> What needs my attention today?

If you’re preparing a report and drafting customer replies, your agent might summarize the project like this.

- **Ready for your review** — The second revision of the report includes counts by refund reason. Please check the table and totals.
- **Changes requested** — The FAQ still needs the refund deadline.
- **Waiting** — Work on the customer reply can start once you accept the report.

[Project status](manual/en/work.md#project-status) · [Set dependencies](manual/en/work.md#work-dependencies)

### Split a large assignment into smaller Works

Start with a goal, such as “I want to improve how we handle customer questions. Where should we start?” Work out a plan with your agent and choose what to review first.

> Split the analysis and the customer reply into separate tasks. I want to review the analysis first.

Review each part on its own. You can accept the analysis and ask for changes to just the reply.

For independent tasks that edit different files, try “Compile the inquiry statistics and fix typos in the existing FAQ in parallel.” Support for parallel work and accepting results together depends on your setup.

[Split work into parts](manual/en/work.md#child-works) · [Run and review work together](manual/en/work.md#grouped-acceptance)

<a id="open-a-result-from-a-notification"></a>

### Open a result from a notification

With automatic notifications enabled, Colvia lets you know when a revision is ready or a decision needs your attention. Open the notification to see the corresponding record. Review the result, then request changes or accept it in your project chat. If you miss a notification, ask “Is anything ready for review?”

[Notification settings](manual/en/maintenance.md#notifications) · [Review submissions](manual/en/work.md#review)

### Hand the project to a teammate

> Write up our decisions and what’s left to do so a teammate can take over.

Sharing a folder leaves your personal Colvia records on your device. Keep decisions, their reasons and next steps in a project document your teammate can read. [Prepare a handoff](manual/en/work.md#project-handoff)

<a id="principles"></a>

## How we design Colvia

**Human-led AI Work.** People set the goals and scope. Agents carry out the work. Before you accept a result, you should be able to see what changed, what the agent checked and what remains uncertain.

When you develop software with Colvia, you can keep using Codex or Claude Code to implement features, run tests and write documentation. Colvia records the code your agent submitted alongside the checks it reported. Even after switching agents, you can see which revision you accepted and the reasons you gave for requesting changes.

**You and your team decide how to work.** Keep your project’s instructions and review process. You can use Colvia without adopting a new development method or rewriting documents to fit a template. Colvia checks scope and permissions and verifies that the revision you accept is the one you reviewed.

**Keep using your usual tools.** In ordinary Work the agent edits project files directly. When Colvia can separate other changes, it shows them in an [exclusion list](manual/en/work.md#outside-changes). Review that list and accept just the files you requested. To review edits in a separate copy before applying them to the project, use protected Git Work where supported.

Ask for work in your own words. Your agent proposes a plan and Colvia handles the steps behind it. You decide whether to expand the scope and whether to accept the result. The reason you give for a revision can guide future work. Find that decision in the [knowledge portal](#portal) or share it in a [handoff document](manual/en/work.md#project-handoff).

<a id="what-we-want-to-improve"></a>
<a id="roadmap"></a>

## Where Colvia is headed

Our starting point is one person working on a long project across tools. We want to extend that continuity to agents and teams so they can tell who accepted a given result and why.

- **Personal projects.** We want to speed up starts and submissions in large Windows projects, reduce duplicate approval requests and show decisions in order with later explanations clearly marked.
- **Agent collaboration.** We plan to use existing project checks and review practices to keep implementation, review, testing and documentation tied to the same revision.
- **Teams and organizations.** We’re exploring how teams could trace the revisions they signed off on, who had authority and which policies applied, using shared results and checks while personal records stay local.

[Read the full roadmap](ROADMAP.md) for sensitive documents, project knowledge, Linux, additional agents and integrations. See the [release notes](https://github.com/colvia/downloads/releases) for shipped features.

<a id="architecture"></a>

## Architecture at a glance

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="manual/assets/gallery/guide-architecture-en-dark.png">
  <img src="manual/assets/gallery/guide-architecture-en.png" width="960" alt="Colvia connects your chat to the project. Search work history and selected documents together in the portal.">
</picture>

Work in your usual chat. Colvia stores connection details in the project folder and keeps approvals, submissions and decisions under your local user account, organized by project. Your AI provider processes the messages and tool inputs you send to its service.

[Architecture](manual/en/architecture.md) · [What Colvia stores](manual/en/records.md) · [Documentation index](docs/README.md)

<a id="git-backups-and-moving-folders"></a>
<a id="your-project-and-its-records"></a>
<a id="manage"></a>

## Installation, updates, backups and removal

```mermaid
flowchart TD
    I["Install"] --> C["Connect a project"]
    C --> W["Work and review"]
    W --> U["Approve an update"]
    U --> W
    W --> B["Back up records"]
    B --> R["Restore when needed"]
    W --> D["Stop using Colvia"]
    D --> F["Disconnect a folder"]
    D --> A["Remove the app only"]
    D --> X["Preview and confirm full removal"]
    classDef key fill:#1F5F5B,stroke:#1F5F5B,color:#fff
    class W key
```

| Goal | What to check |
| --- | --- |
| [Update](manual/en/maintenance.md#update) | Read the changes and approve the update. If interrupted, follow the [recovery steps](manual/en/maintenance.md#update-recovery). |
| [Back up and restore](manual/en/records.md#backup) | Back up Work records and project files separately. [Check which pseudonym files are covered](manual/en/records.md#pseudonym-retention). |
| [Move a folder](manual/en/records.md#move) or [disconnect](manual/en/maintenance.md#disconnect) | Decide whether to continue at a new location or stop using Colvia in this folder. |
| [Remove only the app](manual/en/maintenance.md#uninstall) | The default option keeps project connections and Work records for later use. |
| [Remove everything Colvia manages](manual/en/maintenance.md#remove-all) | Preview the list. Save any records and restored files you need before approving removal. |

### If you use Claude Desktop on Windows

To remove Colvia, first ask “Show me what removing Colvia would delete. Don’t delete anything yet.” Removing just the app keeps your Work records. Complete removal permanently deletes records for every project in this account, including internal backups. Save anything you need outside the Colvia data folder first.

Removal can stop during preparation inside Claude Desktop. Open a separate Windows PowerShell window from the Start menu as a regular user. Follow the official removal instructions, review the list again and remove only what you approved.

Removal can also take more than five minutes. If interrupted, keep the window and its output open. Check whether removal started and read the recovery instructions before taking any action. Don’t repeat the command or delete folders manually. If the list changes, review and approve it again.

[Remove only the app](manual/en/maintenance.md#uninstall) · [Complete removal](manual/en/maintenance.md#remove-all)

[Troubleshooting](manual/en/reference.md#problems) · [Release notes](https://github.com/colvia/downloads/releases)

## Help improve Colvia

Did a step leave you guessing? Tell us [where you got stuck](https://github.com/kyungseo/colvia/issues/new/choose), suggest a translation or try a [first contribution](CONTRIBUTING.md). You can [follow a change from review to acceptance](docs/development/first-contribution.md) without an agent account. [Report security issues privately](SECURITY.md#english).

## Project history

- `2026-08-10`: Repository created.
- `2026-11-17`: Source repository made public and Preview released.

[When something goes wrong](manual/en/reference.md#problems) · [Questions and bug reports](CONTRIBUTING.md#questions-and-bug-reports) · [Report a security issue privately](SECURITY.md#english) · [Contributing](CONTRIBUTING.md) · [Apache License 2.0](LICENSE)
