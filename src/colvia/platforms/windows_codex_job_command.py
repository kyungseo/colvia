"""Read the full OS command digest for an already admitted Windows Job PID."""

import json
from pathlib import Path, PureWindowsPath
import re

from ..codec import RecordError, require
from .windows_process import run


_ERROR = 'windows-job-command-observation-unproven'
_SHA256 = re.compile(r'[0-9a-f]{64}')


def read_owned_command(pid, system_root):
    # The caller rechecks the same retained live process around this PID query.
    require(type(pid) is int and 1 < pid <= 0xffffffff, _ERROR)
    require(type(system_root) is str, _ERROR)
    root = PureWindowsPath(system_root)
    require(root.is_absolute() and root.drive.endswith(':') and not root.drive.startswith('\\')
            and root == PureWindowsPath(root.anchor) / root.name and root.name, _ERROR)
    shell = root / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    script = (
        "$ErrorActionPreference='Stop';"
        f"$row=@(Get-CimInstance -Namespace root/cimv2 -Query "
        f"'SELECT ProcessId,CommandLine FROM Win32_Process WHERE ProcessId = {pid}');"
        "if($row.Count -ne 1 -or $null -eq $row[0].CommandLine){exit 71};"
        "$line=[string]$row[0].CommandLine;"
        "if($line.Length -lt 1 -or $line.Length -gt 32767 -or $line.Contains([char]0)){exit 72};"
        "$algorithm=[System.Security.Cryptography.SHA256]::Create();"
        "try{$hash=[BitConverter]::ToString($algorithm.ComputeHash("
        "[Text.UnicodeEncoding]::new($false,$false,$true).GetBytes($line))).Replace('-','').ToLowerInvariant()}"
        "finally{$algorithm.Dispose()};"
        "@{pid=[uint32]$row[0].ProcessId;sha256=$hash}|ConvertTo-Json -Compress"
    )
    result = run([str(shell), '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script],
                 cwd=Path(str(shell.parent)), env={'SystemRoot': str(root), 'WINDIR': str(root)},
                 seconds=4, output_limit=512)
    require(result.code == 0 and not result.stderr and 0 < len(result.stdout) <= 512, _ERROR)
    try:
        evidence = json.loads(result.stdout.decode('ascii'))
    except (UnicodeError, ValueError) as error:
        raise RecordError(_ERROR) from error
    require(type(evidence) is dict and evidence.keys() == {'pid', 'sha256'} and
            type(evidence['pid']) is int and evidence['pid'] == pid and
            type(evidence['sha256']) is str and _SHA256.fullmatch(evidence['sha256']) is not None, _ERROR)
    return evidence['sha256']
