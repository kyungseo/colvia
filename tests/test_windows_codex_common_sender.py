import json
from time import monotonic
from types import SimpleNamespace as NS
from unittest import TestCase, main

from colvia.codec import RecordError
from colvia.platforms import windows_codex_scoped_startup as startup
from colvia.platforms.windows_codex_startup_channel import StartupChannel, open_windows_startup_job
from test_foundation_windows_process import Pipes

class Sender(TestCase):
    def test_bounded_reply_request_and_notification(self):
        sent=[]
        def pipe(_h,data):
            count=min(len(data),5)
            sent.append(data[:count])
            return count
        channel=StartupChannel(NS(write_pipe=pipe),None,None,None,None,monotonic()+1)
        frames=[
            {"jsonrpc":"2.0","method":"initialized","params":{}},
            {"jsonrpc":"2.0","id":1,"method":"turn/start","params":{}},
            {"jsonrpc":"2.0","id":2,"result":{"success":True}},
            {"jsonrpc":"2.0","id":"callback-03","result":{"success":True}},
        ]
        for frame in frames:
            channel._send(frame)
        self.assertEqual([json.loads(s) for s in b"".join(sent).splitlines()],frames)
        sent.clear()
        for invalid in (
              {"jsonrpc":"2.0","id":True,"result":{}},
              {"jsonrpc":"2.0","id":"x"*129,"result":{}},
              {"jsonrpc":"2.0","id":3,"result":{"data":"x"*17000}},
              {"jsonrpc":"2.0","id":3,"result":{},"method":"turn/start"},
              {"jsonrpc":"2.0","id":3,"result":[]},
              {"jsonrpc":"2.0","id":3,"error":{}},
              {"jsonrpc":"2.0","id":3,"params":{}},
              {"jsonrpc":"2.0","id":3,"result":{},"extra":None}):
            with self.subTest(frame_keys=sorted(invalid)):
                with self.assertRaises(RecordError):
                    channel._send(invalid)
        self.assertFalse(sent)

    def test_rejects_history_search_and_unknown_methods_before_sending(self):
        sent = []
        channel = StartupChannel(NS(write_pipe=lambda *args: sent.append(args)),
                                 None, None, None, None, monotonic()+1)
        for method in ('thread/search', 'thread/search/stream', 'thread/search/future', 'unexpected/method'):
            for request_id in ({}, {'id':1}):
                with self.subTest(method=method, request=bool(request_id)):
                    with self.assertRaises(RecordError):
                        channel._send({'jsonrpc':'2.0','method':method,'params':{},**request_id})
                    self.assertIsNone(channel.writer)
        for frame in ({'jsonrpc':'2.0','method':'turn/start','params':{}},
                      {'jsonrpc':'2.0','method':'initialized','id':1,'params':{}}):
            with self.assertRaises(RecordError):
                channel._send(frame)
        self.assertFalse(sent)


