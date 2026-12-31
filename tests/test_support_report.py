"""Synthetic manager checks and local support export. No installed home or network."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes
from colvia.manager_entry import main
from colvia.scoped_git import ScopedGitWork
from colvia.scoped_git_interruption import Interruption
from colvia.support_diagnostics import _work
from colvia.updates.space import STAGING_ALLOWANCE
import test_foundation_managed_entry as fixtures


_PRIVATE = 'Unlisted-Credential-370'
_FILE = 'colvia-support.json'


def snapshot(root):
    return {p.relative_to(root): (p.lstat().st_mode, p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in root.rglob('*')}


class SupportTests(unittest.TestCase):
    slot = fixtures.ManagedEntryTests.slot
    tearDown = fixtures.ManagedEntryTests.tearDown

    def setUp(self):
        fixtures.ManagedEntryTests.setUp(self)
        self.output = self.base / _PRIVATE
        self.output.mkdir(mode=0o700)
        self.arguments = ['--output-dir', str(self.output)]
        self.prefix = ['--management-root', str(self.home.root), '--runtime-slot', 'one',
                       '--runtime-manifest-sha256', self.one['manifest_sha256']]

    def invoke(self, *args, code=0, language='en', bound=True, text=False):
        with ExitStack() as stack:
            for name in ('subprocess.Popen', 'socket.socket', 'os.posix_spawn', 'os.execve',
                         'colvia.manager_entry.https_fetcher', 'colvia.ui_language.set_ui_preference'):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            stack.enter_context(patch('colvia.support_report.ui_language', return_value=language))
            stack.enter_context(patch('colvia.ui_language._automatic_language', return_value=language))
            stack.enter_context(patch('colvia.managed_entry.process_runtime', return_value=self.runtime))
            err = stack.enter_context(redirect_stderr(io.StringIO()))
            out = stack.enter_context(redirect_stdout(io.StringIO()))
            prefix = [] if bound else self.prefix
            flags = [] if text else ['--json']
            result = main([*prefix, *flags, *args], entry=self.entry if bound else None)
        self.assertEqual(err.getvalue(), '')
        self.assertEqual(result, code, out.getvalue())
        value = out.getvalue() if text else json.loads(out.getvalue())
        for secret in (_PRIVATE, str(self.base), self.one['manifest_sha256'], 'confidential.docx',
                       'Synthetic Name', 'example.test', 'mapping.json', 'model-response', 'api-key'):
            self.assertNotIn(secret, str(value))
        return value

    def test_readonly_home_and_connected_folder_no_registration(self):
        before = snapshot(self.base)
        for bound in (True, False):
            data = self.invoke('doctor', '--project-root', str(self.root), bound=bound)
            self.assertEqual(data['version'], 1)
            rows = data['checks']
            self.assertEqual(rows['installation']['status'], 'pass')
            self.assertEqual(rows['connection']['status'], 'pass')
            self.assertEqual(rows['recovery'], dict(status='unknown', state='not-configured'))
            self.assertEqual(rows['tool_catalog']['profiles'], ['claude-code-pseudonym'])
            self.assertNotIn('work', rows)
            self.assertEqual(data['failure']['release'], 'unknown')
        self.assertEqual(before, snapshot(self.base))

    def test_install_marker_and_no_automatic_repair(self):
        area = self.home.root / 'operations' / 'one'
        self.home.files.create_directory(area)
        self.home.files.create(area / 'install-intent.json', canonical_bytes({'opaque': _PRIVATE}))
        before = snapshot(self.base)
        result = self.invoke('failure-report')['report']
        self.assertEqual(result['checks']['installation'],
                         dict(status='blocked', code='initial-install-recovery-required'))
        self.assertIn('initial installation', result['summary'][-1])
        self.assertEqual(result['failure']['code'], 'unknown')
        self.assertEqual(before, snapshot(self.base))

    def test_unverified_manager_cannot_write(self):
        self.prefix[-1] = '2' * 64
        before = snapshot(self.base)
        result = self.invoke('doctor', code=2, bound=False)
        self.assertEqual(result['checks']['installation']['status'], 'blocked')
        self.assertEqual(result['current']['release'], 'unknown')
        self.assertIn('recovery', result['summary'][-1])
        self.invoke('failure-report', *self.arguments, '--save', '1' * 64, bound=False, code=2)
        self.assertEqual(before, snapshot(self.base))

    def test_interrupted_download_existing_operation_only(self):
        area = self.home.root / 'operations' / _PRIVATE
        self.home.files.create_directory(area)
        self.home.files.create(area / 'download-intent.json', canonical_bytes({'channel': _PRIVATE}))
        before = snapshot(self.base)
        result = self.invoke('failure-report', '--update', _PRIVATE)['report']
        self.assertEqual(result['checks']['update'], dict(state='download-incomplete', status='blocked'))
        self.assertIn('update-status', result['summary'][-1])
        self.assertEqual(before, snapshot(self.base))

    def test_missing_project_space_and_untrusted_diagnostics(self):
        with patch('colvia.updates.space._available', return_value=STAGING_ALLOWANCE - 1):
            report = self.invoke('doctor', '--project-root', str(self.output), '--work', _PRIVATE)
            self.assertEqual(report['checks']['staging_space']['code'], 'update-space-insufficient')
            self.assertEqual(report['checks']['connection']['status'], 'unknown')
            self.assertEqual(report['checks']['work']['status'], 'unknown')
        with patch('colvia.updates.space._available', side_effect=OSError(_PRIVATE)):
            self.assertEqual(self.invoke('doctor')['checks']['staging_space']['status'], 'unknown')
        with patch.object(self.entry, 'workspace', side_effect=RecordError(_PRIVATE)) as check:
            result = self.invoke('doctor', '--project-root', str(self.output))
            check.assert_called_once_with(self.output, readonly=True, allow_registration=False)
            self.assertEqual(result['checks']['connection'], dict(status='unknown', code='unknown'))

    def _stop(self, first):
        head = SimpleNamespace(ref=SimpleNamespace(sha256='d' * 64, kind='scoped-git.abandoned'))
        plan = SimpleNamespace(payload=dict(title='Synthetic Name', pseudonym_grant='mapping.json',
                                           admission=dict(os='windows', architecture='x64', agent='claude-code')))
        service = SimpleNamespace(authority=self.authority)
        stop = Interruption('start', _PRIVATE, head.ref.sha256)
        stop.step = 'claude-startup'
        details = stop.details(service, {}, first)
        details.update(path='confidential.docx', credential='api-key', account='private@example.test',
                       response='model-response', first_failure_diagnostic=_PRIVATE)
        stop.remember(service, head, details)
        return head, dict(plan=plan, abandoned=head)

    def test_official_start_interruption_and_report_same_without_document_reads(self):
        chain = self._stop('scoped-git-claude-provider-exit')
        before = snapshot(self.base)
        args = ('--project-root', str(self.root), '--work', _PRIVATE)
        with (patch.object(ScopedGitWork, 'status_chain', return_value=chain),
              patch.object(ScopedGitWork, 'reviewed_refs', side_effect=AssertionError('review content')),
              patch.object(ScopedGitWork, 'edit_root', side_effect=AssertionError('live Work')),
              patch.object(ScopedGitWork, 'view', side_effect=AssertionError('full view'))):
            result = self.invoke('failure-report', *args)['report']
            self.assertEqual(self.invoke('doctor', *args), result)
            self.assertEqual(result['failure']['code'], 'scoped-git-claude-provider-exit')
            self.assertEqual(result['failure']['stage'], 'start')
            self.assertEqual(result['failure']['step'], 'claude-startup')
            self.assertEqual(result['checks']['work']['project_application'], 'not-applied')
            self.assertEqual(result['checks']['work']['review'], 'none')
            self.assertIn('scoped-git view', result['summary'][-1])
        self.assertEqual(before, snapshot(self.base))

    def test_unlisted_well_formed_code_not_exported(self):
        with patch.object(ScopedGitWork, 'status_chain', return_value=self._stop(_PRIVATE)):
            result = self.invoke('failure-report', '--project-root', str(self.root), '--work', _PRIVATE)
            self.assertEqual(result['report']['failure']['code'], 'unknown')
            self.assertIn('미확인', self.invoke('doctor', language='ko', text=True))

    def test_application_in_progress_unconfirmed_and_submission_separate(self):
        service = SimpleNamespace(authority=self.authority)
        chain = dict(plan=SimpleNamespace(payload={}), submission=object())
        for state, expected in (('submission', 'not-applied'), ('effect', 'unknown'), ('acceptance', 'applied')):
            head = SimpleNamespace(ref=SimpleNamespace(kind='scoped-git.' + state, sha256='a' * 64))
            chain[state] = head
            service.status_chain = lambda _: (head, chain)
            result = _work(service, _PRIVATE)
            self.assertEqual(result['project_application'], expected)
            self.assertEqual(result['review'], 'available')

    def test_preview_save_exact_one_new_file_and_never_overwrite(self):
        before = snapshot(self.base)
        args = ('failure-report', *self.arguments)
        result = self.invoke(*args)
        self.assertFalse(result['saved'])
        self.assertEqual(before, snapshot(self.base))
        receipt = result['receipt']
        self.assertRegex(receipt, '^[0-9a-f]{64}$')
        saved = self.invoke(*args, '--save', receipt)
        self.assertTrue(saved['saved'])
        self.assertEqual([_FILE], os.listdir(self.output))
        path = self.output / _FILE
        self.assertEqual(json.loads(path.read_bytes()), result['report'])
        self.assertNotIn(receipt, path.read_text())
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        after = snapshot(self.base)
        self.invoke(*args, '--save', receipt, code=2)
        self.assertEqual(after, snapshot(self.base))

    def test_save_requires_same_destination_same_preview_and_receipt(self):
        args = ('failure-report', *self.arguments)
        receipt = self.invoke(*args)['receipt']
        self.invoke(*args, '--save', 'invalid', code=2)
        self.invoke(*args, '--save', receipt, language='ko', code=2)
        self.invoke(*args, '--save', receipt, '--update', _PRIVATE, code=2)
        moved = self.output.with_name('moved')
        self.output.rename(moved)
        self.invoke('failure-report', '--output-dir', str(moved), '--save', receipt, code=2)
        self.output.mkdir(mode=0o700)
        self.invoke(*args, '--save', receipt, code=2)
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertEqual(list(moved.iterdir()), [])

    def test_project_home_links_and_existing_files_refuse(self):
        project, home = self.root / 'support', self.home.root / 'support'
        project.mkdir(mode=0o700)
        home.mkdir(mode=0o700)
        alias = self.output.with_name('alias')
        alias.symlink_to(self.output, target_is_directory=True)
        for path in (project, home, alias, Path('relative'), self.output / '..' / _PRIVATE):
            self.invoke('failure-report', '--output-dir', str(path), code=2)
        self.assertFalse(list(self.output.iterdir()))
        existing = self.output / _FILE
        existing.write_bytes(b'preserve')
        self.invoke('failure-report', *self.arguments, code=2)
        self.assertEqual(existing.read_bytes(), b'preserve')

    def test_argument_conflicts_precede_observation(self):
        with patch.object(self.entry.lease, 'check', side_effect=AssertionError('not parsed')):
            for args in (('doctor', *self.arguments), ('doctor', '--update', 'u', '--project-root', str(self.root)),
                         ('failure-report', *self.arguments, *self.arguments),
                         ('failure-report', '--save', 'a', '--save', 'b')):
                with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                    main(list(args), entry=self.entry)
            self.invoke('doctor', '--work', _PRIVATE, code=2)

    def test_unexpected_error_does_not_escape_as_traceback_or_report(self):
        with patch('colvia.support_report.diagnose', side_effect=RuntimeError(_PRIVATE)):
            for command in ('doctor', 'failure-report'):
                result = self.invoke(command, code=2)
                self.assertEqual(result, dict(saved=False, error='support-request-unconfirmed'))
                self.assertIn('unconfirmed', self.invoke(command, text=True, code=2))

    def test_torn_save_never_claims_absence_and_keeps_the_new_file(self):
        args = ('failure-report', *self.arguments)
        preview = self.invoke(*args)
        with patch.object(self.entry.home.files, 'flush_file', side_effect=OSError(_PRIVATE)):
            result = self.invoke(*args, '--save', preview['receipt'], code=2)
        self.assertEqual(result, dict(saved=None, error='support-report-save-unconfirmed'))
        path = self.output / _FILE
        self.assertEqual(json.loads(path.read_bytes()), preview['report'])
        self.assertIs(self.invoke(*args, '--save', preview['receipt'], code=2)['saved'], False)
        self.assertEqual(json.loads(path.read_bytes()), preview['report'])

    def test_output_cannot_be_selected_unconnected_folder_or_child(self):
        args = ('failure-report', *self.arguments)
        for folder in (self.output, self.base):
            self.invoke(*args, '--project-root', str(folder), code=2)
        self.assertEqual([], list(self.output.iterdir()))

    def test_control_record_chain_checks_workspace_but_still_validates_body_for_work(self):
        from colvia.codec import ObjectRef
        from colvia.scoped_git_records import MODE, PREFIX
        from test_foundation_binding import W

        def reference(name, token):
            return ObjectRef('scoped-git.' + name, 1, 10, token * 64)

        def node(ref, edge, target):
            return SimpleNamespace(ref=ref, payload=dict(links={edge: [0]}), edges=[SimpleNamespace(ref=target)])

        registration = reference('registration', 'a')
        enrollment = reference('enrollment', 'b')
        plan = reference('plan', 'c')
        submission = reference('submission', 'd')
        links = {enrollment: node(enrollment, 'registration', registration),
                 plan: node(plan, 'enrollment', enrollment),
                 submission: node(submission, 'previous', plan)}
        links[plan].payload['work'] = _PRIVATE
        heads = {'workspace:' + W: registration, MODE + ':' + W: enrollment, PREFIX + _PRIVATE: submission}
        service = ScopedGitWork(SimpleNamespace(head=heads.get), SimpleNamespace(workspace=W),
                                self.authority, runner=object())
        with (patch.object(service, 'obj', side_effect=links.__getitem__),
              patch.object(service, 'reviewed_refs', side_effect=RecordError('synthetic-bad-review'))):
            self.assertEqual(_work(service, _PRIVATE)['review'], 'available')
            with self.assertRaisesRegex(RecordError, 'synthetic-bad-review'):
                service.get(_PRIVATE)
            heads['workspace:' + W] = reference('registration', 'e')
            with self.assertRaisesRegex(RecordError, 'scoped-git-workspace-changed'):
                service.status_chain(_PRIVATE)

    def test_help_explains_limits_and_preview(self):
        for command in ('doctor', 'failure-report'):
            with redirect_stdout(io.StringIO()) as stream, self.assertRaises(SystemExit) as done:
                main([command, '--help'], entry=self.entry)
            self.assertEqual(done.exception.code, 0)
            text = ' '.join(stream.getvalue().split())
            self.assertIn('Requires --project-root', text)
            if command == 'doctor':
                self.assertIn('Read-only', text)
                self.assertNotIn('--save', text)
            else:
                self.assertIn('empty local folder', text)
                self.assertIn('--save RECEIPT', text)
                self.assertIn('same --output-dir', text)

    def test_unknown_connection_is_not_a_confirmed_block_or_work_advice(self):
        import sqlite3
        from subprocess import TimeoutExpired
        args = ('--project-root', str(self.root), '--work', _PRIVATE)
        errors = (sqlite3.OperationalError(_PRIVATE), TimeoutExpired(_PRIVATE, 1),
                  OSError(_PRIVATE), RuntimeError(_PRIVATE), RecordError(_PRIVATE), RecordError('lifecycle-busy'))
        for language, hint in (('ko', '연결'), ('en', 'connection')):
            for error in errors:
                with self.subTest(language=language, error=type(error).__name__), \
                        patch.object(self.entry, 'workspace', side_effect=error):
                    doctor = self.invoke('doctor', *args, language=language)
                    preview = self.invoke('failure-report', *args, language=language)
                    self.assertEqual(doctor, preview['report'])
                    self.assertEqual(doctor['checks']['connection']['status'], 'unknown')
                    self.assertEqual(doctor['checks']['work']['status'], 'unknown')
                    self.assertIn(hint, doctor['summary'][-1])
                    self.assertNotIn('scoped-git view', doctor['summary'][-1])
            with patch.object(self.entry, 'workspace', side_effect=RecordError('project-location-changed')):
                blocked = self.invoke('doctor', *args, language=language)
            self.assertEqual(blocked['checks']['connection']['status'], 'blocked')
            self.assertIn(hint, blocked['summary'][-1])
            self.assertNotEqual(doctor['summary'][-1], blocked['summary'][-1])

    def test_manager_initialization_inconclusive_does_not_direct_repair(self):
        for language, label, repair in (('ko', '설치', '복구'), ('en', 'installation', 'recovery')):
            with self.subTest(language=language), \
                    patch('colvia.manager_entry.ManagedEntry', side_effect=OSError(_PRIVATE)):
                doctor = self.invoke('doctor', code=2, language=language, bound=False)
                self.assertEqual(doctor['checks']['installation'], {'status': 'unknown', 'code': 'unknown'})
                self.assertIn(label, doctor['summary'][-1])
                self.assertNotIn(repair, doctor['summary'][-1])

    def test_saved_report_survives_interrupted_output_and_encoding_failure(self):
        for language, label in (('ko', '저장 완료'), ('en', 'Saved')):
            for text in (True, False):
                for error in (KeyboardInterrupt(_PRIVATE), UnicodeEncodeError('ascii', '가', 0, 1, _PRIVATE)):
                    with self.subTest(language=language, text=text, error=type(error).__name__):
                        folder = self.output / (language + str(text) + type(error).__name__)
                        folder.mkdir(mode=0o700)
                        args = ('failure-report', '--output-dir', str(folder))
                        preview = self.invoke(*args, language=language)
                        with patch('colvia.support_report._emit', side_effect=error):
                            value = self.invoke(*args, '--save', preview['receipt'],
                                                code=2, language=language, text=text)
                        self.assertEqual(json.loads((folder / _FILE).read_bytes()), preview['report'])
                        if text:
                            self.assertIn(label, value)
                            self.assertIn(_FILE, value)
                        else:
                            self.assertEqual(value, {'saved': True, 'error': 'support-report-output-failed'})

    def test_last_output_failure_does_not_chain_traceback_or_replay_save(self):
        args = ('failure-report', *self.arguments)
        preview = self.invoke(*args)
        with (patch('colvia.support_report._emit', side_effect=KeyboardInterrupt(_PRIVATE)),
              patch('colvia.support_report.ui_language', return_value='en'),
              patch('builtins.print', side_effect=RuntimeError(_PRIVATE)),
              redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err):
            result = main([*args, '--save', preview['receipt']], entry=self.entry)
        self.assertEqual(result, 2)
        self.assertEqual((out.getvalue(), err.getvalue()), ('', ''))
        self.assertEqual(json.loads((self.output / _FILE).read_bytes()), preview['report'])
        self.assertEqual([_FILE], os.listdir(self.output))

    def test_saved_report_with_korean_ui_and_cp437_output(self):
        args = ('failure-report', *self.arguments)
        preview = self.invoke(*args, language='ko')

        def run(*command):
            raw = io.BytesIO()
            with (io.TextIOWrapper(raw, encoding='cp437', errors='strict', write_through=True) as terminal,
                  patch('colvia.support_report.ui_language', return_value='ko'),
                  redirect_stderr(io.StringIO()) as errors, redirect_stdout(terminal)):
                status = main(list(command), entry=self.entry)
                message = raw.getvalue().decode('cp437')
            self.assertEqual(status, 0)
            self.assertEqual(errors.getvalue(), '')
            self.assertNotIn(_PRIVATE, message)
            return message

        self.assertIn('Current Colvia', run('doctor'))
        text, hint = run(*args).rstrip().rsplit('\n', 1)
        self.assertEqual(json.loads(text), preview['report'])
        self.assertIn('--save ' + preview['receipt'], hint)
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertIn('Saved colvia-support.json', run(*args, '--save', preview['receipt']))
        self.assertEqual(json.loads((self.output / _FILE).read_bytes()), preview['report'])

    def test_unknown_update_and_known_interruption_have_separate_next_steps(self):
        for language in ('ko', 'en'):
            with self.subTest(language=language), \
                    patch('colvia.support_diagnostics.inspect_release',
                          side_effect=[OSError(_PRIVATE), RecordError('manager-update-followup-required')]):
                inconclusive = self.invoke('doctor', '--update', _PRIVATE, language=language)
                blocked = self.invoke('doctor', '--update', _PRIVATE, language=language)
                self.assertEqual(inconclusive['checks']['update']['status'], 'unknown')
                self.assertEqual(blocked['checks']['update']['status'], 'blocked')
                self.assertNotIn('update-status', inconclusive['summary'][-1])
                self.assertIn('update-status', blocked['summary'][-1])

    def test_confirmed_update_block_precedes_unknown_installation(self):
        for language, first in (('ko', '최초 설치'), ('en', 'initial installation')):
            with self.subTest(language=language), \
                    patch('colvia.support_diagnostics.require_initial_completion',
                          side_effect=[OSError(_PRIVATE), RecordError('initial-install-recovery-required')]), \
                    patch('colvia.support_diagnostics.inspect_release',
                          side_effect=RecordError('manager-update-followup-required')):
                update = self.invoke('doctor', '--update', _PRIVATE, language=language)
                install = self.invoke('doctor', '--update', _PRIVATE, language=language)
                self.assertEqual(update['checks']['installation']['status'], 'unknown')
                self.assertEqual(update['checks']['update']['status'], 'blocked')
                self.assertIn('update-status', update['summary'][-1])
                self.assertIn(first, install['summary'][-1])

    def test_ascii_body_with_korean_suffix_selects_encoding_before_printing(self):
        from colvia.support_report import _emit

        args = SimpleNamespace(command='failure-report', json=False)
        receipt = '1' * 64
        for saved in (True, False):
            with self.subTest(saved=saved):
                value = dict(report={'version': 1}, saved=saved, receipt=receipt)
                raw = io.BytesIO()
                with io.TextIOWrapper(raw, encoding='ascii', write_through=True) as sink, redirect_stdout(sink):
                    _emit(args, value, True)
                    body, hint = raw.getvalue().decode('ascii').rstrip().rsplit('\n', 1)
                self.assertEqual(json.loads(body), value['report'])
                self.assertIn('Saved ' + _FILE if saved else '--save ' + receipt, hint)

    def test_closed_stdout_pipe_retains_exit_code_through_interpreter_shutdown(self):
        import subprocess
        import sys

        script = """
import sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
from colvia.support_report import support_command
def unavailable(*args, **kwargs):
    raise OSError('synthetic-private-marker')
args = SimpleNamespace(command='doctor', json=True, work=None, runtime_slot='one',
                       runtime_manifest_sha256='0' * 64, management_root='unused')
raise SystemExit(support_command(args, None, unavailable))
"""
        reader, writer = os.pipe()
        os.close(reader)
        try:
            child = subprocess.run([sys.executable, '-I', '-B', '-S', '-c', script,
                                    str(Path(__file__).resolve().parents[1] / 'src')],
                                   stdin=subprocess.DEVNULL, stdout=writer, stderr=subprocess.PIPE,
                                   timeout=20, check=False)
        finally:
            os.close(writer)
        self.assertEqual(child.returncode, 2)
        self.assertEqual(child.stderr, b'')

    def test_last_broken_pipe_does_not_close_redirected_stream(self):
        class Unavailable(io.StringIO):
            def write(self, text):
                raise BrokenPipeError(_PRIVATE)

        stream = Unavailable()
        self.addCleanup(stream.close)
        with redirect_stdout(stream), redirect_stderr(io.StringIO()) as errors:
            result = main(['--json', 'doctor'], entry=self.entry)
        self.assertEqual(result, 2)
        self.assertFalse(stream.closed)
        self.assertEqual(errors.getvalue(), '')
