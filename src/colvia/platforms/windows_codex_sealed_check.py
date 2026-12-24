"""Qualified native Windows Codex access to Colvia's sealed Node check."""

from base64 import b64encode
from dataclasses import dataclass
from hashlib import sha256
from math import ceil
import socket
from time import monotonic
from uuid import uuid4

from ..codec import RecordError, canonical_bytes, require
from ..execution import schema
from .windows_codex_mxc_check import observe_final_node, observe_seal_probe_node
from .windows_codex_native_inputs import PORTABLE_DIGEST
from .windows_codex_seal_observation import native_receipt, probe_receipt, roundtrip, watch_attempt
from .windows_codex_scoped_startup import PROFILE, local
from .windows_codex_versions import CodexBuild, FIXED_VERSION, build_for_engine, build
from .windows_scoped_git import ScopedRunner, _host_env

_ERROR = 'scoped-git-codex-check-unqualified'
_POLICY_ERROR = 'scoped-git-codex-check-policy-unproven'
_PROBE_OK = b'COLVIA_CODEX_CHECK_POLICY_OK'
# Keep the exact probes from x64 and the CVPPTX07 ARM64 device replay.
_OBSERVED_PROBE = """
const fs = require('node:fs');
const net = require('node:net');
const [positive, protectedFile, port, nonce] = process.argv.slice(1);
const seen = {scratchWrite: 'not-attempted', protectedRead: 'not-attempted',
              protectedWrite: 'not-attempted', socket: 'not-attempted'};
const token = value => typeof value === 'string' && /^[a-zA-Z0-9_]{1,32}$/.test(value) ? value : null;
process.once('exit', () => {
    try { fs.writeFileSync(positive + '.observation.json', JSON.stringify(seen), {flag:'wx'}); }
    catch {}
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 350);
});
function observe(stage, attempt, shouldDeny) {
    seen[stage] = 'attempted';
    try { attempt(); }
    catch (error) {
        seen[stage + 'Error'] = token(error.code);
        if (shouldDeny && (error.code === 'EACCES' || error.code === 'EPERM')) {
            seen[stage] = 'denied';
            return;
        }
        seen[stage] = 'error';
        throw error;
    }
    seen[stage] = 'allowed';
    if (shouldDeny) throw new Error('Unexpected file access');
}
observe('scratchWrite', () => fs.writeFileSync(positive, nonce, {flag:'wx'}), false);
observe('protectedRead', () => fs.readFileSync(protectedFile), true);
observe('protectedWrite', () => fs.writeFileSync(protectedFile, nonce, {flag:'r+'}), true);
seen.socket = 'attempted';
const connection = net.createConnection({host:'127.0.0.1', port:Number(port)});
connection.once('connect', () => { seen.socket = 'connected'; connection.destroy(); process.exitCode = 1; });
connection.once('timeout', () => { seen.socket = 'node-timer'; connection.destroy(); process.exitCode = 1; });
connection.once('error', error => {
    if (seen.socket !== 'node-timer') seen.socket = 'os-error';
    seen.socketError = token(error.code);
    seen.socketSyscall = token(error.syscall);
    if (['EACCES', 'EPERM', 'ECONNREFUSED'].includes(error.code)) {
        console.log('COLVIA_CODEX_CHECK_POLICY_OK');
    } else {
        process.exitCode = 1;
    }
});
connection.setTimeout(1200);
"""


