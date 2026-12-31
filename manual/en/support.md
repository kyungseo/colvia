# Check status and save an error report

[User guide](README.md) · [한국어](../ko/support.md) · English

If installation, an update, a folder connection or a protected Work stops, check the status first. From the account that installed Colvia, try asking your agent for a status check.

> Check the interrupted protected Work. Tell me what the records say about changes to the original and whether a review was submitted. Do not retry or recover it.

## Check status

If the project or Work is unclear, specify the folder and Work. For an update, use the operation ID shown when the update stopped. To check directly, start with the command for your system.

macOS Terminal

```bash
"$HOME/Library/Application Support/Colvia/bin/colvia-manage" doctor
```

Windows PowerShell

```powershell
& (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "Colvia\bin\colvia-manage.exe") doctor
```

For a specific check, add one of the following after `doctor`. Replace the uppercase placeholders with your values.

| What to check | Arguments |
| --- | --- |
| Progress of a specific update | `--update OPERATION_ID` |
| Folder connection | `--project-root "ABSOLUTE_FOLDER"` |
| Protected Work in a connected folder | `--project-root "ABSOLUTE_FOLDER" --work WORK_ID` |

`doctor` is read-only. It may use registered Git to check a Git folder you specify. For JSON output, put `--json` before `doctor`.

- `pass` applies to the named check only. Verifying the recovery runtime does not perform recovery. The protected tool catalog lists supported combinations. It does not check installation or sign-in. In addition to the 16 MiB staging check, review [disk space for setup and updates](maintenance.md#update-space).
- For `blocked`, check the code and next step shown before trying again.
- `unknown` means evidence is missing or inconclusive. Colvia does not substitute the current version for the version at the time of failure. A submission record alone does not establish whether changes reached the original.

If the manager cannot start, follow [setup and update recovery](maintenance.md#update-recovery). For a pseudonymized copy, see [interrupted copy](pseudonym-copy.md#copy-help).

## Review before saving

> Show me an error report for the same item. Save it to the empty folder I choose only after I review it. Do not send it anywhere.

1. Prepare an empty local folder outside projects and the Colvia management folder. Avoid links and shared or synced folders. Use a local APFS folder only you can write to on Mac, or a local NTFS folder on Windows.
2. Replace `doctor` with `failure-report` in the command above. Keep the same selection and add `--output-dir "ABSOLUTE_FOLDER"` with the full path of the output folder. This only previews the report.
3. Check the summary, all fields and the destination. To save, append `--save` and the receipt shown in the preview to the same command. Preview again if the receipt or folder changed. Colvia does not overwrite existing files.
4. Once the save is confirmed, open `colvia-support.json` in that folder. If saving is unconfirmed, first check the folder for a remaining file.

The file includes a summary, format version, current status, and any verified failure stage and code. It excludes paths, file names, personal names, pseudonym mappings, credentials, model responses and raw logs. Colvia does not send the report. Review the file yourself before sharing it. Keep suspected security incidents or data exposure off public issue trackers.
