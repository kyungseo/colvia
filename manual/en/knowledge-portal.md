# Find a decision in the knowledge portal and pick up where you left off

[User guide](README.md) · [한국어](../ko/knowledge-portal.md) · [Review and accept a Work](work.md#review)

“Why did we settle on three retries?” Start with a phrase you remember, even if you’ve forgotten the filename or Work ID. In this exercise, you’ll compare a proposal with a later decision and learn where to check whether anyone implemented it.

## 1. Start in chat

If the portal tool is set up in your [connected project](install.md), ask your agent to open it.

> Open this project’s knowledge portal.

When your default browser opens, enter a Work title or words you remember from the records. Searching the portal and reading source documents or accepted revisions runs on your device and uses no AI tokens. Asking in chat to open the portal or analyze evidence uses tokens in that conversation. Run the search again after changing files or search scope. Earlier source links check the current file and permissions again.

For a question about both a change in direction and release scope, open the passages under **Evidence for this question** above the results. Read the recorded proposals and decisions there, then check any verified Work acceptance separately. Reasons or acceptance that you cannot trace to a record still need checking. Ask for an exact release to see decisions for that version. For a release series such as 0.7, check the version shown for each source.

### Select sentences to paste into chat

1. Ask “Open this project’s knowledge portal.” Search for “payment retries” and choose `Select sentence` next to a match in the results or in the source reader. Use `Deselect sentence` to remove one or `Clear all` to remove the entire selection.
2. Choose `Review text to copy` at the bottom of the screen. Check the title, source, revision, and selected sentences. Use `Include the adjacent lines` if you need context. If the text is split into batches, copy the current batch and choose `Review remaining sentences`.
3. Choose `Copy with sources`. Colvia checks the source and permissions again, then confirms when the text is copied. Paste the evidence into the chat you choose and add your own request, for example “Compare the earlier five-attempt proposal with the accepted three-attempt limit.”

This one-time copy works with chat excerpts off. You can review the preview while the portal stays open. If you leave the portal unused for two hours, reopen it from the chat or launcher. Your approved search scope stays available. If an item changes or access is withdrawn, search for the current source and choose it again. If automatic copy fails, copy the text shown. Your selection stays available. Use `Deselect this batch` after copying it yourself if you want to keep only the remaining sentences. Protected documents and credentials are excluded. The portal cannot remove text after you paste it into a chat.

![Selecting payment retry passages and reviewing the text and sources before copying](../assets/gallery/portal-copy-sentences-en.gif)

At the top of the portal, choose English or 한국어 for this portal session. Choose Follow Colvia to use your Colvia language setting. Source documents and searches stay in their original language.

On a first visit, the portal may suggest this project’s README and document folders. Connected Work records and verified accepted revisions are searchable by default. You can choose documents later under Manage search scope, above the search box.

A general question like “Where did we leave off?” can show suggested plans or progress documents. These suggestions are based on the type of document. Open the source to check what it says, or search for a phrase you remember for a more specific match.

Try a phrase from the records, such as “prevent duplicate charges” or “check a second payment.” When Work records are in scope, an empty search offers **Browse accepted revisions**. Open a revision to read the accepted text and check the linked submission.

You can paste a full question from chat or a sentence from a document into Search. If only part of the wording occurs in your sources, open the matching passage and check the context.

For a long Work history, choose **Project records** to search Work separately. If search is partial, use **Continue through remaining Work** before deciding that a record is missing.

You can review different previews in different tabs. If you save a scope change in one tab, review any scope preview opened earlier before trying to save it. When you return to another tab, the portal checks whether search scope or protection changed before showing what you previously opened.

## 2. Register a practice folder

Create an empty folder named `practice-notes` inside the project. Use a text editor to save the following text as UTF-8 in `Plan.md` inside that folder.

```markdown
# Order processing proposal
We propose up to 5 retries. Review customer wait times before deciding.
```

Open the portal and add the practice folder. If you haven’t set up the chat tool, run `./colvia knowledge open` from the root of the connected project. In Windows PowerShell, replace `./colvia` with `.\colvia.cmd`.

1. In Manage search scope, select `practice-notes`. If it isn’t listed, enter its name relative to the project.
2. Select Preview selection and review what will be included and excluded. Select Include in search, then Back to search.
3. Search for `wait times`. Select `practice-notes` in the search scope to look in that folder alone.

![The scope preview shows the chosen README, what will be included, and that chat excerpts are off](../assets/gallery/portal-source-scope-preview-en.jpg)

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

Manage search scope lists the count and refresh state for each source. Select Check now to refresh the view. Select Pause to stop searching a folder temporarily or Remove from list to stop tracking it. Review the change before you confirm. A separately selected file can stay in scope. To keep a parent folder and omit one of its subfolders, choose the subfolder under Subfolder exclusions and preview the exclusion.

![The preview explains how pausing a folder affects local search and future chat excerpts](../assets/gallery/portal-source-scope-exclusion-en.jpg)

After reviewing scope, select Back to search to search all included sources with the same query. Use Tab and Shift+Tab to move, Enter to search or open a link, and Space to expand a section.

If Colvia skips a UTF-16 or CP949 document because it cannot read it as UTF-8, keep the original. Open it in a text editor using its original encoding and check that the characters look right. Use **Save As** to make a UTF-8 copy under a different name. Add the copy in Manage search scope, or save it in an approved folder and search again.

Adding a folder leaves chat excerpt permissions as they were. Pausing a source or excluding a subfolder also revokes any allowed excerpts from those documents. To share excerpts again after restoring local search, approve them separately.

### Pick up a Work before adding documents

Search for a Work by name. For example, enter `payment retry` if your project has a Work called `Improve payment retries`. In **Pick up from the record**, read the reason for starting, the approved plan and verification criteria, the revision request, what was accepted, the acceptance record, and which Work follows. Open the original record for its reason and the accepted text for the exact revision.

Plans, reviews, and acceptance records are searchable before you add any documents. The submission’s check results and the acceptance record have separate entries. If the acceptance record includes a reason, you can read it there. If a protected Work has no separately recorded reason for starting, you can still read its plan or check. Search by title or reason to find an unstarted candidate, which is marked as a candidate.

## 3. Open the portal from chat next time

In a Codex or Claude Code chat for the connected project, ask “Open this project’s knowledge portal.” If the tool is available, it opens in your system default browser. For first-time setup, review the project and chat tool in the agent’s preview, then approve registration. Start a new chat in the same project and ask again. If the chat app prompts for project trust or tool approval, verify the project and tool.

To open the portal just this once, ask for that in chat or use the direct command below. To manage registration from the terminal, start with this preview.

```sh
./colvia knowledge chat-setup
```

Preview the project settings for Codex and Claude Code. To set up only one, add `--client codex` or `--client claude`. Review the project and files, then repeat the command with the `--receipt` from the preview to confirm. The Colvia entry contains this computer’s installation paths. Check the files shown in the terminal or JSON preview before staging them in Git or sharing them.

When you receive the project on another computer, check `.codex/config.toml` for Codex or `.mcp.json` for Claude Code.

- **Already registered** means you can keep the current settings and start a new chat.
- A **conflict or format error** keeps the file intact. Back up the file and review only the old `colvia_knowledge` entry for a conflict. For a format error, repair the TOML or JSON in the reported file. Keep settings for other tools.
- After **partial or unverified setup**, check the per-file statuses and run the same command again for a fresh preview. Use the new `--receipt` when you register this installation.

To search now, run `./colvia knowledge open` on macOS or `.\colvia.cmd knowledge open` on Windows from the connected project folder. This opens the default browser without chat setup.

If the chat app prompts you to trust the project or connect an MCP tool, verify the project and tool. Start a new conversation in that project. The chat tool asks the system to open the default browser. You enter the search in the browser.

> Open this project’s knowledge portal.

You can also ask in chat to add sources.

> Include the docs and meeting notes folders in this project’s knowledge search.

The same scope manager opens in the default browser. Review the candidates and preview the selection, then choose Include in search to apply it.

Keep the conversation open while you browse. To close only the portal, select **Close portal** at the top of the page. If the session expires, open the portal again.

## 4. Add a decision and compare the sources

Keep the proposal. Add `Decision.md` to the same folder.

```markdown
# Order processing decision
Supersedes: [earlier proposal](Plan.md)
We decided to reduce the maximum number of retries from 5 to 3.
This reduces customer wait times. Operations checks recovery after the last failure.
```

1. Search again for `retries`. The next search includes new documents in the approved folder.
2. Expand Surrounding text and open the source. In the decision card, expand Document references and open the earlier proposal under Replaces. The proposal suggested five retries. The decision explains why the team chose three. For separate search hits with no link, or conflicting decisions, check the sources to see which applies.
3. Select Back to search results and search for `Operations`. Open the passage that identifies who checks recovery.

**The exercise has no evidence of implementation yet.** You’ve created two documents. The card can say “Work application unverified. No accepted revision is linked.” If it says an accepted revision needs confirmation, check the acceptance history for the Work the document refers to.

## 5. Check the accepted revision and the next task

- In a project with an accepted Work, search for a requirement or a phrase from a decision. If a linked acceptance appears, check the file and revision number and open the accepted text.
- If the working file has changed, use the accepted revision to see what was approved. If a document points to a different revision, check the acceptance record.
- Look for a linked follow-up and check its prerequisites. If there’s no follow-up record, you can decide what to do next. Opening a result doesn’t start a new Work.

You can also check the same project from the terminal. The second command opens the first source in the first result.

```sh
./colvia knowledge search "retries"
./colvia knowledge source --query "retries" --result 1 --item 1
```

### Hand over project documents

Use existing project documents to keep the goals and progress, the reasons for decisions, the changes made after review, the approaches that failed, and the first file to open next. Use relative Markdown links between the plan, decisions and handoff so someone with only the documents can use them. The portal shows the type and status written in the document. It checks acceptance separately in the Work record.

A new document in a selected folder becomes searchable on the next lookup. For a document written elsewhere, review the folder or file under Manage search scope. To check one file without editing the scope, run `./colvia knowledge scope --file docs/Handoff.md`. Adding a source and allowing chat excerpts are separate choices.

In a different connection, a matching Work title or revision can still leave the document’s acceptance marked **Check applicability**. You can still read the decision and next step. When the link is verified, open the accepted revision to read the recorded result and compare it with the current file. The project documents and any result files you share can be opened without the portal.

## 6. Ask the agent to summarize the evidence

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
| Only part of the material was searched | Choose **Continue through the remaining documents** to see the next section, or narrow the sources above the search box. The portal checks documents in groups of up to 1,600. Local Markdown and text files up to 16 MiB are searchable and long files open in sections. JSON and files enabled for direct agent lookup have a 4 MiB limit. You can manually copy eligible passages from longer Markdown and text files in the portal. For larger sources, add the relevant passages in Markdown with the original title and location. If Work records are incomplete, open the Work details and acceptance history. |
| The source changed after your search | Search again to open the current location. Review and reselect a file or folder if it was replaced. |
| The portal finds a passage but chat doesn’t | Local selection and chat excerpt permissions are separate. Keep the passage local if it can’t be shared. |
| You need a pseudonym copy | See the [pseudonym copy guide](pseudonym-copy.md). Keep originals containing real names, mappings and restored files out of search. |
