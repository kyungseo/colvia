"""Build-time rendering of pinned first-install/repair entry scripts.

The release builder verifies a normalized bundle before producing a script. The
script contains a concrete HTTPS asset identity, not a floating latest download.
The pinned manager owns existing-install trust verification and version choice.
No public URL, signing key or usable release command is invented by this module.
"""
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
import hashlib,re,stat,zipfile
from ..codec import require,decode_canonical
from ..guide_topics import LOCAL_REMOVAL_SCRIPTS
from ..tree import canonical_entries
from ..worker_state import path_namespace
from .fetch import BUNDLE_MIN_BYTES_PER_SECOND, BUNDLE_STARTUP_SECONDS
from .package import _portable
from .purge_stage import WINDOWS_PREPARATION
from .space import STAGING_ALLOWANCE

@dataclass(frozen=True)
class BootstrapBundle:
    length:int
    sha256:str
    manifest_sha256:str
    os_name:str
    architecture:str
    python:str
    manager:str
    expanded_length:int
    local_removal:str|None=None
    recovery_bridge:bool=False


def inspect_bundle(path):
    path=Path(path);require(path.is_file() and not path.is_symlink(),'bootstrap-bundle-unavailable')
    info=path.stat();require(0<info.st_size<=2*1024**3,'bootstrap-bundle-limit')
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        while raw:=stream.read(1024*1024):digest.update(raw)
    with zipfile.ZipFile(path) as z:
        entries=z.infolist();require(0<len(entries)<=100001,'bootstrap-entry-limit');names=[]
        for i in entries:
            require(not i.is_dir() and not i.flag_bits&1 and not i.extra and i.orig_filename==i.filename and
                    i.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) and
                    stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG) and not (i.external_attr>>16)&0o7000,
                    'bootstrap-entry-unsupported');names.append(_portable(i.filename))
        require(len(names)==len(set(names)) and 'manifest.json' in names,'bootstrap-inventory-mismatch');path_namespace(names)
        require(z.getinfo('manifest.json').file_size<=4*1024**2,'bootstrap-manifest-limit')
        raw=z.read('manifest.json');m=decode_canonical(raw);require(type(m) is dict,'bootstrap-manifest-invalid')
        entries=canonical_entries(m['inventory']);index={v['path']:v for v in entries}
        require(all(v['kind']=='regular' for v in entries) and set(names)==set(index)|{'manifest.json'},'bootstrap-inventory-mismatch')
        payload_length = sum(v['size'] for v in entries)
        require(payload_length<=4*1024**3,'bootstrap-expanded-limit')
        expanded_length = len(raw) + payload_length
        for v in entries:
            require(z.getinfo(v['path']).file_size==v['size'],'bootstrap-content-mismatch');h=hashlib.sha256();count=0
            with z.open(v['path']) as member:
                while chunk:=member.read(1024*1024):count+=len(chunk);require(count<=v['size'],'bootstrap-expanded-limit');h.update(chunk)
            require(count==v['size'] and h.hexdigest()==v['sha256'],'bootstrap-content-mismatch')
        require((m['os'],m['architecture']) in (('macos','arm64'),('windows','arm64'),('windows','x64')),'bootstrap-platform-unavailable')
        require(m['python'] in index and index[m['python']]['mode']=='100755' and m['manager'] in index,'bootstrap-entry-unavailable')
        removal_member = 'adapters/colvia-work/' + LOCAL_REMOVAL_SCRIPTS[m['os']]
        removal = None
        if removal_member in index:
            require(0 < index[removal_member]['size'] <= 128*1024, 'bootstrap-local-removal-invalid')
            removal = z.read(removal_member).decode('utf-8')
            require('\x00' not in removal, 'bootstrap-local-removal-invalid')
        result=BootstrapBundle(info.st_size,digest.hexdigest(),hashlib.sha256(raw).hexdigest(),m['os'],m['architecture'],
                               m['python'],m['manager'],expanded_length,removal,m.get('release')=='0.7.2')
    after=path.stat();require((info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)==
                             (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),'bootstrap-bundle-changed')
    return result


