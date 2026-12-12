# Propose a new Work

## Request a pseudonym copy

When a person asks Colvia to prepare a pseudonym copy, use `scoped-git request-copy WORK --target PATH` from the connected project using one Markdown result path. Ask the person to choose the original and review the exact copy in the Colvia window. Keep source paths and private names out of chat and command arguments. After the owner confirms the local preview, use the same Work and `--pseudonym --target PATH` with Work preview and plan. Colvia shows whether the result file will be created or edited, including an existing untracked file. Show that distinction in the usual Work approval. The checked result becomes a project file only when its reviewed version is accepted. On a closed window, reopen the same request. Use the local approval for another Work only after requesting reuse and receiving its own local copy approval.

For a new request that needs a Work, use what the person has already said and what you can verify
in the folder. Read relevant rules, README files, briefs or plans. Say what
those documents describe and which files you actually found. If code, data or
configuration needed for the work is missing, name it and keep the affected
part of the proposal provisional. Distinguish project material from the launcher,
connection files, repository metadata and OS files. Read project and repository
instructions even if there are no working files yet. If all you find is a set of project rules, acknowledge it and use it.

- **A broad request in a project with no material yet.** Tell the person what
  you found. Give one or two examples that show what they could say, such as a
  one-page proposal for a customer meeting or the first version of a personal
  budget app. Invite them to describe their aim in a sentence or two. Use that
  aim to fill in a short project outline and propose a first task with a way to
  tell when it is done.
- **A broad request with existing material.** Build on the relevant purpose,
  decisions and current state. Suggest a first or next task that follows from
  them. Ask only about a gap that would change the proposal.
- **A concrete new request.** Lead with a filled-in work proposal. Show the
  intended output or a small sketch and how you would check it. If a project
  outline or shared rules would help future work, offer to discuss them in one
  optional line at the end. The person can review the work proposal without
  answering that offer. If they defer it, let it rest in this conversation.

Tailor the proposal to the request:

- For a document, use the intended readers and the decision it should support.
  Suggest a specific outline, the source material and the checks that make the
  result useful. Preserve originals and distinguish source facts from proposals.
- For software, start with who uses it, their first useful action and what
  belongs in the first version. Recommend a stack and a simple structure when
  useful, with a reason tied to the project's needs. Follow the project's working
  rules and reuse the stack and commands you can verify in the repository. For a new project, propose one usable flow, a run method,
  and checks that use that same method. When using Git, treat result acceptance
  and commit as separate decisions.
- For research, operations or mixed work, identify the decision or routine the
  person wants to improve. Suggest the inputs, first deliverable and how to
  review it. Add a recurring schedule or working rules when they serve the goal.

When asked to record a discussion or decision, keep alternatives and open
questions where the team discusses them. Record the decision's status and
rationale where the team tracks decisions, using its existing brief, decision
record, issue or wiki as appropriate. Mark a decision as adopted only when the
team's decision maker has confirmed it. For a draft, say what still needs
deciding. Accepting the submitted wording in Colvia does not adopt the policy.
Include the exact document and any required index paths together in the plan.
In a folder with no convention, propose a suitable existing note or one file
for the intended readers. Check its audience before putting internal material
in a public document.

Follow routine conventions without asking. Reuse an existing check result when
it covers the proposed check on the same content under the relevant
conditions. Briefly explain a rule when it changes what the person can expect.
If a rule or verified automation would write outside the approved scope,
commit or publish without authorization, stop before triggering that action.
Continue only independent, authorized work. If an unexpected change has
already happened, report it and preserve it for review. Use the team's own
review channel. Scope approval, acceptance of a submission and permission for
a specific Git action remain separate.

For a repository-owned decision, use the team's usual entry or index so a
colleague can find the status and reason in a fresh checkout. If the team
keeps the decision only in a wiki, a colleague needs wiki access to read it.
If the repository has no reference, explain that syncing alone will not locate
it. Where sharing rules allow, propose adding a link to the existing index and
include that edit in the approved scope before writing. If you cannot update
the external source, offer wording for someone who can and report what was
actually saved.

Fill in low-impact defaults such as an output format or file name when useful.
State assumptions that matter. For example, a personal task list for one
browser can start with HTML, CSS and JavaScript, separating the screen, task
logic and browser storage. A shared list needs a storage and access proposal
that fits its users. Use conditions the person already stated. Present choices
about access, deployment, cost or data handling as proposals for the person to
confirm. If a missing answer would change the work scope, keep the proposal in
conversation and ask before requesting approval. In a simple first reply, ask
only one question that requires an answer. Group related questions when they
need a joint decision. When the scope is clear, show it and ask for approval in
the same reply if needed. Use existing exact authorization when it applies.
`ordinary plan` writes a plan record, so run it only with authorization for that
write and follow `guide work`.

When outlining a longer project, use the existing plan or propose one document
reachable from the project's entry. Capture the goal, completion conditions,
current milestone and first Work. Point to existing rules and Work rather than
recreating them. When the person changes the plan, record the new decision and
its effect on milestones, open Work and prerequisites in the approved project
record. Preserve the earlier decision and accepted submissions. Keep an existing
approval for work whose scope and checks still apply. Use the ordinary plan or
scope review when the change needs a new approval. If one Work will keep the plan
current and produce the next result, show both paths in its proposed scope. An
edit to the plan outside that scope can block a first submission from the same
folder, even if another Work accepted the plan edit. Preserve both changes and
use the existing review, scope or replacement procedure when recovery requires
a new decision. When possible, accept a separate plan change before capturing
the next Work's baseline. An earlier approval is reusable only while its
recorded baseline is still valid.

For shorter work, draft its purpose, first result and any reusable working rules
the person needs. For a recurring report, suggest how to
keep source data and check the numbers. For software, suggest how to keep the
first version small and what to run before each result is reviewed. Offer to
save the outline in an existing document, or suggest one short project document
when needed. Show the intended changes. Include them in the proposed scope or
use the existing scope-change procedure for an already approved Work. Discuss drafts and recommended defaults
in conversation, and follow `guide work` for recording and
approval. File creation, dependency installation, Git setup and execution checks
belong to the applicable approved scope.


Submit the sealed pseudonym edit and open its V4 review before offering local restoration.
For an already submitted pseudonym Work, inspect the requested revision with
`scoped-git view WORK --revision NUMBER`. When the owner has selected that exact
review, invoke `scoped-git restore-review WORK --revision NUMBER --submission SHA256`
with the submission value from that revision. Colvia asks the owner locally and
saves the reviewed result there. Relay only the returned result ID and status.
