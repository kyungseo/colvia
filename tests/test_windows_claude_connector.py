"""Windows Claude local connector checks without a provider turn."""

from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import json
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.platforms import windows_scoped_git as scoped
from colvia.platforms.process import ProcessResult
from colvia.platforms.windows_claude_worker import Conversation
from colvia.platforms.windows_scoped_git_audit import _trace_calls


SESSION = 'bbe7ebd2-fb24-4b70-b9a8-ff852ff55de7'
CURRENT = '2.1.340 (Claude Code)'
FALLBACK = '2.1.333 (Claude Code)'


class WindowsClaudeVersionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd()/'synthetic-claude'
        self.agent = self.root/'claude.exe'
        self.shell = self.root/'powershell.exe'
        self.home = self.root/'private-login'
        self.tools = {'agent': {'path': str(self.agent)}}
        self.paths = {'agent': self.agent}
        self.auth = {'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty',
                     'configDirectory': str(self.home)}
        self.runner = scoped.ScopedRunner(Mock())

    def preflight(self, observed, selected, *, code=0):
        provisioned = Mock()
        provisioned.claude_version.return_value = selected
        self.provisioned = provisioned
        self.provider_run = Mock(side_effect=[
            ProcessResult(code, (observed+'\n').encode(), b''),
            ProcessResult(0, json.dumps(self.auth).encode(), b''),
        ])
        with (patch.object(self.runner, '_provisioned_tools', return_value=provisioned),
              patch.object(self.runner, 'inspect_tools', return_value=self.paths),
              patch.object(self.runner, '_pin', return_value=nullcontext()),
              patch.object(self.runner, '_signed_container_shell', return_value=self.shell),
              patch.object(self.runner, '_claude_runtime', return_value=({'CLAUDE_CONFIG_DIR': str(self.home)}, self.home)),
              patch('colvia.platforms.windows_group_workers.claude_managed_absent'),
              patch.object(scoped, '_host_env', return_value={}), patch.object(scoped, 'run', self.provider_run)):
            return self.runner._claude_preflight(self.tools)

    def test_managed_version_must_match_before_authentication(self):
        self.assertEqual(self.preflight(CURRENT, CURRENT), (self.paths, self.shell, self.home, CURRENT))
        self.provisioned.verify_selected.assert_called_once_with(self.tools)
        self.provisioned.claude_version.assert_called_once_with(self.agent)
        self.assertEqual([call.args[0][1:] for call in self.provider_run.call_args_list],
                         [['--version'], ['auth', 'status']])
        for observed, selected, exit_code in [(FALLBACK, CURRENT, 0), (CURRENT, CURRENT, 1),
                (CURRENT+' extra', CURRENT, 0), (FALLBACK, '', 0), (CURRENT, None, 0)]:
            with self.subTest(observed=observed, selected=selected, exit_code=exit_code):
                with self.assertRaisesRegex(RecordError, 'scoped-git-agent-version-unqualified'):
                    self.preflight(observed, selected, code=exit_code)
                self.assertEqual(self.provider_run.call_count, 1)
        self.assertEqual(self.preflight(FALLBACK, None)[-1], FALLBACK)

    def test_version_does_not_substitute_for_login_or_its_directory(self):
        self.auth['configDirectory'] = str(self.root/'regular-login')
        with self.assertRaisesRegex(RecordError, 'scoped-git-session-policy-unproven'):
            self.preflight(CURRENT, CURRENT)
        self.auth['loggedIn'] = False
        with self.assertRaisesRegex(RecordError, 'scoped-git-agent-login-required'):
            self.preflight(CURRENT, CURRENT)

    def test_version_refusal_preserves_the_first_failure_without_launching(self):
        code = 'scoped-git-agent-version-unqualified'
        with (patch.object(self.runner, 'prepare_start', side_effect=RecordError(code)),
              patch.object(scoped, 'JobAPI') as job):
            receipt = self.runner.start(self.root, {'tools': self.tools})
        self.assertEqual(receipt, {'closed': True, 'protected': False, 'child': 'not-launched',
                                   'reason': 'launch-preflight-failed', 'first_failure': code})
        job.assert_not_called()

    def test_closed_session_reports_the_observed_version(self):
        directory = self.root/'run'
        self.runner.files.read_stream.side_effect = lambda path, limit: nullcontext(BytesIO(b'policy'))
        self.runner.files.read.side_effect = lambda path, limit: b'probe' if path.name=='probe-receipt.json' else b'policy'
        config = {'session': SESSION, 'edit': str(directory/'editing'), 'auth_root': str(self.home),
                  'audit': str(directory/'audit')}
        pinned = ((directory/'settings.json', b'policy'),)
        job = Mock(**{'exited.return_value': True, 'active.return_value': 0, 'code.return_value': 0})
        with (patch.object(self.runner, 'prepare_start', return_value=(config, [str(self.agent)], pinned, b'probe', CURRENT)),
              patch.object(self.runner, '_pin', return_value=nullcontext()),
              patch.object(self.runner, '_claude_runtime', return_value=({}, self.home)),
              patch.object(scoped, 'JobAPI', return_value=SimpleNamespace(start=Mock(return_value=job))),
              patch.object(scoped, '_ClaudeLoginExpiry', return_value=SimpleNamespace(observe=lambda now: None)),
              patch.object(scoped.audit, 'verify', return_value={'count': 0})):
            receipt = self.runner.start(directory, {'tools': self.tools})
        self.assertEqual(receipt['agent_version'], CURRENT)
        self.assertIs(receipt['protected'], True)
        self.assertIs(receipt['closed'], True)
        job.close.assert_called_once()