_WINDOWS_PREFLIGHT = r"""# Use memory-only interop so Windows PowerShell does not need compiler files.
function New-ColviaPreflightNative {
    $name = [Reflection.AssemblyName]::new('ColviaPreflight' + [Guid]::NewGuid().ToString('N'))
    $access = [Reflection.Emit.AssemblyBuilderAccess]::Run
    if ($PSVersionTable.PSEdition -eq 'Core') {
        $assembly = [Reflection.Emit.AssemblyBuilder]::DefineDynamicAssembly($name, $access)
    } else {
        $assembly = [AppDomain]::CurrentDomain.DefineDynamicAssembly($name, $access)
    }
    $module = $assembly.DefineDynamicModule($name.Name)
    $type = $module.DefineType('ColviaPreflightNative', [Reflection.TypeAttributes]::Public)
    $flags = [Reflection.MethodAttributes]'Public, Static, PinvokeImpl'
    $convention = [Reflection.CallingConventions]::Standard
    $winapi = [Runtime.InteropServices.CallingConvention]::Winapi
    $unicode = [Runtime.InteropServices.CharSet]::Unicode
    $preserve = [Reflection.MethodImplAttributes]::PreserveSig
    $machine = [uint16].MakeByRefType()
    $length = [uint32].MakeByRefType()
    $bytes = [uint64].MakeByRefType()
    $method = $type.DefinePInvokeMethod('GetCurrentProcess', 'kernel32.dll', $flags,
        $convention, [IntPtr], [Type[]]@(), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('IsWow64Process2', 'kernel32.dll', $flags,
        $convention, [bool], [Type[]]@([IntPtr], $machine, $machine), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('GetCurrentPackageFullName', 'kernel32.dll', $flags,
        $convention, [int], [Type[]]@($length, [IntPtr]), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('GetDiskFreeSpaceExW', 'kernel32.dll', $flags,
        $convention, [bool], [Type[]]@([string], $bytes, $bytes, $bytes), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('GetVolumePathNameW', 'kernel32.dll', $flags,
        $convention, [bool], [Type[]]@([string], [Text.StringBuilder], [uint32]), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('GetFileInformationByHandle', 'kernel32.dll', $flags,
        $convention, [bool], [Type[]]@([IntPtr], [IntPtr]), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('CreateFileW', 'kernel32.dll', $flags, $convention, [IntPtr],
        [Type[]]@([string], [uint32], [uint32], [IntPtr], [uint32], [uint32], [IntPtr]), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('GetFinalPathNameByHandleW', 'kernel32.dll', $flags, $convention, [uint32],
        [Type[]]@([IntPtr], [Text.StringBuilder], [uint32], [uint32]), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('SetFileInformationByHandle', 'kernel32.dll', $flags, $convention, [bool],
        [Type[]]@([IntPtr], [int], [IntPtr], [uint32]), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('RegOpenKeyExW', 'advapi32.dll', $flags, $convention, [int],
        [Type[]]@([IntPtr], [string], [uint32], [uint32], [IntPtr].MakeByRefType()), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    $method = $type.DefinePInvokeMethod('RegCloseKey', 'advapi32.dll', $flags, $convention, [int],
        [Type[]]@([IntPtr]), $winapi, $unicode)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $preserve)
    return $type.CreateType()
}

function Assert-ColviaNativeArchitecture([Type]$Native, [uint16]$Expected) {
    $processMachine = [uint16]0
    $nativeMachine = [uint16]0
    try { $ok = $Native::IsWow64Process2($Native::GetCurrentProcess(), [ref]$processMachine, [ref]$nativeMachine) }
    catch { throw 'bootstrap-architecture-unavailable. Could not identify the native Windows architecture.' }
    if (-not $ok -or $nativeMachine -notin @(0x8664, 0xAA64)) {
        throw 'bootstrap-architecture-unavailable. Could not identify the native Windows architecture.'
    }
    if ($nativeMachine -ne $Expected) { throw 'This installer does not match the native Windows architecture.' }
}

function Test-ColviaRemovalRequest {
    return ((Get-Variable -Name Uninstall -ErrorAction SilentlyContinue) -and
            ($Uninstall -or $UninstallPreview -or $Purge -or $PurgePreview -or $ResumeUninstall -or $RestoreUninstall -or $ResumePurge)) -or
           ((Get-Variable -Name Action -ErrorAction SilentlyContinue) -and ($Action -in @('uninstall','purge')))
}

function Assert-ColviaStageLocation([Type]$Native, [string]$Path, [long]$CreatedAt = 0, [switch]$ProbeOnly) {
    $item = Get-Item -LiteralPath $Path -Force
    Assert-ColviaPrivateEntry $item $true
    $born = $item.CreationTimeUtc.ToFileTimeUtc()
    if ($CreatedAt -ne 0 -and $CreatedAt -ne $born) { throw 'bootstrap-directory-changed' }
    $access = if ($CreatedAt -ne 0) { [uint32]0x10080 } else { [uint32]0x80 }
    $raw = $Native::CreateFileW($Path, $access, 3, [IntPtr]::Zero, 3, 0x02200000, [IntPtr]::Zero)
    $handle = [Microsoft.Win32.SafeHandles.SafeFileHandle]::new($raw, $true)
    try {
        if ($handle.IsInvalid) { throw 'bootstrap-directory-unavailable' }
        $name = [Text.StringBuilder]::new(32768)
        $size = $Native::GetFinalPathNameByHandleW($raw, $name, [uint32]$name.Capacity, 0)
        if ($size -eq 0 -or $size -ge $name.Capacity) { throw 'bootstrap-directory-unverified' }
        $info = [Runtime.InteropServices.Marshal]::AllocHGlobal(52)
        try {
            if (-not $Native::GetFileInformationByHandle($raw, $info) -or
                ([Runtime.InteropServices.Marshal]::ReadInt32($info, 0) -band 0x410) -ne 0x10 -or
                [Runtime.InteropServices.Marshal]::ReadInt64($info, 4) -ne $born) {
                throw 'bootstrap-directory-changed'
            }
            $same = [string]::Equals($name.ToString(), ('\\?\' + $Path), [StringComparison]::OrdinalIgnoreCase)
            if ($same -and -not $ProbeOnly) { return }
            $message = 'bootstrap-app-context. Windows redirected the preparation folder. No installation changes were made. Open standard Windows PowerShell from Start and run the same command there once. / Windows가 준비 폴더를 다른 위치에 만들었습니다. 설치된 항목은 없습니다. 시작 메뉴에서 일반 Windows PowerShell을 열고 같은 명령을 한 번 실행하세요.'
            if (Test-ColviaRemovalRequest) {
                $message = 'bootstrap-app-context. The preparation path differs. Open standard Windows PowerShell from Start. Check status first, then get a fresh preview and approval before starting removal. / 준비 경로가 다릅니다. 시작 메뉴에서 일반 Windows PowerShell을 열고 상태를 확인하세요. 제거를 시작하려면 목록을 다시 보여 주고 새 승인을 받으세요.'
            }
            # Only this newly created empty directory, by the same pinned
            # handle. FileDispositionInfo refuses a non-empty directory.
            if ($CreatedAt -ne 0) {
                [Runtime.InteropServices.Marshal]::WriteInt32($info, 1)
                if (-not $Native::SetFileInformationByHandle($raw, 4, $info, 4)) {
                    if ($same) { throw 'bootstrap-location-check-cleanup-incomplete' }
                    $message += ' The preparation folder remains. / 준비 폴더가 남아 있습니다.'
                }
            }
            if (-not $same) { throw $message }
        } finally { [Runtime.InteropServices.Marshal]::FreeHGlobal($info) }
    } finally { $handle.Dispose() }
}

function Get-ColviaInstallParent([Type]$Native) {
    $guidance = 'No installation changes were made. Open standard Windows PowerShell from Start and run the same installation command once. / 설치된 항목은 없습니다. 시작 메뉴에서 일반 Windows PowerShell을 열고 같은 설치 명령을 한 번 실행하세요.'
    if (Test-ColviaRemovalRequest) {
        $guidance = 'Open Windows PowerShell from Start. Check status and get a fresh removal preview and approval before starting. / 시작 메뉴에서 일반 Windows PowerShell을 열어 상태부터 확인하세요. 제거를 시작하려면 목록을 다시 확인하고 승인을 받으세요.'
    }
    $length = [uint32]0
    try { $packageStatus = $Native::GetCurrentPackageFullName([ref]$length, [IntPtr]::Zero) }
    catch { throw "bootstrap-package-query-unavailable. $guidance" }
    if ($packageStatus -eq 122 -and $length -gt 0) { throw "bootstrap-app-context. $guidance" }
    if ($packageStatus -ne 15700) { throw "bootstrap-package-query-unavailable ($packageStatus). $guidance" }

    $parent = [Environment]::GetFolderPath('LocalApplicationData')
    if ($parent -notmatch '^[A-Za-z]:\\' -or -not [IO.Directory]::Exists($parent)) {
        throw "bootstrap-local-appdata-unavailable. $guidance"
    }
    $parent = [IO.Path]::GetFullPath($parent)
    $cachePath = '\\Packages\\[^\\]+\\LocalCache(?:\\|$)'
    if ($parent -match $cachePath -or $env:LOCALAPPDATA -match $cachePath) {
        throw "bootstrap-app-context. $guidance"
    }
    $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($parent))
    if ($drive.DriveType -ne [IO.DriveType]::Fixed) { throw "bootstrap-local-appdata-unavailable. $guidance" }
    for ($dir = [IO.DirectoryInfo]::new($parent); $null -ne $dir; $dir = $dir.Parent) {
        if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "bootstrap-local-appdata-unavailable. $guidance"
        }
    }
    return $parent
}

function Assert-ColviaFreeSpace([Type]$Native, [string]$Directory, [uint64]$Required, [string]$Phase) {
    $available = [uint64]0
    $total = [uint64]0
    $free = [uint64]0
    $volume = [Text.StringBuilder]::new(32768)
    if (-not $Native::GetVolumePathNameW($Directory, $volume, [uint32]$volume.Capacity) -or
        -not $Native::GetDiskFreeSpaceExW($Directory, [ref]$available, [ref]$total, [ref]$free)) {
        throw "bootstrap-space-query-unavailable ($Phase). Check access to the installation volume. / 설치 볼륨에 접근할 수 있는지 확인하세요."
    }
    if ($available -lt $Required) {
        throw "bootstrap-space-insufficient ($Phase) on $volume. Available $available bytes, required $Required bytes. Free space on this volume and try again. / 볼륨 $volume 공간 부족. 사용 가능 $available 바이트, 필요 $Required 바이트. 여유를 확보한 뒤 다시 실행하세요."
    }
}

function Stop-ColviaDiskWrite($Failure, [string]$Phase, [string]$Stage, [string]$Message) {
    for ($cause = $Failure.Exception; $null -ne $cause; $cause = $cause.InnerException) {
        if ($cause -is [IO.IOException] -and $cause.HResult -in @(-2147024784, -2147024857)) {
            throw "bootstrap-disk-full ($Phase). Free space on the installation volume, then retry with the same installer. / 설치 볼륨의 여유를 확보한 뒤 같은 설치기를 다시 실행하세요. Recovery files / 복구 자료 $Stage"
        }
    }
    if ($Message) { throw $Message }
    throw $Failure
}
"""


_WINDOWS_DOWNLOAD = """
function Receive-ColviaBundle([uri]$Uri, [IO.Stream]$Output, [long]$Length) {
    $request = [Net.WebRequest]::CreateHttp($Uri)
    $request.AllowAutoRedirect = $false
    $request.AutomaticDecompression = [Net.DecompressionMethods]::None
    $request.Timeout = 10000
    $request.ReadWriteTimeout = 15000
    $response = $null
    $watch = [Diagnostics.Stopwatch]::StartNew()
    try {
        $response = $request.GetResponse()
        if ($response.StatusCode -ne [Net.HttpStatusCode]::OK -or
            ($response.ContentLength -ge 0 -and $response.ContentLength -ne $Length)) {
            throw 'Unexpected Colvia download response.'
        }
        $source = $response.GetResponseStream()
        $buffer = [byte[]]::new(65536)
        $received = [long]0
        while ($true) {
            $deadline = STARTUP + $received / MINIMUM_RATE
            if ($watch.Elapsed.TotalSeconds -ge $deadline) { throw 'The Colvia download is progressing too slowly.' }
            $count = $source.Read($buffer, 0, $buffer.Length)
            if ($watch.Elapsed.TotalSeconds -ge $deadline) { throw 'The Colvia download is progressing too slowly.' }
            if ($count -eq 0) { break }
            $received += $count
            if ($received -gt $Length) { throw 'The Colvia download exceeded its expected size.' }
            $Output.Write($buffer, 0, $count)
        }
        if ($received -ne $Length) { throw 'The Colvia download was incomplete.' }
    } finally {
        try { if ($null -ne $response) { $response.Dispose() } } finally { $request.Abort() }
    }
}
""".replace('STARTUP', str(BUNDLE_STARTUP_SECONDS)).replace('MINIMUM_RATE', str(BUNDLE_MIN_BYTES_PER_SECOND))


def render_windows_preflight(bundle):
    """The read-only checks shared by Windows bootstrap and native qualification."""
    machine = {'arm64': '0xAA64', 'x64': '0x8664'}[bundle.architecture]
    required = bundle.length + bundle.expanded_length + STAGING_ALLOWANCE
    return _windows_parent_check(machine) + f"Assert-ColviaFreeSpace $native $parent {required} 'download-and-expand'\n"


def _windows_parent_check(machine):
    return _WINDOWS_PREFLIGHT + f"""$ErrorActionPreference = 'Stop'
try {{ $native = New-ColviaPreflightNative }} catch {{ throw 'bootstrap-native-preflight-unavailable. Open Windows PowerShell from Start and run the same Colvia installation command there.' }}
Assert-ColviaNativeArchitecture $native {machine}
$parent = Get-ColviaInstallParent $native
"""