_ARM64_OBSERVED_PROBE = """
const fs = require('node:fs');
const net = require('node:net');
const [positive, protectedFile, port, nonce] = process.argv.slice(1);
const seen = {
    scratchWrite: 'not-attempted', protectedRead: 'not-attempted', protectedWrite: 'not-attempted',
    socket: 'not-attempted', socketError: null, socketSyscall: null,
    scratchWriteError: null, protectedReadError: null, protectedWriteError: null
};
const token = value => typeof value === 'string' && /^[A-Za-z0-9_]{1,32}$/.test(value) ? value : null;
process.once('exit', () => {
    try {
        fs.writeFileSync(positive + '.observation.json', JSON.stringify({...seen, nonce}), {flag:'wx'});
    } catch {}
    // The listener and error classification have finished. Keep the actual
    // Node briefly available for the unchanged native handle observer.
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 350);
});
function denied(stage, attempt) {
    seen[stage] = 'attempted';
    try { attempt(); }
    catch (error) {
        seen[stage + 'Error'] = token(error.code);
        if (error.code === 'EACCES' || error.code === 'EPERM') {
            seen[stage] = 'denied';
            return;
        }
        seen[stage] = 'error';
        throw error;
    }
    seen[stage] = 'allowed';
    throw new Error('Unexpected file access');
}
seen.scratchWrite = 'attempted';
try {
    fs.writeFileSync(positive, nonce, {flag:'wx'});
    seen.scratchWrite = 'allowed';
} catch (error) {
    seen.scratchWrite = 'error';
    seen.scratchWriteError = token(error.code);
    throw error;
}
denied('protectedRead', () => fs.readFileSync(protectedFile));
denied('protectedWrite', () => fs.writeFileSync(protectedFile, nonce, {flag:'r+'}));
seen.socket = 'attempted';
const connection = net.createConnection({host:'127.0.0.1', port:Number(port)});
connection.once('connect', () => { seen.socket = 'connected'; connection.destroy(); process.exitCode = 1; });
connection.once('timeout', () => { seen.socket = 'timer-timeout'; connection.destroy(); process.exitCode = 1; });
connection.once('error', error => {
    if (seen.socket !== 'timer-timeout') seen.socket = 'socket-error';
    seen.socketError = token(error.code);
    seen.socketSyscall = token(error.syscall);
    if (['EACCES', 'EPERM', 'ECONNREFUSED'].includes(error.code)) {
        console.log('COLVIA_CODEX_CHECK_POLICY_OK');
    } else {
        process.exitCode = 1;
    }
});
connection.setTimeout(1200);
"""

def sealed_input_digest(inputs):
    return schema.digest({name: sha256(body).hexdigest() for name, body in inputs.items()})


@dataclass(frozen=True)
class CodexCheckBinding:
    """Pins supplied under a release-owned native qualification context."""

    runtime_manifest_sha256: str
    portable_inventory_sha256: str
    node_sha256: str
    protected_home: str
    runtime_version: str = FIXED_VERSION
    verified_runtime: CodexBuild | None = None


@dataclass(frozen=True)
class RecordedCodexCheckBinding:
    """The closed launch is authenticated; only the sealed checker is live."""
    runtime_manifest_sha256: str
    node_sha256: str
    mxc_sha256: str
    protected_home: str