class WindowsClaudeTranscriptTests(unittest.TestCase):
    def test_only_the_bound_transcript_uses_extended_native_observation(self):
        from colvia.platforms import windows_scoped_git_audit as audit
        from colvia.storage.windows import local_path

        windows_path = r'C:\Users\fixture\claude-home\projects' + '\\' + 'work-' + 'a'*210
        windows_path += '\\' + SESSION + '.jsonl'
        with self.assertRaisesRegex(RecordError, 'windows-local-path-required'):
            local_path(windows_path)
        self.assertEqual(audit.transcript_spelling(windows_path), windows_path)
        for unsafe in ('relative.jsonl', r'\\server\workspace\trace.jsonl',
                       r'C:\workspace\..\trace.jsonl', r'C:\workspace\NUL.jsonl'):
            with self.subTest(unsafe=unsafe):
                with self.assertRaises(RecordError):
                    audit.transcript_spelling(unsafe)

        approved = Path.cwd() / 'fake-private-auth'
        safe = approved / 'projects' / 'fixture' / (SESSION + '.jsonl')
        outside = approved.parent / 'other-auth' / 'projects' / 'fixture' / safe.name
        config = {'session': SESSION, 'auth_root': str(approved)}
        files = Mock()
        for rejected in (outside, safe.with_name('foreign.jsonl')):
            with self.subTest(rejected=rejected):
                files.read.return_value = json.dumps(str(rejected)).encode()
                with patch.object(audit, '_read_transcript') as reader:
                    with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
                        audit.verify(files, approved / 'audit', config, Mock())
                reader.assert_not_called()

        with (patch.object(audit, 'sys', SimpleNamespace(platform='win32')),
              patch('colvia.platforms.windows_observation.Observer') as observer):
            observer.return_value.read_file.return_value = b'fixture'
            self.assertEqual(audit._read_transcript(files, safe), b'fixture')
            observer.assert_called_once_with(files=files)
            observer.return_value.read_file.assert_called_once_with(
                safe, audit._TRACE_LIMIT, spellings=audit.transcript_spelling, extended=True
            )


class WindowsClaudeNoticesTests(unittest.TestCase):
    def rate(self, status='allowed', **changes):
        return {'type': 'rate_limit_event', 'session_id': SESSION, 'uuid': SESSION,
                'rate_limit_info': {'status': status, 'utilization': .05, 'overageStatus': 'rejected'},
                **changes}

    def audit(self, *rows):
        raw = b''.join(json.dumps(row).encode()+b'\n' for row in rows)
        return _trace_calls(raw, SESSION, {'Edit': {'approved.txt'}})

    def edit(self, path='approved.txt'):
        return {'type': 'assistant', 'sessionId': SESSION, 'notice_field': {'new': 'data'},
                'message': {'content': [{'type': 'tool_use', 'name': 'Edit',
                            'id': 'toolu_edit', 'input': {'file_path': path}}]}}

    def test_transcript_ignores_informational_rows_and_preserves_rejections(self):
        status = {'type': 'system', 'subtype': 'notification', 'sessionId': SESSION, 'new': [1, 2]}
        shaped = self.rate('allowed_warning')
        shallow = {'type': 'rate_limit_event', 'sessionId': SESSION, 'utilization': .05}
        self.assertEqual(self.audit(status, shaped, self.edit(), shaped, shallow, status), {})
        for failure in (self.rate('rejected'), self.rate(session_id='foreign'),
                        self.rate(rate_limit_info=None), self.rate(rate_limit_info={'status': 'maybe'}),
                        {**shallow, 'status': 'rejected'},
                        {**self.edit(), 'isApiErrorMessage': True},
                        {**self.edit(), 'session_id': 'foreign'},
                        {'type': 'result', 'session_id': SESSION, 'subtype': 'error', 'is_error': True},
                        {'type': 'result', 'session_id': SESSION, 'subtype': 'success'}):
            with self.subTest(failure=failure):
                with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
                    self.audit(self.edit(), failure)
        with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
            self.audit(status, self.edit('outside.txt'))

    def test_worker_notices_neither_authorize_tools_nor_complete_a_turn(self):
        root = Path.cwd()
        worker = Conversation(root, [root/'approved.txt'], SESSION, 'synthetic prompt')
        init = {'type': 'system', 'subtype': 'init', 'session_id': SESSION, 'cwd': str(root),
                'tools': ['Read', 'Edit', 'Write'], 'mcp_servers': [], 'permissionMode': 'manual'}
        info = {'type': 'system', 'subtype': 'status', 'session_id': SESSION, 'status': 'requesting'}
        success = {'type': 'result', 'subtype': 'success', 'session_id': SESSION, 'is_error': False}
        self.assertIsNone(worker.receive(init))
        for row in (info, self.rate(), self.rate(), info):
            self.assertIsNone(worker.receive(row))
        self.assertEqual(worker.calls, {})
        self.assertFalse(worker.result)
        request = {'type': 'control_request', 'session_id': SESSION, 'request_id': 'local-call',
                   'request': {'subtype': 'can_use_tool', 'tool_name': 'Write',
                               'input': {'file_path': str(root/'outside.txt')}}}
        self.assertEqual(worker.receive(request)['response']['response']['behavior'], 'deny')
        for failure in (self.rate('rejected'), self.rate(rate_limit_info=None), {**info, 'session_id': 'foreign'},
                        {**request, 'session_id': 'foreign'}, {**success, 'is_error': None},
                        {**success, 'is_error': True}, {**success, 'subtype': 'error'}):
            with self.subTest(failure=failure):
                with self.assertRaisesRegex(RecordError, 'group-worker-turn-incomplete'):
                    worker.receive(failure)
        self.assertFalse(worker.result)
        self.assertIsNone(worker.receive(success))
        self.assertTrue(worker.result)


if __name__ == '__main__':
    unittest.main()
