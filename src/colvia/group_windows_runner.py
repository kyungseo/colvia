"""Run the approved file check with the pinned Windows process-container policy."""
from contextlib import contextmanager, ExitStack
import ctypes as C
import hashlib
import json
from pathlib import Path
import os
import subprocess
import time
from uuid import uuid4

from .codec import RecordError, decode_canonical, require
from .platforms.windows_architecture import pe_architecture, require_group_architecture
from .release_protected_tools import BUNDLED_MXC_PATH, BUNDLED_NODE_PATH, windows_mxc_image
from .platforms.windows_process import DEFAULT_WINDOWS_PROCESS_SECONDS, WINDOWS_MXC_SHUTDOWN_SECONDS, run
from .storage.windows import local_path


MXC_RUNNER = 'native/group-checks/wxc-exec.exe'
MXC_SHA256 = '6d466c6b0109bab4bcace6738e11f886d801ea977346db49707488fcbd3afc8a'
HARNESS = 'lib/colvia/group_windows_harness.py'
ARM64_GROUP_FEATURE = 'windows-arm64-group-v1'


def group_runner(architecture):
    if architecture == 'arm64':
        return BUNDLED_MXC_PATH, windows_mxc_image(architecture).sha256
    require(architecture == 'x64', 'group-platform-unqualified')
    return MXC_RUNNER, MXC_SHA256
DLLS = ('kernel32.dll', 'ntdll.dll', 'ucrtbase.dll', 'ws2_32.dll', 'mswsock.dll', 'nsi.dll')
DIAGNOSTIC_LIMIT = 64 * 1024


def _system_root():
    kernel = C.WinDLL('kernel32', use_last_error=True)
    kernel.GetWindowsDirectoryW.argtypes = (C.c_wchar_p, C.c_uint32)
    kernel.GetWindowsDirectoryW.restype = C.c_uint32
    path = C.create_unicode_buffer(32768)
    length = kernel.GetWindowsDirectoryW(path, len(path))
    require(0 < length < len(path), 'group-check-system-root-unavailable')
    return Path(local_path(path.value))


def _input_ready(child, transcript, nonce, executable, architecture=None):
    prefix = b'COLVIA-FILE-CHECK-READY ' + nonce + b' '
    received = [line.rstrip(b'\r\n')[len(prefix):] for line in transcript.splitlines(keepends=True)
                if line.endswith(b'\n') and line.startswith(prefix)]
    if not received:
        return False
    require(len(received) == 1 and 0 < len(received[0]) <= 10 and received[0].isdigit(),
            'group-check-runtime-handshake-invalid')
    match = child.contains_process(int(received[0]), executable) if architecture is None else child.contains_process(
        int(received[0]), executable, architecture=architecture)
    require(match, 'group-check-runtime-process-unowned')
    return True


def _policy(python, harness, nonce, canaries, cwd, root, scratch, windows, protected, seconds):
    paths = [python, harness, *canaries, cwd, root, scratch, windows, *protected]
    for path in paths:
        local_path(path)
    env = {'SystemRoot': str(windows), 'LOCALAPPDATA': str(scratch), 'TEMP': str(scratch), 'TMP': str(scratch)}
    return dict(version='1.0.0', containment='processcontainer',
                lifecycle={'destroyOnExit': True, 'preservePolicy': False},
                process={'commandLine': subprocess.list2cmdline([str(python), '-I', '-B', '-S', '-X', 'utf8',
                         str(harness), 'supervise', nonce.decode('ascii'), str(seconds), *map(str, canaries)]),
                         'cwd': str(cwd), 'env': [name+'='+value for name,value in env.items()],
                         'inheritDefaultEnv': False, 'timeout': (seconds + WINDOWS_MXC_SHUTDOWN_SECONDS) * 1000},
                filesystem={'readwritePaths': [str(root), str(scratch)],
                            'readonlyPaths': [str(python.parent), str(harness), *[str(windows/'System32'/dll) for dll in DLLS]],
                            'deniedPaths': [str(path) for path in protected]},
                network={'egress': {'default': 'deny'}, 'ingress': {'default': 'deny', 'hostLoopback': 'deny'}},
                ui={'disable': True, 'clipboard': 'none', 'injection': False})


