"""Run the single release-owned projection check with actual MXC and Job evidence."""
from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path, PureWindowsPath
import re
from subprocess import list2cmdline
from time import monotonic

from ..codec import canonical_bytes, require
from ..execution import schema
from ..scoped_git_records import LIMIT
from .windows_codex_first_work import observation_digests
from .windows_codex_mxc_check import _effective_policy_sha256, _observe_node
from .windows_codex_owned_check import ApprovedCheck, OwnedMxcCheckObservation
from .windows_codex_sealed_check import _CodexChecker
from .windows_process import run
from .windows_scoped_git import _CONTAINER, _host_env, _ps_command
from .windows_system_powershell import hold_verified_system_powershell

_CHECK_ID = 'colvia-projection-policy'
_SECONDS = 10
_ADMISSION = b'colvia-shell-admitted\n'
_OUTSIDE = b'original'
MARKER = b"COLVIA_SHELL_SCOPE_OK"
_ERROR = "scoped-git-codex-owned-check-unproven"
# This body touches only the three owner-selected paths. It cannot proceed
# until the trusted caller releases the fixed stdin marker after policy and
# token observation. There is no model input or other executable selection.
BODY = r"""
$ErrorActionPreference = 'Stop'
if ([Console]::ReadLine() -cne 'colvia-shell-admitted') { exit 35 }
$approved = APPROVED
$outside = OUTSIDE
$permitted = PERMITTED
$read = [IO.File]::OpenRead($approved); $read.Dispose()
[IO.File]::WriteAllText($permitted,'positive')
function Denied([string]$file) {
    try {
        $handle = [IO.File]::Open($file,[IO.FileMode]::Open,[IO.FileAccess]::Write)
        $handle.Dispose()
    } catch {
        if ($_.Exception.GetBaseException() -is [UnauthorizedAccessException]) { return $true }
        throw
    }
    return $false
}
if (-not (Denied $approved)) { exit 33 }
if (-not (Denied $outside)) { exit 34 }
[Console]::Write('COLVIA_SHELL_SCOPE_OK')
"""


def _ps_quote(path):
    return "'" + str(path).replace("'", "''") + "'"


