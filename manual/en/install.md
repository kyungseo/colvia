# Install Colvia and connect a project

[User guide](README.md) · [한국어](../ko/install.md) · English

Installation, updates and protected tool setup need a direct HTTPS connection to their official download endpoints. For a network that requires a proxy, ask the network administrator for an approved direct connection before starting these operations. On a managed PC, ask your IT administrator if your organization’s execution policy blocks the official installer or update. Leave the policy and security settings in place.

Install Colvia once for the operating-system account that will use it. Connect each project folder you want to use with that installation.

[Install](#install) · [Check the installed version](#check-installed-version) · [Connect a project folder](#connect) · [If access is blocked](#access)

## Before you begin

We recommend at least 1 GB of free disk space before you install or update Colvia. Downloading and unpacking the installer files requires temporary space. Backing up Work records or installing additional tools may require more space.

- Open the Codex or Claude Code installation you already use. If you do not have either, install one. Sign in when your tool asks you to.
- Check that your operating system and agent are among the [supported environments](reference.md#environments).
- You may need to approve OS execution or notifications and sign in to your Codex or Claude subscription yourself. The installer prepares the Python runtime Colvia uses.

- On Mac, open Terminal in the account that will use Colvia. It installs into that account’s `~/Library/Application Support/Colvia`. Run the command without `sudo`. Each account keeps its own Colvia records and Codex or Claude login.

<a id="install" name="install"></a>

## Install

On Windows, open ordinary PowerShell from the Start menu as a standard user. If Colvia reports that it cannot verify the installation location from an app shell, continue in ordinary PowerShell. If it reports a lack of disk space, check the required and available space shown in the message.

Copy and run the installation command for your operating system from the [official installation page](https://colvia.github.io/downloads/#en). Colvia downloads and verifies the release files and prepares its own Python runtime. The Preview packages are for macOS on Apple Silicon (ARM64), Windows 11 on ARM64, and Windows 11 on x64. On Windows, match the package to the system type under Settings → System → About. When setup completes, [check the installed version](#check-installed-version). For an existing 0.6.4 installation, follow [the first update from 0.6.4](maintenance.md#update-from-064). If installation stops, see [installation and update recovery](maintenance.md#update-recovery).

On Windows, protected Work requires Windows 11 build 26300 or later. Check the OS build in Settings → System → About before installing for protected Work. See [protected Work tool preparation](work.md#protected-tool-preparation) for the official CLI and companion files.

<a id="windows-install-security" name="windows-install-security"></a>

### If Windows security software blocks installation

Stop the installation and open **Protection history** in Windows Security, or check the detection details in the security tool you use. When you report the problem, include the following details.

- The downloaded filename or the official installation page URL you used, and the Colvia version you tried to install
- When it happened, the step that was blocked, and the exact message. Say whether you were downloading, running the installer, or checking the installed version.
- The security tool and exact detection name, plus the security intelligence version and the blocked filename if available
- The Windows version and build, and your system type (x64 or ARM64)
- The SHA-256 if the file is still available and you already have the hash

Check that your report contains no tokens or account information. Keep your security settings in place.

<a id="check-installed-version" name="check-installed-version"></a>

### Check the installed version

Once setup completes, run the following command to see the version next to `Colvia`.

macOS Terminal

```sh
"$HOME/Library/Application Support/Colvia/bin/colvia-manage" status
```

Regular PowerShell on Windows

```powershell
& (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "Colvia\bin\colvia-manage.exe") status
```

After a trial, you can [uninstall and keep your records](maintenance.md#uninstall) or [remove project connections and account records permanently](maintenance.md#remove-all).

<a id="connect" name="connect"></a>

## Connect a project folder

Start a new task in an empty folder, or connect a folder that already contains your files. You can use Colvia without Git. After installation, open the folder in Codex or Claude Code and ask the following. To connect a Git repository, open its top-level folder. It contains a hidden `.git` entry and usually has the repository’s name.

> Connect this folder to Colvia.

- A folder without Git: you can connect it as a regular folder. If the first connection offers a Git choice, answer “Use a regular folder” or “Start using Git here.” See [the conditions and changes for starting Git](#first-git). A subfolder inside a Git repository counts as part of that repository and can’t be connected on its own, so use a folder outside any Git repository.
- An existing Git repository: you can use Git already registered with Colvia for the same account. If you have not registered the Git executable Colvia will use, your agent will ask you to register it first. [Review and approve the registration](git.md#git-register), then ask for the connection preview. Git registration applies to the account’s Colvia installation; the project connection applies to the selected folder.

On Windows, connect from a fixed local NTFS drive. If a sync placeholder, shortcut or redirected location blocks the preview, keep the original files. For a folder you have never connected, use an unsynced local NTFS folder and ask for another preview. For a folder already connected, check the existing connection before moving it. See [continue after moving a project](records.md#move).

In the connection preview your agent shows in the chat, check the folder, the launcher and guidance Colvia will add, and where it will store records. Then approve the connection. Colvia uses your existing project rules and appends its guidance to the agent instructions where applicable.

Once connected, [start with what you want to do](work.md#start). On macOS, describe the change you want in your usual chat. Colvia uses ordinary Work, so you can review the result and accept it in the same project. On supported Windows setups, for a first protected Work, use the plan preview to see whether your combination can prepare its dedicated tools and whether it needs a separate sign-in. See [protected Work preparation](work.md#protected-tool-preparation).

### Change the Colvia display language

Colvia starts in Korean if your system display language is Korean. Otherwise, it starts in English. You can get started without choosing a language.

If you prefer Korean, just say “Switch Colvia to Korean” at any time. To switch back, say “Switch Colvia to English.” To follow your device settings again, say “Use my system language for Colvia.”

Ask in any connected project. Your choice applies to all your Colvia projects under the same user account on this device. Your conversation language and document contents stay the same.

### What a connection changes

| Location | What it holds |
| --- | --- |
| The project folder | The project launcher (`colvia` on macOS, `colvia.cmd` on Windows), connection information, and entry guidance for agents |
| The operating system’s user-data directory | A SQLite database with each project’s Work records, plus the dedicated launcher and manager |

Colvia keeps Work records for each project in a local SQLite database in the operating system’s user-data directory. The project folder contains connection information and entry guidance. Apps and CLIs use the same dedicated launcher. The exact paths are listed under [files and folders](reference.md#locations).

In a connected project, use `./colvia guide` on macOS or the project’s `colvia.cmd` on Windows (`.\colvia.cmd guide` in PowerShell). The agent uses the project overview from the same launcher to find both ordinary and protected Work. It checks accepted results when you ask for a version you already accepted.

<a id="first-git"></a>

### Start Git during the first connection

On supported Windows setups, connecting a folder to start new file work begins with a proposal to connect with Git and use protected Work. You can connect the folder on its own or defer Git.

If the folder has never been connected and does not use Git, you can start Git during connection when the folder is on the same volume as Colvia’s local records and the two directories do not overlap. This works with an empty folder or one that already holds files.

If you choose Git, check the folder path and the new local repository’s initial branch (`main`) in the connection preview. If Colvia also needs to register Git for your account, the same preview identifies the executable. Also check the launcher and guidance to be added and where records will be stored. Any Git repository already created and any registration already applied remain if you cancel the connection. Approve if those details are right, or cancel at the preview. Your files stay unstaged. If protected Work needs a first commit, review the files it will include and decide on that commit separately. Connecting a remote is another decision.

For a regular folder you already connected, follow the guide to [start using Git and keep the existing Work](git.md#adopt-git).

### If a connection is interrupted

If connection stops after approval, ask the agent to resume the same connection using its operation ID. If the connection also starts Git, you can instead ask it to cancel the connection and show a new preview before Colvia prepares the project connection files. Any repository or account registration already created stays in place.

<a id="access" name="access"></a>

## If access is blocked

If work stops, ask the agent where it got blocked. These three cases each need a different next step:

- A launcher that won’t start
- A folder or record store the agent can’t read or write
- A change Colvia refuses because it’s outside the approved scope

If the app or CLI lets you grant access to just the path you need, use that option. If you can’t verify a way to grant access to that path alone, pause the affected changes and check what is blocked and what you can do next. Keep filesystem access limited to the necessary paths and leave trial features disabled while you check. See [the environments and run methods verified for this Preview](reference.md#environments).

Depending on the agent, you may need to grant access to the Colvia record folder in addition to the project folder. Tested setups are listed under [supported environments](reference.md#environments).

---

Next · [Follow along](tutorial.md) · [Assign and review work](work.md)