class ManagedFileCheck:
    """Resolve inputs only through the selected and verified private slot."""

    def __init__(self, entry):
        self.entry = entry

    def _manifest(self):
        lease = self.entry.lease
        slot = lease.verified
        location = self.entry.home.slots.root / 'slots' / slot.slot
        raw = self.entry.home.files.read(location/'manifest.json', 4*1024*1024)
        require(hashlib.sha256(raw).hexdigest() == slot.manifest_sha256, 'slot-manifest-mismatch')
        value = decode_canonical(raw)
        inputs = {item['path']: item for item in value['inventory']}
        architecture = require_group_architecture(error='group-check-runtime-unavailable')
        runner, digest = group_runner(architecture)
        extras = {name for name in inputs if name.startswith('native/group-checks/')}
        require(value['os'] == 'windows' and value['architecture'] == architecture and
                inputs.get(runner, {}).get('sha256') == digest and HARNESS in inputs and
                extras == ({runner} if architecture == 'x64' else set()),
                'group-check-runtime-unavailable')
        if architecture == 'arm64':
            require(ARM64_GROUP_FEATURE in value['features'], 'group-windows-arm64-unavailable')
            parent = Path(runner).parent.as_posix()
            require({name for name in inputs if name.startswith(parent + '/')} == {runner, BUNDLED_NODE_PATH},
                    'group-check-runtime-inventory')
        require(Path(slot.python) == location/value['python'] and value['python'].startswith('runtime/'),
                'group-check-runtime-unavailable')
        return location, value['python'], inputs, architecture, runner, digest

    def available(self):
        try:
            self._manifest()
        except (OSError, RecordError):
            return False
        return True

    @contextmanager
    def _pinned(self):
        with self.entry.lease.hold(), ExitStack() as handles:
            location, python, manifest, architecture, runner, runner_digest = self._manifest()
            files = self.entry.home.files
            api = files.api
            runner_directory = Path(runner).parent.as_posix()
            directory_members = {name for name in manifest if name.startswith(runner_directory + '/')}
            inputs = {name: row for name, row in manifest.items()
                      if name.startswith('runtime/') or name == HARNESS or name in directory_members}
            require(len(inputs) <= 512, 'group-check-runtime-inventory')
            opened = {}

            def pin(relative):
                if relative in opened:
                    return opened[relative]
                path = location / relative
                want = inputs.get(relative)
                hash_content = want is not None and relative != BUNDLED_NODE_PATH
                # Open file data or a directory listing to enforce delete sharing on NTFS.
                access = 0x80020080 if want is not None else 0x20081
                handle = handles.enter_context(api.opened(path, access=access, share=1))
                state = api.state(handle, path)
                api.private(handle)
                require(state['directory'] == (want is None), 'group-check-runtime-inventory')
                if want:
                    require(state['links'] == 1 and state['size'] == want['size'], 'group-check-runtime-inventory')
                # ARM64's Node is used by individual Work, not this runner.
                # Hold its identity against replacement and verify the directory names.
                if hash_content:
                    digest = hashlib.sha256()
                    total = 0
                    with files._stream_handle(handle) as stream:
                        if Path(relative).suffix.casefold() in ('.exe', '.dll', '.pyd'):
                            require(pe_architecture(stream) == architecture, 'group-check-runtime-machine-mismatch')
                        while chunk := stream.read(1024*1024):
                            total += len(chunk)
                            require(total <= want['size'], 'group-check-runtime-inventory')
                            digest.update(chunk)
                    require(total == want['size'] and digest.hexdigest() == want['sha256'],
                            'group-check-runtime-inventory')
                opened[relative] = (handle, state)
                return handle,state

            handles.enter_context(api.ancestors(location))
            pin('.')
            for relative in inputs:
                for parent in reversed(Path(relative).parents):
                    pin(parent.as_posix())
                pin(relative)

            def check_inventory():
                for relative,(handle,state) in opened.items():
                    path = location / relative
                    require(api.state(handle, path) == state, 'group-check-runtime-changed')
                    if state['directory'] and (relative == 'runtime' or relative.startswith('runtime/') or
                                               relative == runner_directory):
                        names = {name for name in opened if Path(name).parent.as_posix() == relative and name != relative}
                        with os.scandir(path) as entries:
                            require({(Path(relative)/entry.name).as_posix() for entry in entries} == names,
                                    'group-check-runtime-inventory')

            check_inventory()
            runtime = dict(manifest=self.entry.lease.verified.manifest_sha256, runner=runner_digest,
                           harness=inputs[HARNESS]['sha256'])
            yield (location/runner, location/python, location/HARNESS), runtime, architecture
            check_inventory()

    def __call__(self, port, definition, root, scratch):
        start = time.monotonic_ns()
        stdout = stderr = b''
        state, code, runtime = 'unavailable', None, None
        proof = None
        closed = False
        limit = definition['output_bytes']
        try:
            require_group_architecture()
            control = scratch.parent/'control'
            port.files.create_directory(control)
            canaries = (control/'protected.txt', scratch.parent/'unlisted.txt')
            payload = b'Colvia file-check protection control\n'
            for canary in canaries:
                port.files.create(canary, payload)
                require(port.files.read(canary) == payload, 'group-check-protection-control-unavailable')
            nonce = uuid4().hex.encode('ascii')
            result_nonce = uuid4().hex.encode('ascii')
            script = definition['script'].encode('utf-8')
            cwd = root/definition['cwd']
            require(port.observer.location(cwd) is not None, 'group-check-cwd-unavailable')
            windows = _system_root()
            seconds = definition['timeout_seconds']
            with self._pinned() as ((runner, python, harness), runtime, architecture):
                require(not any(p.is_relative_to(root) or p.is_relative_to(scratch) for p in (runner, python, harness)),
                        'group-check-runtime-overlap')
                protected = [port.root, port.authority/'stores', port.authority/'lifecycle',
                             port.authority/'active.json', port.authority/'effect.lock',
                             port.authority/'lifecycle.lock', control]
                stage = port.authority/'effects'
                try:
                    port.files.private_directory(stage)
                except FileNotFoundError:
                    pass
                else:
                    protected.append(stage)
                request = _policy(python, harness, nonce, canaries, cwd, root, scratch, windows, protected, seconds)
                raw = json.dumps(request, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                request_file = scratch.parent/'request.json'
                port.files.create(request_file, raw)
                from .group_windows_candidate import controls
                proof = controls(port, scratch.parent)
                with port.api.ancestors(request_file), port.api.opened(request_file, share=1):
                    env = {'SystemRoot': str(windows), 'TEMP': str(scratch), 'TMP': str(scratch)}
                    transport_seconds = seconds + WINDOWS_MXC_SHUTDOWN_SECONDS
                    try:
                        result = run([str(runner),str(request_file)], cwd=runner.parent, env=env,
                                     seconds=transport_seconds, output_limit=limit+DIAGNOSTIC_LIMIT,
                                     protected_mxc=transport_seconds > DEFAULT_WINDOWS_PROCESS_SECONDS,
                                     architecture=architecture,
                                     input_bytes=result_nonce+b'\n'+script,
                                     admit_input=lambda child, data: _input_ready(child, data, nonce, python, architecture))
                    except RecordError as err:
                        # The process adapter supersedes the original exception
                        # if job or pipe closure cannot be established.
                        if err.code not in ('process-timeout','process-output-limit'):
                            raise
                        result = None
                        stopped = err
                require(all(port.files.read(canary) == payload for canary in canaries)
                        and port.files.read(request_file, 65536) == raw,
                        'group-check-protection-control-changed')
                closed = True
                if result is None:
                    raise stopped
            stdout, stderr = result.stdout, result.stderr
            marker = (b'COLVIA-FILE-CHECK-RESULT '+result_nonce+b' '+hashlib.sha256(script).hexdigest().encode('ascii')
                      +b' ')
            results = [line[len(marker):] for line in stdout.splitlines() if line.startswith(marker)]
            if results == [str(result.code).encode('ascii')]:
                state, code = 'exited', result.code
            elif results == [b'timeout'] and result.code == 124:
                state = 'timeout'
            else:
                stderr += b'\nIsolated file-check result missing.'
        except KeyboardInterrupt:
            state, code, stderr = 'interrupted', None, b'process-cancelled'
        except (OSError, RecordError) as error:
            reason = error.code if isinstance(error, RecordError) else 'group-check-runtime-unavailable'
            state = {'process-timeout': 'timeout', 'process-cancelled': 'interrupted',
                     'process-output-limit': 'output-limit'}.get(reason, 'unavailable')
            code = None
            stderr = reason.encode('ascii')
        if len(stdout)+len(stderr)>limit:
            state,code='output-limit',None
            stdout = stdout[:limit]
            stderr = stderr[:limit-len(stdout)]
        outcome = dict(outcome=state, exit_code=code, elapsed_ns=time.monotonic_ns()-start, runtime=runtime)
        if closed and state in ('exited', 'timeout', 'output-limit'):
            outcome['_disposal'] = proof
        return outcome,stdout,stderr
