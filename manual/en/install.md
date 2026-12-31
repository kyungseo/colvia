# Install Colvia and connect a project

[User guide](README.md) · [한국어](../ko/install.md) · English

To install or update Colvia or prepare tools for protected Work, you need a direct HTTPS connection to the official download sites. If your network requires a proxy or your device policy blocks setup, leave security settings in place and ask IT how to connect.

Install Colvia once under the account you’ll use on this computer. You can use it for several projects. Connect each project folder once.

[Install](#install) · [Check the installed version](#check-installed-version) · [Connect a project folder](#connect) · [If access is blocked](#access)

## Before you begin

We recommend at least 1 GB of free disk space before you install or update Colvia. Downloading and unpacking the installer files requires temporary space. Backing up Work records or installing additional tools may require more space.

- Open the Codex or Claude Code installation you already use. If you do not have either, install one. Sign in when your tool asks you to.
- Check that your operating system and agent are among the [supported environments](reference.md#environments).
- You may need to approve the app launch or sign in to your Codex or Claude subscription. Colvia includes its own Python runtime.
- If your Mac asks about notifications when you connect your first project, we recommend choosing Allow. You’ll get an alert when a result is ready for review. If you decline, you can still check results in the project.

- On Mac, open Terminal in the account that will use Colvia. It installs into that account’s `~/Library/Application Support/Colvia`. Run the command without `sudo`. Each account keeps its own Colvia records and Codex or Claude login.

On Windows, Colvia includes Microsoft Execution Containers (MXC) and Node.js for internal checks. On Apple silicon Mac, Colvia includes Node.js for its pseudonymized copy checks.

<a id="install" name="install"></a>

## Install

On Windows, open Windows PowerShell from the Start menu and run the command as a regular user. You don’t need administrator rights. You can ask your agent to install Colvia. If a desktop app such as Claude asks you to open PowerShell, run the command once in that window. If disk space is low, check the required and available space shown.

Copy and run the installation command for your operating system from the [official installation page](https://colvia.github.io/downloads/#en). Colvia downloads and verifies the release files and prepares its own Python runtime. The Preview packages are for macOS on Apple Silicon (ARM64), Windows 11 on ARM64, and Windows 11 on x64. On Windows, match the package to the system type under Settings → System → About. When setup completes, [check the installed version](#check-installed-version). If installation stops, see [installation and update recovery](maintenance.md#update-recovery).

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

<a id="chat-setup" name="chat-setup"></a>

### Connect from chat (recommended)

Set this up once to say “Connect this folder to Colvia” in a new local folder without having to tell your agent where Colvia is installed.

If you agree, Colvia adds the same instructions (a skill) to Codex and Claude Code for this account. No folders connect automatically. You preview and approve the changes for each folder.

Your app may ask to save a preview in Colvia’s private folder outside the project. Allowing that save does not connect the folder. Review the proposed files before approving the connection.

- Codex uses `.agents/skills/colvia-connect/SKILL.md`.
- Claude Code uses `.claude/skills/colvia-connect/SKILL.md`.

Colvia leaves existing skills with the same name alone. If you pressed Enter to decide later or saw no prompt, run the command for your system. Review the paths and enter `y` to register the skill.

If you chose `n`, Colvia won’t ask again. To opt in later, review both paths above and replace `offer` with `enable` in the command below. This starts registration without another prompt.

macOS Terminal

~~~sh
"$HOME/Library/Application Support/Colvia/bin/colvia-manage" agent-skills offer
~~~

Windows PowerShell

If setup didn’t offer to register the Skill, run this command once in Windows PowerShell. Skip this step if you already registered the Skill for this account.

~~~powershell
& (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "Colvia\bin\colvia-manage.exe") agent-skills offer
~~~

Open the project locally. In Claude Desktop, choose a local folder in the Code tab. If the agent doesn’t find Colvia, select `colvia-connect` from the skills list in a new chat and repeat your request. If the skill is missing, restart the app or CLI.

You can also skip the skill. Start your request with the line for your system.

- Mac — “Use the installed `~/Library/Application Support/Colvia/bin/colvia` to read `guide management` first.”
- Windows — “Use the installed `%LOCALAPPDATA%\Colvia\bin\colvia.exe` to read `guide management` first.”

Then add the request you need.

- “Preview the changes before connecting this folder.”
- “Show me the path and scope before registering Git for Colvia.”
- “I moved this project. Check the old and new locations.”
- “I want to restore a backup on this computer. Show me what would be restored first.”

<a id="connect" name="connect"></a>

## Connect a project folder

Start a new task in an empty folder, or connect a folder that already contains your files. You can use Colvia without Git. After installation, open the folder in Codex or Claude Code and ask the following. To connect a Git repository, open its top-level folder. It contains a hidden `.git` entry and usually has the repository’s name.

> Connect this folder to Colvia.

If your agent can’t find Colvia, check [chat setup](#chat-setup). Requesting a preview leaves your folder unchanged.

- A folder without Git: you can connect it as a regular folder. If the first connection offers a Git choice, answer “Use a regular folder” or “Start using Git here.” See [the conditions and changes for starting Git](#first-git). A subfolder inside a Git repository counts as part of that repository and can’t be connected on its own, so use a folder outside any Git repository.
- An existing Git repository: you can use Git already registered with Colvia for the same account. If you have not registered the Git executable Colvia will use, your agent will ask you to register it first. [Review and approve the registration](git.md#git-register), then ask for the connection preview. Git registration applies to the account’s Colvia installation; the project connection applies to the selected folder.

On Windows, connect from a fixed local NTFS drive. If a sync placeholder, shortcut or redirected location blocks the preview, keep the original files. For a folder you have never connected, use an unsynced local NTFS folder and ask for another preview. For a folder already connected, check the existing connection before moving it. See [continue after moving a project](records.md#move).

In the connection preview your agent shows in the chat, check the folder, the launcher and guidance Colvia will add, and where it will store records. Then approve the connection. Colvia uses your existing project rules and appends its guidance to the agent instructions where applicable.

Before sharing sensitive material, look under `Protected Work readiness` in the connection preview. Check the `Pseudonymous copy` row for your tool. Its requirements can differ from those for `Standard protected Work`. On Apple silicon Macs, only Claude Code can process [pseudonymized copies](pseudonym-copy.md#copy-ready). You can still connect folders and use ordinary Work with Codex on Mac. If the copy row says `Not supported in this release`, you cannot start a pseudonymized Work with that tool. You decide whether to use another tool.

Once connected, [tell your agent what you want to do](work.md#start). On Mac and Windows, the agent first suggests ordinary Work. It edits your project files directly before acceptance. Changes remain if you decline the result. To edit a separate copy on Windows, ask for [protected Git Work](work.md#protected-tool-preparation) and check tools and dedicated sign-in in the connection preview. The Work preview does not check sign-in.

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

### Editing your project instructions

Edit team rules in `AGENTS.md` and `CLAUDE.md` outside the section between `<!-- colvia:managed:start -->` and `<!-- colvia:managed:end -->`. Keep both markers intact and out of examples. After formatting or regenerating a file with `/init`, check that the original section appears exactly once.

Colvia preserves existing text and adds guidance where needed. Updates leave both files alone. [Disconnecting](maintenance.md#disconnect) or fully removing Colvia removes only guidance added by this connection. Recognized guidance already in a clone stays in place, including after disconnection.

- **On another computer**, check the connection with the installed Colvia manager. Instructions alone do not connect a project. Leave `colvia`, `colvia.cmd` and `.colvia-link.json` out of manual commits.
- **To start a separate project from a copy**, keep the original untouched and copy only project materials and team rules to a new folder. Leave local launchers, connection metadata and `.git` behind. Clone the repository if you need its Git history. Never run a copied launcher.
- **If connection stops**, check for linked instruction files. Colvia will not edit their targets. Agree on independent regular files with your team and preview again.
- **If your agent misses the instructions**, open a new chat at the project root and ask “Show me the Colvia work in this folder.” If `AGENTS.override.md` or long instructions hide the guide, [check with the installed manager](#chat-setup).

Keep your team rules when running parallel Codex tasks on Windows. If a Work folder’s `AGENTS.md` includes team rules, Colvia uses the Codex login for protected Work. The worker receives the approved task and file paths. It cannot read the project’s instruction file.

<a id="first-git"></a>

### Start Git during the first connection

On Mac and Windows, you can start ordinary Work and prepare copies for chat without Git. Protected Work, including work with a pseudonymized copy, requires a Git project with at least one commit. You can start Git when you connect the folder.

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
