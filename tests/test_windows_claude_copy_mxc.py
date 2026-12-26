"""In-memory Windows, TLS and Job doubles. Never launch a client or connect."""
from contextlib import ExitStack, nullcontext
from hashlib import sha256
from io import BytesIO
import json
from pathlib import PureWindowsPath
from threading import Event
import unittest
from unittest.mock import MagicMock, patch

from colvia.codec import RecordError
from colvia.execution.guards import wire_bytes
from colvia.platforms import (windows_claude_copy as runner, windows_claude_copy_mxc as mxc,
                              windows_claude_copy_mxc_policy as policy, windows_claude_copy_mxc_wire as wire)
from colvia.platforms.windows_job import JobMemberIdentity, JobSnapshot, PrimaryTokenObservation
from colvia.release_protected_tools import windows_mxc_image


class FixturePath(PureWindowsPath):
    def iterdir(self):
        return iter(())


ROOT = FixturePath('C:/trial')
PROFILE = ROOT/'claude-home'
DENIED = (ROOT/'authorities', FixturePath('C:/project'), FixturePath('C:/document/original.txt'))
AGENT = r'C:\program\claude.exe'
SESSION = 'cbbdce51-c399-4106-9fd2-7af339cbda65'
ADDRESS = str(policy._INBOUND[0][9])


def _tools(arch):
    return {'agent': {'path':AGENT, 'identity':{}, 'sha256':'b'*64},
            'mxc': {'path':r'C:\bin\wxc-exec.exe', 'identity':{}, 'sha256':windows_mxc_image(arch).sha256}}


