# Propose a new Work

In the first plan and each revised plan, show the title and intended result, Work mode, files to change and any material exclusions, and how the result will be checked. State when the project files will change. Even a one-line plan needs the scope and check. Keep private paths and sensitive inputs local. Before execution, obtain human approval of this specific plan unless it is already covered by valid authorization. Starting the Work does not accept the result or authorize a commit.

## Start a new Work

On Windows, use the connected project's read-only `--json work preview WORK
--agent-kind codex` or `--agent-kind claude-code`, matching the host already in
use. Include the available title, edited/added/deleted/renamed paths, check
inputs and actual checker arguments. For a pseudonym Work with the built-in
check, leave the check inputs and arguments out of both preview and plan. Read `work preview --help` for the exact
flags. For a new folder without Git, see the first connection in
`guide management`. Ask whether to prepare Git when it is needed for the
protected route. A connection preview, a tool inspection and a Work preview
grant no permission to write a plan, install tools or start a Work.

- `protected-proposed`: show the actual changes, checks, protection, network
  limits and compatibility notice. When `login` is `not-checked`, explain
  that the preview did not check protected Work sign-in. Before recording
  the plan, check that any existing sign-in is current for this provider
  in this installation. Use the preview command for the exact Work mode
  (including `--pseudonym` when present). The provider shares sign-in across
  modes in one installation.
  If sign-in is still needed, show the returned `login_command` after
  `.\colvia.cmd` in the connected folder. The person signs in directly.
  Wait for success. Never collect authentication codes or copy credentials.
  With authorization to record this exact
  protected plan, use `scoped-git plan` with the same inputs and the actual
  agent kind, then follow `guide work` for approval and start.
- `existing-work`: open the existing record using its returned command. If
  more than one route is shown, match the intended Work before changing it.
- `protected-inputs-required`: fill what the conversation already supplies;
  ask only about a missing fact that changes the proposed scope or checks.
- `protected-tools-setup-required` or `protected-unavailable`: show the reason
  and next available preparation. Follow `guide recovery` or the returned
  tool preview. `ordinary-choice-required` allows presenting ordinary Work as
  a separate choice. Proceed with ordinary Work only after the person chooses
  it and authorizes the presented plan. A failed or declined protected route,
  a closed owner window and missing data grant no ordinary start.
  Never suggest switching modes for a pseudonymous copy, a failed Git or
  policy check, or an unknown error. Keep the original request and preview
  again after the problem is resolved. Offer an ordinary alternative only
  when the preview explicitly supplies `ordinary_command`.

On macOS, propose ordinary Work for normal requests. For an explicitly
requested protected flow, use its read-only preview and verify support. An
existing ordinary Work on any platform continues under its existing record.
Short questions and eligible direct corrections still follow the startup guide.

## Use a sensitive source document

Treat a stated sensitivity concern (“민감정보가 있어” or “this file has confidential
details”) as a reason to offer local review before opening the source. Start
with the requested result: “Colvia can prepare a copy on this device so you can
review any names and masks before I use it.” Ask once whether to open local
review if the person has only flagged sensitivity. If the person already asks
to hide customer names or work from a guarded copy, open local review without
an extra chat confirmation. A routine document request needs no privacy prompt.

- Do not open, upload, search, quote, or ask for the path, private names, or any
  password of the original. The owner chooses the original outside the project,
  enters any real names, and reviews the copy in the Colvia window. If the
  protected setup is unavailable, explain what the user can do from the
  installed preview. Keep the source local while the user decides.
- When the local Windows picker cannot verify the selected file's path, have
  the owner keep the original and select the actual file outside the project.
  If needed, they can save a separate copy in an unsynced local NTFS folder
  and choose it in the same request. Confirm that this attempt sent no copy.
  Keep the original and its path out of chat.
- Use the connected launcher with `scoped-git request-copy WORK --target PATH`.
  If the starting folder is already known locally, add `--from-directory DIRECTORY`.
  This opens the picker in that folder. Let the person select the source and
  approve the copy. Do not ask for a private path in chat.
  Choose one project Markdown output per Work. When the person has not named a
  file, propose a clear name such as `requirements.md` or `implementation.md`.
  The owner can stage multiple name and mask changes, remove mistakes from
  their lists and apply each list at once. Discarding a list returns to the
  same preview with the earlier choices. Sending still requires approval.
  The Work identifier and target describe the result, not the source.
  “이 문서를 가명 처리해서 요약해 줘” can start with one approved summary,
  for example `summary.md`. Use a short title that does not mention the
  original name, location or private contents.
- If the response says the copy is already approved, check the existing Work
  for delivery and review status before retrying. Approval on this device
  does not establish delivery. If no Work was recorded, continue with its
  preview and ask for the usual scope approval.
- When the local response is approved, use the same Work and
  `--pseudonym --target PATH` with Work preview and plan. Unless the owner
  specified a project check, omit both `--input` and `--arg` in both commands.
  Colvia supplies a built-in format check. Do not look for or create a check
  script. If the owner requested a custom check, confirm both the command
  and its inputs. Never silently replace it with the default.
  After the local review window closes, check its response. Show the scope
  in chat or the terminal. For the built-in check, explain that it covers
  one nonempty UTF-8 Markdown file up to 512 KiB. The owner reviews the
  content. Select the eligible installed agent for this OS using `--agent-kind` when needed. The preview
  shows whether the target is new, untracked, or already tracked. Present the
  actual scope and ask for the usual Work approval before starting. A locally
  approved preview is permission to use that copy within the approved Work.
  A checked result reaches the project only after acceptance of its review.
- “이걸 바탕으로 구현 계획서도 만들어 줘” uses a separate Work for the new output.
  When the earlier approved source and Work are unambiguous, use
  `scoped-git request-copy NEW_WORK --target NEW_PATH --reuse APPROVED_WORK APPROVED_TARGET`
  so the person can review the same names and masks again. Keep both Work
  approvals and future revisions independent.
- If the window closes, the same request and original can resume. If the
  original has changed, follow the product guidance to choose it in a new
  Work. An unreadable or locked document stays local. Ask the owner to prepare
  a readable copy on this device and then choose it through the picker.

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

When the conversation reaches an important trade-off, a longer-term change of
direction or a confirmed decision, offer one short line before the person asks
for a record, such as “Shall I capture the reason and its impact in the plan?”
If the person declines or defers, continue the Work under its existing
authorization and let the offer rest.

### Keep the project understandable in its own files

Start with the project entry and the team's existing documents, then use Work
history for evidence that is available to verify. Update or link existing
content. If the team has no convention, propose only the file needed now. A
longer project may start with `PLAN.md`. A separate `STATUS.md`,
`HANDOFF.md`, `briefs/` or `decisions/` can wait until it serves a real
need. A single file can cover status and handoff. Include any new folder or
index change in the scope before writing.

| Conversation | Where to keep what matters |
| --- | --- |
| Start a longer project | Use the plan for the goal, completion conditions, milestones, current stage, first or next action, and remaining decisions. |
| Compare important options | Use the team's brief or a section of the plan for the question, alternatives, criteria, trade-offs, risks and your recommendation. Keep unchosen options and open questions marked as proposals. |
| Choose a direction or replace an earlier one | Use the decision record for the confirmed choice, the person's stated reason, impact on files or later work, and when to revisit it. Preserve the earlier decision and why it was made. Link the successor in both directions where the files' scope permits. |

A person's explicit decision is the basis for marking a choice as adopted. Use
the reasons already given and leave missing reasons open. Separate the agent's
checks or recommendation from the person's decision. Keep proposal, adoption,
review acceptance and actual application distinct. Policy adoption, Git
actions, publishing, search scope and chat excerpts each use their existing
permissions. A request to write or an existing approval that covers the exact
changes needs no repeat question. Declining a short offer leaves the current
Work available. Small corrections and greetings need no document offer.

Write the outcome and reason in ordinary language. Link the human-readable
project files with relative paths and keep any private Work reference
supplementary. Give enough context in the text to understand the decision if
an external reference or personal record is unavailable. Use supported,
approved summaries of evidence. Exclude private source text, credentials,
pseudonym mappings, chat transcripts and full trial logs.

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
For an ordinary proposal, `ordinary plan` writes a plan record. Run it only
with authorization for that write and follow `guide work`.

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

For submitted pseudonym results, use `guide work` for review and local restoration.
