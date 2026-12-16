# Product principles

Start with a task a person can describe in a sentence. What decision would they struggle to make if they used their preferred agent on its own? Use the [report example](../../README.md#core) to compare the two paths.

## What should the person be able to tell?

| User question | What to preserve | How to check a proposed change |
| --- | --- | --- |
| Did the task grow beyond what I approved? | The approved scope, proposed changes and the user's decision. | Ask for a report, then introduce a reason to edit the source data. Check how the user sees and approves the change in scope. Explain when files can change for each Work type. |
| What did the agent actually check? | The submitted revision, the checks the agent reported, any independent evidence and the user's acceptance as distinct facts. | Submit a report without a totals check. The user should be able to identify the gap and request the check. A submission or acceptance alone proves nothing about the totals. |
| Can I pick up where I left off? | The plan, changes, reasons the user provided, accepted revision and next action when available. | Reopen the project in a fresh chat. Try a different supported agent or interface. Can the user find the accepted revision and its rationale without pasting the conversation? Leave missing reasons unknown. |

## Where should a feature live?

1. **Try the agent first.** Run the task using its built-in features. If the agent already handles it well, use that path. When native support is likely to improve soon, prefer a small, reversible integration over building a second implementation.
2. **Identify the gap that matters across tools.** For example, an agent can resume its own conversation. Colvia can help a different agent identify the exact revision a person accepted. Build only the part that preserves a decision, protects user data or helps someone resume the project. A possible future feature cannot satisfy a protection needed today.
3. **Compare the effort for the user.** Count repeated explanations, prompts and manual steps. Keep ordinary requests conversational. Ask for a decision when scope, disclosure or acceptance changes. Preserve protection checks even when simplifying the steps around them.
4. **Revisit the choice as tools evolve.** If native support closes the gap, simplify or retire the overlap. Check that users can still retrieve existing decisions and files, understand what changed and keep the same protections.

Keep personal records separate from project files. For a handoff, let the user choose what to write into a document that remains readable after disconnecting Colvia. See [project handoffs](../../manual/en/work.md#project-handoff) and [regression scenarios](regression-testing.md).
