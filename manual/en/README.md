# Colvia user guide

[한국어](../ko/README.md) · English

[About Colvia](../../README.md) · [Switch chats or agents](work.md#resume) · [What gets masked](pseudonym-copy.md#mask-coverage) · [Git checks](git.md#credential-coverage)

<a id="the-shortest-path"></a>

## If you are new

[Install and connect a folder](install.md) → [Draft an inquiry report](tutorial.md) → [Review the result](work.md#review)

[Set up chat or connect without a skill](install.md#chat-setup)

Once connected, describe the task in your usual chat. You don’t need to memorize commands.

> Summarize this week’s customer inquiries on one page.

The agent proposes which files to create and how to check the report. Approve the scope if it matches your request. Read the report, then request changes or accept the revision you want. Colvia calls each assignment a Work.

On Mac and Windows, the agent first suggests ordinary Work to create or edit files. Your project files change before acceptance and stay changed if you decline the result.

To keep the originals untouched, ask to work on a copy before editing starts. On Windows, you can request [protected Git Work](work.md#protected-git-work). On Apple silicon Macs, protected Work is available only for [pseudonymized copies](pseudonym-copy.md#copy-ready) with Claude Code. If the requested mode is unavailable, the agent stops. Only you can choose a different way to proceed.

| Goal | Start here |
| --- | --- |
| Draft requirements from a sensitive document | [Review a pseudonymized copy and restore names](pseudonym-copy.md) |
| Find out why a decision changed | [Search the knowledge portal and take evidence back to chat](knowledge-portal.md) |
| Record an accepted change in Git | [Check and commit](git.md#git-integration) |

## Returning to a project

> Let’s pick up where we left off. Show me the last accepted revision and what’s next.

Start a new chat in the same folder. Find pending reviews in [project status](work.md#project-status) and look up [decisions and reasons](work.md#decision-history). For a teammate, [leave a handoff in the project](work.md#project-handoff).

If these features are new to you, check [how to open the portal](knowledge-portal.md#open-portal) and [requirements for pseudonymized copies](pseudonym-copy.md#copy-ready).

## If something goes wrong

[Access](install.md#access) · [Blocked submission](work.md#review) · [Interrupted copy](pseudonym-copy.md#copy-help) · [Setup or update recovery](maintenance.md#update-recovery) · [Backup and restore](records.md#backup) · [Check status and save an error report](support.md)

<details>
<summary>What to check if editing a pseudonymized copy stops</summary>

![Windows shows the delivered copy, unchanged original project and missing review.](../assets/gallery/work-recovery-windows.png)

In this Korean example, the copy was delivered. The original project is unchanged and there is no new review. Check locally whether a restored file was saved. This Work ended. Resolve the reported cause before starting a new Work. Use the lookup command for your own Work.

</details>

## Learn more

[Overview](overview.md) · [Environments and commands](reference.md) · [Architecture](architecture.md) · [Accept several results together](work.md#grouped-acceptance) · [Notifications](maintenance.md#notifications)

[Update](maintenance.md#update) · [Disconnect](maintenance.md#disconnect) · [Keep records when uninstalling](maintenance.md#uninstall) · [Remove everything](maintenance.md#remove-all)

## Using Colvia

| Guide | What it covers |
| --- | --- |
| [Assign and review work](work.md) | Starting a task, approving scope, reviewing and accepting a submission, asking for changes, picking up in a new chat, follow-ups, child Works and isolated folders |
| [Working with Git](git.md) | Registering Git, putting an accepted result into Git, recovering an interrupted Git integration, [adopting Git in a connected folder](git.md#adopt-git) |
| [Records, backups, and moving folders](records.md) | What Colvia keeps, backup and restore, continuing after moving a folder |
| [Updates, notifications, disconnecting, and removal](maintenance.md) | Updating and recovering an interrupted update, notifications, disconnecting a project, removing and reinstalling while keeping records |

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="../assets/gallery/scope-en-dark.png"><img src="../assets/gallery/scope-en-light.png" width="420" alt="Approve the scope, then review the result and accept it or request changes."></picture></p>

## Find by situation

| Situation | Where to look |
| --- | --- |
| I want to check the installed version | [Check the installed version](install.md#check-installed-version) |
| The agent can’t access a folder or the records | [If access is blocked](install.md#access) |
| I want to step away before submitting | [Save a progress note](work.md#progress-note) |
| I want to leave A and work on B | [Switch Work, pause and resume](work.md#work-lifecycle) |
| Add files before submission or during a requested revision | [Approve a table edit and a new appendix together](work.md#scope-change) |
| I want to continue yesterday’s task in a new chat | [Pick up in a new chat or with another agent](work.md#resume) |
| A submission was refused | [Delegate and review](work.md#review) |
| I want to commit an accepted result | [Put an accepted result into Git](git.md#git-integration) |
| I moved the project folder | [Continue after moving a project folder](records.md#move) |
| An update stopped midway | [If setup or an update stops](maintenance.md#update-recovery) |
| I want to stop using Colvia in this project | [Disconnect a project](maintenance.md#disconnect) |
| I want to remove Colvia and keep my records | [Remove Colvia and keep your records](maintenance.md#uninstall) |

## If you use an earlier trial build

Trial builds before the public release kept records in a `.hrn/` folder inside the project. Material for projects that still use that setup is collected under [Earlier trial reference](earlier-profile/README.md). If you started with the official installer, follow the current guide.

## Getting help

[Questions and bug reports](../../CONTRIBUTING.md#questions-and-bug-reports) · [Report a security issue privately](../../SECURITY.md#english) · [Contributing](../../CONTRIBUTING.md)
