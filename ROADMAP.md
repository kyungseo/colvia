# Where Colvia is headed

[한국어](ROADMAP.ko.md) · [User guide](manual/en/README.md) · [Release notes](https://github.com/colvia/downloads/releases)

**Human-led AI Work**

Colvia aims to let people delegate more work to AI while retaining control over its direction and outcome.

We start with one person managing a project over time. We want to extend that continuity to collaboration among agents and people, team decisions and shared knowledge. Individuals should always be able to use Colvia independently, without joining an organizational service.

## Design philosophy

**People make the decisions and delegate the work.** You set the goal, approve the scope and decide whether to accept the result. Agents choose how to work within that scope. Colvia should make it clear what was checked and what remains uncertain so you can make an informed decision.

**Work records should be independent of the tools that produced them.** People should be free to change agents without reopening an old chat to understand a decision. Whoever takes over should be able to tell what was approved, which revision was accepted and what evidence informed that choice.

**Build on advances in AI agents.** Agents keep getting better at writing code, running tests and editing documents. We avoid duplicating capabilities that agents already handle well or are well placed to improve. We focus on helping people carry their decisions and the evidence behind them from one agent to the next.

**People and teams set their own project rules.** Projects differ in how they develop software, define quality and document decisions. Colvia should fit existing instructions, checks and reviews. Avoid prescribing a development method or asking people to copy existing records into another template.

**Before adding a step, ask what it protects.** Keep the checks that enforce approved scope and access limits and confirm that the revision a person accepts is the one they reviewed. Avoid asking people to repeat the same decision. When scope or access needs to change, explain the difference and ask for approval.

**Build project knowledge through everyday work.** Connect plans, revision requests, checks and accepted results. Distinguish reasons recorded at the time from interpretations added later. The next person should be able to find the decision and follow it back to its sources.

## How collaboration can grow

| Scope | Goal | Where this stands |
| --- | --- | --- |
| One person and a project | Carry approved scope and results across chats and tools | Foundation of the 0.7 Preview |
| Agents with distinct roles | Coordinate responsibilities and handoffs across implementation, review, testing and documentation | A direction for parallel work |
| A project team | Bring individual results together and identify the revision the team signs off on | A proposed collaboration model |
| Multiple projects and an organization | Apply consistent rules for authority, policy, audit and knowledge management across teams | An optional service under consideration |

The same information should be recorded for each assignment, however many people take part. That includes the approved scope, the exact revision submitted, the checks reported and the acceptance decision. Agents could use them to review the same revision, teams to sign off on combined work and organizations to trace who had authority and which policies applied.

Release order and timing remain open. See the [reference guide](manual/en/reference.md) for supported environments and requirements.

### Sustaining a long project on your own

In the 0.7 Preview, Colvia records each assignment as a Work. Open the connected project on the same device under the same account and you can find plans, revision requests and accepted revisions across Codex, Claude Code, desktop apps and terminals. Chat transcripts stay with their respective tools.

**Project records should outlast an AI session.** Colvia stores status, scope approvals, submissions and checks in a local SQLite database for each project. It saves a decision and its link to the accepted revision in one transaction. You can identify what you accepted after a session ends or its context resets, with no separate server to run. Keep a backup of these local records alongside your project files in case you replace or lose your device.

You can already find pending reviews and change requests and compare an accepted revision with the current files. As projects grow, we want to reduce the effort it takes to manage them.

- Bring changes since your last decision and the questions that need your attention into one view when you return.
- When the scope changes, distinguish the new request from what you already approved. Ask only for the additional decision.
- Let work continue within the approved scope while you’re away. After an interruption, identify changed files, completed checks and a safe point to resume. You’ll still need to sign in and complete any additional authentication yourself. Each tool’s usage limits still apply.
- Keep connection, updates, backup, recovery and disconnection reliable as records accumulate. For recurring problems, explore ways for people to remove sensitive details, review a diagnostic report and choose whether to share it.

### Coordinating agents with distinct roles

In supported environments you can already run assignments in parallel and review submissions together. We want to preserve which revision each agent examined and what that agent was responsible for.

We’d start by separating implementation from independent review and identifying which checks need to run again after a revision. We’d then extend that approach to testing and documentation, coordinating dependencies, file conflicts, usage, cancellation and recovery across groups of tasks. Adding agents should reduce the burden of reviewing the same work repeatedly.

### Team collaboration and governance

Teams need to know **who has the authority to decide and which result each person took responsibility for.** Accepting an individual contribution and signing off on an integrated result are separate decisions with different owners.

We’d start with the team’s existing Git, pull request and automated testing workflows. People would keep personal records on their devices and choose the results and evidence to share. The team could then review the changes, the build produced from a particular commit, its checks and remaining exceptions together before signing off.

This would help when one person needs to sign off on work from several teams. Teams that already complete sign-off through pull request reviews and CI can keep their existing process.

Longer term, we want to support assignments, reviewer selection, role-based authority, multiple approvers and changes of responsibility. When a result changes, the team should be able to tell which prior decisions still apply. Signing off on a result, merging changes and deploying them each require their own authority.

### Decisions across projects and organizations

We’re exploring an optional service for coordinating priorities, tracking progress and managing approvals and sign-off across teams.

Organizations need to account for the policy and authority in effect when a decision was made, as well as sensitive data handling, audit records, retention periods and cost allocation. Projects need room to choose their own practices and decide what to share. Our goal is to support both.

We’d first test whether an organization can receive an exported submission with its checks and return a decision tied to that exact revision. If the connection drops, local work should continue while tasks requiring organizational approval remain pending.

## Priorities across every stage

### Control over sensitive information

People need to review what they give to an AI service and what they put in a repository. In the 0.7 Preview, [pseudonymous copies](manual/en/pseudonym-copy.md) let you review what a separate worker receives. [Checks before a Git commit](manual/en/git.md#credential-coverage) look for known patterns such as exposed keys and tokens.

Areas for improvement include keeping names and aliases consistent across documents, distinguishing people with identical names, detecting internal addresses and hostnames, comparing extracted content with the original and selecting which sections to share.

Colvia already reports only the restoration status and result ID to the chat. The restored document remains on disk, where an agent with access to your account’s files may be able to read it. We’re exploring a way to read the result locally without saving a restored file.

### From work records to project knowledge

The [knowledge portal](manual/en/knowledge-portal.md) searches a project’s Work records and documents you select. Repeated requests in chat can use tokens each time. Searching and reading in the browser uses no AI tokens because the portal makes no model calls. Asking an agent to open the portal or analyze selected passages may use tokens.

We want to bring **the original proposal, reasons for changes, the accepted result and subsequent work** together in one view. When plans, decision records, reviews and accepted results disagree, show the sources side by side and identify the work that needs verification. Missing links should remain visible.

As collaboration grows, teams should be able to use decisions and evidence that individuals choose to share. A [handoff document](manual/en/work.md#project-handoff) saved in the project remains readable and editable after you disconnect Colvia.

### Performance and reliability

We want to shorten the wait to start, submit and review groups of results in large Windows projects. We’ll explore better change detection and fewer repeated reads while retaining direct file checks when finalizing submissions. For knowledge search, we’ll evaluate a full-text index against retrieval speed, initial indexing cost, disk use and how quickly edits, deletions and exclusions take effect.

### Platforms and integrations

We’re exploring support for Linux, additional agents and local models. We’re also considering having Colvia launch an agent in a separate environment for document work. The same principles for scope, submissions, cancellation, recovery and human acceptance should hold across environments. We want to broaden coverage by distinguishing checks we can automate from those that need a physical device.

A longer-term goal is to connect issues and service requests with external approval and execution logs, Git history and CI checks. People should be able to trace the result they reviewed and accepted even when another tool coordinated the work. We’d first define which records to exchange and in what format, then evaluate API and MCP integrations.

## Help shape the roadmap

Tell us about recurring friction, gaps in your existing tools or points where a team loses track of a decision. We’d like to discuss proposals affecting supported environments, permissions or record formats before implementation.

[Contribution guide](CONTRIBUTING.md) · [Find a first issue](https://github.com/kyungseo/colvia/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) · [Suggest a change](https://github.com/kyungseo/colvia/issues/new/choose) · [Report a security issue privately](SECURITY.md#english)