_MAC_EXISTING = r"""# Ordinary updates use the verified installed manager when it supports the target layout.
colvia_recovery='Existing Colvia installation cannot be verified. Keep its files and use the explicit Colvia installation recovery procedure.'
colvia_refuse_existing() { printf '%s\n' "$colvia_recovery" >&2; exit 2; }
colvia_private_directory() {
    [ -d "$1" ] && [ ! -L "$1" ] &&
        [ "$(/usr/bin/stat -f '%u' "$1")" = "$colvia_uid" ] &&
        case "$(/usr/bin/stat -f '%OLp' "$1")" in *00) true;; *) false;; esac
}
colvia_private_file() {
    [ -f "$1" ] && [ ! -L "$1" ] &&
        [ "$(/usr/bin/stat -f '%u:%l' "$1")" = "$colvia_uid:1" ] &&
        case "$(/usr/bin/stat -f '%OLp' "$1")" in
            *[0145][0145]) true;; *) false;;
        esac
}
if [ "$command" = bootstrap-install-or-update ] ||
   { [ "$command" = bootstrap-update-after-recovery ] && [ "$#" -eq 2 ]; }; then
    root="$parent/Colvia"
    # Search/read permission and a resolved parent are required even to decide
    # absence. A dangling link, unreadable location or partial home is not new.
    [ -r "$parent" ] && [ -x "$parent" ] &&
        [ "$(CDPATH= cd -P -- "$parent" && pwd -P)" = "$parent" ] || colvia_refuse_existing
    if [ -e "$root" ] || [ -L "$root" ]; then
        colvia_uid=$(/usr/bin/id -u)
        if [ -e "$root/uninstall.json" ] || [ -L "$root/uninstall.json" ]; then
            [ "$command" = bootstrap-install-or-update ] || colvia_refuse_existing
            colvia_private_directory "$root" && colvia_private_file "$root/uninstall.json" || colvia_refuse_existing
        else
        launcher="$root/bin/colvia-manage"
        identity="$root/entry.json"
        colvia_private_directory "$root" && colvia_private_directory "$root/bin" &&
            colvia_private_file "$launcher" && [ -x "$launcher" ] &&
            colvia_private_file "$identity" || colvia_refuse_existing
        [ "$(/usr/bin/stat -f '%z' "$identity")" -le 16384 ] &&
        [ "$(/usr/bin/stat -f '%z' "$launcher")" -le 67108864 ] || colvia_refuse_existing
        [ "$(/usr/bin/plutil -extract version raw -expect integer "$identity" 2>/dev/null)" = 1 ] &&
            [ "$(/usr/bin/plutil -extract os raw -expect string "$identity" 2>/dev/null)" = macos ] &&
            [ "$(/usr/bin/plutil -extract architecture raw -expect string "$identity" 2>/dev/null)" = arm64 ] || colvia_refuse_existing
        expected=$(/usr/bin/plutil -extract sha256 raw -expect string "$identity" 2>/dev/null) || colvia_refuse_existing
        case "$expected" in *[!0-9a-f]*) colvia_refuse_existing;; esac
        [ "${#expected}" -eq 64 ] || colvia_refuse_existing
        actual=$(/usr/bin/shasum -a 256 "$launcher") || colvia_refuse_existing
        [ "${actual%% *}" = "$expected" ] || colvia_refuse_existing
        installed=$("$launcher" --json status) || colvia_refuse_existing
        release=$(printf '%s' "$installed" | /usr/bin/plutil -extract release raw -expect string -) || colvia_refuse_existing
        if [ "$command" = bootstrap-update-after-recovery ]; then
            case "$release" in 0.7.0|0.7.1) :;; *) colvia_refuse_existing;; esac
        elif [ "$release" = 0.6.4 ]; then
            command=bootstrap-mac-legacy-update
        elif "$launcher" update; then
            exit 0
        else
            status=$?
            printf '%s\n' 'Colvia update stopped. Review the message above and use explicit recovery if requested.' >&2
            exit "$status"
        fi
        fi
    elif [ "$command" = bootstrap-update-after-recovery ]; then
        colvia_refuse_existing
    fi
fi
"""


def offer_macos_agent_skills(root):
    """Offer the optional guide after first installation, before removing the preparation directory."""
    import os
    import subprocess
    import sys

    from ..agent_skills import first_connection_intro
    from ..ui_language import ui_text
    from .installation import ManagerHome
    from .native_entry import NativeEntryUpdate

    if (sys.stdout.isatty() and sys.stderr.isatty()
            and not os.environ.get('CI') and not os.environ.get('NONINTERACTIVE')):
        try:
            # The installer script may be coming from a pipe. The choice
            # belongs to the foreground terminal.
            with open('/dev/tty', 'rb') as terminal:
                if os.tcgetpgrp(terminal.fileno()) == os.getpgrp():
                    home = ManagerHome(root, os_name='macos', architecture='arm64')
                    launcher = home.root/'bin'/'colvia-manage'
                    home.files.private_directory(launcher.parent)
                    selected = home.slots.selection()[1]['selected']
                    native = NativeEntryUpdate(home, selected, 'agent-skills-offer')
                    expected = native.candidate()
                    require(expected is not None
                            and home.files.read(home.root/'entry.json') == native.description(expected)
                            and home.files.read(launcher, len(expected)) == expected and os.access(launcher, os.X_OK),
                            'native-entry-changed')
                    if subprocess.run([str(launcher), 'agent-skills', 'offer'], stdin=terminal).returncode == 0:
                        return
        except (OSError, ValueError, KeyError, KeyboardInterrupt):
            # The installation is already complete. The user may choose again later.
            pass
    print(*first_connection_intro(), sep='\n')
    print(ui_text('Colvia 설치는 완료됐습니다. 첫 연결 안내 없이도 직접 연결할 수 있습니다.',
                  'Colvia is installed. You can connect directly without adding the connection guide.'))
    print('    ~/.agents/skills/colvia-connect/SKILL.md')
    print('    ~/.claude/skills/colvia-connect/SKILL.md')
    print(ui_text('나중에 선택하려면 다음 명령을 실행하세요.', 'Run this command to choose later.'))
    print('    "$HOME/Library/Application Support/Colvia/bin/colvia-manage" agent-skills offer')