class PolicyTests(unittest.TestCase):
    def test_network_and_temporary_environment(self):
        for arch in ('arm64', 'x64'):
            args = (ROOT/'copy'/'sdk', PROFILE, DENIED, _tools(arch))
            with patch.object(policy, '_addresses', return_value=(ADDRESS,)):
                cfg = policy.request('sdk', policy.layout(*args), runner._argv(AGENT, (), SESSION),
                                     policy.system_environment('C:/Windows', arch))
            self.assertEqual(cfg['network'], {
                'egress': {'default':'deny','allow':[{'to':[{'cidr':ADDRESS+'/32'}],
                                                      'ports':[{'protocol':'tcp','port':443}]}]},
                'ingress': {'default':'deny','hostLoopback':'deny'}})
            fs = cfg['filesystem']
            self.assertEqual(fs['readonlyPaths'], [str(args[0]/'work'), AGENT])
            self.assertEqual(fs['readwritePaths'], [str(args[0]/'scratch'), str(PROFILE)])
            self.assertEqual(fs['deniedPaths'], list(map(str, DENIED)))
            env = dict(pair.split('=',1) for pair in cfg['process']['env'])
            self.assertEqual(env['CLAUDE_CONFIG_DIR'], str(PROFILE))
            for name in ('HOME','USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP','CLAUDE_CODE_TMPDIR'):
                self.assertEqual(env[name], str(args[0]/'scratch'))
            self.assertFalse(any('PROXY' in key or 'TOKEN' in key or 'API_KEY' in key for key in env))
            pin = policy.effective_sha256(cfg)
            fs['deniedPaths'].pop()
            self.assertNotEqual(policy.effective_sha256(cfg), pin)

    def test_reject_overlapping_or_ambiguous_paths(self):
        directory = ROOT/'copy'/'sdk'
        for path in (directory, ROOT, directory/'scratch', PROFILE/'private', 'C:/program', 'C:/bin',
                     'C:/copy/../project','relative',r'\\share\drive\folder'):
            with self.subTest(path=path), self.assertRaises(RecordError):
                policy.layout(directory, PROFILE, (*DENIED, path), _tools('x64'))

    def test_individual_tls_peers_and_rejections(self):
        with patch.dict(policy.os.environ, {}, clear=True), \
                patch.object(policy.socket, 'getaddrinfo') as dns, patch.object(policy.socket, 'socket') as sock, \
                patch.object(policy.ssl, 'create_default_context') as tls:
            for peer in (None, '127.0.0.1', '10.1.1.1', '::1', '192.0.2.1'):
                dns.return_value = [(0,0,0,'',(peer,443))] if peer else []
                with self.assertRaises(RecordError):
                    policy._addresses()
            sock.assert_not_called()
            dns.return_value = [(0,0,0,'',(ADDRESS,443))]*2
            dns.reset_mock()
            for key in ('SSL_CERT_FILE', 'SSL_CERT_DIR', 'SSLKEYLOGFILE'):
                with patch.dict(policy.os.environ, {key:'unsafe'}), self.assertRaises(RecordError) as rejected:
                    policy._addresses()
                self.assertEqual(rejected.exception.code, 'scoped-git-claude-mxc-tls-environment')
            dns.assert_not_called()
            tls.assert_not_called()
            wrap = tls.return_value.wrap_socket
            stream = wrap.return_value.__enter__.return_value
            stream.getpeercert.return_value = {'verified': True}
            stream.getpeername.return_value = (ADDRESS,443)
            self.assertEqual(policy._addresses(), (ADDRESS,))
            self.assertEqual(wrap.call_args.kwargs, {'server_hostname':'api.anthropic.com'})
            sock.return_value.__enter__.return_value.connect.assert_called_once_with((ADDRESS,443))
            stream.getpeername.return_value = (ADDRESS,80)
            with self.assertRaises(RecordError):
                policy._addresses()
            wrap.side_effect = OSError()
            with self.assertRaises(RecordError):
                policy._addresses()

    def test_wire_rejects_duplicate_keys_nonfinite_or_invalid_utf8(self):
        for bad in (b'{"a":{"x":1,"x":2}}', b'{"a":NaN}', b'{"b":Infinity}', b'{"c":1e400}',
                    b'{"d":"\\ud800"}',b'{"f":"\xff"}',b'[]', b'{}{}'):
            with self.subTest(bad=bad), self.assertRaises(RecordError):
                wire._decode(bad)

    def test_catalog_limit_excludes_host_denials(self):
        from types import SimpleNamespace
        from colvia.platforms.claude_extensions import catalog, disabled_plugins
        from colvia.platforms.windows_job import command_line

        base = set(disabled_plugins())
        for names in ([], sorted(base), sorted(base) + ['more@builtin', 'next@builtin'],
                      *([f'future-{i}'.ljust(96, 'z')+'@builtin' for i in range(n)] for n in range(129))):
            with self.subTest(count=len(names), overlap=bool(base.intersection(names))):
                rows = [dict(id=name, enabled=True) for name in reversed(names)]
                plugins = catalog(SimpleNamespace(code=0, stdout=json.dumps(rows).encode()))
                argv = runner._argv(AGENT, plugins, SESSION)
                settings = json.loads(argv[argv.index('--settings')+1])
                self.assertEqual(set(settings['enabledPlugins']), base.union(names))
                self.assertTrue(all(v is False for v in settings['enabledPlugins'].values()))
                command_line(argv)
                mxc._check_sdk_args(argv, AGENT)

    def test_plugin_settings_cannot_omit_baseline_enable_or_supply_invalid_ids(self):
        from colvia.platforms.claude_extensions import disabled_plugins

        argv = runner._argv(AGENT, ('future@builtin',), SESSION)
        index = argv.index('--settings')+1
        settings = json.loads(argv[index])
        original = settings['enabledPlugins']
        one = next(iter(disabled_plugins()))
        for bad in ({key:False for key in original if key != one},
                    {**original, 'future@builtin':True}, {**original, 'future@builtin':0},
                    {**original, 'other@untrusted':False}, list(original), None):
            with self.subTest(value=bad), self.assertRaises(RecordError):
                changed = list(argv)
                changed[index] = json.dumps(dict(settings, enabledPlugins=bad), separators=(',', ':'))
                mxc._check_sdk_args(changed, AGENT)
        with self.assertRaises(RecordError):
            runner._argv(AGENT, tuple(f'future-{i}@builtin' for i in range(129)), SESSION)

    def test_no_injected_startup_payload(self):
        argv = runner._argv(AGENT, ('trial@builtin',), SESSION)
        mxc._check_sdk_args(argv, AGENT)
        for args in (argv+['unapproved'], argv[1:], [*argv[:-2], '--', 'prompt'],
                     ['other' if a=='--safe-mode' else a for a in argv]):
            with self.assertRaises(RecordError):
                mxc._check_sdk_args(args, AGENT)


