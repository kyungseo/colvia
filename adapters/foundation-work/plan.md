# Propose a new Work

In the first plan and each revised plan, show the title and intended result, Work mode, files to change and any material exclusions, and how the result will be checked. State when the project files will change. Even a one-line plan needs the scope and check. Keep private paths and sensitive inputs local. Before execution, obtain human approval of this specific plan unless it is already covered by valid authorization. Starting the Work does not accept the result or authorize a commit.

## Start a new Work

On Mac and Windows, preview new file edits with the connected launcher's
`--json work preview WORK`. Use `--title`, `--target` for existing files, `--add`
for new files, `--delete` or `--rename FROM TO` as appropriate. The preview is
read-only. Existing Works keep their recorded modes. Short questions and
eligible direct corrections still follow the startup guide.

- `ordinary-proposed` is the default. You may specify `--kind ordinary`.
  Before editing, explain that ordinary Work changes the project directly
  before acceptance. Declining a result or a failed submission leaves edits
  in place. Never promise an automatic rollback. Preserve unrelated edits.
  Confirm the files, checks and exclusions. Use `ordinary plan` with the
  approved `--path` entries, title, goal and checks only when authorized.
  For a large project, relay `plan_wait_notice` before recording the plan.
  A Git count may omit untracked files. If size is unknown, mention that
  planning can take minutes above 10,000 files. Do not scan again to count.
  On Windows, mention protected Git Work as a separate option if ready.
- `ordinary-unavailable`: stop and explain the blocker. Never bypass a
  failed Git, file or policy check or start an unrecorded edit.
- If the person requests protection or says “원본 건드리지 말고” or “leave
  the originals untouched”, request `--kind protected --agent-kind codex`
  or `--kind protected --agent-kind claude-code` for the chosen agent.
  For sensitive copies follow the local review below. Use `--pseudonym`
  on preview and plan. Include the actual check inputs and arguments
  except for the built-in copy check. See `work preview --help` for flags.
  If protection or the copy is unavailable, stop and ask how to meet the
  requested protection. Never offer or start direct edits, even if an older
  preview includes an ordinary option. Never open a private original.
  Without Git, see `guide management`. A preview never authorizes setup,
  plan recording or execution.
- `protected-proposed`: show the actual changes, checks, protection, network
  limits and compatibility notice. For a Mac Claude Code pseudonym proposal,
  include the returned `sign_in_check.notice` with the scope before asking for
  approval. Explain that one short sign-in request uses the personal subscription
  and carries no document, name mapping or project path. Include it in the same
  approval as the task. Approval of the copy alone is insufficient. Wait for
  permission to execute before performing the check in `guide work`.
  When `login` is `not-checked`, explain
  that the preview did not check protected Work sign-in. Before recording
  the plan, use a current confirmation from the connection preview or
  the person who signed in for this provider in this installation. A tool
  preview reporting `ready` confirms tool setup only. For setup, use the
  preview command for the exact Work mode (including `--pseudonym` when
  present). Obtain approval before preparing tools. Finish setup before
  sign-in. On Windows, a provider shares sign-in across modes in one installation.
  If sign-in is still needed, show the returned `login_command` after
  `.\colvia.cmd` on Windows or `./colvia` on Mac in the connected folder.
  The person signs in directly.
  Wait for success. Never collect authentication codes or copy credentials.
  With authorization to record this exact
  protected plan, use `scoped-git plan` with the same inputs and agent kind.
  Omit the preview-only `--kind` and `--network` flags. Follow `guide work` for
  approval and start.
- `existing-work`: open the existing record using its returned command. If
  more than one route is shown, match the intended Work before changing it.
- `protected-inputs-required`: fill what the conversation already supplies;
  ask only about a missing fact that changes the proposed scope or checks.
- `protected-tools-setup-required` or `protected-unavailable`: show the reason
  and next available preparation. Follow `guide recovery` or the returned
  tool preview. Resolve the blocker before previewing again.
- Older commands with provider, checker or network flags and no `--kind`
  still preview protection. An `ordinary-choice-required` result does not
  authorize a mode change. Follow the protection request above. For an
  unrelated new file edit, preview again without protected options.

## Use a sensitive source document

