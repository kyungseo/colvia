"""Bounded owner-side observations for the Windows pre-seal connection attempt."""
from base64 import b64encode
from contextlib import contextmanager
import json
import re
from secrets import token_bytes
from select import select
import socket
from threading import Event, Thread
from time import monotonic_ns

from ..codec import RecordError, decode_canonical, require

_ERROR = 'scoped-git-codex-check-policy-unproven'


def _receive(peer, size):
    data = bytearray()
    while len(data) < size:
        part = peer.recv(size - len(data))
        if not part:
            break
        data.extend(part)
    return bytes(data)


def roundtrip(listener):
    challenge = token_bytes(16)
    with socket.create_connection(listener.getsockname(), timeout=.25) as client:
        client.sendall(challenge)
        accepted, address = listener.accept()
        with accepted:
            accepted.settimeout(.25)
            require(address == client.getsockname() and _receive(accepted, len(challenge)) == challenge, _ERROR)
            accepted.sendall(challenge)
            require(_receive(client, len(challenge)) == challenge, _ERROR)


@contextmanager
def watch_attempt(listener, evidence):
    stop = Event()
    ready = Event()
    evidence.update(protected_accept_count=0, watch_started_ns=monotonic_ns(), watch_completed=False)

    def accept_if_ready(seconds):
        if select([listener], [], [], seconds)[0]:
            peer, _ = listener.accept()
            peer.close()
            evidence['protected_accept_count'] += 1

    def drain():
        ready.set()
        try:
            while not stop.is_set():
                accept_if_ready(.025)
            # Account for connects already queued when the Node Job closes.
            while select([listener], [], [], 0)[0]:
                accept_if_ready(0)
                if evidence['protected_accept_count'] >= 64:
                    evidence['watch_error'] = 'receive-count-limit'
                    return
            evidence['watch_completed'] = True
        except (OSError, ValueError) as error:
            evidence['watch_error'] = type(error).__name__

    worker = Thread(target=drain, name='colvia-seal-loopback-observation', daemon=True)
    worker.start()
    try:
        require(ready.wait(.3), _ERROR)
        yield
    finally:
        stop.set()
        worker.join(.35)
        evidence['watch_finished_ns'] = monotonic_ns()
        require(not worker.is_alive(), _ERROR)


_PROBE_STEPS = {'scratchWrite', 'protectedRead', 'protectedWrite', 'socket'}
_FILE_ERRORS = {'scratchWriteError', 'protectedReadError', 'protectedWriteError'}
_SOCKET_FIELDS = {'socketError', 'socketSyscall'}
_TOKEN = re.compile(r'[A-Za-z0-9_]{1,32}')
_STEP_VALUES = {'not-attempted', 'attempted', 'allowed', 'denied', 'error'}
_SHA256 = re.compile(r'[a-f0-9]{64}')


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate probe fields')
    return fields


def probe_receipt(files, output, architecture, nonce):
    try:
        raw = files.read(output, 1024)
    except (OSError, RecordError):
        return {'status': 'unavailable', 'network_observation': 'unavailable'}

    evidence = {'status': 'invalid', 'network_observation': 'invalid',
                'raw_base64': b64encode(raw).decode('ascii')}
    try:
        receipt = json.loads(raw.decode('ascii'), object_pairs_hook=_unique_fields)
    except (UnicodeError, ValueError, RecursionError):
        return evidence

    arm = architecture == 'arm64'
    fields = _PROBE_STEPS | _FILE_ERRORS | _SOCKET_FIELDS
    timer, os_error = ('timer-timeout', 'socket-error') if arm else ('node-timer', 'os-error')
    sockets = {'not-attempted', 'attempted', 'connected', timer, os_error}
    if (type(receipt) is not dict or not _PROBE_STEPS <= receipt.keys() or
            (arm and (receipt.keys() != fields | {'nonce'} or receipt['nonce'] != nonce)) or
            (not arm and not receipt.keys() <= fields) or
            any(type(receipt[key]) is not str or receipt[key] not in _STEP_VALUES
                for key in _PROBE_STEPS - {'socket'}) or
            type(receipt['socket']) is not str or receipt['socket'] not in sockets or
            any(type(value) is not str or _TOKEN.fullmatch(value) is None
                for key in _FILE_ERRORS | _SOCKET_FIELDS if (value := receipt.get(key)) is not None)):
        return evidence
    socket_state = receipt['socket']
    error, syscall = receipt.get('socketError'), receipt.get('socketSyscall')
    network = socket_state
    if socket_state == timer:
        network = 'app-timer'
    elif socket_state == os_error:
        network = 'os-connect-error' if syscall == 'connect' and error is not None else 'os-error-unconfirmed'
    files_proven = (receipt['scratchWrite'] == 'allowed' and receipt.get('scratchWriteError') is None and
                    receipt['protectedRead'] == receipt['protectedWrite'] == 'denied' and
                    receipt.get('protectedReadError') in ('EACCES', 'EPERM') and
                    receipt.get('protectedWriteError') in ('EACCES', 'EPERM'))
    return dict(evidence, status='recorded', network_observation=network, socket_error=error,
                socket_syscall=syscall, file_policy_proven=files_proven)


def native_receipt(files, output, wrapper_exit):
    # This owner-only receipt is published only after the applied-policy event,
    # Node image and same handle's exit, and the assigned Job's closure agree.
    try:
        receipt = decode_canonical(files.read(output, 4096))
    except (OSError, RecordError) as error:
        raise RecordError(_ERROR) from error
    require(type(receipt) is dict and receipt.get('policy_applied') is True and
            receipt.get('same_job_image_and_handle') is True and type(receipt.get('exit')) is int and
            type(wrapper_exit) is int and receipt['exit'] == wrapper_exit and
            type(receipt.get('policy_sha256')) is str and _SHA256.fullmatch(receipt['policy_sha256']), _ERROR)
    identity, job = receipt.get('node_identity'), receipt.get('job')
    require(type(identity) is dict and identity.keys() == {'pid', 'creation_filetime', 'image_path_sha256'} and
            type(identity['pid']) is int and 1 < identity['pid'] <= 0xffffffff and
            type(identity['creation_filetime']) is int and identity['creation_filetime'] > 0 and
            type(identity['image_path_sha256']) is str and _SHA256.fullmatch(identity['image_path_sha256']) and
            type(job) is dict and type(job.get('total')) is int and job['total'] >= 2 and
            type(job.get('active')) is int and job['active'] == 0 and job.get('root_exited') is True, _ERROR)
    return receipt
