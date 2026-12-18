# Product principles

Start with a task a person can describe in a sentence. What decision would they struggle to make if they used their preferred agent on its own? Use the [report example](../../README.md#core) to compare the two paths.

## What should the person be able to tell?

| User question | What to preserve | How to check a proposed change |
| --- | --- | --- |
| Did the task grow beyond what I approved? | The approved scope, proposed changes and the user's decision. | Ask for a report, then introduce a reason to edit the source data. Check how the user sees and approves the change in scope. Explain when files can change for each Work type. |
| What did the agent actually check? | The submitted revision, the checks the agent reported, any independent evidence and the user's acceptance as distinct facts. | Submit a report without a totals check. The user should be able to identify the gap and request the check. A submission or acceptance alone proves nothing about the totals. |
| Can I pick up where I left off? | The plan, changes, reasons the user provided, accepted revision and next action when available. | Reopen the project in a fresh chat. Try a different supported agent or interface. Can the user find the accepted revision and its rationale without pasting the conversation? Leave missing reasons unknown. |

<a id="project-rules"></a>

## What must remain true when another tool is active?

1. Require a human decision on scope. In ordinary Work, distinguish direct edits from what enters a review. Keep protected execution isolated.
2. Bind acceptance and application to the reviewed revision. Recheck inputs that establish identity, authority and file safety. Preserve prior evidence when a check stops.
3. Report the checks performed and what remains unknown. An exclusion is a path-level observation with unknown authorship. It grants no authority.
4. Respect the user's environment. For every new refusal, name the specific guarantee lost if work continues. Compare unrelated activity with the same activity affecting a required input. Never require a quiet machine or a particular editor. Reject ambiguous ownership boundaries, unsafe paths and unverified execution. A first-party bundled artifact can require an exact digest. A user-managed tool needs verified origin, compatibility and a fresh execution check. Keep exact identity for an already approved operation.
5. Explain how to resume. Retry a transient read only before side effects. For an uncertain write, show how to check its outcome before any further action.

## Which decisions belong to the project?

People and teams choose their development process, quality standards, review roles and document formats. They may already have an agent harness with its own instructions and checks. A project with no such setup should be able to start small.

When proposing or reviewing a feature, use these questions in the existing design discussion.

- **What does the project already do?** Look for an existing instruction, check, review or document that meets the need. Reuse it where access permits. Offer a template or an extra report as a choice. A team can require its own report without making that report a prerequisite for everyone.
- **What does each new requirement protect?** For each mandatory prompt, file or check, identify the decision or protection lost if it were removed. Keep checks for approved scope, access to private data and the exact revision under review. Remove duplicate steps when those protections still hold.
- **What can the agent actually verify?** Preserving a team’s rules does not prove a worker read them or ran the checks. If a required check cannot run within the approved scope, identify what remains unverified and explain how the user can proceed. Never grant access, bypass a check or claim compliance on the user’s behalf.

For example, a project may already run its tests through one command. Use that command when authorized and report what it checked. Requiring the team to install a second test runner or transcribe the output adds work without improving the evidence.

Use the [project workflow scenarios](regression-testing.md#project-workflows) when a change affects these decisions.

## Where should a feature live?

1. **Try the agent first.** Run the task using its built-in features. If the agent already handles it well, use that path. When native support is likely to improve soon, prefer a small, reversible integration over building a second implementation.
2. **Identify the gap that matters across tools.** For example, an agent can resume its own conversation. Colvia can help a different agent identify the exact revision a person accepted. Build only the part that preserves a decision, protects user data or helps someone resume the project. A possible future feature cannot satisfy a protection needed today.
3. **Compare the effort for the user.** Count repeated explanations, prompts and manual steps. Keep ordinary requests conversational. Ask for a decision when scope, disclosure or acceptance changes. Preserve protection checks even when simplifying the steps around them.
4. **Revisit the choice as tools evolve.** If native support closes the gap, simplify or retire the overlap. Check that users can still retrieve existing decisions and files, understand what changed and keep the same protections.

Keep personal records separate from project files. For a handoff, let the user choose what to write into a document that remains readable after disconnecting Colvia. See [project handoffs](../../manual/en/work.md#project-handoff) and [regression scenarios](regression-testing.md).
