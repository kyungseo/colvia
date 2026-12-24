"""Own one authenticated local transport for the release-pinned Code Mode host."""

from contextlib import ExitStack
from hashlib import file_digest
import os
from pathlib import Path
from secrets import token_hex
import shutil
import socket
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from time import monotonic, sleep

from ..codec import RecordError, require
from .windows_codex_host_isolation import (
    AppContainerProcess, Capabilities, check_host_token, identity, network_policy, profile,
    tcp_owner, tcp_rows,
)
from .windows_codex_native_inputs import hold_native_file


_ERROR = 'scoped-git-codex-protected-host-unproven'
_CLOSURE = 'scoped-git-codex-protected-host-closure-unproven'
_H2_PREFACE = b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'
_BUFFER = 65536
_STARTUP_DIRECTION_BYTES = 16 * 1024 * 1024
_CONNECT_SECONDS = 3
_IO_SECONDS = 30


def allowed_peer(sock, app_child, app_image, app_identity, *, owner=tcp_owner,
                 identify=identity, expired=lambda: False):
    """Read only kernel metadata. An unknown or changed owner cannot supply bytes."""
    local, peer = sock.getsockname(), sock.getpeername()
    if local[0] != '127.0.0.1' or peer[0] != '127.0.0.1':
        return False
    for _ in range(10):
        if expired():
            return False
        found = owner(local, peer)
        if found is not None:
            return (found == app_identity[0] and
                    identify(app_child.api, app_child.process, app_child.job, app_image) == app_identity)
        sleep(.02)
    return False


def copy_pinned_host(source, image, size, digest):
    with open(source, 'rb') as input_file, image.open('xb') as output:
        shutil.copyfileobj(input_file, output, _BUFFER)
    with image.open('rb') as stream:
        require(image.stat().st_size == size and file_digest(stream,'sha256').hexdigest() == digest, _ERROR)


