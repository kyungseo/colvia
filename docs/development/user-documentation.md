# Writing the Colvia user guides

These guidelines cover the repository READMEs, `manual/` and the guides shipped with the Colvia Preview. For the language of a particular page, see [Document language](document-ownership.md#document-language).

Write for someone who opened the page to make a decision or do one thing. Lead with the outcome, show a realistic request and explain what the reader gets back. Use a fresh chat, a changed file or a pending decision to show when a project record matters. Give a first-time reader the shortest path to a result. Put prerequisites before commands.

## Page roles

- `README.md` is the English repository introduction; `README.ko.md` is its Korean counterpart. The repository README introduces Colvia, shows a concrete task, then offers a first step. Cover the everyday scope, advanced or optional features, target environments and a link to the limits section, what changes on connection and what is preserved or lost on exit. Describe the human decision and relevant limits where they affect the example. Link to the manual for procedures.
- The first exercise guides the reader through one small project. Installation, updates, recovery and removal have their own page. Explain which changes affect one project and which affect other projects using the same operating-system account’s Colvia installation.
- Put implementation details in the architecture or operations reference. Move earlier exercise identities and results to development records; user pages link there when useful. Keep unfinished release checks and review logs in development records. Separate existing behavior, tested environments and future directions.
- Write English and Korean for their own readers. Keep examples, numbers, conditions, decision authority and destinations equivalent. Use natural language in examples and real commands in command blocks. Label an illustrative exchange instead of presenting it as observed output.

### Examples to consult when revising a guide

Use these pairs when writing new material or editing an existing passage. Choose wording that fits the reader and the record. Keep adding a pair here when it resolves a recurring ambiguity.

| If a draft says | Show the reader | Why |
| --- | --- | --- |
| “Changes were requested” | “The reviewer asked the agent to show the currency next to each amount.” | Name the requester, recipient and requested change when they are known. The reader may be someone other than the original reviewer. |
| “The email draft is scheduled” | “The reviewer accepted revision 2, so the prerequisite for drafting the email is met. Starting the draft is a separate decision.” | Identify the exact result and what its acceptance changes. Starting the draft remains a separate decision. |
| “A proposal is available” | “One proposal is waiting for your review. Ask to see revision 2.” | Give the count, the version and a next action the reader can take in the same chat. Label an illustrated chat reply as an example. |
| “Nothing sent yet.” / “아직 보내지 않았어요.” | “Colvia shares only the final copy you approve with the AI. It does not send the original.” / “Colvia는 원본을 AI에 전달하지 않으며, 사용자가 승인한 최종 사본만 전달합니다.” | In a copy preview, name the sender, the recipient and the approval that controls sharing. “The original stays on this device” describes storage and leaves transmission unclear. Keep a separate step for the actual approval. |
| “Continue in chat” / “채팅 이어가기” | “Copy with sources” / “출처와 함께 복사” → “Copied. Paste into your chat, add a question and send it.” / “출처와 함께 복사했어요. 채팅에 붙여넣고 질문을 적어 보내세요.” | Use this example when the portal copies selected excerpts and their sources to the clipboard. Reserve the success message for a confirmed copy. The reader chooses the conversation and sends the message. |

In Korean, “금액 옆에 통화 단위를 표시해 달라고 요청했습니다” leaves the requester and recipient implicit. When the record supports the roles, use “검토자가 에이전트에게 금액 옆에 통화 단위를 표시해 달라고 요청했습니다.” Use “내가” or “you” for a past decision only when the context establishes who made it. Apply the same distinction in captions, diagram arrows and alt text.

#### Give the reader one short request

Start with the result the reader wants. Explain separately what the user will see, what stays local and when a decision is needed. Use a real label from the installed interface for each action. A placeholder illustrates an input. Keep its label and any required format visible after typing.

| Short Korean example | What to explain beside it |
| --- | --- |
| “이 프로젝트 지식 포털 열어줘.” | Show where to check which folders are included, open a matching passage and return to the results. Distinguish searching locally from sending content to an agent. |
| “제안요청서를 가명 처리해서 요구사항을 정리해 줘.” | Show how to choose the original locally, review the proposed changes and stop before sharing. Only promise source references if the workflow requires and verifies them. |
| “받은 앱 파일을 Finder에서 두 번 클릭하세요.” | Place the application name next to the action it performs. Use the corresponding Windows action in a Windows guide. |

See [interface guidelines](interface-guidelines.md) for the checks to make before capturing a screen.

#### Current capability and a planned presentation improvement

This Korean example distinguishes an available query from a proposed improvement to how its results are presented.

Before:

> 지금도 한 Work의 결정과 그때 검토한 판을 찾아볼 수 있습니다. 앞으로는 결정 순서에 따라 당시 남긴 말과 나중에 덧붙인 설명을 한 장에서 구분해 읽기 쉽게 보여 주려 합니다.

After:

> 현재도 Work별 결정 이력과 당시 검토한 버전을 조회할 수 있습니다. 앞으로는 결정 순서에 맞춰 당시 기록한 결정 내용과 사후 추가 설명을 한 화면에서 구분해 볼 수 있도록 개선하려 합니다.

The revision names the available action and its objects directly: “Work별 결정 이력” and “당시 검토한 버전”. “당시 남긴 말” does not say whether it means a recorded decision or something said in chat, so the revision names “당시 기록한 결정 내용”. Avoid “메모” here: it is also the name of the separate progress-note feature. “당시” identifies the version reviewed at the time, rather than a version currently awaiting review. “개선하려 합니다” retains the exploratory status of the direction; “개선합니다” would sound like a firmer commitment. “한 화면” describes the proposed presentation, not an already available screen or a new way to store later explanations. “버전” follows the README wording here; elsewhere keep the established “판” for a submitted revision, as in “2판”.

## Conditions and evidence

State the available behavior and what the reader needs to do. Keep conditions that change a decision or action: prerequisites, authority, scope, recovery, destructive effects and known limits. Missing validation does not by itself mean a feature is unsupported; removing a caveat must not broaden a support or behavior claim.

Keep general environments and limits in `manual/en/reference.md#environments` and its Korean counterpart. Other pages link there. Pages for the earlier `.hrn` profile live under `manual/*/earlier-profile/`; the retained installed index is `docs/earlier-profile.md` in source. The `docs/README.md` generator refreshes the earlier-profile anchor links. Repeat a specific condition next to the action it changes, especially before deletion or disconnection. Do not scatter test histories or lists of unmeasured benefits through user flows. Keep necessary technical evidence and citations in the documents whose readers need them; this rule is not a reason to remove evidence from research or technical references.

Keep agent and operator contracts precise. An editorial pass on user guides does not change agent behavior, acceptance authority or the meaning of runtime records.

## Navigation

Use Korean then English at the repository entries and the two manual indexes. Link the alternate language and show the current language as text. Each guide begins with its title and a link back to its own language index. Finish sequential lessons with the next useful action. Reference pages return to the index or link to a related topic. Keep a stable anchor or a forwarding link when a section moves.

For the SQLite Preview, the installed entry is `distribution/foundation-guides/README.md`. The language indexes in the same directory lead to pages from `manual/`. The build’s `guide_sources` defines the installed names. Check language switches and relative links at those destinations. The installation page and platform install scripts are the official HTTPS links allowed in the shipped guides.

The earlier-profile builder uses `distribution/README-installed.md` and preserved copies of the earlier index and agent entries. It maps them to their original installed names. Prepare this inventory through the explicit earlier-profile source process. The public root README and active source docs index stay in the repository.

## Review before delivery

Check both directions: no claim beyond the capability definitions, and no caveat that does not affect the reader’s decision or action. Check links and anchors from the file where readers open them, including installed copies. Check both languages against the capability definitions and current evidence before changing a support claim. Render Mermaid, light and dark SVG, and Korean Markdown emphasis. Keep a public support promise separate from a development build or an isolated observation.

## Check affected guidance

[DR-0008 acceptance and activation](../decisions/DR-0008-development-record-and-documentation-checkpoints.md#acceptance-and-activation) records the accepted scope and effective date of these checks. The table helps identify which guidance and artifacts a change affects. [Maintaining](../MAINTAINING.md#evidence-reuse-and-selection) determines the depth and selection of actual checks by behavior.

Use the rows that match the affected surfaces.

| If the change affects | What to compare |
| --- | --- |
| A source-only explanation or navigation route | Check the changed prose and its rendering. Check equivalent English and Korean instructions for paired pages. For moved pages or sections, check outgoing links at the new location and incoming addresses and anchors from the earlier location. |
| A shipped guide or installed entry | Before freezing the candidate, compare the source with its generated guide, intended installed paths and per-platform packaging map. In each affected ZIP, verify the actual members, bytes and internal link destinations. Use Maintaining to select checks for the affected entry, update, repair or detach consumer. |
| Release-facing guidance | Compare affected instructions and support claims with the release notes and any existing changelog for the same release. Record publication or installation when observed and authorized. |
| A command, permission, recovery or support claim | Compare the implementation or actual help with the applicable evidence. Identify the architecture and build, filesystem and folder type, and command path when they affect the claim. For recovery, confirm the command and location of retained material. |
| A changed host test tool or operator instructions | The maintainer or designated operator checks invocation, byte encoding, approval file permissions, exit codes and log capture against the applicable runbook. |

Use the root `AGENTS.md` and `CLAUDE.md`, the instructions used by the actual project entry, and the installed guide or launcher help when a change affects agents. For people using the project, look at the paired root and manual pages, the documentation index, `CONTRIBUTING`, `SECURITY.md` and the applicable release guidance. Record the relevant surfaces, verified identities and any remaining limits in the owning development or release record. Store private environment details and original failures with the applicable evidence and runbook.
