# Using Colvia

[한국어](../ko/README.md) · English · [Check the installed version](install.md#check-installed-version)

Colvia is a local workflow tool for working with AI agents. Approve the scope proposed by Codex or Claude Code, then review the result and decide whether to accept it. Colvia keeps approvals and submissions on your device. Open the same project to pick up the work in a new chat or with another agent.

[Draft requirements from a pseudonym copy](pseudonym-copy.md) · [Find a decision and its sources](knowledge-portal.md)

1. [Install and connect the folder](install.md). Start a new task in an empty folder, or connect a folder that already contains your files. You can use Colvia without Git. In your usual chat, ask, “Connect this folder to Colvia.”

   For new file Work on supported Windows setups, the agent proposes Git and protected Work first. Review the preview before deciding. If you are connecting a Git repository, start at its root. If Git is not registered yet, the connection preview stops and asks you to register it first. [Review and approve the registration](git.md#git-register), then ask for the connection preview.

   Review the folder, the files Colvia will add, and where it will store records before approving the connection. When the first-connection preview offers Git, choose whether to keep the folder plain or start using Git. Both choices work with empty folders and existing files. Once you have finished any open Work, you can [adopt Git and keep your Work](git.md#adopt-git).
2. [Say what you want to do in the current chat](work.md#start). In an empty folder, a sentence such as “I want to summarize the meeting in one page” is enough to start. You can also connect a project you already work in. The agent uses any goal you’ve shared and the existing project material to propose a plan. Saving a plan keeps the existing contents of the files it lists. These contents and later submissions are kept in records and backups.
3. [Review the result](work.md#review) and [see the recorded follow-up](work.md#follow-up). Open the same project in a new chat to continue. The agent needs access to both the connected folder and the record folder.

[Switch Work, pause and resume](work.md#work-lifecycle)

[Approve a table edit and a new appendix together](work.md#scope-change)

[Accept and apply 2–8 submissions together on macOS or Windows x64](work.md#grouped-acceptance)

## Returning to a project

- Before proposing a longer project, read `guide plan`. If the first result is unclear, ask one question that would change the plan. Mark unresolved conditions in the draft.
- For a request to continue, read `guide work` and check the project overview first. Open the identified ordinary or protected Work and read the recorded state. For an accepted version, check the acceptance and its submission.
- For a project with several stages, ask the agent to save the first plan in an existing project document. Keep the goal, completion conditions, current milestone and first Work together. When the plan changes, record which stages and Works it affects.
- Open the same folder in a new chat and say “Pick up where we left off.” The agent checks the project plan and Work records for accepted results, work in progress and what is waiting.
- To hand the project to someone else, use [a handoff in the project’s own files](work.md#project-handoff). Keep the reason, evidence and next action readable after disconnecting.
- Before stepping away, [leave a progress note](work.md#progress-note) if you haven’t submitted the work yet. When you return, compare the note with your current files.
- Ask “What needs my attention?” to [see what needs review and what needs revision](work.md#project-status). You can also find [the version behind a decision](work.md#decision-history) or [the result another task is waiting for](work.md#work-dependencies).

For short questions and small corrections you request directly, check [when you can skip creating a Work](work.md#without-work). Continue edits that belong to an existing Work using its records.

After installation, see [updates and recovery](maintenance.md#update), [disconnecting a project](maintenance.md#disconnect), [removing Colvia while keeping records](maintenance.md#uninstall), and [permanently removing account records](maintenance.md#remove-all).

If you moved the project folder, [ask your agent to reconnect the existing records at its new location](records.md#move) before starting new work.

See the [platform and agent access requirements](reference.md#environments) for your setup.

If something goes wrong · [If access is blocked](install.md#access) · [If setup or an update stops](maintenance.md#update-recovery) · [Find help by situation](reference.md#problems)

Learn more · [Colvia at a glance](overview.md) · [Follow along](tutorial.md) · [Working with Git](git.md) · [Records and backups](records.md) · [Architecture](architecture.md) · [Commands and glossary](reference.md)

[Colvia](../../README.md)
