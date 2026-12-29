"""Start the Windows review renderers over their existing private input pipe."""

import base64
import hashlib
import subprocess

from .codec import require

WIN32_COMMAND_LIMIT = 32767  # UTF-16 code units including the terminating NUL.

# Only program lengths and the digest are substituted into this command.
# Read one exact LF-terminated line and keep the reader for the JSON frames.
_LOADER = r"""
$ErrorActionPreference='Stop'
$utf8=[Text.UTF8Encoding]::new($false,$true)
$reader=[IO.StreamReader]::new([Console]::OpenStandardInput(),$utf8,$false)
try {
    $chars=[char[]]::new(__ENCODED_SIZE__)
    $alphabet='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/='
    for ($i=0;$i -lt $chars.Length;$i++) {
        $ch=$reader.Read()
        if ($ch -lt 0 -or $alphabet.IndexOf([char]$ch) -lt 0) {throw 'Invalid window program'}
        $chars[$i]=[char]$ch
    }
    if ($reader.Read() -ne 10) {throw 'Invalid window program'}
    $encoded=[string]::new($chars)
    $raw=[Convert]::FromBase64String($encoded)
    if ($raw.Length -ne __RAW_SIZE__ -or [Convert]::ToBase64String($raw) -cne $encoded) {
        throw 'Invalid window program'
    }
    $sha=[Security.Cryptography.SHA256]::Create()
    try {$digest=[BitConverter]::ToString($sha.ComputeHash($raw)).Replace('-','')}
    finally {$sha.Dispose()}
    if ($digest -cne '__DIGEST__') {throw 'Invalid window program'}
    $program=[ScriptBlock]::Create($utf8.GetString($raw))
} catch {
    $reader.Dispose()
    exit 1
}
try {. $program} finally {$reader.Dispose()}
"""


class _WindowCommand(list):
    """Keep the launch arguments and their one private startup write together."""

    __slots__ = ('preamble',)

    def __init__(self, argv, preamble):
        super().__init__(argv)
        self.preamble = preamble


def windows_window_transport(command, source, error):
    require(len(command) >= 3 and command[-2] == '-EncodedCommand', error)
    raw = source.encode('utf-8')
    encoded = base64.b64encode(raw)
    require(bool(raw), error)
    loader = (_LOADER.replace('__ENCODED_SIZE__', str(len(encoded)))
              .replace('__RAW_SIZE__', str(len(raw)))
              .replace('__DIGEST__', hashlib.sha256(raw).hexdigest().upper()))
    argv = [*command[:-2], '-Command', loader]
    length = len(subprocess.list2cmdline(argv).encode('utf-16-le')) // 2 + 1
    require(length <= WIN32_COMMAND_LIMIT, error)
    return _WindowCommand(argv, encoded + b'\n')


def write_window_program(command, stream):
    if isinstance(command, _WindowCommand):
        stream.write(command.preamble)
        stream.flush()