_WINDOWS_EXISTING = r"""# The bootstrap may discover an installed entry, but must never repair it.
function Get-ColviaExistingHome([string]$Root) {
    # Confirm absence by enumerating the already checked parent. Access or
    # enumeration failures must not be converted into permission to install.
    $entries = @([IO.Directory]::EnumerateFileSystemEntries([IO.Path]::GetDirectoryName($Root), 'Colvia'))
    if ($entries.Count -eq 0) { return $null }
    if ($entries.Count -ne 1) { throw 'Ambiguous Colvia installation path.' }
    Get-Item -LiteralPath $entries[0] -Force -ErrorAction Stop
}
function Assert-ColviaPrivateEntry($Item, [bool]$Directory, [bool]$InheritedDirectory = $false) {
    if ($Item.PSIsContainer -ne $Directory -or
        ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Invalid installed path.' }
    # Use the .NET ACL API through Get-Acl, rather than matching localized user names.
    $acl = Get-Acl -LiteralPath $Item.FullName
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid -or
        ($Directory -and -not $InheritedDirectory -and -not $acl.AreAccessRulesProtected)) { throw 'Installed path is not private.' }
    $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
    if ($rules.Count -eq 0 -or $rules.Count -gt 32) { throw 'Installed permissions are unavailable.' }
    $allowed = 0
    foreach ($rule in $rules) {
        if ($rule.IdentityReference.Value -ne $sid -or
            $rule.AccessControlType -ne [Security.AccessControl.AccessControlType]::Allow -or
            ($rule.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly)) {
            throw 'Installed path is not private.'
        }
        $allowed = $allowed -bor [int]$rule.FileSystemRights
    }
    if (($allowed -band 0x1f01ff) -ne 0x1f01ff) { throw 'Installed owner access is incomplete.' }
}
function Get-ColviaInstalledCommand($HomeItem, [Type]$Native, [string]$Architecture, [switch]$OfferAgentSkills) {
    Assert-ColviaPrivateEntry $HomeItem $true
    $root = $HomeItem.FullName
    $bin = Get-Item -LiteralPath (Join-Path $root 'bin') -Force
    Assert-ColviaPrivateEntry $bin $true
    $entry = Get-Item -LiteralPath (Join-Path $root 'entry.json') -Force
    $launcher = Get-Item -LiteralPath (Join-Path $bin.FullName 'colvia-manage.exe') -Force
    Assert-ColviaPrivateEntry $entry $false
    Assert-ColviaPrivateEntry $launcher $false
    if ($entry.Length -gt 16384) { throw 'Installed entry record is too large.' }

    # Hold exact, single-link bytes while checking the installed verifier and
    # using its read-only inspection. Release them before the updater runs so
    # Windows can replace its native launcher during an authorized update.
    $recordFile = $null
    $launcherFile = $null
    try {
        $recordFile = Open-ColviaInstalledFile $Native $entry.FullName
        $launcherFile = Open-ColviaInstalledFile $Native $launcher.FullName
        if ($recordFile.Length -gt 16384 -or $launcherFile.Length -gt 64MB) {
            throw 'Installed entry exceeds its size limit.'
        }
        $reader = [IO.StreamReader]::new($recordFile, [Text.UTF8Encoding]::new($false, $true))
        try { $identity = ConvertFrom-Json -InputObject $reader.ReadToEnd() } finally { $reader.Dispose() }
        if (($identity.version -isnot [int] -and $identity.version -isnot [long]) -or
            $identity.version -ne 1 -or $identity.os -cne 'windows' -or
            $identity.architecture -cne $Architecture -or $identity.sha256 -cnotmatch '^[0-9a-f]{64}$') {
            throw 'Invalid installed entry record.'
        }
        $hasher = [Security.Cryptography.SHA256]::Create()
        try { $digest = [BitConverter]::ToString($hasher.ComputeHash($launcherFile)).Replace('-', '').ToLowerInvariant() }
        finally { $hasher.Dispose() }
        if ($digest -cne $identity.sha256) { throw 'Installed launcher hash changed.' }

        $info = [Diagnostics.ProcessStartInfo]::new($launcher.FullName, '--inspect-only')
        $info.UseShellExecute = $false
        $info.RedirectStandardOutput = $true
        $info.StandardOutputEncoding = [Text.UTF8Encoding]::new($false, $true)
        $process = [Diagnostics.Process]::Start($info)
        try {
            $pending = $process.StandardOutput.ReadToEndAsync()
            if (-not $process.WaitForExit(120000)) { $process.Kill(); throw 'Installed runtime verification timed out.' }
            if ($process.ExitCode -ne 0 -or -not $pending.Wait(5000)) { throw 'Installed runtime verification failed.' }
            $inspection = ConvertFrom-Json -InputObject $pending.Result
        } finally { $process.Dispose() }
        if ($OfferAgentSkills) {
            # Use the installed launcher while its verified bytes are held.
            & $launcher.FullName 'agent-skills' 'offer'
            if ($LASTEXITCODE -ne 0) { throw 'Colvia Skill selection did not finish.' }
            return
        }
    } finally {
        if ($null -ne $launcherFile) { $launcherFile.Dispose() }
        if ($null -ne $recordFile) { $recordFile.Dispose() }
    }
    $command = $inspection.command
    if ($inspection.source_inspection_only -isnot [bool] -or -not $inspection.source_inspection_only -or
        $command -isnot [Array] -or $command.Count -ne 10 -or
        $command[1] -cne '-I' -or $command[2] -cne '-B' -or $command[4] -cne '--management-root' -or
        $command[5] -ne $root -or $command[6] -cne '--runtime-slot' -or
        $command[7] -isnot [string] -or $command[7] -cnotmatch '\A[A-Za-z0-9][A-Za-z0-9._-]{0,159}\z' -or
        $command[8] -cne '--runtime-manifest-sha256' -or $command[9] -isnot [string] -or
        $command[9] -cnotmatch '\A[0-9a-f]{64}\z') {
        throw 'Invalid installed runtime selection.'
    }
    $slot = Join-Path $root ('runtime\slots\' + $command[7])
    foreach ($path in @($command[0], $command[3])) {
        if (-not ($path -is [string]) -or
            -not $path.StartsWith($slot + '\', [StringComparison]::OrdinalIgnoreCase) -or
            $path -ne [IO.Path]::GetFullPath($path)) { throw 'Invalid installed runtime path.' }
    }
    return $command
}
function Assert-ColviaRegistrationFolder([Type]$Native, [string]$Root) {
    # A legacy manager can select the update before noticing an orphaned registration.
    # Only ERROR_FILE_NOT_FOUND proves absence in the 64-bit view of HKEY_CURRENT_USER.
    $path = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\Colvia.Colvia'
    $key = [IntPtr]::Zero
    try {
        $hkcu = [IntPtr](-2147483647)
        $read64 = 0x20019 -bor 0x100  # KEY_READ | KEY_WOW64_64KEY
        $status = $Native::RegOpenKeyExW($hkcu, $path, 0, $read64, [ref]$key)
        if ($status -eq 2 -and $key -eq [IntPtr]::Zero) { return }
        if ($status -ne 0 -or $key -eq [IntPtr]::Zero) { throw 'Could not read the Colvia app registration.' }
        $folder = Get-Item -LiteralPath (Join-Path $Root 'winget') -Force -ErrorAction Stop
        Assert-ColviaPrivateEntry $folder $true
    } catch {
        throw 'Update stopped. Check the Colvia app registration and its winget folder. / 업데이트를 중단했습니다. Colvia 앱 등록과 설치 위치의 winget 폴더를 확인하세요.'
    } finally {
        if ($key -ne [IntPtr]::Zero -and $Native::RegCloseKey($key) -ne 0) { throw 'Could not close the Colvia registration key.' }
    }
}
function Read-ColviaUpdateProof($Lines, [string]$operation, $current) {
    # ConvertFrom-Json may unwrap a single-item array. Check the outer shape
    # before parsing, and require scalar fields before comparing their values.
    $text = ($Lines -join [Environment]::NewLine).Trim()
    if (-not $text.StartsWith('{')) { throw 'Invalid update status.' }
    $proof = ConvertFrom-Json -InputObject $text -ErrorAction Stop
    if ($proof.operation -isnot [string] -or $proof.operation -cnotmatch '\Aupdate-[0-9a-f]{32}\z' -or
        $proof.operation -cne $operation -or $proof.state -isnot [string] -or
        $proof.state -cnotmatch '\A(?:updated|current)\z' -or $proof.receipt -isnot [string] -or
        $proof.receipt -cnotmatch '\A[0-9a-f]{64}\z' -or $proof.selected -isnot [bool] -or
        -not $proof.selected -or $proof.target -isnot [pscustomobject] -or
        $proof.target.slot -isnot [string] -or $proof.target.slot -cnotmatch '\A[A-Za-z0-9][A-Za-z0-9._-]{0,159}\z' -or
        $proof.target.slot -cne $current[7] -or $proof.target.manifest_sha256 -isnot [string] -or
        $proof.target.manifest_sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $proof.target.manifest_sha256 -cne $current[9]) {
        throw 'Update completion does not match the verified installation.'
    }
    return $proof
}
function Write-ColviaSetupMessage([string]$Message, [switch]$ToError) {
    # Windows PowerShell 5.1 can lose Korean text on a code-page 437 console.
    # Keep redirected messages on their original streams and leave the code page alone.
    try {
        if ($Host.Name -ceq 'ConsoleHost' -and [Environment]::UserInteractive) {
            # ConsoleHost can send WriteErrorLine to stdout. Keep pipes separate.
            if ($ToError -and -not [Console]::IsErrorRedirected -and -not [Console]::IsOutputRedirected) {
                $Host.UI.WriteErrorLine($Message)
                return
            }
            if (-not $ToError -and -not [Console]::IsOutputRedirected) {
                $Host.UI.WriteLine($Message)
                return
            }
        }
    } catch { }
    if ($ToError) { [Console]::Error.WriteLine($Message) }
    else { [Console]::Out.WriteLine($Message) }
}
function Initialize-ColviaNotifications([string]$Root, [Type]$Native, [string]$Architecture, $Current) {
    $savedExit = $global:LASTEXITCODE
    try {
        if ($null -eq $Current) {
            $Current = @(Get-ColviaInstalledCommand (Get-ColviaExistingHome $Root) $Native $Architecture)
        }
        $arguments = @($Current[1..9]) + @('--json', 'notice-register', '--automatic')
        $raw = & $Current[0] @arguments
        if ($LASTEXITCODE -ne 0) { throw 'notification registration did not finish' }
        $result = ConvertFrom-Json -InputObject ($raw -join [Environment]::NewLine)
        if ($null -eq $result -or $result.state -isnot [string] -or $result.state -cnotin @('enabled','skipped') -or
            $result.changed -isnot [bool]) { throw 'notification registration unconfirmed' }
        if ($result.state -ceq 'enabled') {
            Write-ColviaSetupMessage 'Colvia notification registration confirmed. / Colvia 알림 등록을 확인했습니다.'
        }
    } catch {
        Write-ColviaSetupMessage -ToError 'Colvia is installed. Check notification setup from standard PowerShell opened from Start. / Colvia 설치는 끝났습니다. 시작 메뉴에서 일반 PowerShell을 열고 알림 등록을 확인하세요.'
        [Console]::Error.WriteLine('& (Join-Path ([Environment]::GetFolderPath(''LocalApplicationData'')) ''Colvia\bin\colvia-manage.exe'') notice-registration-status')
    } finally {
        $global:LASTEXITCODE = $savedExit
    }
}
function Show-ColviaAgentSkills([bool]$AcceptInput, [string]$Root, [Type]$Native, [string]$Architecture) {
    $command = '& (Join-Path ([Environment]::GetFolderPath(''LocalApplicationData'')) ''Colvia\bin\colvia-manage.exe'') agent-skills offer'
    $savedExit = $global:LASTEXITCODE
    try {
        $nonInteractive = @([Environment]::GetCommandLineArgs() | Where-Object {
            $_ -imatch '^[-/]non[a-z]*$' -and 'noninteractive'.StartsWith($_.Substring(1), [StringComparison]::OrdinalIgnoreCase)
        }).Count -gt 0
        if ($AcceptInput -and -not $nonInteractive -and $Host.Name -ceq 'ConsoleHost' -and
            [Environment]::UserInteractive -and -not [Console]::IsInputRedirected -and
            -not [Console]::IsOutputRedirected -and -not [Console]::IsErrorRedirected) {
            Get-ColviaInstalledCommand (Get-ColviaExistingHome $Root) $Native $Architecture -OfferAgentSkills
            return
        }
    } catch {
        Write-Output 'Colvia is ready. The optional Skill selection can be retried. / Colvia 준비는 끝났습니다. 선택 사항인 Skill 설정은 다시 실행할 수 있습니다.'
    } finally {
        $global:LASTEXITCODE = $savedExit
    }
    Write-Output 'Connect from chat (recommended) / 채팅에서 바로 연결하기(권장)'
    Write-Output 'Register once and ask “Connect this folder to Colvia” in new folders without explaining the installation path each time. / 한 번 등록한 뒤 새 폴더에서 “이 폴더를 Colvia에 연결해 줘”라고 요청할 수 있습니다.'
    Write-Output 'The same Skill goes to ~/.agents/skills and ~/.claude/skills. Each connection still needs a preview and approval. / Codex와 Claude Code에 같은 Skill을 추가하며 매번 연결 미리보기와 승인을 거칩니다.'
    Write-Output 'Colvia is installed. You can also connect directly. / Colvia 설치는 완료됐으며 직접 연결도 가능합니다.'
    Write-Output 'Choose later in PowerShell. / 나중에 PowerShell에서 선택하세요.'
    Write-Output $command
}
function Open-ColviaInstalledFile([Type]$Native, [string]$Path) {
    $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    try {
        # BY_HANDLE_FILE_INFORMATION is 13 DWORDs; number of links is DWORD 10.
        $buffer = [Runtime.InteropServices.Marshal]::AllocHGlobal(52)
        try {
            if (-not $Native::GetFileInformationByHandle($stream.SafeFileHandle.DangerousGetHandle(), $buffer) -or
                ([Runtime.InteropServices.Marshal]::ReadInt32($buffer, 0) -band 0x410) -or
                [Runtime.InteropServices.Marshal]::ReadInt32($buffer, 40) -ne 1) {
                throw 'Installed entry must be a regular single-link file.'
            }
        } finally { [Runtime.InteropServices.Marshal]::FreeHGlobal($buffer) }
        return $stream
    } catch { $stream.Dispose(); throw }
}
"""