class ProtectedHost:
    def __init__(self, files, launch, resources: ExitStack):
        self.files = files
        self.launch = launch
        self.resources = resources
        self.app = self.host = self.deadline = self.connection = self.expected_app = None
        self.disconnected = Event()
        self.work_turn_started = False
        self.stopped = Event()
        self.failed = Event()
        self.lock = Lock()
        self.threads = []
        self.pending_connections = set()
        self.report = {'before_body_rejected': 0, 'to_host_bytes': 0, 'from_host_bytes': 0}
        self.listener = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(8)
        self.listener.settimeout(.20)
        self.endpoint = self.listener.getsockname()
        self.url = f'http://127.0.0.1:{self.endpoint[1]}'

    def attach(self, child, deadline):
        require(self.host is None, _ERROR)
        self.app = child
        self.deadline = deadline
        executable = Path(str(self.launch.executable))
        self.expected_app = identity(child.api, child.process, child.job, executable)
        architecture = self.launch.architecture
        require(architecture=='x64' or (architecture=='arm64' and self.launch.file_worker),_ERROR)
        relative, size, digest = next(row for row in self.launch.runtime.core
                                      if row[0]=='bin/codex-code-mode-host.exe')
        source = executable.parent.parent.joinpath(*relative.split('/'))
        # Keep the image outside the editor's read/write grants. A reused
        # installation must already permit the isolated boot; never edit its ACL.
        staged_image = None
        image = source
        if not self.launch.portable_in_place:
            parent = Path(str(self.launch.scratch.parent))
            folder = self.resources.enter_context(TemporaryDirectory(prefix='cm-', dir=parent))
            staged_image = image = Path(folder)/source.name
            copy_pinned_host(source,image,size,digest)
        sid, equal, home = profile(child.api,self.resources,token_hex(8),staged_image,self.report)
        self.resources.enter_context(hold_native_file(self.files,image,size,digest,image=True,architecture=architecture))
        network_policy(child.api, sid, equal, self.report)
        require(self.report.get('host_sid_has_loopback_exemption') is False, _ERROR)
        original_env = dict(self.launch.environment)
        env = {name: original_env[name] for name in ('SYSTEMROOT','WINDIR','PATH') if name in original_env}
        env.update(LOCALAPPDATA=str(home),TEMP=str(home/'Temp'),TMP=str(home/'Temp'),RUST_LOG='off')
        cwd = home if self.launch.portable_in_place else image.parent
        try:
            host = AppContainerProcess(child.api,child.job,[str(image),'--listen','grpc+stdio://'],
                                       cwd,env,Capabilities(sid,None,0,0))
        except PermissionError as error:
            if self.launch.portable_in_place:
                raise RecordError('scoped-git-codex-host-in-place-unavailable') from error
            raise
        self.host = host
        self.resources.callback(host.close)
        projections = self.launch.writes if self.launch.file_worker else ()
        if self.launch.namespace_plan_sha256 is not None:
            projections = (*projections, self.launch.namespace_marker)
        check_host_token(child.api, host.info.process, sid, equal, self.launch.home, self.report,
                         projections=projections)
        self.report['host_pid'], self.report['host_creation_filetime'] = host.original_identity
        self.report['owned_app_pid'], self.report['owned_app_creation_filetime'] = self.expected_app
        self.worker('host.accept', self.accept)
        self.worker('host.stderr', self.drain_stderr)
        host.resume()

    def worker(self, check, operation):
        def run():
            try:
                operation()
            except (OSError, RecordError, RuntimeError):
                with self.lock:
                    if not self.stopped.is_set():
                        self.report.setdefault('first_failure_check', check)
                        self.failed.set()
        thread = Thread(target=run, daemon=True)
        with self.lock:
            self.threads.append(thread)
        thread.start()

    def begin_work_turn(self):
        require(self.host is not None and not self.work_turn_started and not self.expired(), _ERROR)
        self.work_turn_started = True

    def expired(self):
        return (self.stopped.is_set() or self.failed.is_set()
                or (not self.work_turn_started and monotonic() >= self.deadline))

    def check_connected(self):
        self.check()
        if self.disconnected.is_set():
            raise RecordError('scoped-git-codex-connection-closed')

    def accept(self):
        while not self.expired():
            try:
                sock, _ = self.listener.accept()
            except TimeoutError:
                continue
            try:
                approved = allowed_peer(sock,self.app,Path(str(self.launch.executable)),
                                        self.expected_app,expired=self.expired)
                with self.lock:
                    if self.expired() or not approved:
                        self.report['before_body_rejected'] += 1
                        sock.close()
                        continue
                    if len(self.pending_connections) >= 4:
                        sock.close()
                        self.report.setdefault('first_failure_check', 'host.pending-peers')
                        self.failed.set()
                        return
                    self.pending_connections.add(sock)
                sock.settimeout(_CONNECT_SECONDS)
                self.worker('host.peer', lambda sock=sock: self.serve_peer(sock))
            except BaseException:
                sock.close()
                raise

    def pair_is_live(self):
        host = self.host
        require(host is not None and not self.failed.is_set() and
                host.identify() == host.original_identity, _ERROR)
        return host.original_identity[0]

    def check(self):
        if self.failed.is_set():
            error = RecordError(_ERROR)
            error.check = self.report.get('first_failure_check')
            raise error

    def serve_peer(self, sock):
        try:
            prefix = bytearray()
            while len(prefix) < len(_H2_PREFACE):
                part = sock.recv(len(_H2_PREFACE)-len(prefix))
                require(part and not self.expired(), _ERROR)
                prefix.extend(part)
            self.handle_stream(sock,bytes(prefix))
        finally:
            with self.lock:
                self.pending_connections.discard(sock)
                sock.close()

    def handle_stream(self,sock,prefix):
        require(prefix == _H2_PREFACE, _ERROR)
        with self.lock:
            require(self.connection is None and not self.expired(), _ERROR)
            self.connection = sock
        self.host.write(bytes(prefix))
        self.report['to_host_bytes'] = len(prefix)
        sock.settimeout(_IO_SECONDS)
        self.worker('host.response', self.from_host)
        while not self.expired():
            try:
                raw = sock.recv(_BUFFER)
            except TimeoutError:
                if not self.work_turn_started:
                    raise
                # A live admitted provider can be quiet while it works.
                continue
            if not raw:
                self.disconnected.set()
                return
            delivered = self.report['to_host_bytes'] + len(raw)
            require(self.work_turn_started or delivered <= _STARTUP_DIRECTION_BYTES, _ERROR)
            self.host.write(raw)
            self.report['to_host_bytes'] = delivered

    def from_host(self):
        while not self.expired():
            raw = self.host.a.read_pipe(self.host.stdout, _BUFFER)
            if not raw:
                self.disconnected.set()
                return
            delivered = self.report['from_host_bytes'] + len(raw)
            require(self.work_turn_started or delivered <= _STARTUP_DIRECTION_BYTES, _ERROR)
            self.connection.sendall(raw)
            self.report['from_host_bytes'] = delivered

    def drain_stderr(self):
        size = 0
        while not self.expired():
            raw = self.host.a.read_pipe(self.host.stderr, _BUFFER)
            if not raw:
                return
            size += len(raw)
            require(size <= _BUFFER, _ERROR)

    def stop_transport(self):
        self.stopped.set()
        self.listener.close()
        with self.lock:
            for sock in tuple(self.pending_connections):
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                sock.close()

    def confirm_closed(self):
        """The normal startup-channel path has already stopped the entire Job."""
        host = self.host
        if host is None:
            return
        require(host.a.WaitForSingleObject(host.info.process, 0) == 0, _CLOSURE)
        until = monotonic()+2
        with self.lock:
            workers = tuple(self.threads)
        for worker in workers:
            worker.join(max(0, until-monotonic()))
        require(not any(worker.is_alive() for worker in workers), _CLOSURE)
        address, port = socket.inet_aton(self.endpoint[0]), self.endpoint[1]
        require(not any(state in (2,3,4,5,8) and (address,port) in ((local,lp),(remote,rp))
                        for state,local,lp,remote,rp,_pid in tcp_rows(5)), _CLOSURE)
        require(self.listener.fileno() == -1 and
                not self.pending_connections and
                (self.connection is None or self.connection.fileno() == -1), _CLOSURE)
        self.report['host_closed'] = True
        self.report['remaining_active_tcp'] = 0