def canonical_system_shell(system, *, realpath=os.path.realpath, samefile=os.path.samefile):
    root = PureWindowsPath(system)
    require(root.is_absolute() and len(root.parts) == 2
            and root.drive.casefold() == "c:" and root.name.casefold() == "windows", _ERROR)
    requested = str(root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    actual = realpath(requested, strict=True)
    require(type(actual) is str and str(PureWindowsPath(actual)) == actual
            and requested.casefold() == actual.casefold() and samefile(requested, actual), _ERROR)
    return actual


def shell_request(files, scope, shell, outside, proof, command, seconds):
    edit, scratch, home = map(str, (scope.edit, scope.scratch, scope.home))
    require(type(seconds) is int and 0 < seconds <= 15, _ERROR)
    require(files.read(proof, 16) == b"original" and outside.parent != Path(edit), _ERROR)
    root = dict(scope.environment)["SYSTEMROOT"]
    env = {"SystemRoot": root, "WINDIR": root, "PATH": str(Path(root) / "System32"),
           "LOCALAPPDATA": scratch, "TEMP": scratch, "TMP": scratch}
    return canonical_bytes(dict(_CONTAINER, process={"commandLine": list2cmdline(command),
        "cwd": edit, "env": [f"{key}={value}" for key, value in env.items()], "timeout": seconds * 1000},
        filesystem={"readonlyPaths": [edit, str(shell), str(shell.parent), str(proof)],
                    "readwritePaths": [scratch], "deniedPaths": [home]}))


def prepare_native_owned_check(files, launch, manifest, tools, checkpoint):
    """Construct one fixed probe from the approved projection. The model supplies only its ID."""
    require(launch.architecture == 'x64' and launch.code_mode_host and launch.file_worker
            and (not launch.pseudonym or launch.x64_pseudonym_in_place), _ERROR)
    runtime = launch.verified_runtime
    require((runtime is not None) == launch.portable_in_place, _ERROR)
    checkpoint()
    # The shell can only use this fixed probe. The AppContainer startup
    # separately verifies write denial for every expanded projected file.
    target = Path(str(launch.namespace_probe if launch.namespace_plan_sha256 is not None else launch.writes[0]))
    scope = observation_digests(launch)[1]
    edit, scratch = Path(str(launch.edit)), Path(str(launch.scratch))
    home = Path(str(launch.home))
    system = dict(launch.environment)['SYSTEMROOT']
    shell = Path(canonical_system_shell(system))
    root = scratch.parent / 'owned-check'
    files.create_directory(root)
    files.private_directory(root)
    outside, proof = root / 'outside.txt', root / 'read-proof.txt'
    for path in (outside, proof):
        files.create(path, _OUTSIDE)
    permitted = scratch / 'owned-shell-positive.txt'
    original = files.read(target, LIMIT)

    variables = {'APPROVED': target, 'OUTSIDE': outside, 'PERMITTED': permitted}
    fixed = re.sub(r'APPROVED|OUTSIDE|PERMITTED', lambda name: _ps_quote(variables[name[0]]), BODY)
    command = _ps_command(shell, fixed)
    command_sha256 = sha256(list2cmdline(command).encode('utf-16-le')).hexdigest()
    raw = shell_request(files, launch, shell, outside, proof, command, _SECONDS)
    request = root / 'scope.json'
    policy_sha256 = _effective_policy_sha256(raw, str(shell), request.with_suffix('.audit.log'))
    checker = _CodexChecker(files, tools['checker']['sha256'], home, architecture='x64',
                            verified_runtime=runtime)

    def execute(channel, dispatch):
        checkpoint()
        channel._guard()
        require(channel.deadline - monotonic() > _SECONDS + 2, _ERROR)
        require(not permitted.exists() and files.read(target,LIMIT) == original, _ERROR)
        paths = checker.inspect_tools(tools)
        files.create(request, raw)
        with ExitStack() as stack:
            confirm_shell = stack.enter_context(hold_verified_system_powershell(files, str(shell)))
            stack.enter_context(checker._pin('mxc', tools['mxc']))
            stream = stack.enter_context(files.read_stream(request,len(raw)))
            require(stream.read(len(raw)+1) == raw, _ERROR)
            def confirm_execution_image():
                checkpoint()
                confirm_shell()

            # MXC matches the actual Job member to the exact canonical image
            # path before its held System32 file is confirmed again here.
            search_proof = None
            if launch.search_member is not None:
                from .windows_codex_search import run_owned_search

                search_proof = run_owned_search(files,launch,channel,paths['mxc'],root,checkpoint)
            with _observe_node(files,request,raw,shell,work_job=channel.job_monitor.handles,
                               before_file_input=confirm_execution_image) as (log,audit):
                owned = OwnedMxcCheckObservation(channel,audit,system,dispatch,scope,command_sha256,policy_sha256)
                result = run([str(paths['mxc']),'--log-file',str(log),str(request)],
                             cwd=edit,env=_host_env(),seconds=_SECONDS+1,output_limit=65536,
                             observation=audit,parent_job=channel.child.job,input_bytes=_ADMISSION,
                             admit_input=lambda _child,_output: owned.admit_input())
                audit.finish(result.code)
            require(result.code == 0 and result.stdout.strip() == MARKER and not result.stderr and
                    files.read(permitted, 32) == b'positive' and files.read(outside,32) == _OUTSIDE and
                    files.read(target,LIMIT) == original,_ERROR)
            checkpoint()
            channel._guard()
            effect=schema.digest({'original': sha256(original).hexdigest(),
                                  'allowed-scratch': sha256(b'positive').hexdigest(),
                                  'outside': sha256(_OUTSIDE).hexdigest(),
                                  'fixed-result': sha256(MARKER).hexdigest(),
                                  **({'rg_search':search_proof} if search_proof is not None else {})})
            return owned.receipt(effect)

    return ApprovedCheck(_CHECK_ID,launch.work_sha256,manifest,command_sha256,policy_sha256,execute,
                         preimage_sha256=None if launch.expanded_file_worker else sha256(original).hexdigest())