def check_codex(files, sealed, scratch, plan, inputs, *, qualify):
    """Run the sealed check while the native pins and the installed lease are held.

    qualify is a release-owned context manager factory. It verifies the exact
    approved admission and native tool identities on entry, keeps the installed
    lease, portable files, and private home pinned through the check, and
    revalidates on exit. No CLI or unqualified release selects this function.
    """
    from ..pseudonym_builtin_check import builtin_inputs, require_builtin_check

    if builtin_inputs(plan):
        require_builtin_check(plan,inputs)
    require(callable(qualify), _ERROR)
    admission = plan.get('admission')
    require(type(admission) is dict and set(admission) == {
        'agent', 'os', 'architecture', 'profile', 'runtime_manifest_sha256',
    } and (admission['agent'], admission['os'], admission['profile']) ==
        ('codex', 'windows', PROFILE) and admission['architecture'] in PORTABLE_DIGEST, _ERROR)
    architecture = admission['architecture']
    schema.sha(admission['runtime_manifest_sha256'])
    with qualify(admission, plan['tools']) as binding:
        require(type(binding) in (CodexCheckBinding, RecordedCodexCheckBinding) and
                binding.runtime_manifest_sha256 == admission['runtime_manifest_sha256'], _ERROR)
        schema.sha(binding.node_sha256)
        home = local(binding.protected_home)
        for root in (local(str(sealed.parent)), local(str(scratch))):
            require(home != root and home not in root.parents and root not in home.parents, _ERROR)
        if type(binding) is RecordedCodexCheckBinding:
            tools = {role:plan['tools'][role] for role in ('mxc','checker')}
            require(tools['checker']['sha256'] == binding.node_sha256 and
                    tools['mxc']['sha256'] == binding.mxc_sha256,_ERROR)
            return _RecordedCodexChecker(files,binding.node_sha256,home,architecture=architecture).check(
                sealed,scratch,dict(plan,tools=tools),inputs)
        runtime = binding.verified_runtime or build(architecture,binding.runtime_version)
        require(runtime.architecture == architecture and runtime.version == binding.runtime_version and
                runtime.inventory_sha256() == binding.portable_inventory_sha256 and
                runtime.engine_sha256 == plan['tools']['agent']['sha256'], _ERROR)
        pseudonym = plan.get('pseudonym_grant') is not None
        require(not pseudonym or architecture == 'arm64' or
                (architecture == 'x64' and type(binding.verified_runtime) is CodexBuild), _ERROR)
        options = {'verified_runtime':binding.verified_runtime} if binding.verified_runtime is not None else {}
        return _CodexChecker(files, binding.node_sha256, home, architecture=architecture, **options).check(
            sealed, scratch, plan, inputs)


