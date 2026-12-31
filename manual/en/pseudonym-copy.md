# Share a pseudonymized copy of a document

<a id="extract-requirements-from-an-rfp-without-uploading-the-original"></a>

<a id="work-from-a-request-for-proposals-without-uploading-the-original"></a>

[User guide](README.md) · [한국어](../ko/pseudonym-copy.md) · [Retention and removal](records.md#pseudonym-retention)

## 1. Start with one request

Hide names or contact details in a contract, résumé, customer inquiry or meeting notes before sharing what you need. Use your own words. If you ask to hide information and the result you want is unclear, the agent asks whether you need an answer in chat or a file in your project.

### What do you need?

- **I only need an answer → Paste into chat** — [Copy the text you reviewed](#local-copy), paste it into the chat you want to use, and ask your question. Ask the chat to keep the brackets and 12-character code on each alias in its reply.
- **I need a result file → Ask an agent to write the document** — [Assign the work using the approved copy](#protected-copy), then review the revision the agent submits.

Keep the original and its path out of chat. Save the original outside your project and choose it in the Colvia window. If you leave out the request to hide information, the agent may read the original directly using your account permissions.

<a id="local-copy"></a>

### Create a copy on your device

> Hide the names in this contract and give me text I can paste into a chat.

1. Check that the folder is connected to Colvia. Creating a copy and restoring a reply in a connected plain folder require neither Git nor an AI sign-in. To open the review window yourself, run `./colvia pseudonym review` in Terminal on Mac or `.\colvia.cmd pseudonym review` in Windows PowerShell.
2. Choose one original outside the project. The review window shows the full text Colvia extracted, with aliases and masks in place. Line breaks and layout can change. If Colvia couldn’t read an image or table, check the original. Text inside images isn’t checked.

   For HWP or HWPX documents, try saving a Word (.docx) copy in Hancom Hangul and opening it in Colvia. We haven’t tested files exported this way in Colvia 0.7.1. Compare the text, tables and numbers in the preview with the original.

3. Choose `Next to check` to review possible secrets and names, then amounts and business details, followed by technical terms and numbers. The counters show your position in the group and in the full list. Highlighted amounts and percentages are still visible. To use an alias, select the whole value with its unit or the entire numeric part. Use `Still visible in the copy` to decide what else to hide before sharing. To check automatic changes and similar names under `Optional`, choose `Next item to recheck` in `More`.
4. Look for organization names and abbreviations that Colvia missed. For example, if an organization’s name is still visible in three places, drag across the full name. If you see `Alias all 3 matches`, first check that all three refer to the same organization. **Choosing it immediately applies the same alias to all three.**
5. Check the text you intend to share, then choose `Create local copy`. Colvia saves the copy and the list of names paired with their aliases on this device. **Colvia does not automatically send the original or the copy to chat.**

Colvia doesn’t autosave edits before you create the copy. On Mac and Windows, if the review window closes unexpectedly while Colvia is still running, you may see `Resume review` once. Choose it to return to the last change you applied.

#### Check the copy against the original

- **PDF** — Colvia usually adds a space between lines in a cell. It joins values such as phone numbers split after a hyphen without adding a space. Covered parts of merged cells stay blank. If you see “Check original page 2”, look for missing content on that page. Check amounts and document numbers even on unmarked pages. Some fonts can cause digits or symbols to be misread.
- **Word and Excel** — If text in a text box or shape is omitted, check the location at the end of the copy. Colvia lists the paragraph in Word, or the visible sheet and, when available, the cell address in Excel.
- **PowerPoint** — Speaker notes stay out of the copy. Check the original for requirements mentioned only in the notes.
- **CSV, TXT and MD** — Colvia reads UTF-8, Korean Windows text (CP949) and UTF-16 with a byte order mark (BOM). If the encoding is unclear or the text looks wrong, save the file as UTF-8 in the app that created it. Names or passport numbers may remain visible in tab-separated TXT tables. Compare the table with the original and mask any remaining values before sharing.

#### Change several amounts or numbers together

1. Select an amount, percentage, number or certificate number in the list. Choose `Change this…` above the text. When several values of the same type remain eligible, look for that type and its count in the menu.
2. Select a row you want to leave unchanged and choose `Skip or include selected rows`. Check that the label changes to `[Skip]` and the count drops. Review every page before applying.
3. Choose aliases if you want to restore the values later. Distinct values get separate aliases. Masked values stay hidden when you restore a reply. During review, choose `Undo` once to reverse the whole change.

#### Review tools and shortcuts

Use the toolbar above the copy to visit highlights or reverse an edit. In a narrow window, open `More` for additional tools. `Change this…` and the button for `Next visible occurrence` or `Next updated occurrence` are on the selection line directly above the text.

| Action | Mac | Windows |
| --- | --- | --- |
| Undo | ⌘Z | Ctrl+Z |
| Redo | ⇧⌘Z | Ctrl+Y |
| Focus the search field | ⌘F | Ctrl+F |
| Find the next match | ⌘G | F3 |

Undo and Redo show the type of edit, the number of locations and one affected passage. In the search field, Undo applies to your typing first.

You cannot copy selected text from the preview with ⌘C or Ctrl+C. Choose `Create local copy`, then `Review before copying`. Check the text before you choose `Copy to clipboard`.

#### Find text in the original or the copy

Match the spelling, spacing and case. Searching selects a location without changing the text.

- `Find in original` searches the text extracted from the original. If a name has already been replaced, the search selects its alias or mask in the copy. If a name occurs three times and two of those occurrences share one mask, Colvia shows three matches in the original and two locations in the copy.
- `Find in copy` searches the text you see now. Check whether a name is still visible or look for its alias. For example, a search for “System” also finds the alias “System A”. The results separate visible original text from matches that include all or part of an alias or mask. `Find names or text` excludes these labels.
- Repeat a search to move to the next match. Before editing the text or using `Undo`, choose `Back to reading` to return to your previous position. Select the text again before editing.

#### Look up several names at once

Choose `Find names or text` and enter names, addresses or IDs, one per line or separated by tabs. You can enter up to 64 items of 256 characters each. Blank lines also count toward the limit. Enter abbreviations and variations in spacing or case separately. Choose `Find matches`. If an entry is too long or contains an invisible character, correct it on the input screen and try again, or choose `Back to review`.

1. `Matches by input line` shows each line number and what you entered. A duplicate points to the first line with that spelling. Check your spelling if you see `Not found in original`. `No longer visible` means Colvia found the name in the original but it no longer appears as original text in the copy. Values flagged as sensitive, such as credentials, appear as 〔Masked〕 in the results.
2. Click a row and choose `Go to visible match` to select the first available location. A name inside an email address you chose to show counts as visible even if you cannot select that part of the address on its own. `Next name` skips duplicate spellings and moves to the next name with a selectable match. Moving between matches leaves the copy unchanged.
3. Choose `Name results`, then `Edit name list` to revise your last search. Lines containing protected values are left blank. Choose `Back to previous results` to cancel your changes. Choosing `Clear results` or ending the review clears the list.

#### Correct missed or mistaken matches

Click a highlight or drag across the text you want to change on one line to open the editing menu immediately. You can also right-click a highlight or your selection. Check that the selection includes the first and last letters of the name. If either is missing, dismiss the menu and drag again, or use `Find names or text` to find the full name. Colvia trims spaces at both ends.

Click a group heading to expand its list. Choosing a location in the list, searching, or using a control such as `Next to check` or `Next highlight` selects the corresponding text. Check the selection, then choose `Change this…` directly above the text.

| What you want to do | Menu item and effect |
| --- | --- |
| Use one alias for the same name throughout | A command such as `Alias all 3 matches` immediately applies one alias to the number of locations shown. |
| Change a single occurrence | Choose `Use an alias` for a single match. If you can change several matches, choose `Alias just this one` to change only your selection. |
| Decide by location | Use `Choose where to use an alias…` to skip exceptions and check how many locations will change. Check the context first if two people share a name. |
| Check who an alias represents | Select the alias and choose `View original value`. The original name appears in this window. |
| Check a masked contact detail | Select the mask for a phone number, email address or address that can be disclosed and choose `View masked contact…`. Only this window shows the original value. The copy keeps it masked. |
| Hide a value even in restored replies | Choose `Mask (cannot restore in replies)…` and check the locations. Restoring names in the reply will leave this text hidden. |
| Show a phrase hidden by mistake | Choose `Restore original text…`. Initially only your selection says `[Show original]`. To change another location, select its row and choose `Show or hide originals`. Rows marked `[Keep as is]` stay unchanged. Check the total and read the text your recipient will see before applying. |

If you started with one occurrence, select its alias again. Choosing `Use the same alias for 2 more matches` immediately applies the same alias to two more occurrences of that spelling. Colvia skips excluded and overlapping locations. If the shortcut is unavailable, check each location separately. **Two people with the same name may receive the same alias even if you edit one occurrence at a time.**

Click a row in the location list. If it stays unselected, drag across the text in that row. To skip two out of 30 matches, select the rows and choose `Skip or include selected rows`. The default colors highlight `[Skip]` in purple and `[Show original]` in red. Check the `[Include]` and `[Skip]` labels. The total should be 28 across all pages.

After applying an edit, choose `Next visible occurrence` on the selection line directly above the text to check where the same text remains. When none remains, `Next updated occurrence` appears in the same place. Use `Undo` to reverse an edit and `Redo` to reapply it.

Undo removes the highlights added by that edit. The original checks and those from other active edits remain. Even with zero exact matches, a name with different capitalization can appear inside a longer word. Check the remaining count and look for abbreviations and full names separately.

#### Check what is still visible

Even when nothing remains under `Check first`, addresses, building names and internal system names can still be visible. Use `Find names or text` to look for phrases you know. If you replaced only the city in an address, check the postal code too.

If you replace only the file name in a path, the folder names stay in the copy. Use `Next to check` to visit flagged locations and `Find in copy` to look for anything the list missed.

With the default colors, blue marks an alias, gray a mask, and orange an automatic change to review. Yellow marks amounts and business details, cyan marks percentages, and purple marks text skipped in a batch. All three show text that is still visible in the copy. On Mac, a thick underline marks the current selection. The list also shows the status of each location.

Under `Check possible name matches`, select an alias and choose `Compare original names…` to see related spellings together on this device. Check whether “Maple Harbor” and “Maple Harbor Ltd.” refer to the same organization. Each spelling keeps its own alias.

`Names and possible secrets` under `Check first` and `Technical terms, numbers and address details` and `Other items to check` under `Still visible in the copy` count locations where original text is still visible. If a name appears in three listed places, the count stays at three while all three remain visible. `Skipped in batch, still visible` and `Kept` appear as separate counts. `Optional` can list locations under `Check automatic changes` or `Compare names`. **Unlisted names and keys may remain.** Use `Find in copy` to check the text you intend to share.

The list may show the beginning of a name or amount still visible in the document. In the technical list, a number after `#` identifies a location. Gaps can appear as you edit.

Select all the digits of an amount or percentage. Include the currency or percent sign if you want it replaced too. For example, give `$35,000` in “We will pay $35,000 in full” an alias such as `Amount A`. If you replace the same value elsewhere in the copy, Colvia reuses its alias. Keep bank account numbers masked.

`Visible amounts, business and system details` can point to amounts, budget and ownership percentages, company size or finances, past projects or references, internal roles or permissions, and internal database names. Several clues together can identify a person or organization even after names are hidden. Expand the group and choose a location. Check the selection, then choose `Change this…` to mask it. Long lists of technical terms and numbers appear in their own group. **Keep copies of confidential or restricted documents out of external distribution and external AI tools.**

- To keep the selected text visible, choose `Leave as is in the copy…` and check the location. Anyone who receives the copy can read this text.
- For an eligible contact detail, address or date of birth, choose `Restore original text…` and check the value before choosing `Show original here`. Only this occurrence becomes visible. Colvia masks it again in follow-up questions.
- If you made an email address visible, `Mask whole value (cannot restore)…` masks the full address even if you select only part of it. Check the full value before confirming. The same applies to phone numbers, addresses and dates of birth.
- A password field in a two-column table can describe how a password is set. Choose `Restore original text…`. Check that the phrase is a description and contains no password or key, then choose `Show this phrase here`. Locked passwords, keys, resident registration numbers, bank account numbers and cloud account IDs stay masked.

#### What the automatic check covers

Colvia uses field labels and value formats to find organizations, people, hostnames, domains, IP addresses, accounts and repositories. It may hide common words or miss spellings and text split across lines in Korean, English and mixed-language documents. Check accounts, keys, passwords and the full paths to servers and repositories. Decide separately what else to hide, such as a budget.

If Colvia has already identified 한나래 as a name, it replaces just the name in 한나래에게도, 한나래씨가, and 한나래팀장님은. It may leave 한나래길 visible and flag it for review because it could be a different word.

For a two-syllable Korean name such as 한결, what follows matters. Once Colvia recognizes the name, it replaces it in 한결에게도. The name may remain visible before 씨 or a job title, as in 한결씨가 and 한결팀장님은. Before sharing, use `Next to check` to review flagged passages and `Find in copy` to search for real names.

A date next to a name or a building after an address can identify someone. These clues remain visible in the copy. Check whether the date is a birthday or a deadline before deciding what to mask. Different spellings of an organization keep separate aliases so you can restore the exact wording.

Use `Find in original` to check organization names, people’s names and job titles in the text and tables. If `Check related organizations (optional)` appears, expand it and choose a location. Check the selection and choose `Change this…`, or select the name directly in the text.

We checked the same 97 passages in the text and tables of one synthetic Korean Word proposal before and after refining the general rules. Counts include both aliases and masks.

| Automatic check | Exact span | Extra text hidden | Partly hidden | Unchanged |
| --- | ---: | ---: | ---: | ---: |
| First evaluation | 55 | 3 | 4 | 35 |
| After rule changes | 60 | 1 | 4 | 32 |

A client name and an authentication secret still remained visible. These results exclude manual corrections and text inside images.

On the first pass through a new synthetic English Markdown proposal, Colvia covered 42 of 144 target passages exactly and left 102 unchanged. The targets included contract numbers, amounts and job titles. All 15 organization names remained visible. Colvia covered 11 of 28 personal names. All 49 passages marked for preservation stayed visible.

**Text flagged for review is still visible.** In the Korean proposal, 36 passages remained fully or partly visible after the rule changes. The review list flagged the entire remaining text in 21, part of it in three and none in 12. After we improved phone number recognition, the review list flagged 32 of the 102 unchanged English passages in full. The other 70 had no flags. The formats and test items differ, so the results cannot be compared by language.

In another synthetic Korean proposal, we rechecked 107 previously missed passages. The automatic check covered all 71 structured values, 23 of 25 names and organizations and all 11 address and facility details. One match hid the full address around the designated detail. We manually corrected an organization in a past projects table and a consortium abbreviation. All 30 passages previously masked in error stayed visible.

In separate Korean, English and mixed-language staffing tables with a labeled name column, Colvia found all eight names in each table. This result does not establish accuracy for missing headings, misaligned columns or long English documents.

#### Use the approved copy

If Colvia detects a restriction on external sharing, the warning appears first when you review the copy before copying or saving. Check permission to share with an external AI even if you see no warning.

In the same window, choose `Review before copying` or `Review before saving` to check the types and counts of information still visible. Choose `Edit remaining originals`, then use `Next to check` to move through the flagged text. After the unresolved items, `Originals left visible` groups the text you skipped in a batch, kept, or chose to show again. Choose `Edit again` to resume where you left off.

- To keep your edits in a separate copy, choose `Create a new local copy`. The new copy gets a different code. Restore earlier replies with the earlier copy.
- To keep using the copy you made earlier, choose `Back to previous copy`. If you made changes, you can choose `Discard edits and return to copy` or `Keep editing`.

If you close the window and reopen a copy from `Recent copies`, you won’t see the review highlights or counts. Start with the original to review it again.

- **Paste into chat** — Choose `Review before copying`, check the text, then choose `Copy to clipboard`. Only the copy’s text goes to the clipboard. Paste it into your chat, add a question and send it. Pasting can share the text with that service. Ordinary chat has no protected Work isolation. Clipboard history and synced devices can retain a copy. If you want to restore names in the reply, add a request such as this:

  > Summarize the payment terms. In your reply, keep each alias marker exactly as it appears in the copy, including both brackets and the 12-character code at the end, as in `⟦Organization A·1234567890ab⟧`.
- **Save a copy or restored reply** — For a copy, choose `Review before saving`, then `Save file`. For a restored reply, choose `Save file` on the restoration screen. Create a new TXT or MD file in a private folder outside connected projects, Git repositories, Colvia storage and folders registered for search. Use `Show in folder` to locate the file. A path copied with `Copy path` may contain personal information. Colvia doesn’t track exported files you later move, edit or register for search.
- **Request a project file for review** — Choose `Protected Work` for [instructions](#protected-copy). Review the copy and scope separately. Exceptions for chat do not carry over.

If Colvia cannot verify a save, check whether it created a file. If a new filename in an allowed folder also fails, check your registered search sources in the knowledge portal.

#### Ask another question or restore a reply

If you closed the copy window, ask the agent in the connected Colvia folder where you made the copy.

> Reopen my recent pseudonymous copy so I can restore names in a reply.

Use your ordinary chat for questions about the copy. Restore the names yourself in the Colvia window.

1. Use the copy you pasted into chat. If you’re choosing it from `Recent copies`, check the document name, time and **full 12-character code**. For example, `⟦Organization A·1234567890ab⟧` has the code `1234567890ab`. Copies of Markdown sources default to `.md`. Other copies default to `.txt`. The suggested filenames `colvia-copy-123456.txt` and `colvia-reply-123456.md` use only the first six characters.
2. Enter a follow-up in `Hide names in a follow-up`. Colvia reuses the aliases in this copy. A regular term you chose to keep stays visible if no other occurrence is masked or aliased. Check for new names and abbreviations. Colvia cannot check what you type directly into chat.
3. Copy the reply from chat, choose `Restore names in a reply`, then paste it. You can also select a UTF-8 TXT or MD file outside the project. Automatic restoration requires an exact match for the brackets, name and code. Masked values stay hidden. Check `Unmatched aliases` for damaged markers or aliases from other copies. A completely missing marker may produce no warning. Compare the restored reply with the original for missing or incorrect names and organizations.
4. Choose `Review aliases` to check shortened names such as `Organization A`. A matching code without brackets (`Organization A·1234567890ab`) or inside square brackets (`[Organization A·1234567890ab]`) also needs confirmation. Other copies may use the same name. Choose `Restore here` only if the context matches. When in doubt, choose `Leave unchanged`. If you see a list of matches, choose `Skip or include selected rows` to exclude exceptions. Check how many will be restored across all pages.
5. Check red marks for original information and passages that need review. The restored reply includes original names. Use `Save file` to keep a separate local result. Keep originals, mappings, restored replies and [private files](records.md#pseudonym-retention) out of chat.

To reopen it from a terminal, run `./colvia pseudonym recent` on Mac or `.\colvia.cmd pseudonym recent` on Windows in the same connected folder. You can also use the `pseudonym reopen` command and copy ID shown on exit.

If you move or edit the original, or an update changes how Colvia reads the text, a verified copy still lets you restore replies. Colvia can no longer compare them with values masked in the original. If you see a message that Colvia can’t mask a follow-up question, keep your draft somewhere private and review the original again. Start with the original to edit a closed copy.

<a id="chat-file"></a>

#### Ask for a file in chat when protected Work is unavailable

For example, if you use Codex on Mac, you can paste the copy into chat yourself. Colvia never switches to this route automatically. **With this method, Colvia cannot prevent the agent from reading other files on your device.** Keep the original and any restored text outside your project.

1. In the Colvia window, choose the original you saved outside your project and [create a local copy](#local-copy).
2. Review the copy you want to share, copy it, and paste it into your chat with the agent.
3. Ask Codex to create a file. The result file contains aliases.

   > Create requirements.md from this text. Keep every alias marker exactly as shown, including both brackets and the 12-character code at the end.

4. If you need the real names, copy the text from the result file and paste it into `Restore names in a reply` in the same Colvia copy. A missing marker may produce no warning. Compare the result with the original for missing or incorrect names and organizations. Save the restored text separately in a private folder outside the project.

<a id="protected-copy"></a>

### Submit a project file for review with protected Work

Use protected Work when you need a result file to review in your project. Connect a [Git project](install.md#first-git) with at least one commit, [check that your tool is supported](#copy-ready), and sign in with a personal subscription before asking. If you’ve already prepared the document for ordinary chat, use protected Work to approve the copy and scope for this task.

> This contract is sensitive. Hide the names and summarize the requirements in requirements.md.

Before you select a file, the Work preview checks whether your chosen agent supports pseudonymized copies. If you use Codex on Mac or an unsupported Windows configuration, stop the protected request here. You can also [learn what changes if you paste a copy into chat yourself](#chat-file). If you choose a different agent, preview the Work again.

Choose the original on your device only when Colvia asks. If you already approved a copy for this Work and output file, you can continue without selecting it again. Colvia masks information it detects, such as email addresses, and shows you a preview. Replace names with aliases or mask anything Colvia missed.

![Replace Blue Island Store with Organization A and restore the name locally in the revision you choose.](../assets/gallery/guide-copy-en.png)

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

These requirements apply only when you ask an agent to create a file through protected Work. Ask “Can I have an agent create a file from a pseudonymized copy here?” Check the tool and sign-in requirements in the connection preview. The Work preview does not check sign-in. Use a personal subscription. Organization-managed accounts and API keys aren’t supported for this feature. [Requirements by platform](reference.md#protected-git-environments)

- **Windows 11 x64 or ARM64** — Use build 26300 or later. Check the “Pseudonymous copy” row for your agent when connecting. Standard protected Work can be ready even when copies are unavailable. Colvia includes Microsoft Execution Containers (MXC) and Node.js for its internal checks.
  - For Codex, use the official standalone Codex CLI 0.172.0 or later with its companion files. If prompted, sign in separately with your personal ChatGPT account.
  - Use native Claude Code for Windows 2.1.333 or later. Pseudonymous Work with Claude Code requires a direct connection to the service. It cannot start on a network that requires a proxy. Consult your network administrator before changing any security settings.
  - If “Claude Code · Pseudonymous copy” shows “Dedicated sign-in required”, keep using your current Windows account. Finish setting up the tools, open a regular PowerShell window in the connected folder and run the sign-in command shown. Sign in again for Colvia with your usual personal Claude Pro or Max account. On this installation, Claude Code uses that sign-in for both standard protected Work and pseudonymized copies. If you see “Not supported in this release”, keep the original out of chat and check which agents support copies.
- **Apple silicon Mac** — Use Claude Code 2.1.340 or later with your existing personal Claude Pro or Max sign-in. Colvia includes the Node.js checker and uses the macOS sandbox.
  - When you request a result file, the plan includes a Claude Code sign-in check. After approval, your agent sends one short request just before starting. It counts toward your personal subscription usage. The request contains no document, name mapping or project path.
  - If the check fails, the Work stays on hold. Sign in to your usual Claude Code only if prompted. Then tell your agent, “Continue with the approved plan.” You can reuse the plan if it is still valid.
  - If a Work stops after it starts, ask your agent to check its status first. If Colvia recommends a new Work, review and approve the copy and scope again.

If you want Codex on Mac to create a file, you can choose to [paste your reviewed copy into chat and ask for a file](#chat-file).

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

The following table and suggestions apply to protected Work. The [local review for ordinary chat](#local-copy) checks a different set of details and has its own editing controls.

The way a name appears matters. If Colvia finds “Vendor: Blue Island Store,” it can also find and mask the same name elsewhere in the document. A name that only appears in a sentence, as in the exercise, may remain visible.

| What Colvia looks for | Clues it uses |
| --- | --- |
| Email addresses | An address with a local part and a domain, such as `demo@example.org` |
| Korean phone numbers | Groups of digits separated by spaces or hyphens, including an area or mobile prefix. Some `+82` formats also match. |
| Passwords, API keys and tokens | Values with clear boundaries after labels such as `password=`, `비밀번호:` or `비밀번호는`, and some recognizable token formats |
| Company names | A vendor or supplier field, or a name in the title of a quotation |
| People’s names | Fields or table columns such as Contact, Approver, Notify, Project manager or Project lead |
| Business registration numbers | Ten digits in a field such as Business registration number or BRN |
| Identity numbers | Supported number formats on the same line as a passport, driver’s license or U.S. Social Security number (SSN) label |
| Bank account numbers | Eight to eighteen digits in an account field. Values that resemble dates are excluded. |

Security requirements such as password length or token expiration may remain visible. Check that the copy preserves those requirements and hides actual passwords and tokens.

In English text, Colvia can suggest names that match an email address or company domain, and names immediately followed by job titles. Check the surrounding text for people or companies with similar names. Suggestions alone leave the text visible.

When Colvia suggests names for a protected Work, the first screen shows the number next to `Change names`. Open `Change names`, then `Suggested names`.

1. All names on all pages start selected. Check each name’s match count and location. Uncheck false matches and names that refer to different people or organizations. Your exclusions persist when you reopen the list during this review. `Clear all` clears every page.
2. The button shows the total across all pages, for example `Add 27 selected names`. Choose it to add names and aliases to the draft list. The copy stays unchanged.
3. Check the list, choose `Apply` and review the copy. If you only view the suggestions or leave without applying the list, the original names remain visible.

In a new protected task, Colvia masks bank account numbers, identity numbers and credentials it identifies with high confidence. These values cannot be restored in the result. Existing copies keep their earlier masks. Additional suggestions under `Suggested masks` start unchecked. Select any other locations you want to mask.

Open `Suggested masks` to check possible passwords or tokens with unclear boundaries. Colvia also flags some numbers that look like Korean resident registration numbers, 15- or 16-digit card numbers or international phone numbers starting with `+`. It checks the format only, so it may flag order numbers or miss sensitive numbers.

When reviewing a new original, look for other suggestions such as IP addresses, domains and cloud resources. Select types and choose `Review selected types`. A single type opens directly to its locations. To mask a group, choose `Select all listed locations`, uncheck any exceptions and choose `Apply choices`. Viewing suggestions leaves the text unchanged. Unselected values and text after a space or a column separator may remain visible. Review the entire copy even if there are no suggestions.

Names visible in the preview will be sent as shown. Colvia can recognize a name followed by a period at the end of a field. Check names carefully when another sentence follows on the same line or table columns are unclear.

**To restore a name later**, use `Change names` to assign an alias. Check that the alias appears in the preview. Anything marked 〔Masked〕 will stay masked when you restore names.

**Check the preview for details that may still be visible.**

- Names that appear only in a sentence, phone numbers without separators and numbers outside Korea can remain visible.
- In protected Work, check for login IDs, postal addresses, internal hostnames, IP addresses and intranet URLs yourself.

Use `Mask text` to search for details you need to hide and select the occurrences to mask. Check any warnings about missing content. Colvia can’t check text it couldn’t extract from an image or scan.

Colvia can miss passwords and tokens. Remove real credentials from the file before selecting it. The [Git credential check](git.md#credential-coverage) runs separately when you prepare a commit.

## 2. Choose the original on your device

Choose the original document you saved outside the project. On Mac, open **Colvia · Choose the original** and select `Choose file`. On Windows, open the file in **Colvia · Choose the original · Read on this device**

Colvia opens **Pseudonym copy preview** after masking any information it detects. Even if Colvia finds nothing to mask, you still get to review the copy.

## 3. Review and adjust the copy

### Check what Colvia masked

In the example, 〔Masked〕 replaces the email address. “Blue Island Store” and `sample.invalid` are still visible. Check your own documents for details that need the same attention.

Review the cards for slides, PDF pages, sheets or sections. Each slide number appears in the card title and in the copy sent to the agent. Earlier copies or copies prepared in Korean may show `슬라이드 1` and 〔가림〕 instead of `Slide 1` and 〔Masked〕.

Review the relevant sections. For a new Work, you can select `Review Work scope` from any section. This step does not send the copy.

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

Colvia returns to the section you were reading. Check the changed passages. Look for “Organization A,” the 〔Masked〕 marker in place of the email and internal server, and `sample.invalid` in the public example.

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
