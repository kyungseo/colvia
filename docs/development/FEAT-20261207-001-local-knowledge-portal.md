# Local project knowledge portal

The Owner selected a local portal opened from a connected-project chat.
Use one read-only lookup over explicitly selected documents and verified Work.
Keep the HTML view independent of the linked record format. Reuse the installed
runtime and default browser rather than requiring a separate runtime or a port.

## Scope and baseline

Baseline 4db4f41. Add managed CLI commands and the installed agent guide.
Define a small catalog of selected documents that can be extended without changing the search. Use the
canonical Work selection and exact file body for accepted revision display.
The developer CLI additionally takes an explicit catalog in source mode.
No new Work lifecycle action, background service, installation, or publication.

A managed link stores the selected document identities in the private
Colvia user-data home for the verified project and authority instance.
The minimal catalog example is in the installed agent guide. Search and
portal requests do not publish a new Work state.

## Verification

Check explicit records, live document revisions, exact Work acceptance, shared
CLI and HTTP results, request boundaries, screen entry and cleanup. Use small
fixtures for negative checks and keep local operational evidence outside source.
Record separately the status of standard-user packaged checks per platform.

The R0 review is complete. Its findings and dispositions are in the Owner's
private working record. R1 reviewed the candidate source. Device qualification is tracked separately.

## Connected chat entry

The follow-up uses the ordinary local Codex project's supported stdio MCP
registration. The user can print a scoped registration from the managed
launcher. The installed manager validates the process working directory and
registration; the tool takes no arguments. It reuses the read-only portal path
and does not enable tools in protected Work. The chat connection owns the
listener and stops it on disconnect. Test this route separately from invoking
the managed launcher directly and from protected execution.

## First-action guidance follow-up

An explicit request to open the connected project's portal uses the registered
MCP tool first in ordinary local chat. Other requests and unregistered hosts
keep the existing guide path. Existing connections keep their managed files
and receive direct-action guidance from the registered server and tool. The
protected Windows worker keeps its existing policy and verifies either exact
managed guide version. The focused local suite and a model-free App Server
RPC passed. One signed Windows chat turn on the existing connection is still
required to observe the model's first action. The Owner's working record
holds the R0/R1 responses, dispositions and the device trial approval draft.

## Source scope and sharing in the 0.7 integration

The portal reads a project-scoped local catalog. People can select documents or folders and see the effective sources. Preview additions, including future documents under a selected folder. Preserve the query and the return path when users change scope or inspect a source. Show what was skipped when results are incomplete. Keep protected originals, mappings and restored outputs out of the published evidence.

The [chat tool](../../src/colvia/knowledge_chat.py) opens the browser and returns a status message. An ordinary open needs no arguments. A request to manage sources may pass a scope view and folder hints. Only the user confirms the change locally. A separate [agent lookup](../../src/colvia/knowledge.py) can return authorized excerpts. Selecting a local folder does not grant that access. The restriction applies to these Colvia operations and does not govern every tool available to an independent chat host.

A search match can explain a decision without proving its application. Show the source passage, distinguish an explicit relationship from a text match, and check the actual acceptance before linking a revision. A missing link leaves application unconfirmed. Follow [continuity checks](../../tests/test_knowledge_continuity.py) and [Work acceptance checks](../../tests/test_knowledge_work_acceptance.py).

### Scope regression to retain

A synthetic document containing a credential-shaped value was skipped in automatic folder discovery. Explicit local selection made it searchable. Explicit chat permission then exposed the value in a local agent-response fixture. Revocation removed the agent result while preserving local lookup. No external transmission was needed to reproduce the issue.

Exercise explicit documents and Work results as well as automatic sources. Check titles, headings, nearby passages and returned metadata. Keep legitimate local business documents searchable. Verify exclusion, revocation and the handling of protected values against the actual integrated candidate before closing the finding. See [source management](../../tests/test_knowledge_scope.py) and [local-only behavior](../../tests/test_knowledge_first_use.py).
