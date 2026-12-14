# Colvia interface guidelines

People should be able to start with one short request. Colvia handles the steps and asks for decisions in the chosen display language. Use these guidelines when changing notifications, desktop windows, the knowledge portal or command output. Keep [user guides](user-documentation.md) aligned with the actions people can take.

## Display language

Let people choose Automatic, 한국어 or English. Apply their explicit Colvia choice across projects and retain it through updates. In Automatic, use the operating system's display language. Use Korean for Korean language tags such as `ko-KR` and English for other or unavailable languages. Region, keyboard, shell, browser, chat and document language do not change this choice.

- Use the same choice for the portal, local windows, notifications, prompts, human-readable output, recovery steps and accessibility labels. Keep an explicit report language local to that report. The agent can explain the next step in the language of the conversation.
- Offer a visible language switch in the portal. Preserve the query, selected source and reading position. A link must never change a saved preference or grant access to a folder or chat excerpt.
- Translate product-owned strings at the point of display. Preserve user text, filenames, search terms, evidence, masking decisions, restored content and identifiers. Use stable action codes for decisions. Keep machine-readable contracts independent of translated labels.

## What people need to know

Lead with the outcome, the effect on their files and one safe next action. Put technical details and identifiers behind the summary. Use stable status codes for scripts. Show the outcome of this attempt separately from the state of the whole Work.

For example, if the original is intact and an earlier review still exists, say “수정을 마치지 못했습니다. 원본은 그대로이고 새 검토판은 없습니다. 이전 검토판을 열어 이어갈 수 있습니다.” If the operation may have taken effect, say what remains unknown and how to check before repeating it. Never infer that the original is intact from an error alone.

| Surface | Interaction |
| --- | --- |
| System notification | Use a short message safe for a locked screen. Omit names, paths, project details and excerpts. Opening a notification only shows its details. |
| Work detail | Identify the revision the person opened and flag any newer version. Keep missing, unavailable and changed results distinct. A late response must not replace a more recent selection. |
| Pseudonymous copy | Show the next task in the title. Group repeated values and let people inspect individual occurrences. Show the change count, preview and undo path. Distinguish local edits from sharing the reviewed copy. Changes that affect the preview require renewed confirmation. |
| Knowledge portal | Show the search scope and whether chat excerpts are enabled. Adding a local folder does not grant chat access. Explain future additions and exclusions where the scope changes. Keep the query, selected result and reading position on return. Distinguish a match from a confirmed decision or accepted revision. |
| Approval | Name the action, target and effect immediately before confirmation. Closing, returning, pressing Enter during text composition and opening a notification must never grant authority. |

## Layout and input

- Prefer native controls, system fonts and the existing app identity. Use title, body and supporting text, with one prominent action. Start with 20–24 logical units of padding and 8–12 between controls. Keep status readable without color.
- Use persistent labels. A placeholder can show an example but must never contain a real name, path or secret. Keep required instructions visible after typing. Explain disabled actions, empty results and partial results beside the affected control.
- Focus the first useful field. Show focus and support Tab, Shift+Tab, Space, platform editing shortcuts, paste, Korean text composition and an unambiguous cancel path. Preserve input after recoverable errors. Never copy protected content automatically.
- Keep essential controls reachable with long filenames, small windows, larger text and light or dark appearance. Retain a readable fallback when rich presentation is unavailable.

## Verify the changed interaction

Use synthetic documents and the existing Work or installation run. Check the affected platform with keyboard and pointer, Korean and English text, and relevant scaling including 125%, 150% and 200%. Try a normal outcome, cancellation, stale data and recovery. Confirm what changed in the underlying files, what remained local and which action was authorized. Distinguish a design example, an automated check and a test of the installed application in the owning record.
