# Find a decision in the knowledge portal and pick up where you left off

[User guide](README.md) · [한국어](../ko/knowledge-portal.md) · [Review and accept a Work](work.md#review)

“Why did we settle on three retries?” Start with a phrase you remember, even if you’ve forgotten the filename or Work ID. In this exercise, you’ll compare a proposal with a later decision and learn where to check whether anyone implemented it.

## 1. Start in chat

If the portal tool is set up in your [connected project](install.md), ask your agent to open it.

> Open this project’s knowledge portal.

When your default browser opens, enter a phrase you remember from a document or decision. Searching the portal and reading source documents or accepted revisions runs on your device and uses no AI tokens. Asking in chat to open the portal or analyze evidence uses tokens in that conversation.

On a first visit, the portal may suggest this project’s README and document folders. Connected Work records and verified accepted revisions are searchable by default. You can choose documents later under Manage search scope (`검색 범위 관리`), above the search box.

## 2. Register a practice folder

Create an empty folder named `practice-notes` inside the project. Use a text editor to save the following text as UTF-8 in `Plan.md` inside that folder.

```markdown
# Order processing proposal
We propose up to 5 retries. Review customer wait times before deciding.
```

Open the portal and add the practice folder. If you haven’t set up the chat tool, run `./colvia knowledge open` from the root of the connected project. In Windows PowerShell, replace `./colvia` with `.\colvia.cmd`.

1. In Manage search scope (`검색 범위 관리`), select `practice-notes`. If it isn’t listed, enter its name relative to the project.
2. Select Preview selection (`선택 범위 미리보기`) and review what will be included and excluded. Select Include in search (`검색에 포함`), then Return to search (`검색으로 돌아가기`).
3. Search for `wait times`. Select `practice-notes` in the search scope to look in that folder alone.

![Portal preview showing the number of synthetic documents and the local confirmation button](../assets/gallery/portal-source-scope-preview.jpg)

You can search business documents, contracts, meeting notes and customer materials locally within the scope you choose. Files added later to an approved folder appear on the next lookup. Chat excerpts require separate permission. To choose just one file, preview and confirm `./colvia knowledge select --file practice-notes/Plan.md`. The same command can select an individual file outside the project. Shared artifact folders are outside automatic discovery. For a PDF or presentation, save the passages you need in Markdown with the original title, version and page or slide number. Keep pseudonym-copy originals, name mappings and restored copies out of the search scope.

### Manage the sources you added

Manage search scope (`검색 범위 관리`) lists the count and refresh state for each source. Select Check now (`지금 다시 확인`) to refresh the view. Select Pause (`일시 중지`) to stop searching a folder temporarily or Remove from list (`목록에서 빼기`) to stop tracking it. Review the change before you confirm. A separately selected file can stay in scope. To keep a parent folder and omit one of its subfolders, choose the subfolder under Subfolder exclusions (`하위 폴더 제외`) and preview the exclusion.

![Portal scope after excluding docs/internal, with refreshed counts for docs and meeting notes](../assets/gallery/portal-source-scope-exclusion.jpg)

After reviewing scope, select Return to search (`검색으로 돌아가기`) to search all included sources with the same query. Use Tab and Shift+Tab to move, Enter to search or open a link, and Space to expand a section.

Adding a folder leaves chat excerpt permissions as they were. Pausing a source or excluding a subfolder also revokes any allowed excerpts from those documents. To share excerpts again after restoring local search, approve them separately.

## 3. Open the portal from chat next time

Skip setup if the chat tool is already registered or you only use the terminal to open the portal.

```sh
./colvia knowledge chat-setup
```

Review the proposed project settings for Codex and Claude Code. To configure one client, add `--client codex` or `--client claude` to the command. Check the project and files, then repeat the command with the `--receipt` and value from this preview. Keep settings containing local installation paths out of shared repositories.

If the chat app prompts you to trust the project or connect an MCP tool, verify the project and tool. Start a new conversation in that project. The chat tool asks the system to open the default browser. You enter the search in the browser.

> Open this project’s knowledge portal.

You can also ask in chat to add sources.

> Include the docs and meeting notes folders in this project’s knowledge search.

The same scope manager opens in the default browser. Review the candidates and preview the selection, then choose Include in search (`검색에 포함`) to apply it.

Keep the conversation open while you browse. To close only the portal, select Close portal (`포털 종료`) at the top of the page. If the session expires, open the portal again.

## 4. Add a decision and compare the sources

Keep the proposal. Add `Decision.md` to the same folder.

```markdown
# Order processing decision
Supersedes: [earlier proposal](Plan.md)
We decided to reduce the maximum number of retries from 5 to 3.
This reduces customer wait times. Operations checks recovery after the last failure.
```

1. Search again for `retries`. The next search includes new documents in the approved folder.
2. Expand the surrounding text (`앞뒤 문맥`) and open the source. In the decision card, expand Document references (`문서에 적힌 연결`) and open the earlier proposal under Replaces. The proposal suggested five retries. The decision explains why the team chose three. For separate search hits with no link, or conflicting decisions, check the sources to see which applies.
3. Return to the results (`검색 결과로 돌아가기`) and search for `Operations`. Open the passage that identifies who checks recovery.

**The exercise has no evidence of implementation yet.** You’ve created two documents. The card can say Work application unconfirmed, no accepted revision linked. If it says an accepted revision needs confirmation, check the acceptance history for the Work the document refers to.

## 5. Check the accepted revision and the next task

- In a project with an accepted Work, search for a requirement or a phrase from a decision. If a linked acceptance appears, check the file and revision number and open the accepted text.
- If the working file has changed, use the accepted revision to see what was approved. If a document points to a different revision, check the acceptance record.
- Look for a linked follow-up and check its prerequisites. If there’s no follow-up record, you can decide what to do next. Opening a result doesn’t start a new Work.

You can also check the same project from the terminal. The second command opens the first source in the first result.

```sh
./colvia knowledge search "retries"
./colvia knowledge source --query "retries" --result 1 --item 1
```

## 6. Ask the agent to summarize the evidence

**Allow only material you can share in chat.** When Colvia detects credentials in an approved document or Work, it leaves that material out of chat excerpts. Use the local portal to read the evidence you need. Preview each change and append its own `--receipt` and value only to the command you want to approve.

| What to allow | Command in the connected project |
| --- | --- |
| Add just the current version of the practice decision | `./colvia knowledge select --file practice-notes/Decision.md --agent` |
| Also allow excerpts from this project’s Work records | `./colvia knowledge select --agent-work` |
| Revoke all chat excerpt permissions for this project | `./colvia knowledge select --agent-clear` |

With local-only access, chat says excerpt access is off. You can keep using the local portal. To practice a chat answer, the first choice is enough. Review and approve the new version if you change the file. Revocation affects future lookups. It cannot recall text already sent to chat.

> Why did we choose three retries? Check the Colvia records.

If you shared the practice decision, check the cited passage about reducing customer wait times. In a real project, try asking “Which revision put that into effect?” Without a linked acceptance record, the decision alone can’t confirm implementation.

## If you can’t find what you need

| What happened | What to check |
| --- | --- |
| Chat won’t open the portal | Check the connected project and client. Start a new conversation after setup, or use `knowledge open` from the terminal. |
| No results match | Try a shorter phrase from the document. If you’re searching one source, select Search all sources for this query (`이 검색어로 전체에서 다시 검색`), or check the included sources under Manage search scope (`검색 범위 관리`). |
| Only part of the material was searched | If the document list reached its limit, use Subfolder exclusions (`하위 폴더 제외`) to omit folders you don’t need right now. If the search reached its content-reading limit, select one relevant source above the search box. If Work records are incomplete, open the Work details and acceptance history. Search considers up to 1,600 Markdown, text or JSON files per project, up to 4 MiB per file. |
| The source changed after your search | Search again to open the current location. Review and reselect a file or folder if it was replaced. |
| The portal finds a passage but chat doesn’t | Local selection and chat excerpt permissions are separate. Keep the passage local if it can’t be shared. |
| You need a pseudonym copy | See the [pseudonym copy guide](pseudonym-copy.md). Keep originals containing real names, mappings and restored files out of search. |