class Fixture:
    """A private request and audit log with a retained fake process handle."""
    def __init__(self, kind='sdk', arch='x64'):
        self.kind, self.arch = kind, arch
        self.tools = _tools(arch)
        self.api = self
        self.ended, self.sent = Event(), Event()
        self.banner = b'{"type":"result"}\r\n' if kind == 'sdk' else b'{\r\n"loggedIn":true,\r\n"private":"never-record"\r\n}'
        self.stdin = bytearray()
        self.stderr = b''
        self.exit = 0
        self.changes = {}
        self.streams = iter(((1,2),(3,4),(5,6)))
        self.closed = []
        self.exited = self.ended.is_set
        self.token = PrimaryTokenObservation(False, True, True, False, (4,4,4))
        self.pid = 7
        self.identity = JobMemberIdentity(8, 80, sha256(AGENT.encode('utf-16-le')).hexdigest())
        self.stop = MagicMock(side_effect=self.ended.set)
        self.stdout = False

    def run(self, interact=None):
        common = dict(files=self, directory=ROOT/'copy'/self.kind, profile=PROFILE, denied=DENIED,
                      tools=self.tools, architecture=self.arch, checkpoint=lambda:None)
        with ExitStack() as stack:
            def patcher(target, key, replacement):
                stack.enter_context(patch.object(target, key, replacement))
            patcher(mxc,'Path',FixturePath)
            patcher(policy,'_addresses',lambda:(ADDRESS,))
            patcher(wire,'JobAPI',lambda:self)
            patcher(wire,'require_group_child',lambda *_:None)
            patcher(mxc,'require_windows_protection_build',lambda:None)
            patcher(mxc,'require_group_architecture',lambda a:None)
            patcher(mxc,'probe_process_container',lambda *_:None)
            patcher(mxc,'native_group_process',lambda _:self.arch)
            patcher(mxc,'opened_tool',lambda path, role, **kw: nullcontext(self.tools[role]))
            stack.enter_context(patch.dict(mxc.os.environ, {'SYSTEMROOT':r'C:\Windows'}))
            if self.kind == 'auth':
                return mxc.run_auth(**common, validate=lambda status, code:status['loggedIn'] and code==0)
            return mxc.run_sdk(**common, inputs={}, argv=runner._argv(AGENT, (), SESSION),
                               interact=interact or self._interact)

    @staticmethod
    def _interact(channel):
        channel.write({'type':'test'})
        return channel.read()['type']

    def create_private_output(self, path, payload):
        if payload:
            self.payload = payload
            self.config = json.loads(payload)

    def _log(self):
        common = dict(backend='processcontainer', tier='base-container', identity='redacted')
        def row(event, **fields):
            fields.update(self.changes.get(event, {}))
            return b'[1] '+json.dumps(dict(event='mxc.'+event, **fields),separators=(',',':')).encode()+b'\n'
        raw = row('PolicyHash', backend='processcontainer', config_schema_version='1.0.0',
                  policy_hash='sha256:'+policy.effective_sha256(self.config))
        raw += b'[1] process security environment created (processmodel.dll)\n[1] process created (PID: [1] 8[1] )\n'
        raw += row('NetworkPolicyApplied', **common, enforcement_mode='capabilities', default_policy='block',
                   proxy_port=0, firewall_rules_created=0, firewall_applied=False, status='success')
        if self.ended.is_set():
            raw += row('ProcessExited', **common, pid=8, exit_code=self.exit)
            raw += row('SandboxTornDown', **common, pid=8, status='success', firewall_rules_removed=0,
                       firewall_removal_ok=True, preserve_policy=False)
        return raw

    def state(self, handle, path):
        log = path.name=='mxc.log'
        return dict(identity=('a',1), directory=not log, size=len(self._log()) if log and self.ended.is_set() else 0, links=1)

    def read(self, limit): return self._log()[self.offset:self.offset+limit]
    def seek(self, offset): self.offset = offset
    def read_stream(self, *args): return BytesIO(self.payload)
    def _stream_handle(self, handle): return nullcontext(self)
    def directory_identity(self, path): return ['a',1]
    def opened(self, *args, **kwargs): return nullcontext(7)
    def ancestors(self, path): return nullcontext()
    def private(self, *args, **kwargs): pass
    def check_final_path(self, *args, **kwargs): pass
    def create_directory(self, path): pass
    def pipe(self): return next(self.streams)
    def start(self, args, cwd, env, streams, *, before_resume):
        before_resume(self)
        return self

    def read_pipe(self, handle, size):
        if handle == 5:
            return self.stderr
        if self.kind == 'sdk' and not self.stdout:
            self.sent.wait(.5)
        if not self.stdout:
            self.stdout = True
            return self.banner
        self.ended.wait(1)
        return b''

    def write_pipe(self, handle, raw):
        self.stdin.extend(raw[:3])
        if self.stdin.endswith(b'\n'):
            self.sent.set()
        return min(3,len(raw))

    def close(self, handle=None):
        if handle is not None:
            self.closed.append(handle)
        if handle == 2:
            self.ended.set()

    def duplicate_observation_handles(self): return self
    def matches_assigned_child(self): return True
    def creation_filetime(self): return 70
    def open_member(self, pid): return self
    def confirm_identity(self): return self.identity
    def _read_primary_token(self): return self.token
    @property
    def handle(self): return 8
    def active(self): return 0 if self.exited() else 1
    def snapshot(self): return JobSnapshot(2,0,True) if self.exited() else JobSnapshot(1,1,False)
    def exit_code(self): return self.exit
    def code(self): return self.exit