def _mac_local_removal(source):
    if source is None:
        return ''
    delimiter = 'COLVIA_VERIFIED_LOCAL_REMOVAL'
    require(delimiter not in source.splitlines(), 'bootstrap-local-removal-invalid')
    return """case "${1-}" in
  --online-removal-recovery)
    shift
    case "${1-}" in
      --uninstall-preview|--uninstall|--resume-uninstall|--purge-preview|--purge|--resume-purge) ;;
      *) printf '%s\n' 'Choose an explicit online removal recovery action. / 온라인 제거 복구 동작을 지정하세요.' >&2; exit 2;;
    esac;;
  --uninstall-preview|--uninstall|--resume-uninstall|--purge-preview|--purge|--resume-purge)
    exec /usr/bin/perl - "$@" <<'COLVIA_VERIFIED_LOCAL_REMOVAL'
""" + source + ("" if source.endswith(chr(10)) else chr(10)) + """COLVIA_VERIFIED_LOCAL_REMOVAL
    ;;
esac
"""


def _windows_local_removal(bundle):
    if bundle.local_removal is None:
        return '', ''
    from .windows_local_removal import render_windows_local_removal

    parameters = ", [string]$LocalRemovalProof = '', [string]$LocalRemovalProofSha256 = '', [switch]$OnlineRemovalRecovery"
    return parameters, render_windows_local_removal(bundle.architecture)


