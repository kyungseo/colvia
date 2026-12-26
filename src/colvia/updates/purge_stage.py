"""Cleanup of the single just-created external preparation directory after success."""
from contextlib import ExitStack
import hashlib
import os
import re
from pathlib import Path
import stat
import zipfile

from ..codec import canonical_bytes, decode_canonical, require


def _node_identity(info):
    return info.st_dev, info.st_ino


def _regular(info):
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
            'purge-stage-changed')
    return (*_node_identity(info), info.st_mtime_ns, info.st_ctime_ns, info.st_size)


def _walk_error(error):
    raise error


def clean_macos(stage, bundle_sha, identity):
    stage = Path(stage)
    require(stage.is_absolute() and stage.parent.resolve() == stage.parent, 'purge-stage-replaced')
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as held:
        parent = os.open(stage.parent, directory_flags)
        held.callback(os.close, parent)
        root = os.open(stage.name, directory_flags, dir_fd=parent)
        held.callback(os.close, root)
        info = os.fstat(root)
        require(f'{info.st_dev}:{info.st_ino}' == identity and info.st_uid == os.getuid()
                and info.st_mode & 0o077 == 0, 'purge-stage-replaced')
        require(set(os.listdir(root)) == {'bundle.zip', 'runtime'}, 'purge-stage-changed')
        archive_fd = os.open('bundle.zip', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
        archive = held.enter_context(os.fdopen(archive_fd, 'rb'))
        archive_snapshot = _regular(os.fstat(archive_fd))
        require(hashlib.file_digest(archive, 'sha256').hexdigest() == bundle_sha, 'purge-stage-bundle-changed')
        archive.seek(0)
        directories = {}
        items = {}
        with zipfile.ZipFile(archive) as bundle:
            expected = set(bundle.namelist())
            for directory, children, names, fd in os.fwalk('runtime', dir_fd=root, onerror=_walk_error):
                info = os.fstat(fd)
                require(info.st_uid == os.getuid(), 'purge-stage-changed')
                directories[directory] = _node_identity(info)
                for child in children:
                    info = os.stat(child, dir_fd=fd, follow_symlinks=False)
                    require(stat.S_ISDIR(info.st_mode), 'purge-stage-changed')
                for name in names:
                    path = Path(directory) / name
                    member = path.relative_to('runtime').as_posix()
                    require(member in expected, 'purge-stage-unknown-file')
                    leaf = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                    with os.fdopen(leaf, 'rb') as actual, bundle.open(member) as original:
                        snapshot = _regular(os.fstat(leaf))
                        require(hashlib.file_digest(actual, 'sha256').digest() ==
                                hashlib.file_digest(original, 'sha256').digest() and
                                _regular(os.fstat(leaf)) == snapshot, 'purge-stage-changed')
                    items[path] = snapshot
                    expected.remove(member)
        require(not expected and set(directories) == {
            str(parent_path) for path in items for parent_path in path.parents if parent_path != Path('.')
        }, 'purge-stage-changed')
        for directory, children, names, fd in os.fwalk('runtime', dir_fd=root, topdown=False, onerror=_walk_error):
            require(directories.get(directory) == _node_identity(os.fstat(fd)), 'purge-stage-replaced')
            for name in names:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                require(_regular(info) == items.get(Path(directory) / name), 'purge-stage-changed')
                os.unlink(name, dir_fd=fd)
            for child in children:
                info = os.stat(child, dir_fd=fd, follow_symlinks=False)
                require(directories.get(str(Path(directory) / child)) == _node_identity(info),
                        'purge-stage-replaced')
                os.rmdir(child, dir_fd=fd)
        require(directories['runtime'] == _node_identity(os.stat('runtime', dir_fd=root, follow_symlinks=False))
                and archive_snapshot == _regular(os.stat('bundle.zip', dir_fd=root, follow_symlinks=False)),
                'purge-stage-changed')
        os.rmdir('runtime', dir_fd=root)
        os.unlink('bundle.zip', dir_fd=root)
        require(_node_identity(os.fstat(root)) ==
                _node_identity(os.stat(stage.name, dir_fd=parent, follow_symlinks=False)),
                'purge-stage-replaced')
        os.rmdir(stage.name, dir_fd=parent)


def remember_macos_preparation(home, operation, receipt, stage, bundle_sha, identity):
    journal = home.root / 'operations' / operation / 'mac-bootstrap-preparation.json'
    record = dict(version=1, stage=stage.name, bundle_sha=bundle_sha, identity=identity, receipt=receipt)
    home.files.create(journal, canonical_bytes(record))


def retire_macos_preparation(home, operation, receipt, bundle_sha):
    journal = home.root / 'operations' / operation / 'mac-bootstrap-preparation.json'
    try:
        saved = decode_canonical(home.files.read(journal, 1024))
    except FileNotFoundError:
        return
    require(type(saved) is dict and saved.get('version') == 1 and saved.get('receipt') == receipt
            and saved.get('bundle_sha') == bundle_sha, 'purge-stage-receipt-changed')
    name = saved.get('stage')
    require(type(name) is str, 'purge-stage-replaced')
    match = re.fullmatch(r'Colvia-bootstrap-' + bundle_sha[:16] + r'-([1-9][0-9]{0,9})', name)
    require(match is not None, 'purge-stage-replaced')
    stage = home.root.parent / name
    if not (stage.exists() or stage.is_symlink()):
        return
    # The installer execs the managed Python in this same PID. Never retire
    # a directory while that owner may still be using it.
    try:
        os.kill(int(match[1]), 0)
    except ProcessLookupError:
        clean_macos(stage, bundle_sha, saved.get('identity'))
    else:
        raise OSError('preparation-owner-present')


# A stage lives beside, and never inside, the installed management home. The
# launcher holds a per-user lease through download, extraction and child exit.
WINDOWS_PREPARATION = r"""
function Get-ColviaStageItem([string]$Path) {
    try { Get-Item -LiteralPath $Path -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException] { return $null }
}

function New-ColviaStageDirectory([string]$Path, $Acl, [switch]$VerifyLocation, [switch]$ProbeOnly) {
    $created = New-Item -ItemType Directory -Path $Path -ErrorAction Stop
    $born = $created.CreationTimeUtc.ToFileTimeUtc()
    Set-Acl -LiteralPath $Path -AclObject $Acl
    if ($VerifyLocation) {
        Assert-ColviaStageLocation $native $Path -CreatedAt $born -ProbeOnly:$ProbeOnly
    } else {
        Assert-ColviaPrivateEntry (Get-Item -LiteralPath $Path -Force) $true
    }
}

function Read-ColviaStageRecord([string]$Path) {
    Assert-ColviaPrivateEntry (Get-Item -LiteralPath $Path -Force) $false
    $stream = Open-ColviaInstalledFile $native $Path
    try {
        if ($stream.Length -gt 160) { throw 'Invalid preparation receipt.' }
        $reader = [IO.StreamReader]::new($stream)
        try { return $reader.ReadToEnd() } finally { $reader.Dispose() }
    } finally { $stream.Dispose() }
}

function Get-ColviaStageFileId($Stream) {
    $buffer = [Runtime.InteropServices.Marshal]::AllocHGlobal(52)
    try {
        if (-not $native::GetFileInformationByHandle($Stream.SafeFileHandle.DangerousGetHandle(), $buffer)) {
            throw 'Cannot identify the preparation file.'
        }
        $parts = foreach ($offset in @(28,44,48)) {
            [Runtime.InteropServices.Marshal]::ReadInt32($buffer, $offset).ToString('x8')
        }
        return ($parts -join '')
    } finally { [Runtime.InteropServices.Marshal]::FreeHGlobal($buffer) }
}

function Test-ColviaPreparationZip($Stream) {
    if ((Read-ColviaStageRecord $downloadReceipt) -cne (Get-ColviaStageFileId $Stream)) {
        throw 'Preparation ZIP was replaced.'
    }
    if ($Stream.Length -ne $bootstrapBytes) { return $false }
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($hash.ComputeHash($Stream)).Replace('-','').ToLowerInvariant() -ceq $bootstrapSha
    } finally { $hash.Dispose(); $Stream.Position = 0 }
}

function Get-ColviaPreparationArchive {
    $item = Get-ColviaStageItem $bundlePath
    $receipt = Get-ColviaStageItem $downloadReceipt
    if ($null -eq $item) {
        if ($null -ne $receipt) {
            if ((Read-ColviaStageRecord $downloadReceipt) -cnotmatch '^[0-9a-f]{24}$') {
                throw 'Invalid preparation file identity.'
            }
            [IO.File]::Delete($downloadReceipt)
        }
        return $null
    }
    Assert-ColviaPrivateEntry $item $false
    $stream = Open-ColviaInstalledFile $native $bundlePath
    try { return (Test-ColviaPreparationZip $stream) } finally { $stream.Dispose() }
}

function Clear-ColviaPreparationArchive {
    if ($null -ne (Get-ColviaPreparationArchive)) {
        [IO.File]::Delete($bundlePath)
        [IO.File]::Delete($downloadReceipt)
    }
}

function Assert-ColviaStageIdle {
    # A PowerShell process may be killed while its Python child still runs.
    # An unknown result is a reason to preserve the staging files.
    $image = [IO.Path]::GetFileName($bootstrapPython)
    $processes = @(Get-CimInstance Win32_Process -Filter "Name = '$image'" -ErrorAction Stop)
    foreach ($process in $processes) {
        if ($process.ExecutablePath -and $process.ExecutablePath.StartsWith(
                    $runtime + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'An earlier Colvia preparation is still in use.'
        }
    }
}

function Clear-ColviaPreparationRuntime($Verified = $null) {
    $root = Get-ColviaStageItem $runtime
    if ($null -eq $root) { return }
    Assert-ColviaPrivateEntry $root $true
    if ($null -eq $Verified) { $Verified = Get-ColviaPreparationArchive }
    if ($Verified -ne $true) { throw 'Cannot prove the preparation runtime.' }
    Assert-ColviaStageIdle
    Add-Type -AssemblyName System.IO.Compression
    $stream = Open-ColviaInstalledFile $native $bundlePath
    try {
        if (-not (Test-ColviaPreparationZip $stream)) { throw 'Preparation ZIP changed before cleanup.' }
        $zip = [IO.Compression.ZipArchive]::new($stream,[IO.Compression.ZipArchiveMode]::Read,$true)
        try {
            $expected = @{}
            $allowedDirs = @{}
            foreach ($entry in $zip.Entries) {
                $path = [IO.Path]::GetFullPath((Join-Path $runtime $entry.FullName))
                if (-not $path.StartsWith($runtime+'\',[StringComparison]::OrdinalIgnoreCase) -or
                    $expected.ContainsKey($path)) { throw 'Invalid preparation manifest path.' }
                $expected[$path] = $entry
                for ($dir = [IO.Path]::GetDirectoryName($path); $dir -ne $runtime; $dir = [IO.Path]::GetDirectoryName($dir)) {
                    $allowedDirs[$dir] = $true
                }
            }
            $dirs = [Collections.Generic.List[string]]::new()
            $files = [Collections.Generic.List[object]]::new()
            $dirs.Add($runtime)
            $hash = [Security.Cryptography.SHA256]::Create()
            try {
                for ($i = 0; $i -lt $dirs.Count; $i++) {
                    foreach ($item in (Get-ChildItem -LiteralPath $dirs[$i] -Force)) {
                        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                            throw 'Preparation path is a reparse point.'
                        }
                        if ($item.PSIsContainer -and $allowedDirs.ContainsKey($item.FullName)) {
                            Assert-ColviaPrivateEntry $item $true $true
                            $dirs.Add($item.FullName)
                        } elseif (-not $item.PSIsContainer -and $expected.ContainsKey($item.FullName)) {
                            Assert-ColviaPrivateEntry $item $false
                            $entry = $expected[$item.FullName]
                            $actual = Open-ColviaInstalledFile $native $item.FullName
                            try {
                                if ($actual.Length -gt $entry.Length) { throw 'Preparation member changed.' }
                                $original = $entry.Open()
                                try {
                                    if ($actual.Length -eq $entry.Length) {
                                        if ([BitConverter]::ToString($hash.ComputeHash($actual)) -cne
                                            [BitConverter]::ToString($hash.ComputeHash($original))) {
                                            throw 'Preparation member changed.'
                                        }
                                    } else {
                                        $readActual = [IO.BinaryReader]::new($actual)
                                        $readOriginal = [IO.BinaryReader]::new($original)
                                        while ($actual.Position -lt $actual.Length) {
                                            $count = [int][Math]::Min(65536, $actual.Length - $actual.Position)
                                            if ([BitConverter]::ToString($readActual.ReadBytes($count)) -cne
                                                [BitConverter]::ToString($readOriginal.ReadBytes($count))) {
                                                throw 'Incomplete preparation member changed.'
                                            }
                                        }
                                    }
                                } finally { $original.Dispose() }
                                $files.Add(@($item.FullName, (Get-ColviaStageFileId $actual)))
                            } finally { $actual.Dispose() }
                        } else { throw 'Unknown preparation member.' }
                    }
                }
            } finally { $hash.Dispose() }
            foreach ($file in $files) {
                $actual = Open-ColviaInstalledFile $native $file[0]
                try {
                    if ((Get-ColviaStageFileId $actual) -cne $file[1]) { throw 'Preparation member was replaced.' }
                } finally { $actual.Dispose() }
                [IO.File]::Delete($file[0])
            }
            for ($i = $dirs.Count - 1; $i -ge 0; $i--) { [IO.Directory]::Delete($dirs[$i]) }
        } finally { $zip.Dispose() }
    } finally { $stream.Dispose() }
}

function Assert-ColviaPreparationStage {
    Assert-ColviaPrivateEntry (Get-Item -LiteralPath $stage -Force) $true
    if ((Read-ColviaStageRecord $ownerReceipt) -cne ('colvia-windows-preparation-v2:' + $bootstrapSha)) {
        throw 'Preparation ownership receipt is unavailable.'
    }
    foreach ($item in (Get-ChildItem -LiteralPath $stage -Force)) {
        if ($item.Name -cnotin @('bundle.zip', 'archive.id', 'preparation.id', 'runtime') -or
            ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Unknown preparation entry.'
        }
    }
}

function Write-ColviaPreparationWarning {
    $available = [uint64]0
    $total = [uint64]0
    $free = [uint64]0
    [void]$native::GetDiskFreeSpaceExW($parent, [ref]$available, [ref]$total, [ref]$free)
    Write-ColviaSetupMessage -ToError ('설치 준비 파일을 보존했습니다. 여유 {0}바이트. 같은 설치 명령으로 확인하고 계속 남으면 경로를 지원에 알려 주세요. / Kept preparation files. Available {0} bytes. Retry the same installer and give support this path if it remains: {1}' -f $available, $stage)
}

function Clear-ColviaPreparation([bool]$Completed) {
    Assert-ColviaPreparationStage
    # A fully checked download remains available for retry, including rollback
    # instructions from a child that owns the real recovery state elsewhere.
    $ready = Get-ColviaPreparationArchive
    Clear-ColviaPreparationRuntime $ready
    if (-not $Completed -and $ready -eq $true) { return }
    if ($null -ne $ready) { Clear-ColviaPreparationArchive }
    [IO.File]::Delete($ownerReceipt)
    [IO.Directory]::Delete($stage)
}
"""