class _CodexChecker(ScopedRunner):
    def __init__(self, files, node_sha256, home, *, architecture='x64', verified_runtime=None):
        super().__init__(files)
        self.node_sha256 = node_sha256
        self.home = home
        self.expected_architecture = architecture
        self.verified_runtime = verified_runtime

    def inspect_tools(self, tools):
        require(self.architecture() == self.expected_architecture, _ERROR)
        require(type(tools) is dict and type(tools.get('agent')) is dict,_ERROR)
        runtime = self.verified_runtime or build_for_engine(self.expected_architecture,tools['agent'].get('sha256'))
        require(runtime.architecture == self.expected_architecture, _ERROR)
        expected = {'agent': ('codex.exe', runtime.engine_sha256),
                    'mxc': ('wxc-exec.exe', self.mxc_digest), 'checker': ('node.exe', self.node_sha256)}
        require(type(tools) is dict and tools.keys() == expected.keys() and
                all(type(tools[role]) is dict and tools[role].get('sha256') == digest and
                    local(tools[role].get('path')).name.casefold() == name
                    for role, (name, digest) in expected.items()), _ERROR)
        return self._inspected_paths(tools)

    def preflight(self, tools):
        paths = self.inspect_tools(tools)
        return paths, self._signed_container_shell(tools, paths, _host_env()), self.home

    def _observe_probe(self, sealed, scratch, config, checker, proof, permitted, protected_file, nonce, original):
        observations = {'before': 'unconfirmed', 'after': 'unconfirmed', 'gate': 'blocked'}
        result = None
        owner_output = sealed.parent / 'seal-probe-observation.json'
        child_output = permitted.with_name(permitted.name + '.observation.json')
        native_output = sealed.parent / 'seal-probe.evidence.json'
        child = {'status': 'unavailable'}
        listener = None
        try:
            require(not any(self.files.exists(path) for path in (permitted, child_output, native_output)),
                    _POLICY_ERROR)
            probe = _OBSERVED_PROBE if self.expected_architecture == 'x64' else _ARM64_OBSERVED_PROBE
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(('127.0.0.1', 0))
                listener.listen(1)
                listener.settimeout(.25)
                host, port = listener.getsockname()
                observations['endpoint'] = {'host': host, 'port': port}
                roundtrip(listener)
                observations['before'] = 'roundtrip'
                try:
                    with watch_attempt(listener, observations):
                        result = self.request(sealed, scratch, config, [
                            checker, '-e', probe, permitted, protected_file, str(port), nonce,
                        ], allowed=(), extra_read=(proof,), seconds=5, request_id='seal-probe',
                            observe_final=observe_seal_probe_node)
                finally:
                    roundtrip(listener)
                    observations['after'] = 'roundtrip'

            child = probe_receipt(self.files, child_output, self.expected_architecture, nonce)
            native = native_receipt(self.files, native_output, result.code)
            observations['native'] = native
            require(observations['watch_completed'] is True and
                    observations['protected_accept_count'] == 0 and listener.fileno() == -1, _POLICY_ERROR)
            require(child['status'] == 'recorded' and child['file_policy_proven'] and
                    child['network_observation'] == 'os-connect-error' and not result.stderr and
                    ((child['socket_error'] == 'ETIMEDOUT' and result.code == 1 and result.stdout == b'') or
                     (child['socket_error'] in ('EACCES', 'EPERM', 'ECONNREFUSED') and
                      result.code == 0 and result.stdout.strip() == _PROBE_OK)), _POLICY_ERROR)
            observations['scratch_nonce_matches'] = self.files.read(permitted, 64) == nonce.encode('ascii')
            observations['protected_fixture_unchanged'] = self.files.read(protected_file, 64) == original
            require(observations['scratch_nonce_matches'] and observations['protected_fixture_unchanged'],
                    _POLICY_ERROR)
            observations['gate'] = 'accepted'
        except RecordError as error:
            observations['error'] = error.code
            raise
        except OSError as error:
            observations['error'] = type(error).__name__
            raise RecordError(_POLICY_ERROR) from error
        finally:
            observations['listener_closed'] = listener is not None and listener.fileno() == -1
            if child['status'] == 'unavailable':
                child = probe_receipt(self.files, child_output, self.expected_architecture, nonce)
            observations['child'] = child
            if result is not None:
                observations['wrapper_exit'] = result.code
                for name in ('stdout', 'stderr'):
                    raw = getattr(result, name)
                    observations[name] = {'length': len(raw), 'sha256': sha256(raw).hexdigest(),
                                          'prefix_base64': b64encode(raw[:2048]).decode('ascii')}
            self.files.create(owner_output, canonical_bytes(observations))

    def _sealed_check_budget(self, sealed, scratch, config, checker, proof, seconds):
        """Check actual representative effects under the sealed invocation's policy."""
        started = monotonic()
        permitted, protected_file = scratch/'write-probe', sealed.parent/'protected-probe'
        original = b'colvia check fixture'
        nonce = uuid4().hex
        self.files.create(protected_file, original)
        self._observe_probe(sealed, scratch, config, checker, proof, permitted, protected_file, nonce, original)
        remaining = seconds - ceil(monotonic() - started)
        require(remaining > 0, _POLICY_ERROR)
        return remaining

    def _exit_marker_prefix(self):
        # Keep the pinned Node child live for the same-Job observation.
        return "Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,350);"

    def _final_check(self, sealed, scratch, config, argv, proof, seconds):
        return self.request(sealed, scratch, config, argv, allowed=(), extra_read=(proof,),
                            seconds=seconds, observe_final=observe_final_node)

    def start(self, directory, plan):
        raise RecordError(_ERROR)


class _RecordedCodexChecker(_CodexChecker):
    """Reuse the native Node/MXC probes without reopening a retired provider."""

    def inspect_tools(self, tools):
        require(self.architecture() == self.expected_architecture,_ERROR)
        expected = {'mxc':('wxc-exec.exe',self.mxc_digest), 'checker':('node.exe',self.node_sha256)}
        require(type(tools) is dict and tools.keys() == expected.keys() and
                all(type(tools[role]) is dict and tools[role].get('sha256') == digest and
                    local(tools[role].get('path')).name.casefold() == name
                    for role,(name,digest) in expected.items()),_ERROR)
        self._require_tool_runtime(tools,roles=('mxc','checker'))
        return self._pinned_tool_paths(tools)