Offer a local review for sensitive material. Never read the original.
Follow the requested outcome. No special wording is required. If they want
text to paste into a chat or want to restore a reply, use the local route.
If they want the agent to prepare a file from a sensitive document, follow
the protected Work steps. Do not ask them to choose again when that is clear.
Only if the outcome is unclear, ask in their language, for example,
“Would you like text to paste into a chat, or a finished file?” or
“채팅에 붙여 넣을 글이 필요하세요, 아니면 결과 파일로 만들어 드릴까요?”
Do not prompt on routine documents. Do not ask for an attachment.

### Copy for ordinary chat

- On an explicit request, use the connected launcher with `pseudonym review`.
  A plain folder works too. The owner selects the source and edits, approves,
  copies or saves the text locally. Chat and clipboard sync can share this
  content outside the device. There is no Work isolation in ordinary chat.
- For follow-up masking or to restore a reply, use `pseudonym recent` to let
  the owner choose, or `pseudonym reopen COPY_ID` to reopen a known copy in
  the same project. The owner checks the document and pastes a reply or
  selects a text file locally. Return only status and copy ID. Never inspect
  the clipboard, the local window, paths, originals, mappings or restored text.
  Never paste or transmit for the person. Approval does not authorize Work.
  Do not switch to this route to bypass a protected Work requirement.

### Protected Work

- Do not open, upload, search, quote, or ask for the path, private names, or any
  password of the original. The owner chooses the original outside the project,
  enters any real names, and reviews the copy in the Colvia window. If the
  protected setup is unavailable, explain what the user can do from the
  installed preview. Keep the source local while the user decides.
  Never switch routes automatically. If mentioning a separate chat copy,
  explain that ordinary chat does not prevent the agent from reading other
  files. Keep originals and restored results outside the project. Wait for
  an explicit choice. A local copy does not authorize file edits or a change
  to the protection required for an existing request.
- Before any protected picker or reuse request, run the connected launcher's
  `--json work preview WORK --kind protected --agent-kind AGENT --pseudonym --target PATH --title TITLE`.
  Replace AGENT with the selected `codex` or `claude-code`. If unclear, ask.
  Use a short, non-sensitive title and one Markdown output at the project
  root, such as `summary.md`. Keep this Work, agent and target throughout.
  Include the requested check, if any. Never supply a private source path.
- Only `state` = `pseudonym-owner-selection-required` permits a new protected copy window.
  Stop for Mac Codex or an unsupported Windows configuration. On missing
  or failed checks, resolve the blocker before previewing again. Never switch
  agents or fall back to ordinary edits. If the person chooses a new agent,
  preview again with that choice. For `existing-work`, inspect that record.
  If a copy is already approved for this Work and target, follow the preview
  without reopening the picker. Approval does not establish delivery.
- When the local Windows picker cannot verify the selected file's path, have
  the owner keep the original and select the actual file outside the project.
  If needed, they can save a separate copy in an unsynced local NTFS folder
  and choose it in the same request. Confirm that this attempt sent no copy.
  Keep the original and its path out of chat.
- Only for `pseudonym-owner-selection-required`, use the connected launcher
  with `scoped-git request-copy WORK --target PATH`.
  If the starting folder is already known locally, add `--from-directory DIRECTORY`.
  This opens the picker in that folder. Let the person select the source and
  approve the copy. Do not ask for a private path in chat.
  The owner can stage multiple name and mask changes, remove mistakes from
  their lists and apply each list at once. Discarding a list returns to the
  same preview with the earlier choices. Sending still requires approval.
  For “이 문서를 가명 처리해서 요약해 줘”, propose `summary.md`.
  Describe only the result in the Work ID, output name and title.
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
  content. Keep the same `--agent-kind` on both preview and plan. The preview
  shows whether the target is new, untracked, or already tracked. Present the
  actual scope, including any `sign_in_check.notice`, and ask for the usual Work
  approval before starting. A locally
  approved preview is permission to use that copy within the approved Work.
  A checked result reaches the project only after acceptance of its review.
- “이걸 바탕으로 구현 계획서도 만들어 줘” uses a separate Work for the new output.
  Preview that new Work first. Only for `pseudonym-owner-selection-required`
  and an unambiguous earlier approved source and Work, use
  `scoped-git request-copy NEW_WORK --target NEW_PATH --reuse APPROVED_WORK APPROVED_TARGET`
  so the person can review the same names and masks again. Keep both Work
  approvals and future revisions independent.
- If the window closes, preview the same request again before reopening. If the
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
