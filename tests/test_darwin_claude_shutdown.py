"""Exercise the installed Claude turn and native cleanup with synthetic frames."""

import errno
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from colvia.codec import RecordError
from colvia.platforms import darwin_claude_installed as installed
from colvia.platforms import darwin_scoped_native as native
from colvia.platforms.darwin_claude_startup import READ_ERROR, USAGE_LIMITED
from colvia.platforms.darwin_managed_policy import LOGIN_REQUIRED
from colvia.platforms.darwin_scoped_process import AppliedPolicy, DarwinScopedProcess, ProcessPolicy
from colvia.scoped_git_interruption import Interruption, note_native_failure


class ClaudeShutdownTests(unittest.TestCase):
    def setUp(self):
        self.session = str(uuid4())
        self.retry = dict(type='system', subtype='api_retry', session_id=self.session,
                          uuid=str(uuid4()), attempt=1, max_retries=2, retry_delay_ms=1,
                          error='authentication_failed', error_status=401)

    def attempt(self, event, *, cleanup=True):
        deployment = native.NativePolicy('a'*64, 'b'*64)
        launch = installed.Launch('claude-code', self.session, Path('.'), Path('.'), Path('.'),
                                  (), (), ('provider',), (), b'', 'c'*64, b'', b'', in_place=True)
        tools = {'agent': {'path':'provider', 'sha256':'d'*64}}
        backend = Mock(claude_owned_argv=None)
        processes = Mock()
        child = Mock()
        def spawn(kind, request, policy, tools, deadline, start):
            process = start(launch.argv, cwd=launch.cwd, env={})
            return native.BoundChild(process, Mock(), Mock())
        def start(*args, register, **kw):
            register(child)
            return child
        processes.launch.side_effect = start
        backend.spawn.side_effect = spawn
        port = installed.DarwinClaudeInstalledPort(backend, editor_policy=deployment,
                                                    checker_policy=deployment, processes=processes)
        with (patch.object(native, 'admit_claude_management'),
              patch.object(native.BoundGoal, 'digest', return_value='e'*64),
              patch.object(native, 'DarwinScopedProcess') as owner,
              patch.object(installed, 'DarwinClaudeChannel') as channel,
              patch.object(installed, 'ClaudeOwnedTurn') as turn):
            def begin(fixtures, progress):
                progress('claude-provider-initialized')
                if isinstance(event, Exception):
                    raise event
                lines = channel.call_args.kwargs['json_lines']
                lines.feed(json.dumps(event).encode()+b'\n')
                self.fail('expected the provider frame to refuse startup')
            turn.return_value.begin.side_effect = begin
            if cleanup:
                owner.return_value.finish.side_effect = RecordError('scoped-git-process-group-mismatch')
            else:
                owner.return_value.finish.return_value = {'returncode':1}
            try:
                return port._start_approved(launch, object(), tools, lambda: None)
            finally:
                owner.return_value.finish.assert_called_once()
                turn.return_value.send.assert_not_called()
                backend.confirm_claude_effects.assert_not_called()

    def test_cleanup_does_not_hide_first_failure_or_confirm_closure(self):
        limited = dict(type='rate_limit_event', session_id=self.session, uuid=str(uuid4()),
                       rate_limit_info={'status':'rejected'})
        for event, expected in (
                (self.retry, LOGIN_REQUIRED),
                (limited, USAGE_LIMITED),
                (ConnectionResetError(errno.ECONNRESET, 'private-detail'), 'scoped-git-claude-connection-failed'),
                (RecordError(READ_ERROR), READ_ERROR),
                (PermissionError(errno.EACCES, 'private-detail'), 'scoped-git-claude-file-access'),
                *((RecordError(code), expected) for code, expected in installed._TRANSPORT_FAILURES.items()),
                (dict(self.retry, uuid='x'*36), 'scoped-git-claude-transport-refused'),
                (dict(self.retry, session_id='other'), 'scoped-git-claude-startup-unproven')):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(RecordError, 'process-group-mismatch') as caught:
                    self.attempt(event)
                stopped = Interruption('start', 'example', None)
                stopped.capture(caught.exception)
                details = stopped.details(None, {}, caught.exception.code)
                self.assertEqual(details['first_failure'], expected)
                self.assertEqual(details['first_failure_step'], 'darwin-active')
                self.assertEqual(details['cleanup_failure'], 'scoped-git-process-group-mismatch')
                self.assertEqual(details['last_passed_step'], 'claude-provider-initialized')
                if event is self.retry:
                    self.assertEqual(details['first_failure_diagnostic'],
                                     {'frame_kind':'system-api-retry', 'check_kind':'retry-notice'})
                self.assertNotIn(self.session, str(details))
                self.assertNotIn('private-detail', str(details))
                self.assertNotIn('closure', details)
                self.assertNotIn('registered_reaped', details)

    def test_observed_group_mismatch_reports_only_verified_registered_reaping(self):
        from types import SimpleNamespace
        from colvia.scoped_git_interruption import note_native_cleanup, observation

        mismatch = 'scoped-git-process-group-mismatch'
        root = {'pgid': 88, 'ppid': 1, 'birth': 'Mon Jan  1 00:00:00 2024'}
        child = {'pgid': 91, 'ppid': 88, 'birth': 'Mon Jan  1 00:00:01 2024'}
        absent = {'pid': 91, 'birth': child['birth'], 'absent': True}
        policy = ProcessPolicy('a'*64, 'b'*64, 'c'*64, 'd'*64, 1)
        complete = dict(group_absent=True, final_scan_confirmed=True, returncode=0, children=[absent])
        variants = (
            (complete, mismatch, True),
            (dict(complete, children=[]), 'scoped-git-session-closure-unproven', False),
            (dict(complete, final_scan_confirmed=False), 'scoped-git-session-closure-unproven', False),
        )

        for receipt, cleanup_code, reaped in variants:
            with self.subTest(receipt=receipt):
                child_process = Mock(pid=88)
                child_process.poll.return_value = None
                processes = Mock()
                processes.identity.return_value = {'pid': 88, 'birth': root['birth']}
                snapshots = iter(({88: root}, {88: root, 91: child}))

                def observe(_process, known):
                    rows = next(snapshots)
                    known.update(rows)
                    return rows

                def stop(_process, known, *, seconds):
                    self.assertEqual(known[91], child)
                    known[91] = dict(child, pgid=88)
                    child_process.poll.return_value = 0
                    return receipt

                processes.observe.side_effect = observe
                processes.stop.side_effect = stop
                gate = DarwinScopedProcess(processes, child_process, policy)
                gate.attach(AppliedPolicy(policy, 88, root['birth']))
                with self.assertRaisesRegex(RecordError, mismatch) as observed:
                    gate.observe()
                with self.assertRaisesRegex(RecordError, 'scoped-git-process-observation-unavailable'):
                    gate.observe()

                with self.assertRaisesRegex(RecordError, cleanup_code) as stopped:
                    gate.finish()
                processes.close_io.assert_called_once_with(child_process)

                first = note_native_failure(observed.exception, 'darwin-active')
                note_native_cleanup(stopped.exception, first)
                interruption = Interruption('start', 'example', None)
                interruption.capture(stopped.exception)
                details = interruption.details(None, {}, stopped.exception.code)
                head = SimpleNamespace(ref=SimpleNamespace(kind='scoped-git.start', sha256='0'*64))
                chain = dict(start=head, plan=SimpleNamespace(payload=dict(title='example')))
                service = Mock()
                service.closed_start_evidence.side_effect = FileNotFoundError
                with patch('colvia.scoped_git_interruption._read_first', return_value=details):
                    view = observation(service, head, chain, 'example')
                self.assertEqual(view['first_failure'], mismatch)
                self.assertEqual(view['cleanup_failure'], cleanup_code)
                self.assertEqual(view['execution_status'], 'unknown')
                self.assertEqual(view['next_action'], 'check-work-status')
                self.assertNotIn('action_command', view)
                self.assertIs(view.get('registered_reaped', False), reaped)

    def test_diagnostic_never_releases_a_start(self):
        from types import SimpleNamespace as NS
        from colvia.scoped_git_interruption import observation, note_native_cleanup
        from colvia.presentation import protected_interruption_message
        for value, first in ((True, None), *((v, (LOGIN_REQUIRED, 'darwin-active'))
                                             for v in (True, False, 'true', 1, None))):
            error = RecordError('scoped-git-process-group-mismatch')
            error._colvia_registered_reaped = value
            note_native_cleanup(error, first)
            state = Interruption('start', 'example', None)
            state.capture(error)
            head = NS(ref=NS(kind='scoped-git.start',sha256='0'*64))
            service = Mock()
            service.closed_start_evidence.side_effect = FileNotFoundError
            chain = dict(start=head,plan=NS(payload=dict(title='example')))
            extra = state.details(service,chain,error.code)
            with patch('colvia.scoped_git_interruption._read_first',return_value=extra):
                view = observation(service,head,chain,'example')
            self.assertEqual(view['execution_status'],'unknown')
            self.assertEqual(view['next_action'],'check-work-status')
            self.assertNotIn('action_command',view)
            self.assertEqual('registered_reaped' in view,value is True)
            for lang, text in [('ko','기록된 프로세스'),('en','The tracked processes')]:
                with patch('colvia.ui_language.ui_language',return_value=lang):
                    self.assertEqual(text in protected_interruption_message(view),value is True)

    def test_closed_refusal_keeps_original_diagnosis(self):
        result = self.attempt(self.retry, cleanup=False)
        self.assertTrue(result['pre_goal_refused'])
        self.assertEqual(result['child'], 'closed')
        self.assertEqual(result['first_failure'], LOGIN_REQUIRED)

    def test_provider_cannot_supply_a_freeform_diagnostic(self):
        error = RecordError('arbitrary-private-value')
        expected = ('darwin-runtime-refused', 'darwin-active')
        self.assertEqual(note_native_failure(error, 'darwin-active', classified=error.code), expected)
        self.assertEqual(note_native_failure(error, 'darwin-active', classified=LOGIN_REQUIRED), expected)
