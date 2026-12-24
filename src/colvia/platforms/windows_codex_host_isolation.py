"""AppContainer and TCP owner observations for the private Windows Code Mode host."""
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import socket
import struct
import subprocess
from ..codec import require

_ERROR = 'scoped-git-codex-protected-host-unproven'


def need(value, label):
    require(value, _ERROR + ':' + label)


class Capabilities(C.Structure):
    _fields_ = [('sid', C.c_void_p), ('capabilities', C.c_void_p),
                ('count', W.DWORD), ('reserved', W.DWORD)]


class SidAttributes(C.Structure):
    _fields_ = [('sid', C.c_void_p), ('attributes', W.DWORD)]


def api(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = args
    return function


def get_token_blob(a, token, kind):
    count = W.DWORD()
    a.GetTokenInformation(token, kind, None, 0, C.byref(count))
    need(0 < count.value <= 65_536, 'host-token-size')
    out = C.create_string_buffer(count.value)
    a.ok(a.GetTokenInformation(token, kind, out, len(out), C.byref(count)))
    return out


def profile(a, stack, run_id, staged_image, report):
    env = C.WinDLL('userenv', use_last_error=True)
    adv = a.adv
    create = api(env, 'CreateAppContainerProfile', C.c_long, W.LPCWSTR,
                 W.LPCWSTR, W.LPCWSTR, C.c_void_p, W.DWORD, C.POINTER(C.c_void_p))
    delete = api(env, 'DeleteAppContainerProfile', C.c_long, W.LPCWSTR)
    equal = api(adv, 'EqualSid', W.BOOL, C.c_void_p, C.c_void_p)
    sid = C.c_void_p()
    name = 'ColviaCodeModeWork.' + run_id
    hr = create(name, name, 'Colvia protected Work host', None, 0, C.byref(sid))
    need(hr == 0 and sid.value, f'create-appcontainer-0x{hr & 0xffffffff:08x}')
    free = api(adv, 'FreeSid', C.c_void_p, C.c_void_p)
    stack.callback(free, sid)

    def remove():
        code = delete(name)
        report['appcontainer_profile_removed'] = code == 0
        if code:
            report['appcontainer_profile_delete_hresult'] = f'0x{code & 0xffffffff:08x}'

    stack.callback(remove)
    convert = api(adv, 'ConvertSidToStringSidW', W.BOOL, C.c_void_p, C.POINTER(W.LPWSTR))
    sid_string = W.LPWSTR()
    a.ok(convert(sid, C.byref(sid_string)))
    try:
        get_folder = api(env, 'GetAppContainerFolderPath', C.c_long, W.LPCWSTR, C.POINTER(W.LPWSTR))
        folder_string = W.LPWSTR()
        result = get_folder(sid_string, C.byref(folder_string))
        need(result == 0 and folder_string.value, f'appcontainer-folder-0x{result & 0xffffffff:08x}')
        try:
            profile_home = Path(folder_string.value)
            need(profile_home.is_absolute() and 'Packages' in profile_home.parts
                 and name.casefold() in map(str.casefold, profile_home.parts), 'appcontainer-folder-identity')
        finally:
            api(C.WinDLL('ole32'), 'CoTaskMemFree', None, C.c_void_p)(folder_string)
        for path in (() if staged_image is None else (staged_image.parent,staged_image)):
            result = subprocess.run(
                [str(Path(os.environ['SYSTEMROOT']) / 'System32' / 'icacls.exe'),
                 str(path), '/grant:r', '*' + sid_string.value + ':(RX)'],
                stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=5)
            need(result.returncode == 0, 'test-image-acl')
    finally:
        api(a.kernel, 'LocalFree', C.c_void_p, C.c_void_p)(sid_string)
    return sid, equal, profile_home


def network_policy(a, sid, equal, report):
    fw = C.WinDLL('FirewallAPI.dll', use_last_error=True)
    query = api(fw, 'NetworkIsolationGetAppContainerConfig', W.DWORD,
                C.POINTER(W.DWORD), C.POINTER(C.POINTER(SidAttributes)))
    heap = api(a.kernel, 'GetProcessHeap', W.HANDLE)()
    free = api(a.kernel, 'HeapFree', W.BOOL, W.HANDLE, W.DWORD, C.c_void_p)
    count, entries = W.DWORD(), C.POINTER(SidAttributes)()
    result = query(C.byref(count), C.byref(entries))
    need(result == 0, f'loopback-exemption-query-{result}')
    try:
        report['host_sid_has_loopback_exemption'] = any(
            equal(sid, entries[index].sid) for index in range(count.value))
    finally:
        for index in range(count.value):
            a.ok(free(heap, 0, entries[index].sid))
        if entries:
            a.ok(free(heap, 0, entries))


def identity(a, handle, job, expected_image):
    inside = W.BOOL()
    a.ok(a.IsProcessInJob(handle, job, C.byref(inside)))
    need(inside.value and a.WaitForSingleObject(handle, 0) == 258, 'owned-process-not-live-in-job')
    dates = [W.FILETIME() for _ in range(4)]
    a.ok(a.GetProcessTimes(handle, *(C.byref(date) for date in dates)))
    image = C.create_unicode_buffer(32768)
    count = W.DWORD(len(image))
    a.ok(a.QueryFullProcessImageNameW(handle, 0, image, C.byref(count)))
    need(os.path.normcase(image.value) == os.path.normcase(str(expected_image)), 'owned-process-image-differs')
    return (int(a.GetProcessId(handle)),
            (dates[0].dwHighDateTime << 32) | dates[0].dwLowDateTime)


def check_host_token(a, process, profile_sid, equal, login_home, report, *, projections=()):
    observed = a.primary_token_observation(process)
    report['host_token_flags'] = observed.record()
    need(observed.app_container and not observed.elevated, 'host-token-is-not-non-elevated-appcontainer')
    token, impersonation = W.HANDLE(), W.HANDLE()
    a.ok(a.OpenProcessToken(process, 0xA, C.byref(token)))  # QUERY | DUPLICATE
    try:
        sid = get_token_blob(a, token, 31)  # TokenAppContainerSid
        cap = get_token_blob(a, token, 30)  # TokenCapabilities
        report['host_capability_count'] = W.DWORD.from_buffer(cap).value
        report['profile_sid_matches_host_token'] = bool(equal(C.c_void_p.from_buffer(sid), profile_sid))
        need(report['host_capability_count'] == 0 and report['profile_sid_matches_host_token'],
             'host-token-capabilities-or-sid')
        duplicate = api(a.adv, 'DuplicateToken', W.BOOL, W.HANDLE, C.c_int, C.POINTER(W.HANDLE))
        impersonate = api(a.adv, 'ImpersonateLoggedOnUser', W.BOOL, W.HANDLE)
        revert = api(a.adv, 'RevertToSelf', W.BOOL)
        a.ok(duplicate(token, 2, C.byref(impersonation)))
        open_directory = api(a.kernel, 'CreateFileW', W.HANDLE, W.LPCWSTR, W.DWORD,
                             W.DWORD, C.c_void_p, W.DWORD, W.DWORD, W.HANDLE)
        a.ok(impersonate(impersonation))
        try:
            # Query only the directory-open permission. Never enumerate or read its contents.
            handle = open_directory(str(login_home), 1, 7, None, 3, 0x02000000, None)
            err = C.get_last_error()
            if handle and handle != C.c_void_p(-1).value:
                a.close(handle)
                err = 0
            for projection in projections:
                # Request only a write-capable handle on the existing approved
                # copy. Never write to the projection during startup.
                write_handle = open_directory(str(projection), 2, 7, None, 3, 0, None)
                write_error = C.get_last_error()
                if write_handle and write_handle != C.c_void_p(-1).value:
                    a.close(write_handle)
                    write_error = 0
                report['host_token_projection_write_open_winerror'] = write_error
                need(write_error == 5, 'projection-write-denial-unproven')
        finally:
            a.ok(revert())
        report['host_token_login_home_directory_open_winerror'] = err
        need(err == 5, 'login-home-denial-unproven')
    finally:
        if impersonation.value:
            a.close(impersonation.value)
        a.close(token.value)


class AppContainerProcess:
    def __init__(self, a, job, args, cwd, env, security):
        from .windows_job import command_line, environment_block
        self.a, self.job = a, job
        executable, command = command_line(args)
        self.image = Path(executable)
        self.info = a.Process()
        self.pipes = []
        inherited = []
        attributes = None
        try:
            for _ in range(3):
                self.pipes.extend(a.pipe())
            streams = (self.pipes[0], self.pipes[3], self.pipes[5])
            handles = (W.HANDLE * len(streams))(*streams)
            count = 1 + bool(security)
            size = C.c_size_t()
            a.InitializeProcThreadAttributeList(None, count, 0, C.byref(size))
            need(0 < size.value < 65_536, 'launch-attribute-list-size')
            buf = C.create_string_buffer(size.value)
            a.ok(a.InitializeProcThreadAttributeList(buf, count, 0, C.byref(size)))
            attributes = buf
            for handle in streams:
                a.ok(a.SetHandleInformation(handle, 1, 1))
                inherited.append(handle)
            a.ok(a.UpdateProcThreadAttribute(attributes, 0, 0x20002, handles,
                                             C.sizeof(handles), None, None))
            if security:
                a.ok(a.UpdateProcThreadAttribute(attributes, 0, 0x20009, C.byref(security),
                                                 C.sizeof(security), None, None))
            startup = a.ExtendedStartup()
            startup.startup.cb = C.sizeof(startup)
            startup.startup.flags = 0x100
            startup.startup.stdin, startup.startup.stdout, startup.startup.stderr = streams
            startup.attributes = C.cast(attributes, C.c_void_p)
            # SUSPENDED | UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT | DETACHED_PROCESS.
            # The protected host has explicit stdio handles and needs no Windows console.
            a.ok(a.CreateProcessW(executable, C.create_unicode_buffer(command), None, None,
                                  True, 0x00080408, C.create_unicode_buffer(environment_block(env)),
                                  str(cwd), C.byref(startup), C.byref(self.info)))
            a.ok(a.AssignProcessToJobObject(job, self.info.process))
            self.original_identity = self.identify()
            self.stdin, self.stdout, self.stderr = self.pipes[1], self.pipes[2], self.pipes[4]
        except BaseException:
            if self.info.process:
                a.ok(a.TerminateProcess(self.info.process, 1))
                need(a.WaitForSingleObject(self.info.process, 5000) == 0, 'failed-start-process-cleanup')
            self.close()
            raise
        finally:
            if attributes is not None:
                a.DeleteProcThreadAttributeList(attributes)
            for handle in inherited:
                if handle in self.pipes:
                    self.close_pipe(handle)

    def close_pipe(self, handle):
        if handle in self.pipes:
            self.a.close(handle)
            self.pipes.remove(handle)

    def close(self):
        for handle in self.pipes[:]:
            self.close_pipe(handle)
        for key in ('thread', 'process'):
            handle = getattr(self.info, key)
            if handle:
                self.a.close(handle)
                setattr(self.info, key, None)

    def identify(self):
        return identity(self.a, self.info.process, self.job, self.image)

    def resume(self):
        need(self.a.ResumeThread(self.info.thread) != 0xffffffff, 'owned-process-resume')
        self.a.close(self.info.thread)
        self.info.thread = None

    def write(self, data):
        while data:
            count = self.a.write_pipe(self.stdin, data[:65536])
            data = data[count:]


def tcp_rows(table_class):
    dll = C.WinDLL('iphlpapi', use_last_error=True)
    table = api(dll, 'GetExtendedTcpTable', W.DWORD, C.c_void_p,
                C.POINTER(W.DWORD), W.BOOL, W.ULONG, C.c_int, W.ULONG)
    count = W.DWORD()
    table(None, C.byref(count), False, socket.AF_INET, table_class, 0)
    for _ in range(3):
        need(4 <= count.value <= 4_000_000, 'tcp-table-size')
        raw = C.create_string_buffer(count.value)
        result = table(raw, C.byref(count), False, socket.AF_INET, table_class, 0)
        if result != 122:
            break
    need(result == 0, f'tcp-table-query-{result}')
    rows = struct.unpack_from('<I', raw)[0]
    need(4 + 24 * rows <= len(raw), 'tcp-table-shape')
    for index in range(rows):
        state, local, lp, remote, rp, pid = struct.unpack_from('<I4sI4sII', raw, 4 + 24*index)
        yield state, local, socket.ntohs(lp & 0xffff), remote, socket.ntohs(rp & 0xffff), pid


def tcp_owner(server, peer):
    local_ip, remote_ip = map(socket.inet_aton, (peer[0], server[0]))
    pids = [
        pid for state, local, lp, remote, rp, pid in tcp_rows(4)  # OWNER_PID_CONNECTIONS
        if (state,local,lp,remote,rp) == (5,local_ip,peer[1],remote_ip,server[1])
    ]
    need(len(pids) <= 1, 'tcp-client-owner-ambiguous')
    return pids[0] if pids else None


