# Extract requirements from an RFP without uploading the original

<a id="work-from-a-request-for-proposals-without-uploading-the-original"></a>

[User guide](README.md) · [한국어](../ko/pseudonym-copy.md) · [Retention and removal](records.md#pseudonym-retention)

## 1. Start with one request

Connect a [Git project](install.md#first-git) with at least one commit. [Check copy readiness](#copy-ready) for your agent before making this request.

> This RFP is sensitive. Use a pseudonymized copy to draft the requirements in requirements.md.

Before you select a file, the Work preview checks whether your chosen agent supports pseudonymized copies. Stop here if you use Codex on Mac or an unsupported Windows configuration. If you choose a different agent, preview the Work again.

Choose the original on your device only when Colvia asks. If you already approved a copy for this Work and output file, you can continue without selecting it again. Colvia masks information it detects, such as email addresses, and shows you a preview. Replace names with aliases or mask anything Colvia missed.

| Where | What is visible? |
| --- | --- |
| Your current chat | Colvia reports status and result identifiers. Your usual agent may have permission to read local files under your account. Don’t ask it to read the original, name mapping, restored file or a screen showing real names. Use pseudonyms in follow-up questions. |
| Separate worker | Once you approve the copy and scope, the worker drafts the requirements from that copy. Colvia withholds the original and name mapping from the worker. An external model may process the approved text. |
| Local restoration | Choose a reviewed revision and restore the names on your device. Anything you masked, such as a phone number, still appears as 〔Masked〕. [Reopen a saved copy](#open-restored) in the local Colvia window. |

**Keep the original, its path, real names and the name mapping out of chat.** Even a folder name can identify a client. Colvia can’t take back information you type directly into chat. Use the aliases from the copy in follow-up questions and revision requests too.

Colvia keeps a copy of the original, the name mapping and restored documents in a private folder for your account. Colvia does not encrypt those files separately. Use an account you trust. [What survives backup and removal](records.md#pseudonym-retention)

[What Colvia masks and what to check yourself](#mask-coverage)

<a id="copy-ready"></a>

### Can I use this on my computer?

Ask “Can I use a pseudonymized copy here?” Check the tool and sign-in requirements in the connection preview. The Work preview does not check sign-in. Use a personal subscription. Organization-managed accounts and API keys aren’t supported for this feature. [Requirements by platform](reference.md#protected-git-environments)

- **Windows 11 x64 or ARM64** — Use build 26300 or later. Check the “Pseudonymous copy” row for your agent when connecting. Standard protected Work can be ready even when copies are unavailable. Colvia includes Microsoft Execution Containers (MXC) and Node.js for its internal checks.
  - For Codex, use the official standalone Codex CLI 0.172.0 or later with its companion files. If prompted, sign in separately with your personal ChatGPT account.
  - Use native Claude Code for Windows 2.1.333 or later. Pseudonymous Work with Claude Code requires a direct connection to the service. It cannot start on a network that requires a proxy. Consult your network administrator before changing any security settings.
  - If “Claude Code · Pseudonymous copy” shows “Dedicated sign-in required”, keep using your current Windows account. Finish setting up the tools, open a regular PowerShell window in the connected folder and run the sign-in command shown. Sign in again for Colvia with your usual personal Claude Pro or Max account. On this installation, Claude Code uses that sign-in for both standard protected Work and pseudonymized copies. If you see “Not supported in this release”, keep the original out of chat and check which agents support copies.
- **Apple silicon Mac** — Use Claude Code 2.1.340 or later with your existing personal Claude Pro or Max sign-in. Colvia includes the Node.js checker and uses the macOS sandbox.

Choose one Markdown file in the project root for the result. If Colvia rejects a Korean filename, try a short name with English letters and a lowercase `.md` extension, such as `summary.md`. The text can still be in Korean.

If the result file is missing, Colvia shows the scope needed to create it. For an existing file, it starts from the current contents. The project file changes when you accept the reviewed result.

### Make a practice document

Save a two-slide presentation **outside the project folder**. Use text boxes so the words can be extracted. All the details below are fictional.

| Slide | Text to enter |
| --- | --- |
| 1 | Blue Island Store limits failed orders to 3 retries. Contact demo@example.org. The internal server is sample.invalid. |
| 2 | The public example also uses sample.invalid. If the last retry fails, Operations checks the recovery result. |

For practice, mask only the first occurrence of the address. For a real internal address, check every occurrence. One remaining mention can still identify it.

<a id="mask-coverage"></a>

### What Colvia masks and what to check yourself

The way a name appears matters. If Colvia finds “Vendor: Blue Island Store,” it can also find and mask the same name elsewhere in the document. A name that only appears in a sentence, as in the exercise, may remain visible.

| What Colvia looks for | Clues it uses |
| --- | --- |
| Email addresses | An address with a local part and a domain, such as `demo@example.org` |
| Korean phone numbers | Groups of digits separated by spaces or hyphens, including an area or mobile prefix. Some `+82` formats also match. |
| Passwords, API keys and tokens | Values with clear boundaries after labels such as `password=`, `비밀번호:` or `비밀번호는`, and some recognizable token formats |
| Company names | A vendor or supplier field, or a name in the title of a quotation |
| People’s names | Fields or table columns such as Contact, Approver, Notify, Project manager or Project lead |
| Business registration numbers | Ten digits in a field such as Business registration number or BRN |
| Bank account numbers | Eight to eighteen digits in an account field. Values that resemble dates are excluded. |

Security requirements such as password length or token expiration may remain visible. Check that the copy preserves those requirements and hides actual passwords and tokens.

Open `Suggested masks` to check possible passwords or tokens with unclear boundaries. Colvia also flags some numbers that look like Korean resident registration numbers, 15- or 16-digit card numbers or international phone numbers starting with `+`. It checks the format only, so it may flag order numbers or miss sensitive numbers.

Select the occurrences to hide and choose `Add selected locations to the list`. Unselected values and text after a space or a column separator may remain visible. Review the entire copy even if there are no suggestions.

Names visible in the preview will be sent as shown. Colvia can recognize a name followed by a period at the end of a field. Check names carefully when another sentence follows on the same line or table columns are unclear.

**To restore a name later**, use `Change names` to assign an alias. Check that the alias appears in the preview. Anything marked 〔Masked〕 will stay masked when you restore names.

**Check the preview for details that may still be visible.**

- Names that appear only in a sentence, phone numbers without separators and numbers outside Korea can remain visible.
- Colvia has no dedicated rules for login IDs, postal addresses, internal hostnames, IP addresses or intranet URLs.

Use `Mask text` to search for details you need to hide and select the occurrences to mask. Check any warnings about missing content. Colvia can’t check text it couldn’t extract from an image or scan.

Colvia can miss passwords and tokens. Remove real credentials from the file before selecting it. The [Git credential check](git.md#credential-coverage) runs separately when you prepare a commit.

## 2. Choose the original on your device

![Replace Blue Island Store with Organization A and restore the name locally in the revision you choose.](../assets/gallery/guide-copy-en.png)

Choose the RFP you saved outside the project. On Mac, open **Colvia · Choose the original** and select `Choose file`. On Windows, open the file in **Colvia · Choose the original · Read on this device**

Colvia opens **Pseudonym copy preview** after masking any information it detects. Even if Colvia finds nothing to mask, you still get to review the copy.

## 3. Review and adjust the copy

### Check what Colvia masked

In the example, 〔Masked〕 replaces the email address. “Blue Island Store” and `sample.invalid` are still visible. Check your own documents for details that need the same attention.

Review the cards for slides, PDF pages, sheets or sections. Each slide number appears in the card title and in the copy sent to the agent. Earlier copies or copies prepared in Korean may show `슬라이드 1` and 〔가림〕 instead of `Slide 1` and 〔Masked〕.

If a section extends beyond the window, scroll to the end. Select `Next section to review` until you have checked every section. For a new Work, select `Review Work scope` in the final section. If a section fits in the window, its button is available right away. This step does not send the copy.

### Use aliases for names you’ll want to restore

1. Choose `Change names`. Enter `Blue Island Store` as the real name and `Organization A` as the replacement.
2. If you prefer a suggested alias, choose `Use suggestion` below the replacement field. Select `Add →` to add the name to the list. Use `×` at the end of a row to remove a mistake. If you select Apply before adding the name, your input stays in place so you can add it first.
3. Select `Apply` to replace all names left in the list. Check that the preview shows the alias you chose.

Use a supported alias format, such as Organization A or Department B. If the replacement field shows an error, correct it there. If a real name was not found, correct either field as needed and add the name again. Colvia replaces only the marked entry. Remove it from the list if you do not need it.

### Mask details you don’t need to restore

1. In `Mask text`, enter `sample.invalid` and choose `Find locations`. If there are no matches, check the spelling and spaces in the copy and search again. Earlier results remain visible for reference, and your selections are kept.
2. For this exercise, select `Mask` only beside the first occurrence, the internal server. Leave the public example visible. Use `Mask all results` when every occurrence needs masking.
3. You can search for other phrases in the same window. Find locations for any new text before applying. To apply only the locations you have already selected, clear the search field. Check **Manual masks** on the right, then choose `Apply`. When you reopen the window, the list still shows the locations you masked.

### Review what the agent will receive

Colvia returns to the section you were reading. Review the changed sections and any you haven’t read yet. Look for “Organization A,” the 〔Masked〕 marker in place of the email and internal server, and `sample.invalid` in the public example.

<details>
<summary>How to check or change a mask</summary>

- Choose `Show changed locations` to see what changed or `Cancel the last mask change` to undo the last batch.
- Under **Manual masks**, select `Unmask` for an applied mask or `Undo` for a pending change. If Colvia asks you to recheck a location after a name change, select the location again or cancel the name change.
- Open `Automatic masks`. Under **Automatically masked text**, choose an item and select `Locations of selected items`.
- Use `Source review notes` to check for unreadable figures or tables, excluded material such as hidden cells or speaker notes, and how Colvia read saved spreadsheet results. Compare with the original on your device for missing context.

</details>

### Approve the copy and scope

You can restore names you replaced with aliases. Text marked 〔Masked〕 stays masked.

- For a new Work, selecting `Review Work scope` closes the preview. Return to your chat or terminal to check the output file and the proposed check before you approve. Follow the same steps when reusing a previous copy in a new Work.
- When revising a Work, check the masks and the previous review number. Choosing `Send the copy to the agent` lets the agent read this copy and the immediately preceding pseudonym review of this Work. End the request if you do not want to share that review. If it fails the current masking check, Colvia blocks delivery and discards your mask changes. Check the masks again when you start a new Work.

You can start without a project check script. The built-in check verifies that the result is one nonempty UTF-8 Markdown file no larger than 512 KiB. Review the result against your source for accuracy.

Colvia sends the approved copy when work starts.

Use Tab and Shift+Tab to move through controls and Space to press a focused button. In the name editor, Enter adds a name. In the mask editor, Enter finds locations after you finish typing. `Cancel changes`, Esc, or closing an editor discards that editor's pending changes. `End request` or closing the main preview ends the request. You can reopen the local review for the same request before delivery.

Use the following controls if review stops before delivery.

| Screen | What to do |
| --- | --- |
| Review masks before changing the name | Use `Select in the new copy` and `Mask this location` to review the location. `Discard this location selection` returns to the location decision. `Cancel name changes` keeps your previous names and masks. |
| Review earlier masks again | Use `Cancel` to preserve the saved choices. Use `Clear earlier masks and review`, then select the locations in the current copy. |
| Copy exceeds the delivery limit · Could not prepare the copy | Check the progress and the next step shown in the window. Split an oversized source by section. Export unreadable parts again as text. |

## 4. Check and refine the requirements

With automatic notifications on, Colvia alerts you when the first review or a new revision is ready. While a revision is in progress, an older notification shows `Revising · No new review yet`. Opening a notification leaves acceptance to you. When you return to the original chat, ask to open the Work and revision shown in the notification.

Use the alias from the copy in follow-up questions.

> How many retries does Organization A allow for a failed order? Which slide says so?

Open `requirements.md` in the review. If the name is missing, ask “Include the company name from the copy.” Check for `Organization A` instead of the real name and verify these two requirements.

| Requirement | Source to check |
| --- | --- |
| Retry a failed order up to three times. | Slide 1 |
| If the last retry fails, Operations checks the recovery result. | Slide 2 |

Colvia asks the agent to cite the original slides or pages and flag marked omissions. If a reference is missing, ask “Add the slide number to each requirement.” Check any missing images, scans or tables against the original on your device.

To ask a question first, say “Make a pseudonymized copy, answer my question, and save the answer as a short review.” Open that review to check the answer and its sources. You can start with a summary in the same way. Open the summary in the review and keep using pseudonyms in follow-up questions. Use the same review for information it already contains. If evidence is missing, Colvia can propose a follow-up with the same approved copy. You can continue before restoring names or explaining the source again.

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

In **Save a copy with the original names?**, check the file, revision and destination. Use `Show details` to inspect the selection and `Hide details` to collapse it.

1. Choose `Save only this document` to restore that revision, or `Cancel` to leave without saving.
2. Open the saved file at the location shown. “Blue Island Store” should appear in place of “Organization A.” The email address and internal server address should still appear as 〔Masked〕. In Korean text, check the particles after restored names. Colvia adjusts clear cases such as “기관 A는” to “푸른섬상점은” but leaves particles unchanged after names ending in Latin letters or digits.
3. To restore the implementation plan as well, choose its revision separately.

Chat receives a save status and result ID. Keep the restored file on this device and use names from the pseudonymized copy when you continue in chat. Review and accept any changes you want to apply to the project separately.

<a id="open-restored"></a>

### Reopen a saved copy on this device

> Open the restored copy.

If the revision is unclear, name it in your request, for example, “Open the restored copy of the requirements, revision 2.” Stop sharing your screen first because the original names will appear. Check the Work and revision in the local window, then choose `Open saved copy` or `Cancel`.

The read-only view shows the copy Colvia verified when you opened it. Later file changes won’t appear in this window. When you choose `Close`, chat receives only the opening status. Colvia keeps the contents and location on this device. If you move or edit the file and Colvia can no longer verify the saved revision, the viewer won’t open it.

If you forget the location, check the save status of that same revision and ask to reopen its confirmation window. Note the location. Selecting `Cancel` leaves the saved file intact.

The knowledge portal excludes the original, name mapping and restored file when you select them. Copies that Colvia verifies have the same content are also excluded from portal results and chat excerpts. To share information with others, write a separate document using material you can share.

<a id="copy-help"></a>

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
| The selected review could not be restored | Reopen the Work for that document and choose the intended revision again. Check the file name and revision before saving. |
| Some names could not be resolved | Check the locations in the local window. Use the registered spelling for names or spell out ordinary terms, then submit a new review. A different numbered pseudonym is never substituted with the base name. Earlier restored copies and protection records are preserved. |
| An existing file or protection record differs from this restore | Check the existing file on your device. To save again, revise the review and restore the newly submitted revision. |
| Colvia could not complete the local save | Check disk space and folder access, then check the save status of the same review. |
| The response stopped or the save status is unclear | Reopen the same Work and check the review and local save status before repeating any action. |
| The Work ended during editing without a new review | Check project changes and copy delivery separately. If the local save is unconfirmed, check on your device. Resolve the error before starting a new Work as directed. |

See [what to check for each format](work.md#pseudonym-copy). A records export excludes the original, mapping and restored file. Removing only the app and reinstalling it under the same account leaves the mapping in place. Version 0.7 has no separate mapping list or individual mapping deletion.
