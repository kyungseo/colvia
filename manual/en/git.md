# Working with Git

[User guide](README.md) · [한국어](../ko/git.md) · English

For a Git repository, start by [asking to connect the folder](install.md#connect). If you have not registered the Git executable Colvia will use, the connection preview stops and asks you to register it first. Review and approve the registration as described below, then ask for the connection preview. Other projects in the same account can use the registered Git executable. Accepting a result and putting that result into Git are separate decisions.

[Register Git](#git-register) · [Register from the command line](#git-register-cli) · [Put an accepted result into Git](#git-integration) · [Recover an interrupted Git integration](#git-recovery)

When first connecting a folder that does not yet use Git, you can ask “Set up Git when you connect this folder.” See [the conditions and connection preview](install.md#first-git).

<a id="git-and-colvia-records"></a>

## Git keeps a file history. Why does Colvia keep records too?

You can approve a scope or ask for revisions before you have anything to commit. Colvia keeps the version you accept. For example, if you accept a report and then switch branches in the same working folder, you can reopen the accepted report and compare it with the one on your current branch.

If you later commit the accepted file, Git keeps its contents too. A colleague who pulls the branch won’t receive your approvals or requests for changes. [Where Colvia keeps these records and why](architecture.md#why-local-records) · [Recover an interrupted Git integration](#git-recovery)

A design note committed to a shared repository lets colleagues read the reasoning behind a decision. On the device that recorded the Work, Colvia can also show which revision the reviewer read and what changes they requested. A colleague cloning the repository receives the committed document. The local Work records stay on the recording device.

### Decide which connection files belong in Git

- Keep the device-specific launcher, `colvia` or `colvia.cmd`, out of commits. If it’s untracked, you can add its path to the local exclude file for this repository (`.git/info/exclude`). Discuss shared ignore rules with the team.
- Agree on whether to share the Colvia sections in `AGENTS.md` and `CLAUDE.md`. Review the diff for changes to existing rules and for personal information.
- Check which files would be affected before you or your agent discard changes with `git restore .` or clean files with `git clean`. Before using `git stash`, also check that the project instructions and launcher will stay in place.

**If connection files go missing**, preserve current changes before attempting recovery. Don’t reconnect or overwrite remaining files. Disconnection may also stop. Check commit history for tracked instructions or use `git stash list` to locate stashed changes. Compare the contents and recover only this project’s instruction sections and its launcher from this device. Look in local backups for an untracked launcher that wasn’t stashed. Don’t copy one from another machine. Colvia has no command to recreate missing connection files. If you have no backup, keep the remaining files and records intact and [report the problem](https://github.com/kyungseo/colvia/issues/new/choose). Omit private paths and file contents.

<a id="group-launcher" name="group-launcher"></a>

### Check launchers and guides before parallel work

Do not copy the destination launcher to another working folder or commit it. In each folder, run `git ls-files -- colvia colvia.cmd` to see which launchers Git tracks.

- If only an untracked device-specific launcher differs, you can add its exact path (`/colvia` or `/colvia.cmd`) to `info/exclude` in the common Git directory. This affects every worktree in this local repository. Review and approve this scope before an agent changes the file.
- Exclusions have no effect on tracked launchers. Preserve local edits without overwriting launchers or guides. Agree with your team on which files to track, review guide differences and plan from matching working folders.

### When files have changed since acceptance

> Show me the difference between the last accepted revision and the current file. Don’t commit yet.

Colvia stops the commit if a target file has changed since acceptance. Find out why. To keep the changes, submit, review and accept a new revision. Start a new Work if the previous one was accepted as part of a group. It can’t be reopened. If the edit was accidental, preserve unrelated changes, restore the intended content and compare again. Check a fresh commit preview either way. [Compare decisions with the accepted result](knowledge-portal.md#compare-revisions)

<a id="adopt-git"></a>

## Start using Git in a connected folder

In the same folder, ask “I'd like to manage this folder with Git.” Once you have [registered Git](#git-register), the agent checks the folder and its existing Work. The preview offers to create an empty `main` branch or use the repository you already created with `git init`. Approving it keeps your working files, staged changes, Work history and accepted results. Ask for a first commit or a remote separately when you need one.

Use a single project root on the same volume as the Colvia records. All Work must be finished or discarded, including any Work under review or paused. If you have yet to initialize Git, you can finish the Work first. Submodules, linked worktrees, ongoing Git operations and a Git-tracked Colvia locator also require attention before conversion.

If you ran `git init` while a Work was open, ask the agent in the original folder: “Back up my Work and help me finish it before switching to Git.” Colvia checks the original connection and repository. You can review the saved plan or submission, resume paused Work, and submit changes within the approved scope. Git-ignored files still count when Colvia checks for changes outside that scope. To stop a Work, review the discard preview and confirm that decision separately. Past approvals and submissions remain available.

To see your Work, run `./colvia --finish-plain-work ordinary list` on macOS or `.\colvia.cmd --finish-plain-work ordinary list` in PowerShell. Use the same option before `backup export` when following the [backup instructions](records.md). Choose a backup file and a scratch directory outside the project. A Work awaiting its first approval can be inspected or explicitly discarded in this mode. Once every Work is finished or discarded, review and approve the Git conversion; your staging is preserved.

After an interruption, ask the agent to resume the Git conversion. It uses the same operation ID. If your working files or staging have changed, review their current state and approve it again. The preview shows which Git settings or references changed and examples of working and staged paths. An index refresh by another Git client can also require confirmation. If another program initialized Git before Colvia applied its first project change, ask the agent to cancel the conversion and request a new preview for the existing repository. You can still read results accepted before the conversion. To revise those results or put them into Git, agree on the scope in a new Work.

<a id="git-register" name="git-register"></a>

## Register Git

Git registration applies to the account’s Colvia installation, so you do not need to repeat it for each project. If Git is already registered, ask to [connect the repository root](install.md#connect). A folder that stays without Git does not need registration.

After Git updates, you can still connect a project if Colvia verifies the same path and publisher and the version is at least the registered version. If Git changes after you preview a repository connection, ask for a fresh preview. If an older Colvia release blocks an update because Git changed, check the path and publisher, register only the verified Git installation again, then resume the update.

If the connection preview asks you to register Git, or you want to register it in advance, ask:

> Register the Git executable I use for this project with Colvia.

If the folder is not connected yet, [set up chat](install.md#chat-setup) or [register Git manually](#git-register-cli).

The agent can find the executable in its current environment and prepare a registration preview. If it finds several paths, choose the Git installation you use. Check the path in the preview and approve the registration. The agent then applies the original preview. To change an existing registration, review the replacement path and approve the replacement separately. The replacement applies to every project using the registered Git executable in this account. Once registration is confirmed, ask to [connect the repository root](install.md#connect).

If the app or CLI blocks the command or a required path, ask the agent what access it needs. If the host lets you grant only that access, use that option. To register Git yourself, follow the [commands below](#git-register-cli).

<a id="git-register-cli" name="git-register-cli"></a>

### Register Git from the command line

Use the executable from a Git installation you trust. In Windows PowerShell, `(Get-Command git).Source` shows the path. Use ordinary PowerShell to install Colvia, but use Command Prompt (cmd.exe) to save the registration preview. Windows PowerShell 5.1 can re-encode output written with `>` or `Out-File`.

**Windows.** In Command Prompt, use a local NTFS folder that does not already contain `git-registration.json`. Replace the example Git path with the absolute path you found.

```cmd
"%LOCALAPPDATA%\Colvia\bin\colvia.exe" manage git-register-preview "C:\Path\To\Git\cmd\git.exe" > git-registration.json
```

This preview does not run Git. Read the file to check the path, file hash and `receipt` value. The receipt is the confirmation value returned in the preview. Do not edit or re-save the file. If the preview reports an error, do not apply the output file. Address the reported cause and use a fresh filename for another preview. Once you approve the registration, replace `RECEIPT_FROM_PREVIEW` with that value and apply it in the same Command Prompt. Add `--replace` only if you have confirmed that you want to replace an existing registration.

```cmd
"%LOCALAPPDATA%\Colvia\bin\colvia.exe" manage git-register --plan git-registration.json --receipt "RECEIPT_FROM_PREVIEW"
```

**macOS.** Open a terminal in a local folder that does not already contain `git-registration.json`. Replace `/path/to/git` with the absolute path to the Git executable you use. Save the preview, review it as above, then replace `RECEIPT_FROM_PREVIEW` with the value in the approved preview and apply it.

If registration refuses `/usr/bin/git` and Xcode or Command Line Tools is already installed, run `/usr/bin/xcrun --find git` to find its Git executable. If you use a separate Git installation, choose its absolute executable path.

```sh
"$HOME/Library/Application Support/Colvia/bin/colvia" manage git-register-preview "/path/to/git" > git-registration.json
"$HOME/Library/Application Support/Colvia/bin/colvia" manage git-register --plan git-registration.json --receipt "RECEIPT_FROM_PREVIEW"
```

If Colvia reports a change after a Git update, preview the new Git executable. The preview shows the existing registration under `previous` and the new path and SHA-256 under `plan`. To check the version before approval, run the executable from a Git installation you trust with `--version`. The preview lists the path and argument under `version_check`.

Once you approve the replacement, apply it with `--replace`. Colvia checks the executable’s hash again and displays the registered path, version, and SHA-256. Reopen the same Work in an already connected project. If you cancel before applying, the existing registration stays in place. If Colvia cannot confirm the outcome, check `previous` in a fresh preview before continuing. Registering Git leaves your project files and index intact.

<a id="git-worktree-registration" name="git-worktree-registration"></a>

## If a registered Git worktree blocks a command

A missing worktree or an entry marked `bare` can stop Colvia when it checks the repository layout. This can happen during a connection preview or while running a command in a connected project. Ask the agent to show you the entry that blocked the command. To inspect the registrations yourself, run this in the repository.

```sh
git worktree list --porcelain
```

- For a path marked `prunable`, first check whether it is still accessible. If the folder moved or its drive is unavailable, restore access at the original path. If it is gone, ask the repository maintainer to inspect the branch, working files, and staged changes, preserve anything needed, and clear that registration.
- An entry marked `bare` is a repository with Git data and no working folder. Ask the maintainer to identify an eligible Git checkout.

Git’s bulk cleanup can affect several registrations. Preserve the contents of `.git` and other worktree registrations, and check the blocked command again after the maintainer’s action. If you were connecting the project, check the [connection preview](install.md#connect) again.

<a id="git-integration" name="git-integration"></a>

## Put an accepted result into Git

After you [accept a result](#git-and-colvia-records) in a connected project, say **“Commit this.”** Your agent identifies the revision and starts Colvia’s checks. If several results match, choose the one you want. If none is accepted, review the submission first.

Check the files, changes including earlier edits, commit message and any unchecked items. Approve that preview separately to commit. Other staged files stay staged. Nothing is pushed.

If a check blocks the commit or the result cannot be verified, the agent stops. It will not use a direct Git commit to bypass the check. See below for what to fix.

<a id="git-credential-check" name="git-credential-check"></a>
<a id="credential-coverage"></a>

### Files and credentials checked before a commit

**Paths that block additions and edits regardless of content**

| Category | Files and folders |
| --- | --- |
| Environment settings and secrets | `.env`, `.env.local`, `.env.production` and every file under a `secrets/` directory |
| Login files and keystores | `.netrc`, `_netrc` and files ending in `.p12`, `.pfx`, `.jks` or `.keystore` |
| Terraform state and backups | `*.tfstate`, `*.tfstate.backup` and `*.tfstate.<digits>.backup` |

These rules apply at any depth in the project and ignore case. When you delete a tracked file at a protected path, the preview shows only the deletion. Share settings in `.env.example` or `.env.template` outside `secrets/` and keep real keys out of these templates.

Colvia checks the contents of `.env.example` too. Leave the value empty (`API_KEY=`), refer to an environment variable (`API_KEY=${API_KEY}`) or use `API_KEY=<your-api-key>`. A literal example such as `API_KEY=changeme` stops the commit.

**Credentials Colvia looks for in text**

| Category | Examples |
| --- | --- |
| Values written directly into settings or code | Passwords, keys or tokens assigned to fields such as `password`, `secret`, `api_key`, `private_key`, `access_token` or `refresh_token` |
| Recognizable keys and tokens | Some API keys starting with `sk-`, GitHub tokens, AWS access key IDs, Bearer tokens and Stripe live secret keys |
| Private keys | PEM or PGP private key headers |
| Connection details | Passwords embedded in URLs and credentials written directly into `.npmrc` |

The check relies on recognizable formats and context, so it can miss secrets. Git commands you run outside Colvia do not trigger this check.

To review and mask names and contact details before sharing a document with your agent, use a [pseudonymized copy](pseudonym-copy.md#mask-coverage).

<a id="git-credential-help"></a>

<a id="if-the-credential-check-stops-a-commit--v020"></a>

### If the credential check stops a commit

Before creating Git objects, Colvia checks the selected files and their paths, the commit message, the branch name, the author’s name and email, and the operation ID on your device. It looks for recognizable keys and tokens, private keys, passwords embedded in URLs, and secrets written directly into settings. The check stops at the first finding. It shows the location and, when available, the type and line number. The value stays hidden. Before submitting a revision, you can ask your agent to check the other selected files for the same kind of value and report only the locations. For example, replace a key written directly into Python code with a reference such as `api_key = os.getenv("OPENAI_API_KEY")`, then submit and accept the revision. For a finding in the message, edit only the message. In either case, review and approve a fresh preview. Previously stored Work and Git history keep their original contents.

You can share a project `.npmrc`. Colvia blocks literal credentials in settings such as `_authToken`, `_auth`, and `_password`. Keep the registry settings and reference an environment variable such as `${NPM_TOKEN}` for the credential. When you replace a stored token with a reference, the preview shows the new configuration and withholds the old contents.

If you delete a protected file and include an exact copy of its contents at another path in the same commit candidate, Colvia stops even if you renamed the file. The same rule applies if you delete or edit a `.npmrc` that contained credentials and include an unchanged copy of its old contents elsewhere in the candidate. Remove the credential from the file you intend to share, then submit the revision.

**Including images and fonts.** Colvia accepts PNG, JPEG (`.jpg` or `.jpeg`), GIF, WebP and ICO images, and WOFF, WOFF2, TTF and OTF fonts, when the extension matches the file signature. It skips credential checks inside these files. Before approving the commit, review each path and format in the preview or in the JSON field `unchecked_assets` (for example, `{"logo.png": "PNG"}`). Protected paths and exact-copy checks still apply. SVG files go through the text check.

**When another file stops the candidate.** An image or font with a mismatched signature, a PDF, an archive, a database, an executable or another unsupported binary stops preparation. You can first integrate Works that exclude that file. Review the blocked file’s format and contents yourself. Keep private keys and actual passwords out of the commit. Text must be UTF-8. Any line longer than 256 KiB stops the candidate, including in minified JavaScript or CSS.

When the previous contents of the same file contain a recognized credential or cannot be inspected, the preview identifies the deletion or shows the new content with the old side withheld. If Colvia says the previous preview contains material it cannot display, prepare a new preview. Preparing a commit candidate creates Git objects. Applying it to your current branch and staging area is approved separately, after you review the candidate.

### Check staging and repository state

For pseudonymous work, check only the accepted project output. Keep restored copies and mappings out of the commit. If a protected Work commit is interrupted, finish [recovery](#git-recovery) with the same version first. Older versions may not read the new record.

Colvia preserves changes staged for other files. To protect your staged changes, Colvia stops if the staged content for a selected file matches neither the current commit nor the accepted result.

After you resolve and commit a merge, Colvia preserves Git's conflict undo records and unrelated staging when it applies an approved commit. Automatic integration verifies the checksum of Git index versions 2, 3 and 4. Git's `feature.manyFiles` can use version 4 and omit the checksum by default. If a checksum is absent, or the repository uses split or sparse index, keep the current index and settings. Check which workflow your project supports. Finish any active Git operation or unresolved conflict before opening a new Colvia preview.

Changing branches, pulling or rebasing during a Work does not automatically approve a new baseline. Colvia keeps changes outside the scope visible and requires checking how to continue. Independently connecting a repository subfolder, or automatically converting a folder between Git and non-Git operation, is outside the current Preview’s supported workflow. Symlinks and submodules can remain protected, but are not editable targets.

If hooks are present or automatic integration conditions are not met, Colvia does not disable hooks or reset the index on its own. Registering Git LFS alone does not block a commit. Colvia stops if a filter applies to a selected file or if it cannot verify the attributes. Ask “Which files need a conversion?” Windows settings such as `core.autocrlf=true` or `input` alone do not block a commit. Accepted LF text can proceed when Git would keep those bytes and explicit line-ending rules agree. A file with LF endings and an explicit CRLF rule stops the commit.

For both ordinary and protected Work, say “Commit this” to preview any line-ending conversions. For example, if Git would store the 12 CRLF endings in `report.md` as LF and restore them as CRLF on checkout with the same settings, the preview lists the file and count separately. Approve the commit including the conversions to proceed. The accepted revision and working file keep their original CRLF bytes.

Colvia stops if the text to convert has mixed endings or a lone CR, if the indexed file already contains CRLF, or if the conversion is uncertain. Submit and accept any file changes before preparing another preview. Colvia also stops if explicit `core.safecrlf=true` or `warn` could flag a checkout change, or if a conversion policy is active while committing `.gitattributes`. Signing requirements and hooks can also stop a commit. Keep these safeguards in place.

<a id="git-recovery" name="git-recovery"></a>

## Recover an interrupted Git integration

During an interrupted Colvia Git integration, do not delete `index.lock` or make another commit: the index may be temporarily absent while its original is retained. Inspect the integration and use its recovery path; an unconfirmed lock owner needs diagnosis. On Windows, Git integration requires staging on the same volume, and a hook file is treated as active even without a POSIX execute bit.

If Colvia Git integration stops on Windows, ask your agent to show the interrupted integration state and lock location. Recovery can continue if the current lock file matches the record Colvia made before moving it. A pre-commit interruption closes as not applied; after publication starts, recovery checks completion of the already-approved change. Colvia does not adopt or remove another Git program's lock, a changed file, or a lock whose ownership cannot be verified. If the blockage remains after other Git activity ends, preserve the interruption records and request diagnosis. Recovery does not accept a Work or authorize a new Git change.

---

Next · [Records, backups, and moving folders](records.md) · [How it works · The Git boundary](architecture.md#git-boundary)
