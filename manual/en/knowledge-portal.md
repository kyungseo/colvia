# Find a decision in the knowledge portal and pick up where you left off

[User guide](README.md) · [한국어](../ko/knowledge-portal.md) · [Review and accept a Work](work.md#review)

“Why did we settle on three retries?” Start with a phrase you remember, even if you’ve forgotten the filename or Work ID. In this exercise, you’ll compare a proposal with a later decision and learn where to check whether anyone implemented it.

## 1. Start in chat

In a [connected project](install.md), ask in your usual chat:

> Open this project’s knowledge portal.

The first time you open the portal, you may be asked to register the tool for this project. Register it to open the portal from chat next time, or say “Open it just this once without registering.” [Set up the tool or open it directly](#open-portal)

Each new portal session has a different address. A bookmark will not reopen the portal. Ask in chat to open it again.

Searching and reading in the browser use no AI tokens. Chat requests to open the portal or analyze evidence can use tokens.

| Task | Where to look |
| --- | --- |
| Search on this device | The portal searches connected Work records, accepted revisions and documents or folders you included. |
| Check a known Work | Give its title in chat and ask for a specific revision and its decision history. |
| Ask the agent to search across the project | Only sources approved for chat excerpts are eligible. Documents and Work evidence have separate permissions. |
| Read an accepted pseudonym result | Open it in the local portal. Agent search excludes these results from its excerpts. |

If the project has no searchable records yet, select `Choose documents to search` under `Choose documents for this project`. If you already have Work records, search by title or a phrase you remember, even before adding documents. Use `Manage search scope` below the search box to change which folders to include.

Below the search box, check the number of project records and documents in each source. The results show how many documents the portal searched and how many documents and Work records appear on this page. You can select several passages from one document. `Not searched` means you selected a different scope. `Count incomplete` means the full count is unknown.

## 2. Register a practice folder

Create an empty folder named `practice-notes` inside the project. Use a text editor to save the following text as UTF-8 in `Plan.md` inside that folder.

```markdown
# Order processing proposal
We propose up to 5 retries. Review customer wait times before deciding.
```

For this exercise, add just this folder.

1. In Manage search scope, select `practice-notes`. If it isn’t listed, enter its name relative to the project.
2. Select Preview selection and review what will be included and excluded. Select Include in search, then Back to search.
3. Search for `wait times`. Select `practice-notes` in the search scope to look in that folder alone.

## 3. Compare the proposal with the decision

Keep the proposal. Add `Decision.md` to the same folder.

```markdown
# Order processing decision
Supersedes: [earlier proposal](Plan.md)
We decided to reduce the maximum number of retries from 5 to 3.
This reduces customer wait times. Operations checks recovery after the last failure.
```

1. Search for `retries`. The next search includes new documents in the approved folder.
2. Expand `Surrounding text` and open the source. In the decision card, expand `Document references` and open the earlier proposal under `Replaces`. The proposal suggested five retries. The decision says the team lowered the limit to three to cut customer wait times. You’ll need more evidence to explain why they chose exactly three.
3. Select `Back to search results` and search for `Operations`. Open the passage that identifies who checks recovery.

In a large collection, the decision you need may be missing from the results. Try searching again with a key phrase or number from the source.

Try asking two questions about the same documents. `How many retries were originally proposed?` leads to the proposal for five on line 2 of `Plan.md`. `How many retries did we decide on?` leads to the decision to allow three on line 3 of `Decision.md`.

Search for `0.7.0` to see standalone mentions of `0.7.0` or `v0.7.0` first. Results also include the number in filenames, product names, version ranges and prerelease labels. Extra digits, as in `0.7.01`, rule out a match. For a specific prerelease, enter the label as written, such as `0.7.0-rc1` or `0.7.0rc1`. Search for `0.7` or `0.7.x` to find the entire series, including prereleases.

**The exercise has no evidence of implementation yet.** You’ve created two documents. The card can say “Work application unverified. No accepted revision is linked.” If it says an accepted revision needs confirmation, check the acceptance history for the Work the document refers to.

## 4. Take two passages back to chat

![Compare a proposal for five retries with a decision to allow three, then copy the passages with sources and review before sending.](../assets/gallery/guide-portal-en.png)

1. Search for `retries`. Choose `Select passage` beside the five-retry proposal in `Plan.md` and the three-retry decision in `Decision.md`. A passage counts as one selection even when it contains several sentences. Selecting it does not send it to chat.
2. Choose `Review text to copy` at the bottom. Check the filenames, line numbers and any document version or accepted revision. To bring in the reason, choose `Include adjacent sentences`. The extra text shown around the highlighted passage will be copied too.
3. Other apps or devices may share your clipboard. Leave only the text you want to share and choose `Copy with sources`. Colvia rechecks the text and permissions. Paste into your conversation and check for names or sensitive values.
4. Add a question and send it yourself.

> What retry limit did we choose, and why?

Check that the reply distinguishes the proposal of five retries from the decision to allow three to reduce customer wait times. These two documents cannot establish whether the decision was implemented.

When a decision and its reason share a line, turn off `Include adjacent sentences` and use `Quote` to choose a sentence or `Entire line`. Turn on `Include adjacent sentences` to add the nearest sentences on the same line. If you selected the entire line, this adds the nearest sentences from the lines above and below. Review the text outside the highlight before copying. Quotes keep the source Markdown for bold text and links.

If the preview reports missing text, copying is disabled. Leave out adjacent sentences or choose a shorter sentence. To verify the source, open `Source and revision details`. Copying leaves the agent’s excerpt permissions unchanged.

Use `Deselect passage` to remove one selection or `Clear all` to start over. For a large selection, copy the current batch and choose `Review remaining passages`.

This one-time copy works with chat excerpts off. You can review the preview while the portal stays open. If you leave the portal unused for two hours, reopen it from the chat or launcher. Your approved search scope stays available. If an item changes or access is withdrawn, search for the current source and choose it again. If automatic copy fails, copy the text shown. Your selection stays available. Use `I copied this batch. Clear it` after copying it yourself if you want to keep only the remaining passages. Protected documents and credentials are excluded. The portal cannot remove text after you paste it into a chat.

<a id="open-portal"></a>

## Open from chat and set up the tool

In a Codex or Claude Code chat for the connected project, ask “Open this project’s knowledge portal.” If the tool is available, it opens in your system default browser. For first-time setup, review the project and chat tool in the agent’s preview, then approve registration. Start a new chat in the same project and ask again. If the chat app prompts for project trust or tool approval, verify the project and tool.

To open the portal just this once, ask for that in chat or use the direct command below. To manage registration from the terminal, start with this preview.

```sh
./colvia knowledge chat-setup
```

Preview the project settings for Codex and Claude Code. To set up only one, add `--client codex` or `--client claude`. Review the project and files, then repeat the command with the `--receipt` from the preview to confirm. The Colvia entry contains this computer’s installation paths. Check the files shown in the terminal or JSON preview before staging them in Git or sharing them.

When you receive the project on another computer, check `.codex/config.toml` for Codex or `.mcp.json` for Claude Code.

- `Already registered · unchanged` means you can open the portal in a new chat.
- If you see `Check settings`, the file is unchanged. Back up the file and review only the old `colvia_knowledge` entry for a conflict. For a format error, repair the TOML or JSON in the reported file. Keep settings for other tools.
- After `Unverified · check the file`, check the per-file statuses and run the same command again for a fresh preview. Use the new `--receipt` when you register this installation.

To search now, run `./colvia knowledge open` on macOS or `.\colvia.cmd knowledge open` on Windows from the connected project folder. This opens the default browser without chat setup.

If the chat app prompts you to trust the project or connect an MCP tool, verify the project and tool. Start a new conversation in that project. The chat tool asks the system to open the default browser. You enter the search in the browser.

> Open this project’s knowledge portal.

You can also ask in chat to add sources.

> Include the docs and meeting notes folders in this project’s knowledge search.

The same scope manager opens in the default browser. Review the candidates and preview the selection, then choose Include in search to apply it.

If the chat tool rejects a folder, ask “Open Manage search scope” and choose the folder yourself. When calling the tool, set `view=scope` and pass only names such as `docs` in `folders`. Enter subfolder paths in the browser.

Keep the conversation open while you browse. To close only the portal, select **Close portal** at the top of the page. If the session expires, open the portal again.

## Explore sources and search results

At the top of the portal, choose `English` or `한국어` for this session. Choose `Follow Colvia` to return to your Colvia language setting. The portal doesn’t translate queries or documents. For a document that mixes languages, use the wording in the source, as in `Payment retries는 몇 회로 정했지?`.

You can search business documents, contracts, meeting notes and customer materials locally within the scope you choose. Files added later to an approved folder appear on the next lookup. Chat excerpts require separate permission. To choose just one file, preview and confirm `./colvia knowledge select --file practice-notes/Plan.md`. The same command can select an individual file outside the project. Shared artifact folders are outside automatic discovery. For a PDF or presentation, save the passages you need in Markdown with the original title, version and page or slide number. Keep pseudonym-copy originals, name mappings and restored copies out of the search scope.

If the project has a `docs/` folder, Colvia suggests it when you first connect. Confirm the preview to include it. New Markdown files in the selected folder are searchable on the next lookup. New folders start with Markdown. Select **Plain text (.txt)** or **JSON (.json)** in the preview form if you need those formats. Previously registered folders keep their existing formats.

For deliverables, select the subfolder you need, such as `artifacts/reports`, under Manage search scope. This selection is independent of Git ignore rules.

In a large folder, use **Next preview page** or **Previous preview page** to review more files. Your confirmation applies to the selected folders and file formats. Search checks permissions and exclusions across all pages. In the terminal, use the reported `--preview-from` position with the same selection command.

### Add folders outside the project

1. Open **Manage search scope** and find **Add a folder outside this project**.
2. Copy the full path of the folder you need from your file manager and paste it here. Choose any additional formats.
3. Select **Preview external folder**, review what will be included and choose **Include external folder**. You can add multiple external folders to this project’s local search.

Current sources shows the folder, its location and the selected formats. Choose **Remove external folder** and confirm to remove that source. The files stay on your device. If you selected a file individually, check that registration separately. If a folder moved or you want to change its formats, select the folder and formats again. To narrow the formats, remove the folder first. Chat excerpts require their own approval.

### Manage the sources you added

If a file you selected in an earlier version on Mac disappears from search after a restart or edit, select it again. Colvia leaves it out when it cannot verify that it is the same file. On Mac, select individual files on a local APFS volume.

Manage search scope lists the count and refresh state for each source. Select Check now to refresh the view. Select Pause to stop searching a folder temporarily or Remove from list to stop tracking it. Review the change before you confirm. A separately selected file can stay in scope. To keep a parent folder and omit one of its subfolders, choose the subfolder under Subfolder exclusions and preview the exclusion.

After reviewing scope, select Back to search to search all included sources with the same query. Use Tab and Shift+Tab to move, Enter to search or open a link, and Space to expand a section.

If Colvia skips a UTF-16 or CP949 document because it cannot read it as UTF-8, keep the original. Open it in a text editor using its original encoding and check that the characters look right. Use **Save As** to make a UTF-8 copy under a different name. Add the copy in Manage search scope, or save it in an approved folder and search again.

Adding a folder leaves chat excerpt permissions as they were. Pausing a source or excluding a subfolder also revokes any allowed excerpts from those documents. To share excerpts again after restoring local search, approve them separately.

### Pick up a Work before adding documents

You can search plans, reviews and acceptance records before adding any documents. For example, search for `payment retries` to find a Work called “Improve payment retries.”

Open **Pick up from the record** and check three things.

- **Why did the work start?** Read the original reason and approved plan. If a protected Work has no recorded reason, look at its plan and verification criteria.
- **Which revision was accepted?** Check the revision requests and test results. A revision that passed its checks might differ from the one you accepted. Open the acceptance record to check the revision number, read that submission and see any reason you recorded.
- **What comes next?** If a submission is in review, ask to open the revision in the chat where you started the Work, then select `Check again` in the portal. Open any linked next Work and check its prerequisites. You can find unstarted candidates by title or by the reason they were proposed.

If you reopened or discarded a Work after accepting it, **Previously accepted result** still shows the text you accepted then. Before starting a dependent Work, check the current status to see whether you need to accept a revision again.

<a id="compare-revisions"></a>

### Three checks when you return to a project

In a project with previous work, search for a phrase you remember. Before asking a new agent to make changes, check each source in turn.

| Question | Where to look | Retry example |
| --- | --- | --- |
| What did we decide and why? | Decision text and reasons in revision requests | The team reduced the proposed limit from five to three to cut wait times. |
| Which revision did we accept? | Acceptance record and the exact revision of the linked Work | Read the accepted code to check whether it specifies three. |
| What does the file say now? | Open the same project file and compare it with the accepted text | If it says five, look for the reason it changed again. |

Keep the current file intact while you investigate. There may be a later decision or a change still under review. Open any linked follow-up Work. If evidence is missing, leave the affected change unconfirmed.

Check that you can share the passages before pasting them into chat. Then try asking this question.

> The accepted revision says three, but today’s file says five. Did we decide to change it again? Leave the files as they are for now.

If you start a new Work, include the reason in the plan or revision request so you can find it next time. [Write a handoff for a teammate](work.md#project-handoff)

#### Check whether a decision made it into an accepted revision

| Portal label | What to check |
| --- | --- |
| Accepted revision verified | Open that revision and check whether it implements the decision. |
| Acceptance reference mismatch · check applicability | Compare the cited revision with the one actually accepted. |
| Mentions · check whether the document applies | A name alone cannot establish a link. Inspect the submission for that Work. |
| Work application unverified. No accepted revision is linked. | Check the acceptance history of the relevant Work. |
| Conflicting replacement records · check applicability | Compare both sources and their scope to see which decision superseded the other. |

If a record won’t open, check the connected project and permissions first. An acceptance record may still exist. Follow up only on work that depends on this decision.

<a id="portal-accepted"></a>

## Find the accepted revision and the next task

Open a matching line to read the accepted text above and below it. The reader uses the accepted revision. Large accepted revisions open in sections. If the portal cannot verify the whole source within its reading budget or the file cannot be read as UTF-8 text, check the submission reference and file for the same accepted revision in Work details.

You can read accepted pseudonymous text in the local portal. It’s excluded from chat search and `Copy with sources`. Originals, name mappings, and restored copies remain protected. Read the result locally and, if needed, write a summary you are allowed to share in chat.

- In a project with an accepted Work, search for a requirement or a phrase from a decision. If a linked acceptance appears, check the file and revision number and open the accepted text.
- If the working file has changed, use the accepted revision to see what was approved. If a document points to a different revision, check the acceptance record.
- Look for a linked follow-up and check its prerequisites. If there’s no follow-up record, you can decide what to do next. Opening a result doesn’t start a new Work.

You can also check the same project from the terminal. The second command opens the first source in the first result.

```sh
./colvia knowledge search "retries"
./colvia knowledge source --query "retries" --result 1 --item 1
```

For a question about both a change in direction and release scope, open the passages under **Evidence for this question** above the results. Read the recorded proposals and decisions there, then check any verified Work acceptance separately. Reasons or acceptance that you cannot trace to a record still need checking. Ask for an exact release to see decisions for that version. For a release series such as 0.7, check the version shown for each source.

In `Decision evidence and Work records`, check that each passage concerns the subject you asked about. For example, if you ask `Why did we limit payment retries to two?`, check for an unrelated SMS retry limit in the same document. If several decisions appear or a replacement is unclear, follow the line links to compare the sources.

Suppose the minutes say “The team decided to reduce payment retries from the draft limit of five to two.” Five was the proposal. Two was the agreed limit. If the minutes themselves are a draft, look for the approved record.

For a list under “Decisions” or “결정 사항”, read the heading and nearby sentences. “Limit payment retries to three” gives a value. “Operations will set the retry limit later” only tells you who will decide. The portal can miss or misclassify these statements. Check the date and any later changes before relying on a decision.

“We decided not to” records a decision. “We have not yet decided” leaves the question open. If the document says the decision was withdrawn, look for a later record. Check the Work acceptance history to see which revision reflects the decision. Expand a group to see more evidence. If the summary covers only some passages, open the sources from the results below.

A general question like “Where did we leave off?” can show suggested plans or progress documents. These suggestions are based on the type of document. Open the source to check what it says, or search for a phrase you remember for a more specific match.

Try a phrase from the records, such as “prevent duplicate charges” or “check a second payment.” When Work records are in scope, an empty search offers **Browse accepted revisions**. Open a revision to read the accepted text and check the linked submission.

You can paste a full question from chat or a sentence from a document into Search. If only part of the wording occurs in your sources, open the matching passage and check the context.

For a long Work history, choose **Project records** to search Work separately. If search is partial, use **Continue through remaining Work** before deciding that a record is missing.

You can review different previews in different tabs. If you save a scope change in one tab, review any scope preview opened earlier before trying to save it. When you return to another tab, the portal checks whether search scope or protection changed before showing what you previously opened.

### Hand over project documents

Use existing project documents to keep the goals and progress, the reasons for decisions, the changes made after review, the approaches that failed, and the first file to open next. Use relative Markdown links between the plan, decisions and handoff so someone with only the documents can use them. The portal shows the type and status written in the document. It checks acceptance separately in the Work record.

A new document in a selected folder becomes searchable on the next lookup. For a document written elsewhere, review the folder or file under Manage search scope. To check one file without editing the scope, run `./colvia knowledge scope --file docs/Handoff.md`. Adding a source and allowing chat excerpts are separate choices.

In a different connection, a matching Work title or revision can still leave the document’s acceptance marked **Check applicability**. You can still read the decision and next step. When the link is verified, open the accepted revision to read the recorded result and compare it with the current file. The project documents and any result files you share can be opened without the portal.

## Let the agent search for evidence

**Allow only material you can share in chat.** When Colvia detects credentials in an approved document or Work, it leaves that material out of chat excerpts. Use the local portal to read the evidence you need. Preview each change and append its own `--receipt` and value only to the command you want to approve.

| What to allow | Command in the connected project |
| --- | --- |
| Add just the current version of the practice decision | `./colvia knowledge select --file practice-notes/Decision.md --agent` |
| Also allow excerpts from this project’s Work records | `./colvia knowledge select --agent-work` |
| Revoke all chat excerpt permissions for this project | `./colvia knowledge select --agent-clear` |

With local-only access, chat says excerpt access is off. You can keep using the local portal. To practice a chat answer, the first choice is enough. Review and approve the new version if you change the file. Revocation affects future lookups. It cannot recall text already sent to chat.

For “Where did we leave off?” or “What should I do first?”, start with project status to see work in progress and prerequisites. If several Works fit, choose by title. To answer “Why did this change?”, the chat searches evidence allowed for excerpts. You can read other Work evidence and documents you have kept local in the portal.

> Why did we choose three retries? Check the Colvia records.

If you shared the practice decision, check the cited passage about reducing customer wait times. In a real project, try asking “Which revision put that into effect?” Without a linked acceptance record, the decision alone can’t confirm implementation.

## If you can’t find what you need

| What happened | What to check |
| --- | --- |
| Chat won’t open the portal | Check the connected project and client. Start a new conversation after setup, or use `knowledge open` from the terminal. |
| No results match | Try a phrase from a goal, revision reason, check, or document. If you’re searching one source, select Search all sources for this query, or check the included sources under Manage search scope. |
| A document’s text could not be read | Put the passages you need from the PDF or PowerPoint in Markdown. Include the original title, version, and page or slide number, then add the Markdown file to search. |
| Only part of the material was searched | Choose **Continue through the remaining documents** to see the next section, or narrow the sources below the search box. The portal checks documents in groups of up to 1,600. Large accepted revisions and local Markdown, text, and JSON files open in sections. Search only shows a section once the whole source has been verified within the reading budget. If a source was skipped, narrow the search scope. Chat excerpts stay within the existing permissions and checks. |
| The source changed after your search | Search again to open the current location. Review and reselect a file or folder if it was replaced. |
| The portal finds a passage but chat doesn’t | Local selection and chat excerpt permissions are separate. Keep the passage local if it can’t be shared. |
| You need a pseudonymized copy | See the [pseudonymized copy guide](pseudonym-copy.md). Keep originals containing real names, mappings and restored files out of search. |
