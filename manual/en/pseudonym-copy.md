# Work from a request for proposals without uploading the original

[User guide](README.md) · [한국어](../ko/pseudonym-copy.md) · [Retention and removal](records.md#pseudonym-retention)

## 1. Start with one request

Ask your usual agent in a [connected project](install.md).

> Draft a requirements document from this RFP. It contains sensitive information.

Colvia can offer a local review before the agent opens the source. “Please hide the customer name before using this document” can start directly with the local picker.

Choose the original in the Colvia window on your device. Once you approve the scope and the copy, the agent drafts the requirements from that copy. You can review the result and restore names in the revision you choose.

**Keep the original, its path, real names and the mapping out of chat.** Even a folder name can identify a client. Creating a copy later cannot recall information you already sent.

To check first, ask “Can I use a pseudonym copy here?” Check your device and agent in [supported environments](reference.md#protected-git-environments) and the Work preview. If unavailable, switch to a supported setup and keep the original out of chat. The steps below use English screen labels. See [Change the Colvia display language](install.md#change-the-colvia-display-language).

If the result file is missing, Colvia shows the scope needed to create it. For an existing file, it starts from the current contents. The project file changes when you accept the reviewed result.

### Make a practice document

Save a two-slide presentation **outside the project folder**. Use text boxes so the words can be extracted. All the details below are fictional.

| Slide | Text to enter |
| --- | --- |
| 1 | Blue Island Store limits failed orders to 3 retries. Contact demo@example.org. The internal server is sample.invalid. |
| 2 | The public example also uses sample.invalid. If the last retry fails, Operations checks the recovery result. |

For practice, mask only the first occurrence of the address. For a real internal address, check every occurrence. One remaining mention can still identify it.

## 2. Choose the original on your device

Choose the RFP you saved outside the project. On Mac, open **Colvia · Choose the original** and select `Choose file`. On Windows, open the file in **Colvia · Choose the original · Read on this device**

Colvia applies automatic masks and opens **Review the copy for the agent**. You see the copy even if no automatic candidates were found.

## 3. Review and adjust the copy

1. Read to the end of the current section and select `Next section to review`. After an edit, Colvia keeps your current section where possible and remembers which unchanged sections you reviewed. Check the changed and unread sections before approving on the final section.
2. Select `Make adjustments` → `Change names`. Enter a real name and a name to use in the copy, then select `Add to list`. Keep adding names in the same window. To remove a mistake, check the entry and select `Remove selected names`. Review the list and select `Apply name changes` to return to the preview.
3. Select `Make adjustments` → `Find text to mask`. Find sample.invalid, check only the first occurrence, the internal server, then choose `Add selected locations to the list`. Search for other terms in the same window. Check any mistaken entry and choose `Remove selected changes`. Choose `Apply selected masks` to apply the whole list to the preview. Check for internal addresses, server names and extensions that automatic detection may miss.
4. **Applied to the copy · Not sent yet** shows that the local copy changed. Check the count. Select `Show changed locations` to open **Changed mask locations** and see the affected sentences. Select `Back to preview` and use `Cancel the last mask change` if needed. If changing a name asks you to review a mask again, reselect the location or cancel the name change.
5. To inspect automatic masks, select `Make adjustments` → `Automatic mask locations`. In **Automatically masked text**, check an item and select `Locations of selected items`. Use `Back to candidates` to return. Compare the `Source review notes` list with the original on your device. The list separates hidden material that was excluded, content that could not be read, and values read from saved spreadsheet results. Check the indicated source locations, and verify that saved results are current.
6. Contacts and internal servers are marked 〔가림〕. You can restore pseudonyms to the original names in the result. The mask marks stay in place. For a first Work or a new Work that reuses a copy, choose `Review Work scope` and review the scope before approving. When revising an approved Work, `Send the copy to the agent` delivers the copy as the Work starts.

On a small screen, scroll to read all the guidance and the copy. Use Tab or Shift+Tab to move between fields and Space to toggle a location. In Find text to mask, Enter can search after you finish typing. `Discard changes`, Esc, or closing an adjustment screen discards that screen’s changes and returns to the previous screen. Previously applied names and masks stay in place. `End request` or closing the main preview ends the request. If delivery has not occurred, you can reopen the same request and review the original again.

Use the following controls if review stops before delivery.

| Screen | What to do |
| --- | --- |
| Review masks before changing the name | Use `Select in the new copy` and `Mask this location` to review the location. `Discard this location selection` returns to the location decision. `Cancel name changes` keeps your previous names and masks. |
| Review earlier masks again | Use `Cancel` to preserve the saved choices. Use `Clear earlier masks and review`, then select the locations in the current copy. |
| Copy exceeds the delivery limit · Could not prepare the copy | Check the progress and the next step shown in the window. Split an oversized source by section. Export unreadable parts again as text. |

## 4. Check and refine the requirements

With automatic notifications on, Colvia alerts you when the first review or a new revision is ready. While a revision is in progress, an older notification shows `Revising · No new review yet`. Opening a notification leaves acceptance to you. When you return to the original chat, ask to open the Work and revision shown in the notification.

Open `requirements.md` in the review. Look for these two points in the practice document.

| Requirement | Source to check |
| --- | --- |
| Retry a failed order up to three times. | Slide 1 |
| If the last retry fails, Operations checks the recovery result. | Slide 2 |

Colvia asks the agent to cite the original slides or pages and flag marked omissions. If a reference is missing, ask “Add the slide number to each requirement.” Check any missing images, scans or tables against the original on your device.

To ask a question first, say “Make a pseudonym copy, answer my question, and save the answer as a short review.” Open that review to check the answer and its sources. You can start with a summary in the same way. Open the summary in the review and keep using pseudonyms in follow-up questions. Use the same review for information it already contains. If evidence is missing, Colvia can propose a follow-up with the same approved copy. You can continue before restoring names or explaining the source again.

> Who checks the result if all three retries fail?

Look for Operations on slide 2. To make that responsibility more visible in the document, ask for a change.

> Give the Operations check its own section.

Approve the change in scope and check the new revision.

> Use the same material to write an implementation plan in implementation.md.

The plan gets a separate Work. Check the earlier masks and names in the local preview before reusing the copy in the new Work. You can keep refining that document with requests such as “Add a recovery test.” If you return later, open the Work for the file you want to revise and start from its current review.

> Update the recovery conditions in both documents we drafted.

Open each document’s current review and confirm which changes to apply to that Work.

## 5. Restore names in one revision

> Show me the latest revision of each document.

Check each Work’s title, file, revision and contents. The `V4` label identifies a review. You don’t need to edit a document four times.

> Restore the names in just the requirements and save that copy.

The local window highlights name locations when spacing or punctuation differs, or when a registered pseudonym could also be read as an acronym. Confirm the names before saving. If any are ordinary terms, cancel and revise the review.

In **Save a copy with the original names?**, check the file, revision and destination. Use `Show details` or `Hide details` to inspect the selection. Select `Save only this document` to restore that revision, or `Cancel` to leave without saving. Open the saved document on this device from the location shown. The original name should now appear in place of `Organization A`. If you forget the location, check that the same document revision was saved and ask to show its local confirmation again. Note the location and select `Cancel` to keep the existing save. **Manually masked addresses and automatically masked contacts stay masked.** To restore the plan as well, select its revision separately.

Chat receives a save status and result ID. Keep the restored file on this device and use names from the pseudonym copy when you continue in chat. Review and accept any changes you want to apply to the project separately.

The knowledge portal excludes the original, name mapping and restored file when you select them. Copies that Colvia verifies have the same content are also excluded from portal results and chat excerpts. To share information with others, write a separate document using material you can share.

## If you get interrupted

> How far did we get with the requirements?

Check the existing Work for delivery, review, local save and project changes before retrying.

| What happened | What to do |
| --- | --- |
| You closed a window before delivery | Ask to reopen the same local request. If the copy was already sent, check the existing Work first. |
| You selected a file inside the project or a shortcut | Continue the same request and choose the original file outside the project. |
| Windows cannot verify the file’s location | Open the file on your device. If it is online-only, reached through a shortcut or on another filesystem, save a separate copy outside the project in an unsynced folder on a fixed local NTFS drive. Choose it in the same request and review the copy before approving it. Keep the original and its path out of chat. |
| The source changed while you were reviewing | Start a new Work, choose the current original, and review and approve its copy. |
| The file requires a password, cannot be opened, or uses an unsupported format | Open or re-export it in your local document app. Choose a supported copy using the Colvia window. Keep the password and original out of chat. |
| Some pages couldn’t be read | Check the last reported location and export the missing section again as readable text. |
| The size limit was reached | The original can be up to 32 MiB. The approved copy and each result can be up to 512 KiB. For an edit over 20 KiB, ask for sections in the same document. If the original or copy exceeds its limit, choose a smaller set of chapters. |
| Colvia could not finish reading the PDF | You can review up to 512 pages in one file. If reading stalls, check the last page shown on your device. Export the pages you need as a new PDF with selectable text and choose it again. Colvia delivers the copy only after review. |
| I have many names to change | You can register up to 256 names per copy, with up to 256 characters per real name. Shorten the entry or remove an unused name if you reach the limit. Colvia keeps your other names and mask choices. |
| The selected review could not be restored | Reopen the Work for that document and choose the intended V4 review again. Check the file name and revision before saving. |
| Some names could not be resolved | Check the locations in the local window. Use the registered spelling for names or spell out ordinary terms, then submit a new review. A different numbered pseudonym is never substituted with the base name. Earlier restored copies and protection records are preserved. |
| An existing file or protection record differs from this restore | Check the existing file on your device. To save again, revise the review and restore the newly submitted revision. |
| Colvia could not complete the local save | Check disk space and folder access, then check the save status of the same review. |
| The response stopped or the save status is unclear | Reopen the same Work and check the review and local save status before repeating any action. |
| The Work ended during editing without a new review | Check project changes and copy delivery separately. If the local save is unconfirmed, check on your device. Resolve the error before starting a new Work as directed. |

See [what to check for each format](work.md#pseudonym-copy). A records export excludes the original, mapping and restored file. Removing only the app and reinstalling it under the same account leaves the mapping in place. Version 0.7 has no separate mapping list or individual mapping deletion.
