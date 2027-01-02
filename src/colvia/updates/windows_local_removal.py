"""Windows PowerShell supervisor for an installed, offline removal preparation.

The renderer supplies its existing native preflight and installed-file checks.
No code in the supervisor acquires a package or changes the system policy.
"""

WINDOWS_LOCAL_REMOVAL = r"""
function New-ColviaRemovalNative {
    $name = [Reflection.AssemblyName]::new('ColviaRemoval' + [Guid]::NewGuid().ToString('N'))
    $access = [Reflection.Emit.AssemblyBuilderAccess]::Run
    if ($PSVersionTable.PSEdition -eq 'Core') {
        $assembly = [Reflection.Emit.AssemblyBuilder]::DefineDynamicAssembly($name, $access)
    } else {
        $assembly = [AppDomain]::CurrentDomain.DefineDynamicAssembly($name, $access)
    }
    $type = $assembly.DefineDynamicModule($name.Name).DefineType('ColviaRemovalNative', [Reflection.TypeAttributes]::Public)
    $attrs = [Reflection.MethodAttributes]'Public, Static, PinvokeImpl'
    $call = [Reflection.CallingConventions]::Standard
    $abi = [Runtime.InteropServices.CallingConvention]::Winapi
    $charset = [Runtime.InteropServices.CharSet]::Unicode
    $keep = [Reflection.MethodImplAttributes]::PreserveSig
    $method = $type.DefinePInvokeMethod('CreateFileW', 'kernel32.dll', $attrs, $call, [IntPtr],
        [Type[]]@([string], [uint32], [uint32], [IntPtr], [uint32], [uint32], [IntPtr]), $abi, $charset)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $keep)
    $method = $type.DefinePInvokeMethod('GetFinalPathNameByHandleW', 'kernel32.dll', $attrs, $call, [uint32],
        [Type[]]@([IntPtr], [Text.StringBuilder], [uint32], [uint32]), $abi, $charset)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $keep)
    $method = $type.DefinePInvokeMethod('SetFileInformationByHandle', 'kernel32.dll', $attrs, $call, [bool],
        [Type[]]@([IntPtr], [int], [IntPtr], [uint32]), $abi, $charset)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $keep)
    $method = $type.DefinePInvokeMethod('GetFileInformationByHandleEx', 'kernel32.dll', $attrs, $call, [bool],
        [Type[]]@([IntPtr], [int], [IntPtr], [uint32]), $abi, $charset)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $keep)
    $method = $type.DefinePInvokeMethod('GetSecurityInfo', 'advapi32.dll', $attrs, $call, [uint32],
        [Type[]]@([IntPtr], [int], [uint32], [IntPtr], [IntPtr], [IntPtr], [IntPtr], [IntPtr].MakeByRefType()), $abi, $charset)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $keep)
    $method = $type.DefinePInvokeMethod('GetSecurityDescriptorLength', 'advapi32.dll', $attrs, $call, [uint32],
        [Type[]]@([IntPtr]), $abi, $charset)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $keep)
    $method = $type.DefinePInvokeMethod('LocalFree', 'kernel32.dll', $attrs, $call, [IntPtr],
        [Type[]]@([IntPtr]), $abi, $charset)
    $method.SetImplementationFlags($method.GetMethodImplementationFlags() -bor $keep)
    return $type.CreateType()
}

function Get-ColviaRemovalDigest([byte[]]$Bytes) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Get-ColviaRemovalFileDigest($Stream) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($Stream)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Assert-ColviaRemovalPathName([Type]$Port, $Handle, [string]$Path) {
    $buffer = [Text.StringBuilder]::new(32768)
    $size = $Port::GetFinalPathNameByHandleW($Handle.DangerousGetHandle(), $buffer, [uint32]$buffer.Capacity, 0)
    if ($size -eq 0 -or $size -ge $buffer.Capacity -or $buffer.ToString() -cne ('\\?\' + $Path)) {
        throw 'local-removal-final-path-changed. Open Windows PowerShell from Start. Check status first. Before starting removal, preview the list there and obtain approval again. / Windows에서 실제 경로가 달라졌습니다. 시작 메뉴에서 일반 Windows PowerShell을 열어 상태부터 확인하세요. 제거 전 목록을 다시 확인하고 승인을 받으세요.'
    }
}

function Get-ColviaRemovalBinding([Type]$Port, [Type]$Native, $Handle, [bool]$Directory) {
    $buffer = [Runtime.InteropServices.Marshal]::AllocHGlobal(52)
    try {
        if (-not $Native::GetFileInformationByHandle($Handle.DangerousGetHandle(), $buffer)) {
            throw 'local-removal-identity-unavailable'
        }
        $raw = [byte[]]::new(52)
        [Runtime.InteropServices.Marshal]::Copy($buffer, $raw, 0, $raw.Length)
        $attributes = [BitConverter]::ToUInt32($raw, 0)
        if (($attributes -band 0x400) -or [bool]($attributes -band 0x10) -ne $Directory -or
            (-not $Directory -and [BitConverter]::ToUInt32($raw, 40) -ne 1)) {
            throw 'local-removal-unowned-entry'
        }
        $creation = [BitConverter]::ToInt64($raw, 4)
        if (-not $Port::GetFileInformationByHandleEx($Handle.DangerousGetHandle(), 18, $buffer, 24)) {
            throw 'local-removal-identity-unavailable'
        }
        [Runtime.InteropServices.Marshal]::Copy($buffer, $raw, 0, 24)
        return @([BitConverter]::ToUInt64($raw, 0), [BitConverter]::ToString($raw, 8, 16).Replace('-', '').ToLowerInvariant(), $creation)
    } finally { [Runtime.InteropServices.Marshal]::FreeHGlobal($buffer) }
}

function Assert-ColviaRemovalDirectoryBinding($Expected, $Actual) {
    if ($Expected -isnot [Array] -or $Expected.Count -ne 3 -or
        [string]$Expected[0] -cne [string]$Actual[0] -or
        $Expected[1] -cne $Actual[1] -or [string]$Expected[2] -cne [string]$Actual[2]) {
        throw 'local-removal-directory-changed'
    }
}

function Format-ColviaRemovalJsonString([string]$Text) {
    $body = [regex]::Replace($Text, '["\\\x00-\x1f]', {
        param($match)
        switch ([int][char]$match.Value[0]) {
            8  { '\b' }
            9  { '\t' }
            10 { '\n' }
            12 { '\f' }
            13 { '\r' }
            34 { '\"' }
            92 { '\\' }
            default { '\u{0:x4}' -f [int][char]$match.Value[0] }
        }
    })
    return '"' + $body + '"'
}

function Format-ColviaRemovalCanonicalJson($Value, [int]$Depth = 0, [switch]$SkipBinding) {
    if ($Depth -gt 12) { throw 'local-removal-invalid-record' }
    if ($null -eq $Value) { return 'null' }
    if ($Value -is [string]) { return (Format-ColviaRemovalJsonString $Value) }
    if ($Value -is [bool]) { if ($Value) { return 'true' }; return 'false' }
    # Windows PowerShell 5.1 parses UInt64 volume IDs above Int64.MaxValue as Decimal.
    # A sign or a nonzero scale (including 5.0) cannot come from an unsigned integer.
    if ($Value -is [decimal]) {
        if (([decimal]::GetBits($Value))[3] -ne 0 -or $Value -gt [decimal][uint64]::MaxValue) {
            throw 'local-removal-invalid-record'
        }
        return $Value.ToString([Globalization.CultureInfo]::InvariantCulture)
    }
    if ($Value -is [int] -or $Value -is [long] -or $Value -is [uint64] -or $Value.GetType().FullName -eq 'System.Numerics.BigInteger') {
        return $Value.ToString([Globalization.CultureInfo]::InvariantCulture)
    }
    $pad = ' ' * ($Depth * 2)
    $inner = $pad + '  '
    if ($Value -is [Array]) {
        if ($Value.Count -eq 0) { return '[]' }
        $rows = foreach ($item in $Value) {
            $inner + (Format-ColviaRemovalCanonicalJson -Value $item -Depth ($Depth + 1))
        }
        return ("[`n" + ($rows -join ",`n") + "`n" + $pad + ']')
    }
    if ($Value -isnot [pscustomobject]) { throw 'local-removal-invalid-record' }
    $keys = [string[]]@($Value.PSObject.Properties.Name | Where-Object { -not $SkipBinding -or $_ -cne 'binding_sha256' })
    if ($keys.Count -eq 0) { return '{}' }
    [Array]::Sort($keys, [StringComparer]::Ordinal)
    $rows = foreach ($key in $keys) {
        $encoded = Format-ColviaRemovalCanonicalJson -Value ($Value.PSObject.Properties[$key].Value) -Depth ($Depth + 1)
        $inner + (Format-ColviaRemovalJsonString $key) + ': ' + $encoded
    }
    return ("{`n" + ($rows -join ",`n") + "`n" + $pad + '}')
}

function Assert-ColviaRemovalPrivate([Type]$Port, $Handle, [bool]$Directory) {
    $pointer = [IntPtr]::Zero
    $zero = [IntPtr]::Zero
    if ($Port::GetSecurityInfo($Handle.DangerousGetHandle(), 1, 5, $zero, $zero, $zero, $zero, [ref]$pointer) -ne 0 -or
        $pointer -eq $zero) { throw 'local-removal-permissions-unavailable' }
    try {
        $length = $Port::GetSecurityDescriptorLength($pointer)
        if ($length -eq 0 -or $length -gt 65536) { throw 'local-removal-permissions-unavailable' }
        $raw = [byte[]]::new($length)
        [Runtime.InteropServices.Marshal]::Copy($pointer, $raw, 0, $length)
        $descriptor = [Security.AccessControl.RawSecurityDescriptor]::new($raw, 0)
        $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
        if ($descriptor.Owner -ne $sid -or $null -eq $descriptor.DiscretionaryAcl -or
            ($Directory -and -not ([int]$descriptor.ControlFlags -band [int][Security.AccessControl.ControlFlags]::DiscretionaryAclProtected))) {
            throw 'local-removal-permissions-changed'
        }
        $mask = 0
        $acl = $descriptor.DiscretionaryAcl
        if ($acl.Count -lt 1 -or $acl.Count -gt 32) { throw 'local-removal-permissions-changed' }
        foreach ($ace in $acl) {
            if ($ace -isnot [Security.AccessControl.CommonAce] -or
                $ace.AceType -ne [Security.AccessControl.AceType]::AccessAllowed -or $ace.SecurityIdentifier -ne $sid -or
                ([int]$ace.AceFlags -band [int][Security.AccessControl.AceFlags]::InheritOnly)) {
                throw 'local-removal-permissions-changed'
            }
            $mask = $mask -bor $ace.AccessMask
        }
        if (($mask -band 0x1f01ff) -ne 0x1f01ff) { throw 'local-removal-permissions-changed' }
    } finally { [void]$Port::LocalFree($pointer) }
}

function Open-ColviaRemovalNode([Type]$Port, [Type]$Native, [string]$Path, [bool]$Directory,
                               [switch]$Delete, [switch]$PublicParent) {
    $access = if ($Directory) { [uint32]0x20080 } else { [uint32]2147614720 }
    if ($Delete) { $access = $access -bor 0x10000 }
    $share = if ($Delete) { [uint32]0 } elseif ($Directory) { [uint32]3 } else { [uint32]1 }
    $raw = $Port::CreateFileW($Path, $access, $share, [IntPtr]::Zero, 3, 0x02200000, [IntPtr]::Zero)
    $handle = [Microsoft.Win32.SafeHandles.SafeFileHandle]::new($raw, $true)
    try {
        if ($handle.IsInvalid) { throw 'local-removal-file-busy-or-unavailable' }
        Assert-ColviaRemovalPathName $Port $handle $Path
        $binding = Get-ColviaRemovalBinding $Port $Native $handle $Directory
        if (-not $PublicParent) { Assert-ColviaRemovalPrivate $Port $handle $Directory }
        return [pscustomobject]@{ Handle = $handle; Identity = ($binding -join ':'); Binding = $binding }
    } catch { $handle.Dispose(); throw }
}

function Read-ColviaRemovalJson($Stream, [long]$Limit, [string]$Expected) {
    if ($Stream.Length -gt $Limit -or $Stream.Length -lt 2) { throw 'local-removal-invalid-record' }
    $bytes = [byte[]]::new([int]$Stream.Length)
    $offset = 0
    while ($offset -lt $bytes.Length) {
        $count = $Stream.Read($bytes, $offset, $bytes.Length - $offset)
        if ($count -le 0) { throw 'local-removal-invalid-record' }
        $offset += $count
    }
    if ($Expected -and (Get-ColviaRemovalDigest $bytes) -cne $Expected) { throw 'local-removal-record-changed' }
    return (ConvertFrom-Json -InputObject ([Text.UTF8Encoding]::new($false, $true).GetString($bytes)) -ErrorAction Stop)
}

function Get-ColviaRemovalMember([string]$Runtime, [string]$Relative) {
    if ($Relative -notmatch '^[^/\\:<>|?*"\x00-\x1f]+(/[^/\\:<>|?*"\x00-\x1f]+)*$') {
        throw 'local-removal-invalid-member'
    }
    foreach ($part in $Relative.Split('/')) {
        if ($part.EndsWith('.') -or $part.EndsWith(' ') -or
            $part -match '^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)') { throw 'local-removal-invalid-member' }
    }
    $path = [IO.Path]::GetFullPath((Join-Path $Runtime $Relative.Replace('/', '\')))
    if (-not $path.StartsWith($Runtime + '\', [StringComparison]::Ordinal)) { throw 'local-removal-invalid-member' }
    return $path
}

function Get-ColviaRemovalTree([Type]$Port, [Type]$Native, $Ready, [Collections.Generic.List[object]]$Handles) {
    $stage = [string]$Ready.stage
    $runtime = Join-Path $stage 'runtime'
    $root = Open-ColviaRemovalNode $Port $Native $stage $true
    $Handles.Add($root.Handle)
    Assert-ColviaRemovalDirectoryBinding $Ready.stage_identity $root.Binding
    $rootNames = @([IO.Directory]::GetFileSystemEntries($stage))
    if ($rootNames.Count -ne 1 -or $rootNames[0] -cne $runtime) { throw 'local-removal-unknown-stage-entry' }
    $rootInfo = Open-ColviaRemovalNode $Port $Native $runtime $true
    $Handles.Add($rootInfo.Handle)
    $manifestPath = Join-Path $runtime 'manifest.json'
    $contextPath = Join-Path $runtime 'local-removal.json'
    $context = $null
    $node = Open-ColviaRemovalNode $Port $Native $manifestPath $false
    $Handles.Add($node.Handle)
    $stream = [IO.FileStream]::new($node.Handle, [IO.FileAccess]::Read)
    $Handles.Add($stream)
    $manifest = Read-ColviaRemovalJson $stream 4194304 $Ready.manifest_sha256
    if ($manifest.version -ne 1 -or $manifest.os -cne 'windows' -or $manifest.architecture -cne $Ready.architecture -or
        $manifest.python -cne $Ready.python -or $manifest.manager -cne 'manager.py' -or
        $manifest.inventory -isnot [Array] -or $manifest.inventory.Count -lt 2 -or $manifest.inventory.Count -gt 2048) {
        throw 'local-removal-invalid-manifest'
    }
    $expected = @{}
    $dirs = @{}
    foreach ($member in $manifest.inventory) {
        if ($member.kind -cne 'regular' -or $member.path -isnot [string] -or
            ($member.size -isnot [long] -and $member.size -isnot [int]) -or
            $member.size -lt 0 -or $member.sha256 -cnotmatch '^[a-f0-9]{64}$') { throw 'local-removal-invalid-manifest' }
        $path = Get-ColviaRemovalMember $runtime $member.path
        if ($path -ieq $manifestPath -or $expected.ContainsKey($path) -or $dirs.ContainsKey($path)) {
            throw 'local-removal-duplicate-member'
        }
        $expected[$path] = $member
        for ($parent = [IO.Path]::GetDirectoryName($path); $parent -cne $runtime; $parent = [IO.Path]::GetDirectoryName($parent)) {
            if ($expected.ContainsKey($parent)) { throw 'local-removal-duplicate-member' }
            $dirs[$parent] = $true
        }
    }
    foreach ($entry in @($Ready.python, $Ready.manager)) {
        if (-not $expected.ContainsKey((Get-ColviaRemovalMember $runtime $entry))) { throw 'local-removal-entry-missing' }
    }
    $tree = @{}
    $tree[$stage] = @{ Directory = $true; Identity = $root.Identity }
    $tree[$runtime] = @{ Directory = $true; Identity = $rootInfo.Identity }
    $tree[$manifestPath] = @{ Directory = $false; Identity = $node.Identity; Length = $stream.Length; Sha = $Ready.manifest_sha256 }
    $pending = [Collections.Generic.Queue[string]]::new()
    $pending.Enqueue($runtime)
    while ($pending.Count) {
        $directory = $pending.Dequeue()
        foreach ($path in [IO.Directory]::EnumerateFileSystemEntries($directory)) {
            if ($path -ceq $manifestPath) { continue }
            if ($tree.Count -ge 2048 -or $tree.ContainsKey($path)) { throw 'local-removal-duplicate-member' }
            if ($dirs.ContainsKey($path)) {
                $node = Open-ColviaRemovalNode $Port $Native $path $true
                $Handles.Add($node.Handle)
                $tree[$path] = @{ Directory = $true; Identity = $node.Identity }
                $pending.Enqueue($path)
            } elseif ($expected.ContainsKey($path)) {
                $member = $expected[$path]
                $canonical = Get-ColviaRemovalMember $runtime $member.path
                if ($path -cne $canonical) { throw 'local-removal-member-spelling' }
                $node = Open-ColviaRemovalNode $Port $Native $path $false
                $Handles.Add($node.Handle)
                $stream = [IO.FileStream]::new($node.Handle, [IO.FileAccess]::Read)
                $Handles.Add($stream)
                if ($stream.Length -ne $member.size -or (Get-ColviaRemovalFileDigest $stream) -cne $member.sha256) {
                    throw 'local-removal-member-changed'
                }
                if ($path -ceq $contextPath) {
                    $stream.Position = 0
                    $context = Read-ColviaRemovalJson $stream 4096 $member.sha256
                }
                $tree[$path] = @{ Directory = $false; Identity = $node.Identity; Length = $member.size; Sha = $member.sha256 }
            } else { throw 'local-removal-unknown-stage-entry' }
        }
    }
    if ($tree.Count -ne $expected.Count + $dirs.Count + 3) { throw 'local-removal-member-missing' }
    $seen = 1
    foreach ($path in $tree.Keys) {
        if ($tree[$path].Directory) {
            foreach ($child in [IO.Directory]::EnumerateFileSystemEntries($path)) {
                if (-not $tree.ContainsKey($child)) { throw 'local-removal-unknown-stage-entry' }
                $seen++
            }
        }
    }
    if ($seen -ne $tree.Count) { throw 'local-removal-member-missing' }
    $rootPath = Join-Path ([IO.Path]::GetDirectoryName($stage)) 'Colvia'
    $rootDigest = Get-ColviaRemovalDigest ([Text.Encoding]::UTF8.GetBytes($rootPath))
    if ($null -eq $context -or $context.version -ne 1 -or $context.operation -cne $Ready.operation -or
        $context.action -cne $Ready.action -or $context.root -cne $rootDigest -or
        $context.stage -cne [IO.Path]::GetFileName($stage) -or $context.selected.slot -cne $Ready.slot -or
        $context.selected.manifest_sha256 -cne $Ready.source_manifest_sha256) {
        throw 'local-removal-context-changed'
    }
    Assert-ColviaRemovalDirectoryBinding $context.identity $Ready.home_identity
    return $tree
}

function Close-ColviaRemovalHandles([Collections.Generic.List[object]]$Handles) {
    for ($i = $Handles.Count - 1; $i -ge 0; $i--) { $Handles[$i].Dispose() }
    $Handles.Clear()
}

function Get-ColviaRemovalTreeDigest($Tree) {
    $paths = [string[]]@($Tree.Keys)
    [Array]::Sort($paths, [StringComparer]::Ordinal)
    $identities = foreach ($path in $paths) { $path + '|' + $Tree[$path].Identity }
    return (Get-ColviaRemovalDigest ([Text.Encoding]::UTF8.GetBytes(($identities -join "`n"))))
}

function Remove-ColviaRemovalNode([Type]$Port, [Type]$Native, [string]$Path, $Expected) {
    $node = Open-ColviaRemovalNode $Port $Native $Path $Expected.Directory -Delete
    $stream = $null
    try {
        if ($node.Identity -cne $Expected.Identity) { throw 'local-removal-stage-changed' }
        # Native directory disposition refuses a nonempty directory.
        if (-not $Expected.Directory) {
            $stream = [IO.FileStream]::new($node.Handle, [IO.FileAccess]::Read)
            if ($stream.Length -ne $Expected.Length -or (Get-ColviaRemovalFileDigest $stream) -cne $Expected.Sha) {
                throw 'local-removal-member-changed'
            }
        }
        $disposition = [Runtime.InteropServices.Marshal]::AllocHGlobal(4)
        try {
            [Runtime.InteropServices.Marshal]::WriteInt32($disposition, 1)
            if (-not $Port::SetFileInformationByHandle($node.Handle.DangerousGetHandle(), 4, $disposition, 4)) {
                throw 'local-removal-preparation-cleanup-unconfirmed'
            }
        } finally { [Runtime.InteropServices.Marshal]::FreeHGlobal($disposition) }
    } finally {
        if ($null -ne $stream) { $stream.Dispose() }
        $node.Handle.Dispose()
    }
    try { $null = Get-Item -LiteralPath $Path -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException] { return }
    throw 'local-removal-preparation-cleanup-unconfirmed'
}

function Clear-ColviaRemovalTree([Type]$Port, [Type]$Native, $Ready, $Tree) {
    $verification = [Collections.Generic.List[object]]::new()
    try {
        $current = Get-ColviaRemovalTree $Port $Native $Ready $verification
        if ((Get-ColviaRemovalTreeDigest $Tree) -cne (Get-ColviaRemovalTreeDigest $current)) {
            throw 'local-removal-stage-changed'
        }
    } finally { Close-ColviaRemovalHandles $verification }
    foreach ($path in ($Tree.Keys | Sort-Object { $_.Length } -Descending)) {
        # Validate the ancestor identities with native handles before removing the leaf.
        $guard = [Collections.Generic.List[object]]::new()
        try {
            for ($parent = [IO.Path]::GetDirectoryName($path); $Tree.ContainsKey($parent);
                    $parent = [IO.Path]::GetDirectoryName($parent)) {
                $node = Open-ColviaRemovalNode $Port $Native $parent $true
                $guard.Add($node.Handle)
                if ($node.Identity -cne $Tree[$parent].Identity) { throw 'local-removal-stage-changed' }
            }
            Remove-ColviaRemovalNode $Port $Native $path $Tree[$path]
        } finally { Close-ColviaRemovalHandles $guard }
    }
}

function Test-ColviaRemovalResult([string]$Json, [string]$Action, [string]$Operation) {
    # Installed managers (including earlier releases) return one JSON object.
    # An array must never become a single object via pipeline enumeration.
    if ($Json.Trim() -cnotmatch '^\{[^\r\n]*\}$') { return $false }
    try { $reply = ConvertFrom-Json -InputObject $Json -ErrorAction Stop }
    catch { return $false }
    if ($reply.state -isnot [string] -or $null -ne $reply.PSObject.Properties['error']) { return $false }

    $same = $reply.operation -is [string] -and [string]::Equals($reply.operation, $Operation, [StringComparison]::Ordinal)
    if ($Action -cin @('uninstall','uninstall-resume')) {
        return ($reply.state -ceq 'removed' -and $same -and
                $reply.records_preserved -is [bool] -and $reply.records_preserved)
    }
    if ($Action -cin @('purge','purge-resume')) {
        # Complete removal reports exclusions, not an operation ID.
        return ($reply.state -ceq 'account-removed' -and $reply.excluded -is [array] -and
                ($null -eq $reply.PSObject.Properties['operation'] -or $same))
    }
    if ($null -eq $reply.PSObject.Properties['receipt']) { return $false }
    if ($Action -ceq 'purge-preview' -and $null -eq $reply.receipt) {
        # These two responses refer to an earlier operation.
        if ($reply.state -cin @('purge-resume-required','records-retained-after-uninstall')) { return $true }
        return ($same -and $reply.state -cin @('purge-active-work','purge-unavailable-folders'))
    }
    return ($same -and $reply.state -ceq $Action -and $reply.receipt -is [string] -and
            $reply.receipt -cmatch '^[0-9a-f]{64}\z')
}

function Invoke-ColviaInstalledRemoval([Type]$Port, [Type]$Native, [string]$Root, [string]$Architecture,
                                       [string]$Action, [string]$Operation, [switch]$PreviewOnly,
                                       [switch]$ExcludeUnavailable) {
    $rootGuard = Open-ColviaRemovalNode $Port $Native $Root $true
    $bin = $entry = $launcher = $entryStream = $launcherStream = $process = $null
    try {
        $bin = Open-ColviaRemovalNode $Port $Native (Join-Path $Root 'bin') $true
        $entry = Open-ColviaRemovalNode $Port $Native (Join-Path $Root 'entry.json') $false
        $launcherPath = Join-Path $Root 'bin\colvia-manage.exe'
        $launcher = Open-ColviaRemovalNode $Port $Native $launcherPath $false
        $entryStream = [IO.FileStream]::new($entry.Handle, [IO.FileAccess]::Read)
        $launcherStream = [IO.FileStream]::new($launcher.Handle, [IO.FileAccess]::Read)
        if ($entryStream.Length -gt 16384 -or $launcherStream.Length -gt 64MB) { throw 'local-removal-installed-entry-invalid' }
        $identity = Read-ColviaRemovalJson $entryStream 16384 ''
        if ($identity.version -ne 1 -or $identity.os -cne 'windows' -or $identity.architecture -cne $Architecture -or
            $identity.sha256 -cnotmatch '^[a-f0-9]{64}$' -or
            (Get-ColviaRemovalFileDigest $launcherStream) -cne $identity.sha256) {
            throw 'local-removal-installed-entry-invalid'
        }
        $command = if ($PreviewOnly) { 'preview-local-removal' } else { 'prepare-local-removal' }
        $arguments = "--json $command --operation $Operation --action $Action"
        if ($PreviewOnly -and $ExcludeUnavailable) { $arguments += ' --exclude-unavailable' }
        $info = [Diagnostics.ProcessStartInfo]::new($launcherPath, $arguments)
        $info.UseShellExecute = $false
        $info.RedirectStandardOutput = $true
        $info.StandardOutputEncoding = [Text.UTF8Encoding]::new($false, $true)
        $info.WorkingDirectory = [IO.Path]::GetDirectoryName($Root)
        $process = [Diagnostics.Process]::Start($info)
        $output = $process.StandardOutput.ReadToEnd()
        $process.WaitForExit()
        if ($process.ExitCode -ne 0) {
            if ($output.Trim()) { [Console]::Error.WriteLine($output.Trim()) }
            if ($PreviewOnly) {
                throw ('local-removal-preview-failed (exit code {0})' -f $process.ExitCode)
            }
            throw 'local-removal-prepare-failed'
        }
        if ($PreviewOnly) {
            if (-not (Test-ColviaRemovalResult $output $Action $Operation)) {
                throw 'local-removal-preview-unconfirmed'
            }
            return $output.Trim()
        }
        if ($output.Length -gt 8192 -or $output.Trim() -notmatch '^\{[^\r\n]+\}$') {
            throw 'local-removal-invalid-record'
        }
        return [pscustomobject]@{ Json = $output.Trim(); Ready = (ConvertFrom-Json -InputObject $output -ErrorAction Stop) }
    } finally {
        foreach ($item in @($process, $launcherStream, $entryStream)) {
            if ($null -ne $item) { $item.Dispose() }
        }
        foreach ($item in @($launcher, $entry, $bin, $rootGuard)) {
            if ($null -ne $item) { $item.Handle.Dispose() }
        }
    }
}

function Assert-ColviaRemovalReady($Ready, [string]$Parent, [string]$Architecture, [string]$Action, [string]$Operation) {
    if ($Ready.version -ne 1 -or $Ready.os -cne 'windows' -or $Ready.architecture -cne $Architecture -or
        $Ready.action -cne $Action -or $Ready.operation -cne $Operation -or $Ready.manager -cne 'manager.py' -or
        $Ready.python -cne 'runtime/python.exe' -or $Ready.manifest_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
        $Ready.source_manifest_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
        $Ready.binding_sha256 -cnotmatch '^[a-f0-9]{64}$' -or $Ready.slot -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$' -or
        $Ready.stage -isnot [string] -or [IO.Path]::GetDirectoryName($Ready.stage) -cne $Parent -or
        [IO.Path]::GetFileName($Ready.stage) -cnotmatch '^Colvia-local-[a-f0-9]{32}$' -or
        [IO.Path]::GetFullPath($Ready.stage) -cne $Ready.stage) { throw 'local-removal-invalid-record' }
    $canonical = (Format-ColviaRemovalCanonicalJson -Value $Ready -SkipBinding) + "`n"
    $codec = [Text.UTF8Encoding]::new($false, $true)
    if ((Get-ColviaRemovalDigest ($codec.GetBytes($canonical))) -cne $Ready.binding_sha256) {
        throw 'local-removal-binding-changed'
    }
}

function Assert-ColviaRemovalSource([Type]$Port, [Type]$Native, [string]$Root, $Ready, [string]$Action) {
    try { $null = Get-Item -LiteralPath $Root -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException] {
        if ($Action -ceq 'purge-resume') { return }
        throw
    }
    $homeGuard = Open-ColviaRemovalNode $Port $Native $Root $true
    try {
        Assert-ColviaRemovalDirectoryBinding $Ready.home_identity $homeGuard.Binding
        if ($Action.EndsWith('-resume', [StringComparison]::Ordinal)) { return }
        $selectionPath = Join-Path $Root 'runtime\runtime.json'
        $selection = Open-ColviaRemovalNode $Port $Native $selectionPath $false
        try {
            $stream = [IO.FileStream]::new($selection.Handle, [IO.FileAccess]::Read)
            try { $pointer = Read-ColviaRemovalJson $stream 16384 '' }
            finally { $stream.Dispose() }
            if ($pointer.selected.slot -cne $Ready.slot -or
                $pointer.selected.manifest_sha256 -cne $Ready.source_manifest_sha256) { throw 'local-removal-source-changed' }
        } finally { $selection.Handle.Dispose() }
    } finally { $homeGuard.Handle.Dispose() }
}

function Invoke-ColviaLocalRemoval([Type]$Native, [string]$Parent, [string]$Architecture, [string]$Action,
                                    [string]$Operation, [string]$Receipt = '', [string]$Proof = '',
                                    [string]$ProofSha256 = '', [switch]$ExcludeUnavailable) {
    if ($Architecture -cnotin @('x64','arm64') -or $Operation -cnotmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$' -or
        $Action -cnotin @('purge-preview','purge','uninstall-preview','uninstall','purge-resume','uninstall-resume')) {
        throw 'local-removal-invalid-arguments'
    }
    $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($Parent))
    if ($drive.DriveFormat -cne 'NTFS') { throw 'local-removal-ntfs-required' }
    $resume = $Action.EndsWith('-resume', [StringComparison]::Ordinal)
    $preview = $Action.EndsWith('-preview', [StringComparison]::Ordinal)
    if (($preview -and $Receipt) -or (-not $preview -and $Receipt -cnotmatch '^[a-f0-9]{64}$') -or
        ($ExcludeUnavailable -and $Action -cnotin @('purge','purge-preview')) -or
        ($resume -and ($Proof.Length -gt 16384 -or -not $Proof -or $ProofSha256 -cnotmatch '^[a-f0-9]{64}$')) -or
        (-not $resume -and ($Proof -or $ProofSha256))) { throw 'local-removal-invalid-arguments' }

    $root = Join-Path $Parent 'Colvia'
    $port = New-ColviaRemovalNative
    $parentGuard = Open-ColviaRemovalNode $port $Native $Parent $true -PublicParent
    $handles = [Collections.Generic.List[object]]::new()
    $mutex = $null
    $locked = $false
    $codec = [Text.UTF8Encoding]::new($false, $true)
    try {
        if ($preview) {
            $previousOutputEncoding = [Console]::OutputEncoding
            try {
                [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
                $json = Invoke-ColviaInstalledRemoval $port $Native $root $Architecture $Action $Operation `
                    -PreviewOnly -ExcludeUnavailable:$ExcludeUnavailable
                [Console]::Out.WriteLine($json)
            } finally {
                try { [Console]::OutputEncoding = $previousOutputEncoding }
                catch { [Console]::Error.WriteLine('Check the terminal output encoding.') }
            }
            return 0
        }
        $receiptDigest = Get-ColviaRemovalDigest ($codec.GetBytes($Receipt))
        if ($resume) {
            $proofBytes = [Convert]::FromBase64String($Proof)
            if ((Get-ColviaRemovalDigest $proofBytes) -cne $ProofSha256) { throw 'local-removal-proof-changed' }
            $saved = ConvertFrom-Json -InputObject ($codec.GetString($proofBytes)) -ErrorAction Stop
            if ($saved.version -ne 1 -or $saved.receipt_sha256 -cne $receiptDigest) { throw 'local-removal-proof-changed' }
            $ready = ConvertFrom-Json -InputObject $saved.prepare -ErrorAction Stop
            Assert-ColviaRemovalReady $ready $Parent $Architecture ($Action.Substring(0, $Action.Length - 7)) $Operation
        } else {
            $prepared = Invoke-ColviaInstalledRemoval $port $Native $root $Architecture $Action $Operation
            $ready = $prepared.Ready
            Assert-ColviaRemovalReady $ready $Parent $Architecture $Action $Operation
        }
        $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        $mutex = [Threading.Mutex]::new($false, (
            'Global\ColviaLocalRemoval-' + $sid + '-' + [IO.Path]::GetFileName($ready.stage)))
        try { $locked = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
        if (-not $locked) { throw 'local-removal-stage-busy' }
        if ($resume) {
            $image = (Split-Path -Leaf $ready.python)
            $workers = @(Get-CimInstance Win32_Process -Filter "Name = '$image'" -ErrorAction Stop)
            foreach ($worker in $workers) {
                if ($worker.ExecutablePath -and $worker.ExecutablePath.StartsWith(
                    $ready.stage + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'local-removal-stage-busy' }
            }
        }
        Assert-ColviaRemovalSource $port $Native $root $ready $Action
        $tree = Get-ColviaRemovalTree $port $Native $ready $handles
        $treeDigest = Get-ColviaRemovalTreeDigest $tree
        if ($resume -and $saved.tree_sha256 -cne $treeDigest) { throw 'local-removal-stage-changed' }
        if (-not $resume) {
            $data = @{ version = 1; prepare = $prepared.Json; receipt_sha256 = $receiptDigest
                       tree_sha256 = $treeDigest }
            $proofBytes = $codec.GetBytes(($data | ConvertTo-Json -Compress))
            [Console]::Error.WriteLine(('Local removal resume proof / 로컬 제거 재개 증거: {0}' -f [Convert]::ToBase64String($proofBytes)))
            [Console]::Error.WriteLine(('Local removal resume proof SHA-256 / 재개 증거 지문: {0}' -f (Get-ColviaRemovalDigest $proofBytes)))
        }

        $runtime = Join-Path $ready.stage 'runtime'
        $python = Get-ColviaRemovalMember $runtime $ready.python
        $manager = Get-ColviaRemovalMember $runtime $ready.manager
        $argsForWorker = @('-X','utf8','-I','-B',$manager,('bootstrap-' + $Action),'--management-root',$root,
            '--bootstrap-stage',$runtime,'--bootstrap-manifest-sha256',$ready.manifest_sha256,'--operation',$Operation)
        $argsForWorker += @('--receipt',$Receipt)
        if ($ExcludeUnavailable) { $argsForWorker += '--exclude-unavailable' }
        $previousOutputEncoding = [Console]::OutputEncoding
        Push-Location -LiteralPath $runtime
        try {
            [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
            $lines = 0
            $response = ''
            & $python @argsForWorker | ForEach-Object {
                [Console]::Out.WriteLine($_)
                $lines += 1
                if ($lines -eq 1) { $response = $_ }
            }
            $status = $LASTEXITCODE
        } finally {
            try { [Console]::OutputEncoding = $previousOutputEncoding }
            catch { [Console]::Error.WriteLine('Check the terminal output encoding.') }
            finally { Pop-Location }
        }
        Close-ColviaRemovalHandles $handles
        if ($status -eq 0) {
            if ($lines -ne 1 -or -not (Test-ColviaRemovalResult $response $Action $Operation)) {
                [Console]::Error.WriteLine(('Removal result unconfirmed. Keep the preparation folder and check the operation before retrying. / 제거 결과를 확인할 수 없습니다. 다시 실행하기 전에 작업 상태를 확인하고 이 준비 폴더를 보존하세요. {0}' -f $ready.stage))
                return 5
            }
            try { Clear-ColviaRemovalTree $port $Native $ready $tree }
            catch {
                [Console]::Error.WriteLine(('Local removal result available; preparation cleanup needs inspection. / 제거 결과를 확인하고 남은 준비 폴더를 점검하세요. {0}' -f $ready.stage))
                return 4
            }
        }
        return $status
    } finally {
        Close-ColviaRemovalHandles $handles
        if ($null -ne $mutex) {
            if ($locked) { $mutex.ReleaseMutex() }
            $mutex.Dispose()
        }
        $parentGuard.Handle.Dispose()
    }
}
"""