class Receiver(TestCase):
    def test_bounded_stderr_is_recorded_without_using_or_retaining_its_bytes(self):
        stdout = b'{"id":1,"result":{"ready":true}}\n'
        diagnostic = b'private-synthetic-stderr\xff\n{"id":1,"result":{"ready":false}}\n'
        for architecture in ('x64', 'arm64'):
            with self.subTest(architecture=architecture):
                stderr = diagnostic.ljust(65536, b' ')
                api = Pipes(mode='running', out=stdout, err=stderr)
                with open_windows_startup_job((), '', {}, api=api, architecture=architecture) as channel:
                    channel.work_progress = {}
                    api.job.code = lambda: 1
                    self.assertEqual(channel.call('initialize', {}), {'ready': True})
                self.assertTrue(api.job.stopped and api.job.closed)
                self.assertTrue(channel.owned_closure_proven)
                self.assertEqual(channel.work_progress, {
                    'startup_rpc': 'initialize', 'app_server_diagnostic': 'stderr-present',
                })

    def test_stderr_does_not_replace_the_actual_account_reply(self):
        home = startup.local(r'C:\test\home')
        hello = dict(platformFamily='windows', platformOs='windows', codexHome=str(home))
        verified_hello = json.dumps(dict(id=1, result=hello)).encode() + b'\n'
        stdout = verified_hello + b'{"id":2,"result":{"account":null}}\n'
        stderr = b'{"id":2,"result":{"account":{"type":"chatgpt"}}}\n'
        api = Pipes(mode='running', out=stdout, err=stderr)
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-login-required'):
            with open_windows_startup_job((), '', {}, api=api) as channel:
                channel.work_progress = {}
                startup.inspect_startup(channel, NS(home=home, edit=home, file_worker=False))
        self.assertTrue(channel.owned_closure_proven)
        self.assertEqual(channel.work_progress['app_server_diagnostic'], 'stderr-present')
        self.assertEqual(channel.request_id, 2)

    def test_stderr_by_itself_never_supplies_a_reply_or_extends_startup(self):
        api = Pipes(out=b'', err=b'{"id":1,"result":{"ready":true}}\n')
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-startup-transport-unproven'):
            with open_windows_startup_job((), '', {}, api=api, seconds=.05) as channel:
                channel.work_progress = {}
                channel.call('initialize', {})
        self.assertTrue(channel.owned_closure_proven)
        self.assertEqual(channel.work_progress['first_refusal']['code'], 'deadline-expired')

    def test_late_stderr_overflow_is_a_refusal_even_after_a_valid_reply(self):
        class LateDiagnostics(Pipes):
            def eof(self):
                if not self.job.closed:
                    for chunk in (b'private-synthetic-diagnostic'.ljust(32768), b'x' * 32768, b'x'):
                        self.queues[self.outputs[1]].put(chunk)
                super().eof()

        api = LateDiagnostics(mode='running', out=b'{"id":1,"result":{}}\n')
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-startup-transport-unproven'):
            with open_windows_startup_job((), '', {}, api=api) as channel:
                channel.work_progress = {}
                self.assertEqual(channel.call('initialize', {}), {})
        self.assertTrue(api.job.stopped and api.job.closed)
        self.assertTrue(channel.owned_closure_proven)
        self.assertEqual(channel.work_progress['first_refusal'], {
            'stage': 'receive-transport', 'code': 'stderr-limit-exceeded',
        })
        self.assertNotIn('private-synthetic-diagnostic', json.dumps(channel.work_progress))

    def test_diagnostic_limit_guidance_for_a_saved_refusal(self):
        from pathlib import Path
        from unittest.mock import Mock, patch
        from colvia.presentation import failure, protected_interruption_message
        from colvia.scoped_git_interruption import observation

        receipt = {'version': 2, 'stage': 'preflight', 'turn_request': 'not-written',
                   'first_refusal': {'stage': 'receive-transport', 'code': 'stderr-limit-exceeded'}}
        directory = Path('synthetic-edit')
        saved = json.dumps(receipt).encode()

        def read(path, limit):
            if path == directory / 'codex-start-steps.json':
                self.assertLessEqual(len(saved), limit)
                return saved
            raise FileNotFoundError

        head = NS(ref=NS(kind='scoped-git.start', sha256='a' * 64), payload={})
        service = NS(authority=NS(root=Path('synthetic'), files=NS(read=read)),
                     edit_root=lambda _: directory, closed_start_evidence=Mock(side_effect=FileNotFoundError))
        status = observation(service, head, {'start': head, 'plan': NS(payload={'title': 'Test'})}, 'test')
        self.assertEqual(status['first_failure'], 'stderr-limit-exceeded')
        self.assertEqual(status['first_failure_step'], 'receive-transport')
        self.assertEqual(status['execution_status'], 'unknown')
        self.assertEqual(status['next_action'], 'check-work-status')
        for language, cause, keep, caution in (
            ('ko', '진단 출력이 64 KiB', '작업 사본을 보존', '종료를 확인하기 전에는'),
            ('en', 'diagnostic output exceeded 64 KiB', 'Keep the Work copy', 'Do not repeat the request until'),
        ):
            with (self.subTest(language=language),
                  patch('colvia.ui_language.ui_language', return_value=language),
                  patch('colvia.presentation.ui_language', return_value=language)):
                for message in (failure(status['first_failure']), protected_interruption_message(status)):
                    self.assertIn(cause, message)
                    self.assertIn(keep, message)
                    self.assertIn(caution, message)
                    self.assertIn('Work', message)
                pending = dict(status, cleanup_failure='scoped-git-session-closure-unproven')
                warning = '다시 실행하지 마세요' if language == 'ko' else 'do not rerun the task'
                self.assertIn(warning, protected_interruption_message(pending))

    def test_natural_or_racing_failure_is_refused_even_after_a_valid_reply(self):
        for job_mode, exit_code in (('complete', 1), ('complete', 7), ('running', 7)):
            with self.subTest(job_mode=job_mode, exit_code=exit_code):
                api = Pipes(mode=job_mode, out=b'{"id":1,"result":{}}\n', err=b'synthetic warning\n')
                with self.assertRaisesRegex(RecordError, 'scoped-git-codex-startup-transport-unproven'):
                    with open_windows_startup_job((), '', {}, api=api) as channel:
                        channel.work_progress = {}
                        api.job.code = lambda: exit_code
                        self.assertEqual(channel.call('initialize', {}), {})
                self.assertTrue(api.job.closed)
                self.assertIs(api.job.stopped, job_mode == 'running')
                self.assertTrue(channel.owned_closure_proven)
                self.assertEqual(channel.work_progress['first_refusal'], {
                    'stage': 'app-server-closure', 'code': 'app-server-nonzero-exit',
                })

    def test_unknown_exit_status_is_refused_after_controller_stop(self):
        def status_unavailable():
            raise OSError('private synthetic native detail')

        api = Pipes(mode='running', out=b'{"id":1,"result":{}}\n')
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-startup-transport-unproven'):
            with open_windows_startup_job((), '', {}, api=api) as channel:
                channel.work_progress = {}
                api.job.code = status_unavailable
                self.assertEqual(channel.call('initialize', {}), {})
        self.assertTrue(api.job.stopped and api.job.closed)
        self.assertTrue(channel.owned_closure_proven)
        self.assertEqual(channel.work_progress['first_refusal'], {
            'stage': 'app-server-closure', 'code': 'app-server-exit-status-unavailable',
        })


if __name__=="__main__":
    main(verbosity=2)
