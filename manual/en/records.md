# Records, backups, and moving folders

[User guide](README.md) · [한국어](../ko/records.md) · English

What Colvia keeps, how to back up and restore records, and how to continue with existing records after moving a project folder.

[What Colvia keeps](#retained-contents) · [Pseudonym-copy files](#pseudonym-retention) · [Back up and restore](#backup) · [Continue after moving a folder](#move) · [Check a move from the command line](#move-cli)

<a id="retained-contents" name="retained-contents"></a>

## What Colvia keeps

When a Work plan is recorded, Colvia keeps the existing contents of the listed files. It also keeps submitted contents so you can return to the version you reviewed. List only the files the work needs. Colvia keeps information about out-of-scope changes separately from retained file contents.

| When | What is kept |
| --- | --- |
| A plan is recorded | The existing contents of the files in the plan, even before you approve it |
| You request a progress note | A short summary and fingerprints of approved files. Notes are included in backups. |
| You confirm a pause, return, discard or replacement | Reason, original phase, next action and any replacement. Backups include fingerprints of the paths observed at pause. |
| Add files before submission or during a requested revision | The backup includes the additional approval and original contents of existing files added to the scope. A new path is recorded as absent at the time of that approval. |
| A result is submitted for review | The contents changed within the approved scope (the submission) and the check results |
| You decide | Scope approvals, result acceptances, revision requests, and follow-up choices |

Records live in the operating system’s user-data directory, not in the project folder. See [files and folders](reference.md#locations) for the location.

The space and processing time needed for records and backups depend on the number of files and how much changes. Records accumulate over time, so check available space in projects with large files.

Colvia normally [keeps the two latest automatic pre-update backups](maintenance.md#update-space). To retain a specific point in time, export a separate file outside the management folder. Rotating backups leaves current Work records intact.

<a id="pseudonym-retention" name="pseudonym-retention"></a>

## What happens to pseudonym-copy files?

When you approve a copy for ordinary chat, Colvia leaves the original in place and stores its path and fingerprint, the positions of masked values and ordinary terms you chose to keep, the alias mapping and the approved text on this device. When you save a restored reply, Colvia first keeps a private local record, then writes a separate editable file where you choose. If saving stops, the private record may already exist. Moving or deleting the editable file leaves the approval and private record intact. These files are outside the project records backup. Manage your clipboard and anything you paste into chat separately.

| Action | Files and records |
| --- | --- |
| Export and restore project records | The export contains Work records and submitted review contents. It excludes external originals, private source copies, mappings and local restorations. Before switching devices or removing everything, restore the revisions you need and save them in a private location outside Colvia storage. A records backup alone cannot reverse the old pseudonyms on another device. |
| Move or disconnect a project | The original stays at the location you selected outside the project. The owner-area copy, mapping, and local restorations stay on the same device. |
| Discard a Work | The Work ends and its records and owner-area files are retained. Version 0.7 has no dedicated mapping list or individual deletion control. |
| Remove and reinstall Colvia | Removing and reinstalling under the same account preserves Work records and pseudonym-copy files. [Complete removal](maintenance.md#remove-all) is a separate operation and stops before deletion if the files to remove cannot be verified. |

When you use Claude Code for pseudonymous Work on Windows, Colvia may record the original file path in a private folder to block access to the file. The path can remain there after the run finishes or stops early. Keep this folder private.

Open restored files on your device. In agent chat, use only the Work or review ID needed to find the record.

When you confirm a restore, Colvia keeps a local protection record before publishing the saved file. This lets it recognize copies with the same content after a move or copy. Keep edited copies that contain private information on your device, and register only a separately prepared shareable copy in the knowledge portal.

If a save stops, first check the save status of that exact review. A file may have been moved even if its original save location is empty. Before moving an older V4 restore saved without a protection record, confirm the same restore again while the file is in its original save location.

<a id="backup" name="backup"></a>

## Back up and restore records

Backups include contents kept when a plan is recorded, whether or not you approved it, as well as submissions. Store the backup as you would your project data. The Preview provides no way to delete selected retained contents, so review what you want to keep before recording the plan.

A Git commit or clone does not back up Colvia records. Use Colvia export and restore to move Work records, retained contents and acceptance history. Keep project files separately as well. A recovery copy on the same device does not protect against device failure.

To make a backup, you can ask your agent:

> Back up this project’s records.

Ask your agent to confirm completion and show you where it saved the file. Exports include retained contents and are unencrypted. Use private locations outside projects, Git repositories and Colvia storage for both the export and the working folder. Back up project files separately.

An interrupted export may leave a hidden file (`.colvia-export-…`) in the destination folder or verification data in the working folder. These files may contain original content. Keep them private and preserve earlier backups. Check the export status before using any file for recovery. Never delete a file based on its name alone.

On a new device, restore and reconnect the project, then check the knowledge portal’s search scope. You can find accepted Work in the restored records. The backup excludes manually registered documents, folders and their sharing settings. Transfer the originals separately and register only what you need.

Before restoring, check what will be restored.

> Before restoring this backup, check the target project and the Works it retains, and explain the decisions needed to restore and reconnect.

On a new computer, check [chat setup](install.md#chat-setup) before requesting a restore.

1. Export the records to a new file.
2. Store the backup file as you would your project data, preferably on another device or a private external drive.
3. When restoring, check the Works and their retained contents.
4. Check that you have the intended folder and review the proposed changes, then connect the restored records to it.


If an ordinary Work revision came from a different workspace, you can read its history and contents here. Only the original workspace can accept it or request changes, even if the files match. If that workspace is gone, use the retained content as a reference for a new Work.

If the backup includes an unfinished external operation, such as applying files or updating Git, you can’t run it again immediately after restoring. First check which changes the earlier operation completed.

<a id="move" name="move"></a>

## Continue after moving a project folder

### Ask your agent to check the move

If you’ve already moved the folder, open a new chat outside the project folder and ask:

> I moved this project folder. Help me continue with its existing Colvia records.

If your agent can’t find Colvia outside the connected folder, [point it to your installation](install.md#chat-setup). A new project won’t resume the original records.

Give the agent the new path if it asks. With the access it needs, the agent can use the installed Colvia manager to prepare a move preview. Review the old and new paths. Once Colvia verifies it is the same folder, approve updating the existing connection. The agent can apply that preview, and you can open the project at its new location and check your earlier Work.

If you haven’t moved the folder yet, ask the agent to check the move conditions first. At the original location, finish any pending execution, delivery, Git integration, or recovery, or resolve its interrupted state. Keep a current Colvia backup and a separate copy of the project files. Close any chats and launchers that have the folder open, move the folder itself on the same local volume, and make the request above.

### Move conditions

- This flow covers an ordinary folder or a single Git checkout with its own `.git` directory.
- There must be no linked worktrees, submodules or overlapping Colvia project.
- The old location must be absent and Colvia must verify the same folder identity.
- A copy, another volume or a folder inside another Colvia project can fail these checks. If folders overlap, use a non-overlapping location.
- Preserve both sets of files and records, and leave the connection file and database intact.

On macOS, if Colvia asks you to confirm the folder, follow the [connection check guide](maintenance.md#folder-confirmation).

On macOS, same-volume moves were checked for ordinary folders and single Git checkouts on local APFS. On Windows, move verification covers ordinary folders on the same local NTFS volume. Use the manager commands to reconnect the folder and read its existing Work. Git folders on Windows need separate verification. If you’ve already moved a Git folder on Windows, preserve the connection information and records and ask for help diagnosing the move. Use a compatible launcher to open records after a move.

<a id="move-cli" name="move-cli"></a>

### Check a move from the command line

If you prefer commands or the agent can’t get the needed access, use the installed manager outside the project with the existing project ID and the new absolute path. For example, on macOS, save the preview under a new name in a private local directory:

```sh
"$HOME/Library/Application Support/Colvia/bin/colvia" manage --json move-preview PROJECT_ID "/path/to/moved-project" > move-preview.json
```

On Windows, use Command Prompt as a standard user to preserve the preview bytes. Windows PowerShell 5.1 can re-encode output redirected to a file:

```cmd
"%LOCALAPPDATA%\Colvia\bin\colvia.exe" manage --json move-preview PROJECT_ID "C:\Work\MovedProject" > move-preview.json
```

Review the old and new paths from a successful preview. After you approve, use the same installed manager path shown above to apply the exact file and its returned receipt with `manage move-apply --plan move-preview.json --receipt RECEIPT_FROM_PREVIEW --statement "YOUR_APPROVAL" --operation OPERATION_ID`. Keep the file unchanged and use a new operation ID when starting.

If interrupted, inspect `manage move-status OPERATION_ID`. Resume a pending move using `manage move-resume OPERATION_ID` with that same ID. If there is a conflict or the earlier location is still present, keep the records and ask for diagnosis. Once the move completes, reopen the new folder. The move updates the connection and keeps the Work records, decisions and retained file contents.

---

Next · [Updates, notifications, disconnecting, and removal](maintenance.md) · [How it works · Record storage](architecture.md#storage)