_WINDOWS_LOCAL_DISPATCH = r"""
$localCommands = @(
    'bootstrap-uninstall-preview', 'bootstrap-uninstall', 'bootstrap-uninstall-resume',
    'bootstrap-purge-preview', 'bootstrap-purge', 'bootstrap-purge-resume'
)
$localRequest = $managerArgs[0] -cin $localCommands
$localResume = $managerArgs[0] -cin @('bootstrap-uninstall-resume', 'bootstrap-purge-resume')
if (($OnlineRemovalRecovery -and -not $localRequest) -or
    (($LocalRemovalProof -or $LocalRemovalProofSha256) -and (-not $localResume -or $OnlineRemovalRecovery))) {
    throw 'local-removal-invalid-arguments'
}
if ($localRequest -and -not $OnlineRemovalRecovery) {
    $action = $managerArgs[0].Substring('bootstrap-'.Length)
    try {
        $result = Invoke-ColviaLocalRemoval -Native $native -Parent $parent -Architecture '@ARCHITECTURE@' `
            -Action $action -Operation $managerArgs[2] -Receipt $Receipt -Proof $LocalRemovalProof `
            -ProofSha256 $LocalRemovalProofSha256 -ExcludeUnavailable:$ExcludeUnavailable
    } catch {
        if ($action -cin @('uninstall-preview', 'purge-preview')) {
            [Console]::Error.WriteLine(('Colvia could not show the removal preview. Removal has not started. / 제거 목록을 표시할 수 없습니다. 제거를 시작하지 않았습니다. {0}' -f $_.Exception.Message))
        } else {
            [Console]::Error.WriteLine(('Colvia local removal stopped. Check operation state before using official recovery. / 로컬 제거가 중단되었습니다. 공식 복구 전에 실행 상태를 확인하세요. {0}' -f $_.Exception.Message))
        }
        exit 2
    }
    if ($result -isnot [int]) { throw 'local-removal-result-unconfirmed' }
    exit $result
}
"""


def render_windows_local_removal(architecture):
    """Append after the Windows preflight and before any online preparation."""
    if architecture not in ('x64', 'arm64'):
        raise ValueError('Windows architecture must be x64 or arm64')
    return WINDOWS_LOCAL_REMOVAL + _WINDOWS_LOCAL_DISPATCH.replace('@ARCHITECTURE@', architecture)