def render(bundle,url):
    require(type(bundle) is BootstrapBundle,'verified-bootstrap-bundle-required')
    parsed=urlsplit(url)
    require(parsed.scheme=='https' and parsed.hostname and parsed.netloc==parsed.hostname and not parsed.query and not parsed.fragment and
            re.fullmatch(r'/[A-Za-z0-9._/%-]+',parsed.path),'bootstrap-https-asset-required')
    for entry in (bundle.python,bundle.manager):
        require(_portable(entry)==entry and re.fullmatch(r'[A-Za-z0-9._/-]+',entry),'bootstrap-entry-spelling')
    if bundle.os_name=='macos':
        time_limit = BUNDLE_STARTUP_SECONDS + (bundle.length + BUNDLE_MIN_BYTES_PER_SECOND - 1) // BUNDLE_MIN_BYTES_PER_SECOND
        # Older system curl needs a file limit even when the server omits Content-Length.
        file_blocks = (bundle.length + 1023) // 1024  # system sh uses KiB on macOS
        return f'''#!/bin/sh
set -eu
umask 077
for argument do
    if [ "$argument" = --update-after-recovery ] && [ "$1" != "$argument" ]; then exit 2; fi
done
{_mac_local_removal(bundle.local_removal)}command=bootstrap-install-or-update
if [ "$#" -eq 1 ] && [ "$1" = --install-status ]; then
    command=bootstrap-install-status; set --
elif [ "$#" -eq 1 ] && [ "$1" = --resume-reinstall ]; then
    command=bootstrap-reinstall-resume; set --
elif [ "$#" -ne 0 ]; then
    action=$1
    [ "$#" -ge 2 ] || {{ echo 'An explicit recovery operation is required.' >&2; exit 2; }}
    operation=$2
    case "$operation" in ''|*[!A-Za-z0-9._-]*|[!A-Za-z0-9]*) echo 'Invalid installation operation.' >&2; exit 2;; esac
    [ "${{#operation}}" -le 160 ] || exit 2
    case "$action" in
      --update-after-recovery)
        # A partial activation can leave the installed launcher unavailable.
        # Both forms must use this pinned bridge, never the operation archive.
        {'true' if bundle.recovery_bridge else 'false'} || exit 2
        case "$2" in *.*.*) :;; *) exit 2;; esac
        rest=${{2#*.}}
        for part in "${{2%%.*}}" "${{rest%%.*}}" "${{rest#*.}}"; do
            case "$part" in ''|*[!0123456789]*|0?*) exit 2;; esac
            [ "${{#part}}" -le 9 ] || exit 2
        done
        case "$2" in 0.[0123456].*|0.7.[012]) exit 2;; esac
        command=bootstrap-update-after-recovery
        if [ "$#" -eq 2 ]; then
            set -- --release "$2"
        elif [ "$#" -eq 4 ]; then
            case "$3" in update-*) :;; *) exit 2;; esac
            case "${{3#update-}}$4" in *[!0123456789abcdef]*) exit 2;; esac
            [ "${{#3}}" -eq 39 ] && [ "${{#4}}" -eq 64 ] || exit 2
            set -- --release "$2" --operation "$3" --receipt "$4"
        else exit 2; fi;;
      --purge-preview|--purge|--resume-purge)
        case "$operation" in *[!a-z0-9-]*|[!a-z0-9]*) exit 2;; esac
        [ "${{#operation}}" -le 64 ] || exit 2
        shift 2
        case "$action" in
          --purge-preview) command=bootstrap-purge-preview;;
          --purge) command=bootstrap-purge;;
          --resume-purge) command=bootstrap-purge-resume;;
        esac
        if [ "$action" = --purge-preview ]; then
            if [ "$#" -eq 0 ]; then set -- --operation "$operation"
            elif [ "$#" -eq 1 ] && [ "$1" = --exclude-unavailable ]; then set -- --operation "$operation" --exclude-unavailable
            else exit 2; fi
        else
            if [ "$#" -eq 1 ]; then set -- --operation "$operation" --receipt "$1"
            elif [ "$#" -eq 2 ] && [ "$action" = --purge ] && [ "$2" = --exclude-unavailable ]; then set -- --operation "$operation" --receipt "$1" --exclude-unavailable
            else exit 2; fi
        fi;;
      --uninstall-preview)
        [ "$#" -eq 2 ] || exit 2
        command=bootstrap-uninstall-preview; set -- --operation "$operation";;
      --uninstall|--resume-uninstall|--restore-uninstall)
        [ "$#" -eq 3 ] || exit 2
        case "$action" in --uninstall) command=bootstrap-uninstall;; --resume-uninstall) command=bootstrap-uninstall-resume;; *) command=bootstrap-uninstall-restore;; esac
        set -- --operation "$operation" --receipt "$3";;
      --resume-install|--repair-runtime|--resume-repair|--retry-install)
        [ "$#" -eq 2 ] || {{ [ "$action" = --resume-install ] && [ "$#" -eq 3 ]; }} || exit 2
        case "$action" in --resume-install) command=bootstrap-resume-install;; --resume-repair) command=bootstrap-resume-repair;; --retry-install) command=bootstrap-retry-install;; *) command=bootstrap-repair-runtime;; esac
        if [ "$#" -eq 3 ]; then set -- --operation "$operation" --renewal "$3"; else set -- --operation "$operation"; fi;;
      --quarantine-preview)
        [ "$#" -eq 2 ] || exit 2
        command=bootstrap-quarantine-preview; set -- --operation "$operation";;
      --replace-install)
        [ "$#" -eq 3 ] || exit 2
        command=bootstrap-replace-install; set -- --operation "$operation" --receipt "$3";;
      --resume-legacy-update)
        [ "$#" -eq 3 ] || exit 2
        case "$3" in ''|*[!0-9a-f]*) echo 'Invalid update receipt.' >&2; exit 2;; esac
        [ "${{#3}}" -eq 64 ] || {{ echo 'Invalid update receipt.' >&2; exit 2; }}
        command=bootstrap-mac-legacy-update; set -- --operation "$operation" --receipt "$3";;
      --refresh-install)
        [ "$#" -eq 4 ] || exit 2
        command=bootstrap-refresh-install; set -- --operation "$operation" --receipt "$3" --renewal "$4";;
      --rollback-preview)
        [ "$#" -eq 3 ] || exit 2
        command=bootstrap-rollback-preview; set -- --operation "$operation" --receipt "$3";;
      --rollback-update)
        [ "$#" -eq 4 ] || exit 2
        command=bootstrap-rollback; set -- --operation "$operation" --receipt "$3" --rollback-receipt "$4";;
      *) echo 'Unknown recovery action.' >&2; exit 2;;
    esac
fi
[ "$(/usr/bin/uname -s)" = Darwin ] && [ "$(/usr/bin/uname -m)" = arm64 ] || {{ echo 'This installer requires macOS Apple Silicon.' >&2; exit 2; }}
[ -n "${{HOME:-}}" ] && [ "${{HOME#/}}" != "$HOME" ] || {{ echo 'A local user home is required.' >&2; exit 2; }}
parent="$HOME/Library/Application Support"
[ -d "$parent" ] && [ ! -L "$parent" ] || {{ echo 'The user application-data folder is unavailable.' >&2; exit 2; }}
{_MAC_EXISTING}stage="$parent/Colvia-bootstrap-{bundle.sha256[:16]}-$$"
/bin/mkdir -m 700 "$stage"
stage_identity=$(/usr/bin/stat -f "%d:%i" "$stage")
echo "Preparing Colvia. Recovery files: $stage"
bundle_path="$stage/bundle.zip"
(set -C; : > "$bundle_path")
bundle_identity=$(/usr/bin/stat -f '%d:%i' "$bundle_path")
discard_download() {{
    [ ! -L "$stage" ] && [ "$(/usr/bin/stat -f '%d:%i' "$stage" 2>/dev/null)" = "$stage_identity" ] || return 0
    [ ! -L "$bundle_path" ] && [ "$(/usr/bin/stat -f '%d:%i' "$bundle_path" 2>/dev/null)" = "$bundle_identity" ] || return 0
    /bin/rm -f "$bundle_path" && /bin/rmdir "$stage" 2>/dev/null || :
}}
trap 'discard_download' 0
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
resume_archive=''
if [ "${{action:-}}" = --resume-legacy-update ]; then
    update_root="$parent/Colvia"
    update_area="$update_root/operations/$operation"
    prepared="$update_area/release.zip"
    if [ -e "$prepared" ] || [ -L "$prepared" ]; then
        colvia_uid=$(/usr/bin/id -u)
        colvia_private_directory "$update_root" && colvia_private_directory "$update_root/operations" &&
        colvia_private_directory "$update_area" && colvia_private_file "$prepared" ||
            {{ echo 'Could not verify the prepared update files. Keep the current installation and check update status.' >&2; exit 2; }}
        resume_archive="$prepared"
    fi
fi
if [ -n "$resume_archive" ]; then
    [ "$(/usr/bin/stat -f '%z' "$resume_archive")" = '{bundle.length}' ] ||
        {{ echo 'Prepared update does not match this installer. Use the same installer version that started the update.' >&2; exit 3; }}
    (ulimit -f {file_blocks} && /bin/cp -c -P "$resume_archive" "$bundle_path") ||
        {{ echo 'Could not copy the prepared update. Check free space and retry with the same installer.' >&2; exit 3; }}
    colvia_private_file "$bundle_path" ||
        {{ echo 'Could not verify the private update copy.' >&2; exit 3; }}
    bundle_identity=$(/usr/bin/stat -f '%d:%i' "$bundle_path")
else
http_status=$( (
    ulimit -f {file_blocks} || exit 23
    /usr/bin/curl --disable --proto '=https' --tlsv1.2 --fail --silent --show-error \\
        --connect-timeout 10 --speed-limit {BUNDLE_MIN_BYTES_PER_SECOND} --speed-time 15 \\
        --max-time {time_limit} --max-redirs 0 --max-filesize {bundle.length} \\
        --write-out '%{{http_code}}' --output "$bundle_path" '{url}'
) ) || {{
    status=$?
    if [ "$status" -eq 23 ]; then
        echo 'Could not save the Colvia download. Installation changes: none. Check free space and write access before retrying.' >&2
    else
        echo 'Could not download the Colvia package. Installation changes: none. Check the connection before retrying.' >&2
    fi
    exit "$status"
}}
[ "$http_status" = 200 ] || {{ echo 'Unexpected Colvia download response.' >&2; exit 3; }}
fi
[ "$(/usr/bin/wc -c < "$bundle_path" | /usr/bin/tr -d ' ')" = '{bundle.length}' ] || {{ echo 'The Colvia download was incomplete. Installation changes: none. Retry from the official installation page.' >&2; exit 3; }}
actual=$(/usr/bin/shasum -a 256 "$bundle_path")
[ "${{actual%% *}}" = '{bundle.sha256}' ] || {{
    if [ -n "$resume_archive" ]; then
        echo 'The prepared update did not match this installer. Keep its files and use the matching official installer.' >&2
    else
        echo 'The Colvia download failed verification. Installation changes: none. Check the official installation link before retrying.' >&2
    fi
    exit 3
}}
trap - 0 HUP INT TERM
# The build-time verifier admitted only this exact normalized regular-file ZIP.
/bin/mkdir -m 700 "$stage/runtime"
/usr/bin/ditto -x -k "$stage/bundle.zip" "$stage/runtime"
/bin/chmod 700 "$stage/runtime/{bundle.python}"
case "$command" in
  bootstrap-purge*|bootstrap-uninstall*)
    "$stage/runtime/{bundle.python}" -I -B "$stage/runtime/{bundle.manager}" "$command" --management-root "$parent/Colvia" --bootstrap-stage "$stage/runtime" --bootstrap-manifest-sha256 '{bundle.manifest_sha256}' "$@" || exit $?
    "$stage/runtime/{bundle.python}" -I -B -c 'import sys;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/"runtime/lib"));from colvia.updates.purge_stage import clean_macos;clean_macos(*sys.argv[1:])' "$stage" '{bundle.sha256}' "$stage_identity" || {{ echo "Account operation succeeded; verify the remaining preparation directory: $stage" >&2; exit 4; }}
    exit 0;;
  bootstrap-install-or-update|bootstrap-resume-install|bootstrap-retry-install|bootstrap-mac-legacy-update|bootstrap-update-after-recovery)
    set -- "$@" --cleanup-preparation '{bundle.sha256}' "$stage_identity";;
esac
if [ "$command" = bootstrap-install-or-update ] && [ ! -e "$parent/Colvia" ] && [ ! -L "$parent/Colvia" ]; then
    set -- "$@" --offer-agent-skills
fi
exec "$stage/runtime/{bundle.python}" -I -B "$stage/runtime/{bundle.manager}" "$command" --management-root "$parent/Colvia" --bootstrap-stage "$stage/runtime" --bootstrap-manifest-sha256 '{bundle.manifest_sha256}' "$@"
'''
    require(bundle.os_name=='windows','bootstrap-platform-unavailable')
    machine = {'arm64': '0xAA64', 'x64': '0x8664'}[bundle.architecture]
    local_parameters, local_dispatch = _windows_local_removal(bundle)
    return f'''\ufeff#requires -Version 5.1
param([string]$ResumeInstall = '', [string]$RepairRuntime = '', [string]$ResumeRepair = '', [string]$RetryInstall = '', [string]$RefreshInstall = '', [string]$RollbackPreview = '', [string]$RollbackUpdate = '', [string]$Receipt = '', [string]$Renewal = '', [string]$RollbackReceipt = '', [string]$QuarantinePreview = '', [string]$ReplaceInstall = '', [switch]$InstallStatus, [string]$UninstallPreview = '', [string]$Uninstall = '', [string]$ResumeUninstall = '', [string]$RestoreUninstall = '', [switch]$ResumeReinstall, [string]$PurgePreview = '', [string]$Purge = '', [string]$ResumePurge = '', [switch]$ExcludeUnavailable, [switch]$NoAgentSkillsPrompt{local_parameters}, [string]$UpdateAfterRecovery = '', [string]$ResumeUpdate = '')
$managerArgs = @('bootstrap-install-or-update')
$afterRecovery = $PSBoundParameters.ContainsKey('UpdateAfterRecovery') -or $PSBoundParameters.ContainsKey('ResumeUpdate')
if ($afterRecovery) {{
    if ({'$false' if bundle.recovery_bridge else '$true'} -or $args.Count -ne 0 -or
        @($PSBoundParameters.Keys | Where-Object {{ $_ -notin @('UpdateAfterRecovery','ResumeUpdate','Receipt') }}).Count -or
        $UpdateAfterRecovery -cnotmatch '\\A(?:0|[1-9][0-9]{{0,8}})(?:[.](?:0|[1-9][0-9]{{0,8}})){{2}}\\z' -or
        [version]$UpdateAfterRecovery -le [version]'0.7.2') {{ throw 'Invalid update after recovery.' }}
    $managerArgs = @('bootstrap-update-after-recovery', '--release', $UpdateAfterRecovery)
    if ($PSBoundParameters.ContainsKey('ResumeUpdate') -or $PSBoundParameters.ContainsKey('Receipt')) {{
        if ($ResumeUpdate -cnotmatch '\\Aupdate-[0-9a-f]{{32}}\\z' -or $Receipt -cnotmatch '\\A[0-9a-f]{{64}}\\z') {{
            throw 'Invalid update operation or receipt.'
        }}
        $managerArgs += @('--operation', $ResumeUpdate, '--receipt', $Receipt)
    }}
}}
if ($InstallStatus) {{
    if (@(@($ResumeInstall, $RepairRuntime, $ResumeRepair, $RetryInstall, $RefreshInstall, $RollbackPreview, $RollbackUpdate, $QuarantinePreview, $ReplaceInstall) | Where-Object {{ $_ -ne '' }}).Count -gt 0) {{ throw 'Choose one recovery action.' }}
    $managerArgs = @('bootstrap-install-status')
}}
$maintenance = @($PurgePreview, $Purge, $ResumePurge, $UninstallPreview, $Uninstall, $ResumeUninstall, $RestoreUninstall) | Where-Object {{ $_ -ne '' }}
$maintenanceCount = @($maintenance).Count + [int][bool]$ResumeReinstall
$otherCount = @(@($ResumeInstall, $RepairRuntime, $ResumeRepair, $RetryInstall, $RefreshInstall, $RollbackPreview, $RollbackUpdate, $QuarantinePreview, $ReplaceInstall) | Where-Object {{ $_ -ne '' }}).Count + [int][bool]$InstallStatus
if ($maintenanceCount -gt 1 -or ($maintenanceCount -gt 0 -and $otherCount -gt 0)) {{ throw 'Choose one maintenance action.' }}
foreach ($name in $maintenance) {{
    if ($name -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{{0,109}}$') {{ throw 'Invalid installation operation.' }}
}}
foreach ($id in @($PurgePreview,$Purge,$ResumePurge)) {{
    if ($id -ne '' -and $id -cnotmatch '^[a-z0-9][a-z0-9-]{{0,63}}$') {{ throw 'Invalid complete removal operation.' }}
}}
if ($PurgePreview -ne '') {{ $managerArgs = @('bootstrap-purge-preview', '--operation', $PurgePreview) }}
if ($Purge -ne '' -or $ResumePurge -ne '') {{
    if ($Receipt -notmatch '^[0-9a-f]{{64}}$') {{ throw 'A complete removal preview receipt is required.' }}
    if ($Purge -ne '') {{ $managerArgs = @('bootstrap-purge', '--operation', $Purge, '--receipt', $Receipt) }}
    else {{ $managerArgs = @('bootstrap-purge-resume', '--operation', $ResumePurge, '--receipt', $Receipt) }}
}}
if ($ExcludeUnavailable) {{
    if ($PurgePreview -eq '' -and $Purge -eq '') {{ throw 'Choose which folders to exclude during preview.' }}
    $managerArgs += '--exclude-unavailable'
}}
if ($UninstallPreview -ne '') {{ $managerArgs = @('bootstrap-uninstall-preview', '--operation', $UninstallPreview) }}
if ($Uninstall -ne '' -or $ResumeUninstall -ne '') {{
    if ($Receipt -eq '') {{ throw 'The uninstall preview receipt is required.' }}
    if ($Uninstall -ne '') {{ $managerArgs = @('bootstrap-uninstall', '--operation', $Uninstall, '--receipt', $Receipt) }}
    else {{ $managerArgs = @('bootstrap-uninstall-resume', '--operation', $ResumeUninstall, '--receipt', $Receipt) }}
}}
if ($RestoreUninstall -ne '') {{
    if ($Receipt -eq '') {{ throw 'The uninstall preview receipt is required.' }}
    $managerArgs = @('bootstrap-uninstall-restore', '--operation', $RestoreUninstall, '--receipt', $Receipt)
}}
if ($ResumeReinstall) {{ $managerArgs = @('bootstrap-reinstall-resume') }}
if (@(@($ResumeInstall, $RepairRuntime, $ResumeRepair, $RetryInstall, $RefreshInstall, $RollbackPreview, $RollbackUpdate, $QuarantinePreview, $ReplaceInstall) | Where-Object {{ $_ -ne '' }}).Count -gt 1) {{ throw 'Choose one explicit recovery action.' }}
if ($RepairRuntime -ne '') {{
    if ($RepairRuntime -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{{0,159}}$') {{ throw 'Invalid installation operation.' }}
    $managerArgs = @('bootstrap-repair-runtime', '--operation', $RepairRuntime)
}}
if ($ResumeInstall -ne '') {{
    if ($ResumeInstall -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{{0,159}}$') {{ throw 'Invalid installation operation.' }}
    $managerArgs = @('bootstrap-resume-install', '--operation', $ResumeInstall)
}}
if ($ResumeRepair -ne '') {{
    if ($ResumeRepair -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{{0,159}}$') {{ throw 'Invalid installation operation.' }}
    $managerArgs = @('bootstrap-resume-repair', '--operation', $ResumeRepair)
}}
foreach ($operation in @($RetryInstall, $RefreshInstall, $RollbackPreview, $RollbackUpdate, $QuarantinePreview, $ReplaceInstall)) {{
    if ($operation -ne '' -and $operation -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{{0,159}}$') {{ throw 'Invalid recovery operation.' }}
}}
if ($QuarantinePreview -ne '') {{ $managerArgs = @('bootstrap-quarantine-preview', '--operation', $QuarantinePreview) }}
if ($ReplaceInstall -ne '') {{
    if ($Receipt -eq '') {{ throw 'The quarantine preview receipt is required.' }}
    $managerArgs = @('bootstrap-replace-install', '--operation', $ReplaceInstall, '--receipt', $Receipt)
}}
if ($RetryInstall -ne '') {{ $managerArgs = @('bootstrap-retry-install', '--operation', $RetryInstall) }}
if ($ResumeInstall -ne '' -and $Renewal -ne '') {{ $managerArgs += @('--renewal', $Renewal) }}
if ($RefreshInstall -ne '') {{
    if ($Receipt -eq '' -or $Renewal -eq '') {{ throw 'The original receipt and renewal name are required.' }}
    $managerArgs = @('bootstrap-refresh-install', '--operation', $RefreshInstall, '--receipt', $Receipt, '--renewal', $Renewal)
}}
if ($RollbackPreview -ne '') {{
    if ($Receipt -eq '') {{ throw 'The original release receipt is required.' }}
    $managerArgs = @('bootstrap-rollback-preview', '--operation', $RollbackPreview, '--receipt', $Receipt)
}}
if ($RollbackUpdate -ne '') {{
    if ($Receipt -eq '' -or $RollbackReceipt -eq '') {{ throw 'The release and rollback receipts are required.' }}
    $managerArgs = @('bootstrap-rollback', '--operation', $RollbackUpdate, '--receipt', $Receipt, '--rollback-receipt', $RollbackReceipt)
}}
{_WINDOWS_DOWNLOAD}{_WINDOWS_EXISTING}{_windows_parent_check(machine)}{local_dispatch}{WINDOWS_PREPARATION}
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
$bootstrapSha = '{bundle.sha256}'
$bootstrapBytes = [int64]{bundle.length}
$bootstrapPython = '{bundle.python}'
$stage = Join-Path $parent ('Colvia-preparation-' + $bootstrapSha.Substring(0,24))
$bundlePath = Join-Path $stage 'bundle.zip'
$downloadReceipt = Join-Path $stage 'archive.id'
$ownerReceipt = Join-Path $stage 'preparation.id'
$runtime = Join-Path $stage 'runtime'
$lease = [Threading.Mutex]::new($false, ('Global\\ColviaPreparation-' + $sid.Value + '-' + $bootstrapSha))
$locked = $false
$cleanup = $false
$completed = $false
$freshInstall = $false
$archiveLease = $null
try {{
    try {{ $locked = $lease.WaitOne(0) }} catch [Threading.AbandonedMutexException] {{ $locked = $true }}
    if (-not $locked) {{ throw 'Another Colvia installation is preparing the same package. / 같은 설치 준비가 이미 진행 중입니다.' }}
if ($managerArgs[0] -ceq 'bootstrap-install-or-update' -or ($afterRecovery -and $ResumeUpdate -eq '')) {{
    $removedHome = $false
    try {{
        $homeItem = Get-ColviaExistingHome (Join-Path $parent 'Colvia')
        $freshInstall = $null -eq $homeItem
        if ($null -ne $homeItem) {{
            Assert-ColviaPrivateEntry $homeItem $true
            $marker = Get-Item -LiteralPath (Join-Path $homeItem.FullName 'uninstall.json') -Force -ErrorAction SilentlyContinue
            if ($null -ne $marker) {{
                Assert-ColviaPrivateEntry $marker $false
                $removedHome = $true
            }} else {{ $installed = @(Get-ColviaInstalledCommand $homeItem $native '{bundle.architecture}') }}
        }}
    }} catch {{
        throw ('Existing Colvia installation cannot be verified. Keep its files and use the explicit Colvia installation recovery procedure. ' + $_.Exception.Message)
    }}
    if ($afterRecovery) {{
        if ($null -eq $homeItem -or $removedHome) {{ throw 'A recovered installation is required.' }}
        $statusArgs = @($installed[1..9]) + @('--json', 'status')
        $statusOutput = & $installed[0] @statusArgs
        if ($LASTEXITCODE -ne 0) {{ throw 'Installed status command failed.' }}
        $statusText = ($statusOutput -join [Environment]::NewLine).Trim()
        $prior = ConvertFrom-Json -InputObject $statusText -ErrorAction Stop
        if (-not $statusText.StartsWith('{{') -or $prior.release -isnot [string] -or
            $prior.release -cnotmatch '\\A0[.]7[.][01]\\z') {{
            throw 'A recovered installation is required.'
        }}
    }} elseif ($null -ne $homeItem -and -not $removedHome) {{
        Assert-ColviaRegistrationFolder $native $homeItem.FullName
        if ($null -ne (Get-ColviaStageItem $stage)) {{
            try {{ Clear-ColviaPreparation $true }} catch {{ Write-ColviaPreparationWarning }}
        }}
        $installedPython = $installed[0]
        $operation = 'update-' + [Guid]::NewGuid().ToString('N')
        $installedArgs = @($installed[1..9]) + @('update', '--operation', $operation)
        Write-Output ('Colvia update / 갱신 실행 ID: ' + $operation)
        & $installedPython @installedArgs
        $status = $LASTEXITCODE
        if ($status -ne 0) {{
            [Console]::Error.WriteLine('Colvia update stopped. Review the message above and use explicit recovery if requested.')
            exit $status
        }}
        try {{
            $current = @(Get-ColviaInstalledCommand (Get-ColviaExistingHome $homeItem.FullName) $native '{bundle.architecture}')
            $confirmationArgs = @($current[1..9]) + @('--json', 'update-status', $operation)
            $proofOutput = & $current[0] @confirmationArgs
            if ($LASTEXITCODE -ne 0) {{ throw 'Update status command failed.' }}
            $proof = Read-ColviaUpdateProof $proofOutput $operation $current
        }} catch {{
            throw ('Colvia could not confirm the update result. Check update-status for the same operation before retrying. / Colvia 갱신 결과를 확인하지 못했습니다. 같은 실행의 update-status를 확인한 뒤 재시도하세요. ' + $operation)
        }}
        # A legacy manager can activate the bridge but cannot publish its new removal helper.
        if ({'$true' if bundle.recovery_bridge else '$false'} -and $proof.state -ceq 'updated' -and
            $current[9] -ceq '{bundle.manifest_sha256}' -and $installed[9] -cne $current[9]) {{
            try {{
                $finishArgs = @($current[1..9]) + @('--json', 'update-finish-registration', $operation, '--receipt', $proof.receipt)
                $finishOutput = & $current[0] @finishArgs
                if ($LASTEXITCODE -ne 0) {{ throw 'Application registration did not finish.' }}
                $finishText = ($finishOutput -join [Environment]::NewLine).Trim()
                $finish = ConvertFrom-Json -InputObject $finishText -ErrorAction Stop
                if (-not $finishText.StartsWith('{{') -or $finish.state -isnot [string] -or
                    $finish.state -cnotmatch '\\A(?:finished|skipped)\\z') {{
                    throw 'Application registration could not be verified.'
                }}
            }} catch {{
                Write-ColviaSetupMessage -ToError 'Colvia was updated. Check the existing app registration with the command below. / 업데이트가 끝났습니다. 아래 명령으로 기존 앱 등록을 마무리하세요.'
                [Console]::Error.WriteLine(('& (Join-Path ([Environment]::GetFolderPath(''LocalApplicationData'')) ''Colvia\\bin\\colvia-manage.exe'') update-finish-registration ' + $operation + ' --receipt ' + $proof.receipt))
            }}
        }}
        Initialize-ColviaNotifications $homeItem.FullName $native '{bundle.architecture}' $current
        # An installed manager can finish the update while its archive remains.
        # Only the verified current manager can clean the confirmed operation.
        if ($proof.state -ceq 'updated') {{
            try {{
                $workArchive = Join-Path $homeItem.FullName ('operations\\' + $operation + '\\release.zip')
                if (-not (Test-Path -LiteralPath $workArchive)) {{ exit 0 }}
                $cleanupArgs = @($current[1..9]) + @('update-cleanup', '--completed-archive', $operation, $proof.receipt)
                & $current[0] @cleanupArgs
                if ($LASTEXITCODE -ne 0) {{ throw 'Update archive cleanup could not run.' }}
            }} catch {{
                Write-ColviaSetupMessage -ToError 'Update complete. Check the cleanup preview from the installed manager. / 업데이트가 끝났습니다. 설치된 관리 도구에서 update-cleanup-preview를 확인하세요.'
            }}
        }}
        exit 0
    }}
}}
$acl = New-Object Security.AccessControl.DirectorySecurity
$acl.SetOwner($sid)
$acl.SetAccessRuleProtection($true, $false)
$rule = New-Object Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
$acl.AddAccessRule($rule)
if ($null -ne (Get-ColviaStageItem $stage)) {{
    Assert-ColviaStageLocation $native $stage
    Assert-ColviaPreparationStage
    # An existing directory can be shared even when new siblings are redirected.
    $probe = Join-Path $parent ('Colvia-check-' + [Guid]::NewGuid().ToString('N'))
    New-ColviaStageDirectory $probe $acl -VerifyLocation -ProbeOnly
    Clear-ColviaPreparationRuntime
}} else {{
    Assert-ColviaFreeSpace $native $parent {bundle.length + bundle.expanded_length + STAGING_ALLOWANCE} 'download-and-expand'
    try {{ New-ColviaStageDirectory $stage $acl -VerifyLocation }} catch {{ Stop-ColviaDiskWrite $_ 'prepare' $stage }}
    [IO.File]::WriteAllText($ownerReceipt, ('colvia-windows-preparation-v2:' + $bootstrapSha))
}}
$cleanup = $true
$ready = Get-ColviaPreparationArchive
if ($ready -ne $true) {{
    if ($null -ne $ready) {{ Clear-ColviaPreparationArchive }}
    Assert-ColviaFreeSpace $native $parent {bundle.length + bundle.expanded_length + STAGING_ALLOWANCE} 'download-and-expand'
    $oldTls = [Net.ServicePointManager]::SecurityProtocol
    $ownedZip = $null
    try {{
        $ownedZip = [IO.File]::Open($bundlePath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        [IO.File]::WriteAllText($downloadReceipt, (Get-ColviaStageFileId $ownedZip))
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Receive-ColviaBundle '{url}' $ownedZip $bootstrapBytes
    }} catch {{ Stop-ColviaDiskWrite $_ 'download' $stage 'Could not download or save the Colvia package. Installation changes: none. Check the connection, free space and write access before retrying.' }} finally {{
        [Net.ServicePointManager]::SecurityProtocol = $oldTls
        if ($null -ne $ownedZip) {{ $ownedZip.Dispose() }}
    }}
}}
$archiveLease = Open-ColviaInstalledFile $native $bundlePath
if (-not (Test-ColviaPreparationZip $archiveLease)) {{ throw 'The Colvia download failed verification. Installation changes: none. Check the official installation link before retrying.' }}
Assert-ColviaFreeSpace $native $stage {bundle.expanded_length + STAGING_ALLOWANCE} 'expand'
try {{
    New-ColviaStageDirectory $runtime $acl
    # Only the exact build-verified regular-file ZIP is expanded.
    Expand-Archive -LiteralPath $bundlePath -DestinationPath $runtime
}} catch {{ Stop-ColviaDiskWrite $_ 'expand' $stage }}
$python = Join-Path $runtime $bootstrapPython
$manager = Join-Path $runtime '{bundle.manager}'
$resultToken = [Guid]::NewGuid().ToString('N')
$resultLine = 'colvia-bootstrap-result:' + $resultToken
$reported = $false
$noticeCommand = $null
$previousOutputEncoding = [Console]::OutputEncoding
try {{
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    & $python -X utf8 -I -B $manager @managerArgs --management-root (Join-Path $parent 'Colvia') --bootstrap-stage $runtime --bootstrap-manifest-sha256 '{bundle.manifest_sha256}' --windows-result-token $resultToken | ForEach-Object {{
        if ($afterRecovery -and ([string]$_).StartsWith('colvia-bootstrap-result:', [StringComparison]::Ordinal)) {{
            $marker = [regex]::Match([string]$_, '\\A' + $resultLine + ':(update-[0-9a-f]{{32}}):([0-9a-f]{{64}})\\z')
            if ($reported -or -not $marker.Success) {{ throw 'Invalid update result.' }}
            $reportedOperation = $marker.Groups[1].Value
            $reportedReceipt = $marker.Groups[2].Value
            $reported = $true
        }} elseif (-not $afterRecovery -and [string]$_ -ceq $resultLine) {{ $reported = $true }}
        else {{ Write-Output $_ }}
    }}
    $status = $LASTEXITCODE
}} finally {{
    [Console]::OutputEncoding = $previousOutputEncoding
}}
$confirmed = $status -eq 0 -and $reported
if ($confirmed -and $afterRecovery) {{
    if ($ResumeUpdate -ne '' -and ($reportedOperation -cne $ResumeUpdate -or $reportedReceipt -cne $Receipt)) {{
        throw 'Update result does not match the requested operation.'
    }}
    $root = Join-Path $parent 'Colvia'
    $current = @(Get-ColviaInstalledCommand (Get-ColviaExistingHome $root) $native '{bundle.architecture}')
    $confirmationArgs = @($current[1..9]) + @('--json', 'update-status', $reportedOperation)
    $proofOutput = & $current[0] @confirmationArgs
    if ($LASTEXITCODE -ne 0) {{ throw 'Update status command failed.' }}
    $proof = Read-ColviaUpdateProof $proofOutput $reportedOperation $current
    if ($proof.state -cne 'updated' -or $proof.receipt -cne $reportedReceipt -or $proof.target.slot -cne $reportedOperation) {{
        throw 'Update completion does not match the verified installation.'
    }}
    $noticeCommand = $current
}}
# A read-only status check must leave a verified archive available for recovery.
$completed = $confirmed -and $managerArgs[0] -cne 'bootstrap-install-status'
if (-not $confirmed) {{ throw 'Colvia could not confirm the result. Keep the verified package and check installation or recovery status before retrying. / Colvia 처리 결과를 확인하지 못했습니다. 검증된 설치 파일을 보존하고 재시도 전에 설치 또는 복구 상태를 확인하세요.' }}
}} catch {{
    if (-not $cleanup -and $locked -and $null -ne (Get-ColviaStageItem $stage)) {{
        Write-ColviaPreparationWarning
    }}
    throw
}} finally {{
    try {{
        if ($null -ne $archiveLease) {{ $archiveLease.Dispose() }}
        if ($cleanup) {{
            try {{ Clear-ColviaPreparation $completed }} catch {{ Write-ColviaPreparationWarning }}
        }}
    }} finally {{
        if ($locked) {{ $lease.ReleaseMutex() }}
        $lease.Dispose()
    }}
}}
if ($confirmed -and $managerArgs[0] -cin @('bootstrap-install-or-update','bootstrap-resume-install',
        'bootstrap-retry-install','bootstrap-replace-install','bootstrap-reinstall-resume','bootstrap-update-after-recovery',
        'bootstrap-repair-runtime','bootstrap-resume-repair','bootstrap-uninstall-restore')) {{
    Initialize-ColviaNotifications (Join-Path $parent 'Colvia') $native '{bundle.architecture}' $noticeCommand
}}
if ($confirmed -and ($freshInstall -or $managerArgs[0] -cin @('bootstrap-resume-install', 'bootstrap-retry-install'))) {{
    Show-ColviaAgentSkills (-not $NoAgentSkillsPrompt) (Join-Path $parent 'Colvia') $native '{bundle.architecture}'
}}
'''
