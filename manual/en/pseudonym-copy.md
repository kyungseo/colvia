# Work from a request for proposals without uploading the original

[User guide](README.md) · [한국어](../ko/pseudonym-copy.md) · [Retention and removal](records.md#pseudonym-retention)

## 1. Start with one request

Ask your usual agent in a [connected project](install.md).

> Use a pseudonym copy of the RFP to draft requirements.md.

Choose the original in the Colvia window on your device. Once you approve the scope and the copy, the agent drafts the requirements from that copy. You can review the result and restore names in the revision you choose.

**Keep the original, its path, real names and the mapping out of chat.** Even a folder name can identify a client. Creating a copy later cannot recall information you already sent.

To check first, ask “Can I use a pseudonym copy here?” Check your device and agent in [supported environments](reference.md#protected-git-environments) and the Work preview. If unavailable, switch to a supported setup and keep the original out of chat. Korean labels below identify controls in the local window.

If the result file is missing, Colvia shows the scope needed to create it. For an existing file, it starts from the current contents. The project file changes when you accept the reviewed result.

### Make a practice document

Save a two-slide presentation **outside the project folder**. Use text boxes so the words can be extracted. All the details below are fictional.

| Slide | Text to enter |
| --- | --- |
| 1 | Blue Island Store limits failed orders to 3 retries. Contact demo@example.org. The internal server is sample.invalid. |
| 2 | The public example also uses sample.invalid. If the last retry fails, Operations checks the recovery result. |

For practice, mask only the first occurrence of the address. For a real internal address, check every occurrence. One remaining mention can still identify it.

## 2. Choose the original on your device

Choose the RFP you saved outside the project in the “어떤 문서로 작업할까요?” window. Colvia reads the original on your device.

Colvia applies its suggested masks and shows the copy in “에이전트에 보낼 사본을 확인해 주세요” (Review the copy for the agent). This step also opens when no automatic candidates were found. It shows the file, masks, name changes and parts it could not read.

## 3. Review and adjust the copy

1. Read the preview to the end. When it has multiple sections, select “다음 구간 확인” (Review next section) until you reach the last one.
2. Select “자세히 고치기” (Make adjustments) if needed. In “이름 바꾸기” (Change names), enter Blue Island Store in the first field and Organization A in the second. You can also see the locations of automatic masks.
3. Search for sample.invalid with “직접 찾아 가리기” (Find text to mask). Select the internal server occurrence and apply the selection. Internal addresses, server names and extensions may need manual review.
4. Check the copy again. The pseudonym, the three-retry limit, the Operations condition and the public example should remain. The email and internal server should be masked. Check flagged omissions against the original. You can restore changed names later. Masks remain in the restored document.
5. Select “이 사본으로 계속” (Continue with this copy). Review and approve the Work scope before the copy goes to the agent.

If you closed the window before delivery, reopen the same request and choose the same source. Colvia shows your earlier mask choices in the preview and asks you to approve the copy again.

## 4. Check and refine the requirements

Open `requirements.md` in the review. Look for these two points in the practice document.

| Requirement | Source to check |
| --- | --- |
| Retry a failed order up to three times. | Slide 1 |
| If the last retry fails, Operations checks the recovery result. | Slide 2 |

Colvia asks the agent to cite the original slides or pages and flag marked omissions. If a reference is missing, ask “Add the slide number to each requirement.” Check any missing images, scans or tables against the original on your device.

Keep using pseudonyms in follow-up questions.

> Who checks the result if all three retries fail?

Look for Operations on slide 2. To make that responsibility more visible in the document, ask for a change.

> Give the Operations check its own section.

Approve the change in scope and check the new revision.

> Use the same material to write an implementation plan in implementation.md.

The plan gets a separate Work. Check the original and mapping in the local dialog before approving reuse. You can keep refining that document with requests such as “Add a recovery test.”

## 5. Restore names in one revision

> Show me the latest revision of each document.

Check each Work’s title, file, revision and contents. The `V4` label identifies a review. You don’t need to edit a document four times.

> Restore the names in just the requirements and save that copy.

Check the file, revision and destination in the local confirmation window before saving. Open the saved document yourself. The original name should now appear in place of `Organization A`. **Manually masked addresses and automatically masked contacts stay masked.** To restore the plan as well, select its revision separately.

Chat receives a save status and result ID. Review and accept any changes you want to apply to the project separately.

## If you get interrupted

> How far did we get with the requirements?

Check the existing Work for delivery, review, local save and project changes before retrying.

| What happened | What to do |
| --- | --- |
| You closed a window before delivery | Ask to reopen the same local request. If the copy was already sent, check the existing Work first. |
| Some pages couldn’t be read | Check the last reported location and export the missing section again as readable text. |
| The size limit was reached | The approved copy and the output document can each be up to 128 KiB. Split the source by section or use separate Works for the outputs. For an edit over 20 KiB, ask for smaller edits. |
| The response stopped or the save status is unclear | Reopen the same Work and check the review and local save status before repeating any action. |
| The Work ended during editing without a new review | Check project changes and copy delivery separately. If the local save is unconfirmed, check on your device. Resolve the error before starting a new Work as directed. |

See [what to check for each format](work.md#pseudonym-copy). A records export excludes the original, mapping and restored file. Removing only the app and reinstalling it under the same account leaves the mapping in place. Version 0.7 has no separate mapping list or individual mapping deletion.