class ExchangeTests(unittest.TestCase):
    def test_reader_retries_temporary_backpressure_and_stops_on_shutdown(self):
        from queue import Full, Queue

        class Busy(Queue):
            def put(self, item, block=True, timeout=None):
                if not getattr(self, 'retried', False):
                    self.retried = True
                    if stop:
                        pipes.shutdown.set()
                    raise Full
                super().put(item, block=block, timeout=timeout)

        for stop in (False, True):
            with self.subTest(shutdown=stop):
                pipes = wire._Pipes(MagicMock())
                pipes.api.read_pipe.side_effect = [b'frame', b'']
                pipes.incoming = Busy(2)
                pipes._reader(1)
                self.assertTrue(pipes.incoming.retried)
                if stop:
                    self.assertTrue(pipes.incoming.empty())
                    self.assertEqual(pipes.api.read_pipe.call_count, 1)
                else:
                    self.assertEqual(pipes.incoming.get_nowait(), b'frame')
                    self.assertEqual(pipes.incoming.get_nowait(), b'')

    def test_pinned_pair_and_sealed_proof(self):
        for arch in ('x64','arm64'):
            auth, sdk = Fixture('auth',arch), Fixture('sdk',arch)
            ok, first = auth.run()
            self.assertIs(ok, True)
            self.assertNotIn('never-record',str(first))
            self.assertEqual(auth.stdin,b'')
            result, second = sdk.run()
            self.assertEqual(result,'result')
            self.assertEqual(bytes(sdk.stdin),wire_bytes({'type':'test'})+b'\n')
            self.assertEqual(sorted(sdk.closed),[1,2,3,4,5,6])
            self.assertNotIn('trial',str(second))
            self.assertNotEqual(first['policy_sha256'],second['policy_sha256'])
            runner._verify_evidence(dict(plugins=[], auth=first, sdk=second, argv_sha256=second['argv_sha256']),
                                    sdk.tools, arch, SESSION)
            for change in ({'exit':False},{'policy_applied':1},{'user':'x'},{'teardown':False},
                           {'job':dict(second['job'],active=1)}, {'policy_sha256':'bad'}, {'streams_complete':False}):
                with self.subTest(change=change), self.assertRaises(RecordError):
                    mxc.verify_proof(dict(second,**change), kind='sdk', tools=sdk.tools, architecture=arch)

    def test_bad_policy_or_child_never_reaches_payload(self):
        for event, fields in (('PolicyHash',{'policy_hash':'sha256:'+'a'*64}),
                              ('NetworkPolicyApplied',{'status':'failure'}),
                              ('NetworkPolicyApplied',{'firewall_applied':True})):
            job = Fixture()
            job.changes[event] = fields
            with self.assertRaises(RecordError):
                job.run()
            self.assertEqual(job.stdin,b'')
            job.stop.assert_called_once()
        job = Fixture()
        job.token = PrimaryTokenObservation(True, True, True, False, (4,4,4))
        with self.assertRaises(RecordError):
            job.run()
        self.assertEqual(job.stdin,b'')

    def test_reject_incomplete_or_following_output_and_exits(self):
        for extra in (b'\n',b'{}',b'{}\n'):
            job = Fixture()
            job.banner += extra
            with self.assertRaises(RecordError):
                job.run()
        for event, fields in (('ProcessExited',{'exit_code':1}),('SandboxTornDown',{'status':'failure'})):
            job = Fixture()
            job.changes[event] = fields
            with self.assertRaises(RecordError):
                job.run()
        job = Fixture()
        job.stderr = b'private error'
        with self.assertRaisesRegex(RecordError,'stream-unproven'):
            job.run()

    def test_fast_auth_must_have_observed_a_live_token(self):
        job = Fixture('auth')
        connect = wire._Pipes.connect
        def after_exit(*args):
            job.ended.set()
            return connect(*args)
        with patch.object(wire._Pipes,'connect',after_exit):
            self.assertTrue(job.run()[0])
        job = Fixture('auth')
        job.ended.set()
        with self.assertRaises(RecordError):
            job.run()

    def test_indeterminate_pipe_and_job_closure_are_not_swallowed(self):
        job = Fixture()
        close = job.close
        def fail_close(handle=None):
            close(handle)
            if handle == 2:
                raise OSError()
        job.close = fail_close
        with self.assertRaisesRegex(RecordError,'windows-pipe-closure-unknown'):
            job.run()
        job = Fixture()
        job.stop.side_effect = OSError()
        with self.assertRaisesRegex(RecordError,'windows-child-closure-unknown'):
            job.run(lambda _: (_ for _ in ()).throw(RecordError('process-cancelled')))

    def test_cancel_before_reply_proves_closure(self):
        job = Fixture()
        with self.assertRaisesRegex(RecordError,'process-cancelled'):
            job.run(lambda _: (_ for _ in ()).throw(RecordError('process-cancelled')))
        job.stop.assert_called_once()
        self.assertEqual(sorted(job.closed), [1,2,3,4,5,6])
