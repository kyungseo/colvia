# Updates, notifications, disconnecting, and removal

[User guide](README.md) · [한국어](../ko/maintenance.md) · English

Updates and protected tool setup use direct HTTPS to their official download endpoints. If your network requires a proxy, use an approved direct connection with your network administrator. On a managed PC, ask your IT administrator if your organization’s execution policy blocks the official installer or update. Leave the policy and security settings in place. Retry the same recorded update where the recovery instructions indicate it can be resumed.

Procedures you need after installation. Each one has a different reach, so check which one you want first.

| What you want to do | What it affects | What remains |
| --- | --- | --- |
| [Update](#update) | The Colvia installation for this account | Records and connections for projects using this installation |
| [Turn notifications on or off](#notifications) | Notification delivery for this account | Existing Work records |
| [Disconnect a project](#disconnect) | One project | Your files and Work records |
| [Remove Colvia](#uninstall) | The installation for this account | Project files, Work records, approvals, submissions, project connections, settings and update trust |
| [Remove all records](#remove-all) | Every project connected in this account | Your project files and separately stored copies |

<a id="update" name="update"></a>

## Update

Updating preserves your Work records. If a protected Work has finished running, submit its result for review before updating. Changes to verification rules can prevent you from submitting that earlier result later. When you stop using Colvia, choose whether to [keep your records](#uninstall) or [remove them permanently](#remove-all).

The first time you use Colvia in an agent session, the agent runs `manage update-check` once. The check reads only the metadata for the signed release channel configured at installation. If Colvia is up to date, the agent continues without prompting you. If a new version is available, the agent shows your installed version and the available version. After you approve, it runs `manage update --expected TARGET` through the same installed manager and account, using the signed target shown by the check. If the app requests permission, review the command and approve it there. You can also ask your agent to check for an update. If it cannot run the manager in that account, use your terminal.

After the update, the manager shows the previous and installed versions first, followed by two or three highlights for your platform and a link to the official release notes. For an update started with the 0.6.4 manager, run `manage update-status OPERATION_ID` with the same operation ID in the new manager to see the completion message.

For your first update from 0.6.4, follow [the official installer procedure](#update-from-064) first.

To update it yourself, use the same account that installed Colvia and run the current command for your system from the [official installation page](https://colvia.github.io/downloads/#en). If `colvia-manage` is on your `PATH`, you can also run `colvia-manage update`. For a default installation, use the full path below without changing your `PATH`.

macOS Terminal

```bash
"$HOME/Library/Application Support/Colvia/bin/colvia-manage" update
```

Windows PowerShell

```powershell
& (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "Colvia\bin\colvia-manage.exe") update
```

Colvia checks for a newer version at the address verified during installation. If you are already on the current release, Colvia keeps using that runtime.

Before updating, Colvia creates recovery copies of registered records and compares their required capabilities with those declared by the new runtime. This compatibility check does not run every user workflow. Returning to a compatible previous runtime does not roll work history back.

### Updating from 0.7.0 or 0.7.1

The installed manager updates you to 0.7.2 first. If a later release is available, run the update again with the new manager.

On Windows, the 0.7.2 PowerShell installer also replaces the removal helper for an existing app registration. If prompted to finish registration, run the displayed command while 0.7.2 is selected. If you updated directly with the older manager, use `colvia-manage --json update-status OPERATION_ID` to confirm completion and find the `receipt` value. Then run `colvia-manage update-finish-registration OPERATION_ID --receipt RECEIPT`. Use the operation ID and receipt from that same update. This step does not download the app again.

### Updating after restoring an older version from 0.7.2

Use this procedure only if you restored 0.7.0 or 0.7.1 from 0.7.2. Recovery preserves the highest installed sequence. If you have installed a release above 0.7.2, follow the recovery instructions for that release. Once a newer release is available, add the following arguments to the official 0.7.2 installation script. Replace `VERSION` with the current release number above 0.7.2. If the update stopped after preparation, use the operation ID and receipt you received.

| Platform | Start | Resume a prepared update |
| --- | --- | --- |
| macOS | `--update-after-recovery VERSION` | `--update-after-recovery VERSION OPERATION_ID RECEIPT` |
| Windows PowerShell | `-UpdateAfterRecovery VERSION` | `-UpdateAfterRecovery VERSION -ResumeUpdate OPERATION_ID -Receipt RECEIPT` |

<a id="update-space" name="update-space"></a>

### I need more space to update

Ask “Show me which old Colvia installation files I can clean up.” If an update stopped, [check its status and operation ID](#update-recovery) first. If it’s still running, wait for it to finish.

After an update, Colvia gives priority to cleaning up the ZIP it just downloaded. If many old installations remain, check the preview again after cleanup. If Colvia reports that the installation folder identity changed during cleanup, leave the files in place and check the original installation and cleanup records.

1. To preview the cleanup yourself, use the [manager command for your system](#update) above. Replace only the final `update` with `update-cleanup-preview`. Check the counts and total size of eligible ZIP downloads and earlier installations.
2. If you decide to proceed, run the displayed command with the receipt exactly as shown. If prompted to resume cleanup, use the same cleanup receipt. If the state changed before you could apply the cleanup, review a fresh preview.
3. If nothing is eligible or you cannot run the preview, free space elsewhere. Leave the files in Colvia’s management folder in place.

On Mac, finish any cleanup you started in 0.7.1 before switching back to a 0.7.0 recovery installation. Version 0.7.0 cannot read the new cleanup records. A pending cleanup can block a regular uninstall. Even after cleanup finishes, 0.7.0 may block complete removal. If you have already switched back and removal stops, leave the management folder intact and contact support.

The installer cleanup command keeps the current and recovery installations, files needed to resume unfinished updates and your Work backups. Allow space for one new backup in addition to the download and unpacked installation.

After a regular update on Mac or Windows, Colvia keeps the two most recent verified automatic backups per project and removes older automatic backups. It keeps copies needed for unfinished operations or recovery, files you exported yourself, backups from a previous project instance after a restore, and files whose origin or integrity is uncertain. You may see more than two copies in these cases. If cleanup is deferred, the update still succeeds. Colvia checks again on the next update. Leave files in the management folder in place.

<a id="update-from-064" name="update-from-064"></a>

### Continue working after an update from 0.6.4

We recommend at least 1 GB of free disk space before you install or update Colvia. Unpacking files requires temporary space. When you update from 0.6.4, you may get a low disk space warning partway through the update. Colvia keeps the previous installation for recovery, so it continues to take up disk space. If the update stops, [check its status and recovery options](#update-recovery) before retrying.

Start the first update from 0.6.4 yourself. Run the official installation command in your terminal using the account where Colvia is installed. Then open the same project folder to continue an ordinary Work already in progress. The project connection, approvals and prior submissions stay with the project. [Official installation page](https://colvia.github.io/downloads/#en)

Choose protected Work when you start a new Work in a [supported Git environment](work.md#protected-git-work). Once the project contains a protected Work record, Colvia 0.6.4 and earlier cannot write to that project’s Work records.

If the project does not appear after the update, check the installed version and confirm that you opened the same project folder from the same user account. See [connection and access troubleshooting](install.md#access) for next steps.

#### If the Mac update from 0.6.4 stops

If the installed 0.6.4 manager reports an error, keep the installation and project files in place. Save the [official Mac installer](https://colvia.github.io/downloads/preview/macos-arm64/install.sh) in Downloads as `install.sh`. In Terminal, under the same account, run these two lines.

```sh
cd "$HOME/Downloads"
/bin/sh ./install.sh
```

If you already have the Homebrew helper at its default location, you can run `/opt/homebrew/bin/colvia-setup` instead of the two lines above. Choose one method.

The new installer shows the update operation ID before preparing the update and displays a receipt when preparation is complete. Keep both before closing Terminal or restarting your Mac. Replace `OPERATION_ID` below with the displayed value to check the update status.

```sh
"$HOME/Library/Application Support/Colvia/bin/colvia-manage" --json update-status OPERATION_ID
```

When `prepared` is `true`, copy only the characters inside the quotes after `"receipt":`. Use that value and the same installer version. Resume the same update even if `selected` is already `true`. The new runtime may be selected while setup still needs to finish.

```sh
/bin/sh ./install.sh --resume-legacy-update OPERATION_ID RECEIPT
```

If you started with the Homebrew helper, use the same two values in the command below. If the helper has changed, use the original version of the official installer script with the command above.

```sh
/opt/homebrew/bin/colvia-setup --resume-legacy-update OPERATION_ID RECEIPT
```

Colvia verifies and reuses the prepared ZIP when available. If the status is `download-incomplete` and there is no receipt, run the same installer without arguments. If you cannot read the status, leave the installation and project in place and use the operation ID and receipt printed before the update stopped.

<a id="update-recovery" name="update-recovery"></a>

### If setup or an update stops

If an update stops, use `manage update-status OPERATION_ID` through the same installation, or run `colvia-manage update-status OPERATION_ID` in the account that installed Colvia. Use the operation ID from the interrupted update. Check where it stopped before changing installed files. Resuming requires the exact prepared release, matching current state and still-valid verification.

| Situation | How to continue |
| --- | --- |
| Low disk space | Keep the operation ID. After [cleaning up old installation files](#update-space), check the same operation again and follow its resume instructions. |
| The first download was interrupted | Keep the failed attempt’s record and start a new download explicitly. |
| A prepared installation was interrupted | It resumes the same files. |
| Verification expired | Reauthenticate the exact release, or restore the interrupted update files while the previous runtime is still selected. |
| A first installation stopped after putting some files in place and the original release is no longer available | Check the installation status and the quarantine preview. Files proven to belong to that attempt can be retained in quarantine before preparing a new release with the existing trust state. Resume the same quarantine if it stops. |

Changed release targets and externally edited files are not overwritten. Unknown or externally changed files are not automatically cleaned up. Do not erase retained files to bypass recovery checks.

<a id="folder-confirmation" name="folder-confirmation"></a>

### If macOS asks you to confirm a working folder

First identify the project and the folder it uses. Preview the listed projects and check the exact folders against your backup before applying the confirmation. This preserves the original Work scopes, retained contents and decisions. If the operation stops, inspect its status and resume the same operation for the remaining folders. If the folder was moved or replaced, check the [move conditions](records.md#move) before using any connection confirmation. Use a runtime that can read the project’s connection records when resuming.

<a id="notifications" name="notifications"></a>

## Set up notifications

On Windows, the installer registers the notification receiver. On a fresh install, Colvia prepares automatic notifications when you connect your first project. Allow notifications if prompted. You can decline and keep working. If alerts get in the way, say “Turn off Colvia notifications.” Colvia notifies you about new and revised submissions for ordinary Work, protected Work and pseudonymous copies. Parallel Work sends a single alert for the combined result.

You can also receive an alert when a Work stops or needs your decision. Routine chat and progress updates stay quiet. Click to open the record, then decide whether to accept in the project. Your agent can send its own notifications separately.

If you see “Open original chat” in the notification details, select it to return to the conversation where you requested the work. For a terminal session, select “Resume in terminal.” Opening the conversation sends no message and accepts no result. If the button is missing or the conversation does not open, reopen it yourself or ask “Is anything waiting for my review?” in the same project.

Say “Only notify me when I ask” for requested results only. Updates preserve your settings, including when you never enabled alerts. If you declined, allow notifications in system settings and say “Turn on automatic Colvia notifications.” Say “Turn automatic notifications back on” to receive future review alerts. The choice applies to projects using this Colvia installation on this device.

On Windows, turning notifications off keeps the receiver registered and stops even notifications you explicitly request. If prompted to check registration, open Windows PowerShell as a regular user from Start and run this command.

```powershell
& (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Colvia\bin\colvia-manage.exe') notice-registration-status
```

For a pending registration, replace the last word with `notice-registration-resume`. For a missing or outdated receiver, use `notice-register`. Run the revised command once. Stop if ownership or the path is uncertain. If delivery is uncertain, Colvia keeps that event’s record and leaves any resend to a separate decision. If you miss a notification or it doesn’t open the result, ask in the project chat, “Is anything waiting for my review?”

To stop new notifications, ask your agent, “Turn off Colvia notifications for this account.” The installed manager uses `notice-disable`. Existing Work records remain available, and you can still check for results to review in the project chat.

On Mac, if the Colvia notification app is blocked or a banner does not open, open the same project folder in the tool you already use and say “Show the current review.” Your project connection is still there. For ordinary Work, you can request changes or accept the revision you reviewed. For a pseudonymous copy, read the review first and save the selected revision locally. If you cannot open the notification, use the conversation list in Codex or Claude to open the existing chat.

macOS can allow notifications while banners or Notification Center display are turned off. To choose where Colvia alerts appear, open Colvia in System Settings › Notifications.

macOS can hide banners when you share or mirror your display, or when another app is capturing your screen or a window. If you miss a banner, check Notification Center for the Colvia notification. To test banners, check a new notification after sharing, mirroring, or capture has ended. [Apple’s guide to Mac notification settings](https://support.apple.com/en-us/guide/mac-help/mh40583/mac)

### What to keep before you stop using Colvia

| Your goal | Before you proceed |
| --- | --- |
| [Disconnect this folder](#disconnect) | Back up the project record if you plan to resume later. Your documents and Work records remain. |
| [Remove only the app](#uninstall) | Check which account you’ll use to reinstall. Project connections and records remain. |
| [Remove Colvia and its records](#remove-all) | Check the other projects under this account too. Export the records you need outside the managed folder and save restored documents separately. |

A [record backup](records.md#backup) excludes private source copies, name mappings and restored documents. Restore any names you need before permanent removal. Open the saved documents to check them. [What happens to private files](records.md#pseudonym-retention)

Disconnecting leaves pre-existing shared instructions in place. Removing the app alone can leave chat connection skills installed. For complete removal, check the preview for the skills installed by Colvia.

<a id="disconnect" name="disconnect"></a>

## Disconnect a project

Colvia removes only the instructions it added to `AGENTS.md` and `CLAUDE.md`. Surrounding team rules stay in place. If a changed or duplicated [Colvia section](install.md#connect) blocks disconnection, save your current files first. Restore just that section yourself using a verified copy made after connection or Git history, then preview again. If you cannot verify the original section, stop and keep both instruction files intact.

Ask the agent in that project, “Show me how Colvia would disconnect this folder while keeping my files and records.” Review the managed connection and guidance changes before approving them. Your files and Work records remain. If you separately enabled the knowledge portal in Codex or Claude Code, its project setting can remain after disconnecting. If the old tool still appears, review the chat tool’s project configuration and remove only the Colvia knowledge tool entry. Keep your other tools and settings.

If you plan to resume the Work later, [back up the records](records.md#backup) before disconnecting. Check that you have the intended folder and review the proposed changes when connecting restored records to a folder. To remove the installation, use [the record-preserving removal procedure](#uninstall) below.

<a id="uninstall" name="uninstall"></a>

## Remove Colvia and keep your records

Disconnecting a project keeps the skill available for other projects. Both uninstall options remove only unchanged skill files registered by Colvia. Files you edited stay in place. [Skill locations](install.md#chat-setup)

Say “Remove Colvia.” Your agent will ask whether to remove just the app or also your records. If you remove just the app, you can reinstall and continue. [Complete removal](#remove-all) permanently deletes this account’s history for every project. Say “Remove just the app” or “Remove Colvia including all records” to go straight to that preview. Approve deletion only after reviewing the list.

Windows desktop apps may see a different installation folder. Open Windows PowerShell from Start as a regular user for removal. If you already saw a preview in an app, check for an unfinished removal first. If none has started, preview again in that PowerShell window and approve that list. Allow up to 10 minutes for an update or removal. If interrupted, check the status before repeating a command.

With a healthy 0.7 installation, your agent first uses the local removal tool. Preview and removal require no package download. After approval, removal needs space for temporary files. If Colvia cannot verify the installation, removal stops. Recovery with the official installer script below may require internet access and additional downloads. If your app asks to access Colvia storage outside the project, check the location. Granting access does not approve erasing records.

For app-only removal after a WinGet installation, use `winget uninstall --id Colvia.Colvia --exact`. If WinGet cannot find the registration, start with the official script preview below. To delete Work records and connections too, read the complete removal steps first.

If your Mac already has the Homebrew helper, follow the steps below to remove Colvia first. `brew uninstall colvia/tap/colvia-setup` removes only the helper.

Check what the preview will remove and keep before you approve. To run the commands yourself, use the same installer script file for preview and removal. On Mac, if a preparation warning appears with exit code 4, check the command result. A preview does not remove anything. Do not repeat a completed removal to clear the warning.

If local removal on Windows returns exit code 5, the result is unconfirmed. Keep the displayed preparation folder and resume information. Do not repeat the command. For complete removal, check `%LOCALAPPDATA%` for `Colvia`, `Colvia-retired-<operation ID>`, `Colvia-removal-<operation ID>` and any completion file with that last prefix. If all are gone, removal may already be complete. Do not resume or delete anything manually.

To resume removal that keeps records, use `-ResumeUninstall`. For complete removal, use `-ResumePurge` only if one of the items above remains. Use the original operation ID, receipt and local resume values. If any value is missing or the state is unclear, keep the preparation folder and ask for help.

### Remove manually using the official installer script

Use the standard account and default management folder you used to install Colvia. Finish any active Work, Git integration or update and close Colvia work and notification windows. Save the official installer script for [macOS ARM64](https://colvia.github.io/downloads/preview/macos-arm64/install.sh), [Windows x64](https://colvia.github.io/downloads/preview/windows-x64/install.ps1), or [Windows ARM64](https://colvia.github.io/downloads/preview/windows-arm64/install.ps1). Open Terminal or ordinary Windows PowerShell in the folder where you saved it.

**1. Preview the removal.** Choose an unused operation ID. This example uses `remove-colvia`.

macOS Terminal

```bash
/bin/sh ./install.sh --uninstall-preview remove-colvia
```

Windows PowerShell

The first line prepares the command. The next line runs it in a child process so the result stays in this window. Keep the same folder and installer file. Check `$LASTEXITCODE` immediately after each invocation.

```powershell
$invokeColvia = '& ([ScriptBlock]::Create([IO.File]::ReadAllText((Resolve-Path -LiteralPath .\install.ps1).Path)))'
powershell.exe -NoProfile -Command $invokeColvia -UninstallPreview remove-colvia
```

**2. Apply after checking the preview.** Replace `RECEIPT_FROM_PREVIEW` with the receipt displayed in the preview. In PowerShell, continue in the same window.

macOS Terminal

```bash
/bin/sh ./install.sh --uninstall remove-colvia RECEIPT_FROM_PREVIEW
```

Windows PowerShell

```powershell
powershell.exe -NoProfile -Command $invokeColvia -Uninstall remove-colvia -Receipt RECEIPT_FROM_PREVIEW
```

The preview shows the receipt. If interrupted, keep the operation ID, receipt and the local resume values shown before removal started. On Mac, add `--local-stage NAME --local-proof SHA256` to the resume command. On Windows, add `-LocalRemovalProof PROOF -LocalRemovalProofSha256 SHA256`. Use these original values with the same installer and operation.

If Colvia reports that it cannot verify the local installation or resume proof, check the operation state first. When you explicitly choose official online recovery, add `--online-removal-recovery` before the Mac removal option, or add `-OnlineRemovalRecovery` to the Windows command. Online recovery uses the original operation and approval receipt for an already started removal. It can download the package. Do not give it local proof arguments.

Colvia moves the removed installation files to `operations/<operation ID>/retired/` in the [management folder](reference.md#locations). It uses these files to undo an interrupted removal. They continue to occupy disk space while they are retained.

**3. Reinstall when needed.** Run the usual install command in the same account. Open the same project to review its existing Work and submissions. If the installer reports that a reinstall is pending, use `--resume-reinstall` on macOS or `-ResumeReinstall` on Windows with the saved script. Keep your records and the entire management folder for recovery.

If you removed the app after recovering an earlier version, reinstall the exact signed package you had before recovery or a newer release. Colvia checks the installation, update and recovery records to identify the original package. Once reinstallation has started, use the resume option above. You can no longer undo the removal.

To undo an interrupted removal before starting a reinstall, use `-RestoreUninstall <operation ID> -Receipt <receipt>` on Windows or `--restore-uninstall <operation ID> <receipt>` on macOS. After a restore or reinstall, the Windows installer registers the receiver according to your saved preference. If prompted, [check notification registration](#notifications).

<a id="remove-all" name="remove-all"></a>

## Permanently remove Colvia and this account’s Work records

In the connected project, ask your agent, “Remove Colvia completely. Show me what will be deleted first.” Check the local preview for anything you need to keep. If the contents change, review a new preview. Permission to access Colvia storage is separate from approval to erase records.

The preview lists **Other items** (`unrecorded_items`) relative to this account’s Colvia management folder. Approving the list also deletes files and folders you put there. Move anything you need outside that folder, then preview again. You cannot start removal with an old receipt after the list changes.

Complete removal includes read-only files and supported links inside the dedicated sign-in folders (`claude-home`, `codex-home`). The preview counts Windows read-only files, subfolders and links separately. Colvia removes links without following them. A target separately listed for deletion is still removed. Unverified links, hard links and read-only files or folders elsewhere on Windows can stop removal. This includes a read-only sign-in folder itself. Check the location shown in the management folder. For privacy, dedicated sign-in folders and internal project copies show only a folder location.

For extra folders beside a project’s internal records, the preview shows each folder path and file count to keep editing and check copy names private. This also covers folders you add there. Removal also deletes unaccepted editing copies in these folders. Save needed copies before approval. Unverified pseudonym or restore records, altered signed runtime files, or paths that cannot be opened safely can block removal.

If a new or changed item under Other items stops a removal already in progress, move that item outside the management folder. Once the approval record is saved, you can resume with the original operation and receipt. If still blocked, keep the remaining files and removal journal. Check any pending restore or unverified restore records first.

Check the counts of pseudonym files and knowledge profiles before confirming. Complete removal deletes private source copies, mappings, local restorations and portal registrations in Colvia storage. A records backup cannot restore them. Save needed restorations elsewhere before confirming. Original project files, external backups and separately saved restorations remain.

If you opted into managed Work, also check the `.colvia-edit-…` folder beside your project. It may contain your edits and is left in place. Never delete a folder based on its name alone.

[Export any Work you want to keep](records.md#backup) outside the management folder. The preview lists managed project files, Work counts by state, built-in backups and installation files. If a folder has moved or cannot be verified, you can make it available again or exclude it. Connection files may remain in excluded folders and shared Git directories.

If the preview stops at files the installer cannot verify for removal, check the account locally. [Pseudonym-copy files](records.md#pseudonym-retention) can remain there and are outside the records export. Save anything you need before using the manual cleanup below.

The complete removal commands below require a 0.7 installer that supports complete removal. Save the script for your platform from the [official installation page](https://colvia.github.io/downloads/#en). If you only have the 0.6.4 installer, use [manual cleanup with an older installer](#legacy-manual-removal). Run the preview from the account that installed Colvia. On Windows, open the folder containing the installer, [run only the first line to set `$invokeColvia`](#uninstall), then use the commands below in that window.

| Step | macOS Terminal | Windows PowerShell |
| --- | --- | --- |
| Preview | `/bin/sh ./install.sh --purge-preview remove-all` | `powershell.exe -NoProfile -Command $invokeColvia -PurgePreview remove-all` |
| Apply after approving the list | `/bin/sh ./install.sh --purge remove-all RECEIPT` | `powershell.exe -NoProfile -Command $invokeColvia -Purge remove-all -Receipt RECEIPT` |
| Resume an interrupted local removal | `/bin/sh ./install.sh --resume-purge remove-all RECEIPT --local-stage NAME --local-proof SHA256` | `powershell.exe -NoProfile -Command $invokeColvia -ResumePurge remove-all -Receipt RECEIPT -LocalRemovalProof PROOF -LocalRemovalProofSha256 SHA256` |

To exclude all unverified folders, append `--exclude-unavailable` on macOS or `-ExcludeUnavailable` on Windows to both the preview and apply commands. Review the exclusions and files first. Once you approve this list, replace `RECEIPT` with its preview receipt. Colvia disconnects the verified projects first, preserves your files and Git staging, and deletes account databases and built-in backups last.

If another operation is writing, let it finish. If removal stops, keep the operation ID and receipt and resume the same operation. If ownership or file contents have changed, check the error and remaining paths. After removal, check any exclusions and the preparation folder printed by the installer. The last manual step below covers preparation folders from earlier installers.

Excluded folders keep their files. Their Work records in this account are erased with the other records. Use the same installer script file for both steps. If a Mac preparation warning appears with exit code 4, check whether the command previewed or completed removal. Do not repeat a completed action. If an app still blocks removal after active work finishes, first get the command and receipt for continuing in a separate terminal. Then close the app holding the lock. If removal has started, resume the same operation. `remove-all` is an example operation ID. If that name was already used before approval, preview with a new ID. Once removal starts, resume using the original ID and receipt. If a managed file changed during removal, keep a copy of your edit and restore the approved contents and location before resuming. If you cannot restore them, stop and retain the remaining files and removal journal.

If approval files or restore records do not match, preserve the management folder. Finish any pending restore and reconnection. If still blocked, seek help before deleting any mapping.

If you already uninstalled while keeping records, the preview reports `records-retained-after-uninstall`. Reinstall under the same account, verify your records and run the complete removal preview again. If you cannot reinstall, use the manual steps below and check which ones you already completed. Its final step also covers old installer folders listed under `retained_preparation_paths`.

<a id="legacy-manual-removal" name="legacy-manual-removal"></a>

### Manual cleanup with an older installer

A normal uninstall keeps your Work for reinstallation. Use these steps only when you intend to discard **the Work, approvals, submissions and recovery files for every project in this account**. To keep using other projects, [disconnect only the project you are leaving](#disconnect).

1. **Account for the projects you connected.** This Preview has no command that lists every connected folder. The manager’s `status` count can include records kept after disconnection. In a plain folder, look for the hidden file `.colvia-link.json`. In a Git project, run `git rev-parse --path-format=absolute --git-common-dir` and look for `colvia/connection.json` inside the reported directory. Use these files for identification only. If you cannot account for all connections or the originally connected worktree is gone, stop after the record-preserving uninstall.
2. [Export any Work you want to keep](records.md#backup) **outside the folders you will remove**. Confirm that export completed and locate the saved file. Keep your project files separately. In each project’s originally connected folder, ask your agent, “Show me what Colvia added. After I approve, disconnect the project and confirm it finished.” For multiple Git worktrees, use the originally connected worktree. Confirm that [disconnection](#disconnect) reached `detached` for each project. The agent can read `state` from the manager’s `--json` output. Stop on `pending` or an error. Project files, your own instructions, Git history and staged changes stay in place.
3. [Turn off notifications](#notifications) if enabled. Finish active work, close windows and processes using Colvia, then complete **steps 1 and 2 only** of the [normal uninstall](#uninstall). Check the output for your operation ID, `"state": "removed"` and `"records_preserved": true`. Keep the management folder if removal stopped, failed, is in recovery, or you used a custom installation path.
4. Run the command below to **select the default management folder**. It holds every project’s SQLite records, built-in backups, update trust data and uninstall recovery files. Inspect it for personal files, then **run the same command again** to reselect it. Move the selected item to the Trash or Recycle Bin only if its name is `Colvia` and its full path matches [this account’s default management folder](reference.md#locations). Cancel if nothing is selected, the item is a link or junction, or the system offers immediate permanent deletion. On Windows, use ordinary Delete, never Shift+Delete.

   macOS Terminal

   ```bash
   folder="$HOME/Library/Application Support/Colvia"
   if [ -d "$folder" ] && [ ! -L "$folder" ]; then open -R "$folder"; else echo "Cannot verify the default Colvia folder."; fi
   ```

   Windows PowerShell

   ```powershell
   $folder = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Colvia'
   $item = Get-Item -LiteralPath $folder -Force -ErrorAction SilentlyContinue
   if ($item -and $item.PSIsContainer -and -not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { Start-Process explorer.exe -ArgumentList ('/select,"' + $folder + '"') } else { Write-Warning 'Colvia folder not found.' }
   ```

5. Move a `Colvia-bootstrap-…` preparation folder to the Trash or Recycle Bin only if its **exact path** matches a `Recovery files:` line in your installer output. Keep it if you no longer have the log or cannot verify its origin. Leave the exports and personal backups you kept in step 2 outside this cleanup.
6. Confirm that the default `Colvia` folder is gone and that your project files and chosen backups remain. If you want permanent deletion, use the deletion date to select only the items you just moved. On Windows, check the original location too. Once permanently deleted, those records and recovery files cannot be restored from the Trash or Recycle Bin. OS notifications and permissions, manually configured app access or PATH entries, Git history, and system backups such as Time Machine or synced copies can remain.

---

Next · [Supported environments and reference](reference.md) · [How it works · Installation and updates](architecture.md#install-update)
