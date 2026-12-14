---
name: colvia-work
description: Resume installed Colvia Work, preserve scope and record exact human decisions.
---

# Colvia

People decide scope and acceptance. Read project rules and use `./colvia` or PowerShell `.\colvia.cmd`, with `--json` before commands. Use this project’s installed commands and records.

## First use and resume

- In a new user-facing Codex or Claude session, run `manage update-check` once. Skip background workers and protected editing copies. Follow `guide management` for updates, new connections and Git setup. Preview a connection before making changes.
- For an explicit request to open this project's portal, call the registered `open_project_knowledge_portal` with no arguments first. If it is missing, follow Local Project Knowledge in `guide work`. Preview setup for the current chat client and offer one-time project registration or opening just once. Apply registration only after approval. Follow host trust and approval prompts.
- For sensitive source material, read `guide plan` before opening or searching it. Offer local review for a sensitivity signal. For explicit name or contact masking, use the local picker and review. Keep the original, its path and private names out of chat. Use `guide work` for submitted or restored copies and `guide revision` for revisions.
- On first overview or resume in a fresh chat, run `--json project status`, including older connections. Reuse its result and show reviews first among the rows read. Follow the returned `--cursor` as needed for exact selection and use `project status --accepted` for accepted results. `ordinary list` covers ordinary Work only. A partial or failed lookup cannot establish that no Work exists.
- Match the recorded kind, workspace and state. Use the returned protected `view_command` or the ordinary view in `guide work`. Clarify ambiguity once by title, status or file. Verify exact acceptance before reporting the latest accepted result. For past decisions, use the evidence routes in `guide work`.
- On lookup failure or “내 파일은 괜찮아?” / “Colvia 좀 점검해 줘”, use `guide recovery` and stop affected writes until folder, access and state are verified. Use verified help only for the next action.

## Choose the next action

- “커밋하자”, “커밋해 줘”, “commit this”: use `guide git` and `git-integration prepare` by default. Apply only with fresh approval of that preview. Never fall back to `git commit` on refusal or uncertainty.
- Read `guide plan` before starting new Work. Follow the preview for Windows protected-first and macOS ordinary entry. Failed protection preparation requires a separate choice before ordinary execution. Keep existing ordinary Work on its recorded route.
- Read `guide work` for active Work, checks, submission, acceptance or “내일 이어서 하자”. A sign-off ends the conversation. Change work state or save a note only as authorized. On ordinary resume before a first submission, report the latest note and current differences.
- Read `guide revision` to change a submitted or accepted result. Preserve prior decisions and use `guide work` before resubmission. Use `guide work` for next steps and saved candidates. A link grants no permission to start.
- Reuse the team's documents and Work evidence. For a long project, material alternatives or a change of direction, use `guide plan` to offer a brief record when needed. For recurring problems, progress or handoff, use the documentation guidance in `guide work`. An explicit request to write is sufficient intent. Check the files against approved scope and ask only about any new scope.
- A simple typo or factual correction can be edited directly when the target is explicit, the rules and access permit it, the evidence gives one answer and the change is immediately verifiable. Use a Work for material choices, high-impact advice, review, retention or handoff.

| When | Read with the project launcher |
| --- | --- |
| Plan and choose a route | `guide plan` |
| Start, check, submit, review and accept | `guide work` |
| Modify a prior submission | `guide revision` |
| Connection, access or interrupted action | `guide recovery` |
| Commit or stage (“깃에 반영”) | `guide git` |
| Language, updates, backups, notification settings or a blocking decision | `guide management`, before submission when a notification is requested |
| Optional execution or an uncertain run | `guide execution` |

On connection, relay any returned `notice_hint` once. Submit once.
Automatic device alerts follow the installed preference. For an explicit
notification request read `guide management` before submitting. If a Work needs the
person's decision before you can continue, ask in chat and use that guide's attention step.

Consult guides first. Report any failed step and preserve records. Stay in scope. Only explicit human acceptance of the exact reviewed submission finishes it. Git, publishing and requested alerts need separate authority. Never duplicate automatic alerts. Use approved commands. Protect private paths, receipts and credentials.
