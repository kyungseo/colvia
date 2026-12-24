# CHORE-20261212-001 · First external contribution

## Scope and baseline

On 2026-12-12 the Owner selected bilingual contribution onboarding and preparation of follow-up work. Driver Codex. Source base `ad122361f2068523db150d4d6aca89d6b3e1fd90` with existing README changes (Git blobs `8aa8cb9b84f10b242600161fe99bc13bb74484ec` EN, `55d7610682060438ec11cc0b8fbe25a55d242a0c` KO). Initial development index `f5d7bf82ca5cc26d97e0dcaa6e18b542055de4ec`. Existing contribution entries, [ownership guide](document-ownership.md), [workflow](WORKFLOW.md) and [maintenance criteria](../MAINTAINING.md#validation-frequency-and-native-timeouts) remain the basis.

Plan v1 covers public source guidance, GitHub forms, conduct and a small hosted PR check. The portal UI is outside the diff. No product or installed manual changes, rule activation, repository settings, remote issues or publishing. The Owner decides acceptance, merge and distribution separately. Use one bounded local pass per affected change, rerun affected failures and stop for unexpected writes, credentials or uncovered scope. Hosted job timeout is ten minutes. Verify the first path, links, rendering, forms, public disclosure and the synthetic checks. Two authorized tool-free reviews are bounded to 165 seconds per request. R0 reviewed the plan summary only. Private operational metadata stays outside this repository.

## After release

The Owner requested this follow-up list on 2026-12-12 against the baseline above. No listed governance option has been activated.

- **Before opening the first issues.** The maintainer checks the public default branch, both languages, issue chooser, blank questions, PR text, private security route and conduct route. Publish only still-relevant [starter issues](#starter-issue-drafts) with approval. Confirm the actual public 0.7 features first.
- **First PR.** Review workflow changes before approving execution from forks. Check a synthetic fork PR on a hosted runner, its read-only permissions, pass and failure behavior, and a docs-only PR. Keep untrusted work away from personal machines, signing and deployment. Do not require a path-filtered check across all PRs. Consider a required check only after it runs reliably and can report on every required PR. Review pinned actions and interpreter maintenance when support changes.
- **First external submission.** Check authorship, reused licenses and notices, employer permission when relevant, and consent for credits. Thank testers, translators and reviewers by their chosen public handle at release. Evaluate [DCO 1.1](https://developercertificate.org/) before requiring a sign-off. Document public email retention, no-reply use, CLI and web contribution paths, and how to fix a missing sign-off first. Revisit a CLA with appropriate advice before special corporate or dual licensing. No current mandate for either.
- **Repeat participation.** Invite a willing contributor to review a specific area before granting any write access. With reliable coverage, consider CODEOWNERS, reviewer succession, access removal, an independent conduct contact and appeal path. Document decision authority, conflict handling and release responsibilities before expanding privileges. Consider Discussions only if support volume warrants it.

## Starter issue drafts

Each item has one deliverable. At publication, check for duplicates, link the named file, include the expected result and offer maintainer help. Use invented data only.

| Suggested label | Question or task | Starting point and completion |
| --- | --- | --- |
| good first issue | Can you follow the revision example in a fresh fork? | [First contribution](first-contribution.md). Identify the first unclear instruction, supply its replacement and verify the link and command. |
| good first issue | Improve one translated instruction | [English](../../manual/en/README.md) and [Korean](../../manual/ko/README.md). Compare a button with one actual dialog and propose wording for the same action. |
| help wanted | Check keyboard navigation at 150% on Windows | [Interface guide](interface-guidelines.md). Report version, scale, focus order, search Enter and cancel behavior with fake text. Confirm no accidental send. |
| help wanted | Add an example for search after a decision changed | [Portal tests](../../tests/test_knowledge_language.py). Use two synthetic revisions, verify selection survives language switching and an excluded document stays out of results. Agree on any scope change first. |
| help wanted | Protect an intentionally visible repeated value | [Review session](../../src/colvia/pseudonym_review_session.py). Discuss the boundary in an issue first. Propose a synthetic case where only one of two identical occurrences is selected. Check preview, cancellation and retained masking after restoration. |

## A public development example

The [synthetic revision exercise](first-contribution.md) demonstrates a test already in source. For the first real demonstration after 0.7, choose one small public documentation fix in a separate clean project and agree on its scope. Use the public issue, plan, approval, change, request for revision, accepted revision and PR as the chain. Cite the real acceptance record only after verifying the exact revision. If acceptance is missing, say so. A merged PR alone cannot establish Work acceptance.

Write a short standalone account of the problem, trade-off, decision and reproducible check. Link only public paths. Use a new sanitized sample if historical evidence cannot be disclosed, clearly labeled as a reconstruction. Keep private history, personal or organizational identifiers, private links, credentials, machine paths, original logs, sensitive documents and local stores outside the repository and outside any public portal example. Review text, metadata, links and captures for disclosure before asking for publication approval.

## Local verification and review disposition

On 2026-12-12, the development index changed only by adding one navigation entry and one future-work pointer (Git blob `6b77e3a97a0d062e92ec66804d86793b62fcea96`). The scope covers two README inserts, two contributor guides, one bilingual exercise, one conduct page, five GitHub files, this record and the index. No installed content changed. The issue drafts are unpublished.

- Mac, GIL CPython 3.14.7. With `PYTHONPATH=src:tests`, the approval and second-revision examples each passed one test. The record check passed 11 tests. The workflow set passed 15 tests including those examples, outside-scope refusal and resumption. These counts overlap. This does not establish hosted execution, PowerShell behavior, Linux support or installer behavior.
- Local GFM rendering and link checks, YAML parsing and manual workflow inspection cover source guidance. The default branch already accepted private security reports when checked. The action commits were resolved from their official version tags. GitHub rendering and fork permissions still require the post-release checks above.
- R0, plan summary. Accepted separation of product changes, private vulnerability routing, attribution and rights guidance, read-only workflow with pinned actions and cancellation, and disclosure of example limits. This is original conduct text. Use platform reporting until independent moderation is available.
- R1, static review of public additions before editorial follow-up (SHA-256 `ecff57ba013ae6955d0bfd6067a80cc6b106fc6ec3a39bda095b1aaca7c685f1`). Accepted the reporting limits, parallel rights language, sign-off distinction, direct security and Windows links, Korean command, 3.14 exercise with an exact tested baseline, environment limits and issue-first masking discussion. Retained the source baseline and check limits required by the source workflow. The reviews did not run code. Final editorial changes were checked by the Driver. Owner acceptance and publication are pending.
