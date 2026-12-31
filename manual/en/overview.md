# Colvia at a glance

[User guide](README.md) · [한국어](../ko/overview.md) · English

Colvia is a local workflow tool for working with AI agents. Approve the scope proposed by Codex or Claude Code, then review the result and decide whether to accept it. Colvia keeps approvals and submissions on your device. Open the same project to pick up the work in a new chat or with another agent.

[Who does what](#roles) · [Three decisions](#decisions) · [The flow of one Work](#work) · [What is kept where](#where) · [What Colvia does not do](#not)

On both Mac and Windows, ordinary Work is the default for new edits. The agent edits the project directly, and changes remain if you decline the result. On Windows, request [protected Git Work](work.md#protected-tool-preparation) to keep the original files unchanged until acceptance.

| Goal | Start here |
| --- | --- |
| Draft requirements from a sensitive file | [Review a copy locally before sharing](pseudonym-copy.md) |
| Find the reason behind a change | [Compare the proposal with the decision](knowledge-portal.md) |
| Commit your work | [Review the accepted revision and credential check](git.md#git-integration) |

Use the portal to search locally in your browser. If you know a Work by title, you can ask for its history in chat. When searching across the project, the agent can quote only the documents and Work records you’ve allowed for chat excerpts. Read accepted revisions of pseudonymized work in the portal.

<a id="roles" name="roles"></a>

## Who does what

| Who | What they do |
| --- | --- |
| You | Describe the result you want, grant the access needed, and approve the scope your agent proposes. When the agent submits the result, review it and either accept it or ask for changes. |
| Codex and Claude Code | Read the project rules and propose which files to create or change and how to check the result. Once you approve the scope, do the work and submit it with the check results. |
| Colvia | Checks file changes against the approved scope at submission. Keeps plans, approvals, submissions, and decisions on your device so the agent can find and resume the same Work. |

```mermaid
flowchart LR
    U(["You"]) <-->|chat · approve · accept| A["Codex or Claude Code"]
    A -->|work · checks| F["Project files"]
    A -->|record plan · submission · decision| C["Colvia"]
    C -->|check scope at submission| F
    C --> R[("Records on your device")]
    R -.->|new chat · another agent| A
```

Colvia has no chat window of its own. You ask in your usual chat, and the agent calls Colvia when it needs to.

When you ask “What needs my attention?” in a new chat, you are still talking to your agent. The agent can read the project records and distinguish submissions awaiting a reviewer from changes the agent has been asked to make.

```mermaid
sequenceDiagram
    participant P as User
    participant A as Agent
    participant C as Colvia
    P->>A: What needs my attention?
    A->>C: Read project status
    C-->>A: Pending reviews, change requests and records checked
    A-->>P: Proposal revision 2 for review and changes requested to the quote
```

Reading the summary changes no records and starts no Work. [Open the version awaiting review](work.md#project-status) in the same chat.

<a id="decisions" name="decisions"></a>

## Three separate decisions

Granting file or command access in the app or CLI, approving the scope of a Work, and accepting the submission you reviewed are separate decisions.

| Decision | Where you make it | What it means |
| --- | --- | --- |
| Granting access | The app or CLI’s permission prompts | Which files the agent can read or write and which tools it can run |
| Approving scope | In chat with the agent; Colvia records it | You entrust the work with this goal, file scope and checks. |
| Accepting a result | In chat with the agent; Colvia records it | You accept the submission you just read. |

If [an out-of-scope change blocks submission](work.md#review), your files stay in the folder. Review the changes and resolve the issue before submitting again.

A [result notification](maintenance.md#notifications) opens the Work for review. Read the submission and decide whether to accept it. To [commit an accepted result to Git](git.md#git-integration), review the proposed changes and the current staging state, then approve the commit separately.

Colvia checks for known credential patterns and protected paths when you prepare a commit through Colvia. [What the credential check covers](git.md#git-credential-check)

<a id="work" name="work"></a>

## The flow of one Work

Colvia records each task you scope and review as a **Work**.

```mermaid
stateDiagram-v2
    direction LR
    state "Planned" as planned
    state "Scope approved" as approved
    state "In progress" as active
    state "Under review" as review
    state "Accepted" as completed

    [*] --> planned
    planned --> approved: approve scope
    approved --> active: start work
    active --> review: submit for review
    review --> completed: accept result
    review --> active: ask for changes
    completed --> active: revise later
```

1. **Approve the scope.** The agent proposes source material, files to create or change, and checks for the result.
2. **Review the submission and checks.** The agent submits the result and tells you which checks passed, failed, or could not be run.
3. **Accept the result or ask for changes.** If the requested changes fit the approved scope, continue in the same Work.
4. **Record what comes next when you need to.** A new chat can find that decision along with the result.

Some things need no Work at all, such as a short question, looking up a file, or a typo fix you ask for directly. See [what you can do without a Work](work.md#without-work). The full guide is [Assign and review work](work.md).

<a id="where" name="where"></a>

## What is kept where

| Location | What stays there |
| --- | --- |
| The project folder | Your documents and code, the project launcher, connection information, and Colvia guidance in the agent instructions |
| The operating system’s user-data directory | Each project’s records of plans, approvals, submissions and decisions, and the Colvia installation |
| The Git repository | Commits you approved separately. Colvia records do not go there. |

As a result:

- Close a chat or switch agents, and you can still find the records by opening the same project.
- Disconnect a project or remove Colvia, and your files and Work records remain.
- A Git commit or clone does not back up Colvia records. Use [backup and restore](records.md#backup).
- The existing contents of files in a plan, and submitted contents, stay in records and backups. List only the files the work needs. See [what Colvia keeps](records.md#retained-contents).

<a id="not" name="not"></a>

## What Colvia does not do

- **Ordinary Work follows the agent’s permissions.** Start work in your usual app or CLI. At submission, Colvia shows other edits separately. It stops if it cannot verify the approved files or where the result belongs.
- **Protected Work starts a verified CLI.** In a [supported environment](reference.md#protected-git-environments), Colvia uses a protected session to limit the agent’s direct writes to approved files. In [pseudonym-copy Work](work.md#pseudonym-copy), the agent works on an approved copy and local restoration is tracked separately from the review.
- **It does not coordinate concurrent editing by several agents.** Keeping several Works is different from letting several agents edit the same files concurrently.
- **It does not put results into Git automatically.** You review the changes to commit and the staging state, then approve separately.
- **It does not handle your conversations.** Messages and materials you share with an agent follow the AI service’s data handling settings.

Components and record storage are explained in [Architecture](architecture.md).

---

Next · [Install Colvia and connect a project](install.md) · [Follow along](tutorial.md)
