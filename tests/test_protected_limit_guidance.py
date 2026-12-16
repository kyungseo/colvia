"""Check rendered actions and protected submission boundaries, including the actual CLI."""
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from colvia import presentation as ui, scoped_git_records as rules
from colvia.codec import RecordError, canonical_bytes
from colvia.storage.files import PosixFiles
from colvia.storage.windows import WindowsFiles


def language(code):
    return patch('colvia.ui_language.language_status', return_value={'language': code})


class Guidance(TestCase):
    def test_render_registered_limits_in_both_languages(self):
        expected = {
            'managed-regular-input-required', 'scoped-git-target-limit', 'scoped-git-file-bytes', 'scoped-git-total-bytes',
            'scoped-git-check-output-limit', 'scoped-git-mac-pptx-live-boundary-unproven',
            'worktree-count-limit', 'git-index-size-limit', 'git-selection-limit',
            'knowledge-document-too-large', 'knowledge-selection-limit',
            'body-size-limit', 'submission-body-limit', 'manager-project-count-limit',
            'group-member-count-unsupported', 'export-object-count',
        }
        for locale in ('ko', 'en'):
            with language(locale):
                default = ui.failure('unknown-private-example')
                self.assertNotIn('unknown-private-example', default)
                for code in expected | set(ui._LIMIT_GUIDANCE):
                    with self.subTest(locale=locale, code=code):
                        message = ui.failure(code)
                        self.assertNotEqual(message, default)
                        self.assertNotIn(code, message)
                        if locale == 'en':
                            self.assertNotRegex(message, '[가-힣]')
                        else:
                            self.assertRegex(message, '[가-힣]')
                self.assertIn('4 MiB', ui.failure('scoped-git-file-bytes'))
                self.assertIn('32 MiB', ui.failure('scoped-git-total-bytes'))

    def test_preserve_original_text_and_localize_revision_labels(self):
        item = dict(kind='accepted-work', title='원제', work='one', revision=2, files=['파일.md'])
        body = dict(title='원제', path='파일.md', revision=2,
                    before=dict(exists=False), before_basis='absent-at-additional-approval',
                    after=dict(exists=True, text='첫 문장', offset=0, end=10, size=11, next='abc'))
        for locale, label in [('en', 'Accepted'), ('ko', '수락한')]:
            with language(locale):
                listing = ui.human(item)
                detail = ui.human(dict(item, content=body))
                self.assertIn(label, listing)
                self.assertIn(label, detail)
                self.assertIn('ordinary accepted one --revision 2 --path', listing)
                self.assertIn('--cursor abc', detail)
                self.assertIn('첫 문장', detail)
                for output in (listing, detail):
                    self.assertIn('원제', output)
                    self.assertIn('파일.md', output)
                    if locale == 'en':
                        clean = output.replace('원제','').replace('파일.md','').replace('첫 문장','')
                        self.assertNotRegex(clean, '[가-힣]')

    def test_limits_match_the_commands(self):
        from colvia import bodies, group_records
        from colvia.managed_inputs import read_input
        self.assertEqual((rules.TARGET_LIMIT, rules.CHANGE_LIMIT), (8, 64))
        self.assertEqual((rules.LIMIT, rules.TOTAL_LIMIT), (4 * 1024**2, 32 * 1024**2))
        self.assertEqual((bodies.BODY_LIMIT, bodies.SUBMISSION_LIMIT), (256 * 1024**2, 1024**3))
        self.assertEqual(group_records.MAX_MEMBERS, 8)
        pairs = [(f'a{i}.md', f'b{i}.md') for i in range(32)]
        self.assertEqual(len(rules.change_intent([], [], [], pairs)[0]), 64)
        with self.assertRaisesRegex(RecordError, 'scoped-git-target-limit'):
            rules.change_intent(['extra.md'], [], [], pairs)
        port = Mock()
        port.inspect_target.return_value = ({'mode': '100644', 'size': rules.LIMIT + 1}, None)
        with self.assertRaisesRegex(RecordError, 'managed-regular-input-required'):
            read_input(port, 'old')
        port.inspect_target.return_value = ({'mode': '100755', 'size': rules.LIMIT + 1}, None)
        with self.assertRaisesRegex(RecordError, 'managed-regular-input-required'):
            read_input(port, 'mode', size_error='scoped-git-file-bytes')

    def test_paths(self):
        for maximum, check in ((8, rules.editable_names),
                               (64, lambda names: rules.validate_changes(dict.fromkeys(names, 'add'), {}))):
            for count in (0, 1, maximum, maximum + 1):
                names = [f'item{i}.ts' for i in range(count)]
                if 1 <= count <= maximum:
                    check(names)
                else:
                    with self.assertRaisesRegex(RecordError, 'scoped-git-target-limit'):
                        check(names)

    @skipUnless(os.name == 'posix', 'POSIX descriptor checks')
    def test_file_bound_after_type_and_link_checks(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch).resolve()
            f = root / 'input'
            read = PosixFiles().read_under
            code = 'scoped-git-file-bytes'
            f.write_bytes(b'ab')
            self.assertEqual(read(root, 'input', 2, size_error=code), b'ab')
            with self.assertRaisesRegex(RecordError, 'invalid-lifecycle-file'):
                read(root, 'input', 1)
            with self.assertRaisesRegex(RecordError, code):
                read(root, 'input', 1, size_error=code)
            real_read = os.read
            def grow(fd, length):
                with f.open('ab') as stream:
                    stream.write(b'c')
                return real_read(fd, length)
            with patch('os.read', grow), self.assertRaisesRegex(RecordError, 'lifecycle-file-changed'):
                read(root, 'input', 2, size_error=code)
            (root / 'alias').hardlink_to(f)
            (root / 'link').symlink_to(f)
            os.mkfifo(root / 'pipe')
            for name in ('input', 'link', 'pipe'):
                with self.assertRaises((RecordError, OSError)) as caught:
                    read(root, name, 1, size_error=code)
                self.assertNotEqual(getattr(caught.exception, 'code', None), code)

    def test_windows_size_diagnostic_does_not_override_unsafe_handles(self):
        api = Mock()
        api.ancestors.side_effect = lambda *_: nullcontext()
        api.opened.side_effect = lambda *a, **kw: nullcontext('handle')
        store = WindowsFiles(api=api)
        code = 'scoped-git-file-bytes'
        for directory, links, expected in ((True, 1, 'invalid-lifecycle-file'),
                                          (False, 2, 'invalid-lifecycle-file'), (False, 1, code)):
            api.state.return_value = dict(directory=directory, links=links, size=10)
            with self.assertRaisesRegex(RecordError, expected):
                store.read('file', 9, size_error=code)
        with self.assertRaisesRegex(RecordError, 'invalid-lifecycle-file'):
            store.read('file', 9)
        api.ReadFile.assert_not_called()


@skipUnless(sys.platform == 'darwin', 'Mac synthetic protected submission')
class Submission(TestCase):
    def setUp(self):
        from test_scoped_git_candidate import ScopedGitTests
        self.case = ScopedGitTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def test_oversize_preserves_original_index_and_working_copy(self):
        c = self.case
        c.ready()
        p = c.projection()
        with p.open('ab') as stream:
            stream.truncate(rules.LIMIT + 1)
        for locale in ('ko', 'en'):
            with language(locale):
                result = c.cli('submit', error='scoped-git-file-bytes')
                self.assertIn('4 MiB', result['message'])
                if locale == 'en':
                    self.assertNotRegex(result['message'], '[가-힣]')
                    self.assertIn('Unchanged', result['message'])
                else:
                    self.assertIn('미반영', result['message'])
                self.assertEqual(result['interruption']['new_review'], 'none')
        self.assertEqual(p.stat().st_size, rules.LIMIT + 1)
        self.assertEqual(c.target.read_bytes(), b'Owner edit; value = 40;\n')
        c.original_and_index()

    def test_oversize_before_planning(self):
        c = self.case
        with c.target.open('ab') as stream:
            stream.truncate(rules.LIMIT + 1)
        with language('en'):
            git = str(c.git.executable)
            result = c.cli('plan', '--synthetic-opt-in', '--target', 'value.ts', '--title', 'Check size',
                           '--input', 'check.ts', '--arg', 'check.ts', '--mxc', git, '--agent', git,
                           '--checker', git, error='scoped-git-file-bytes')
            self.assertIn('4 MiB', result['message'])
        c.original_and_index()

    def test_check_output_size(self):
        c = self.case
        c.ready()
        overhead = len(canonical_bytes(dict(stdout='', stderr='')))
        for extra in (1, 0):
            result = dict(exit=0, stdout='x' * (rules.LIMIT - overhead + extra), stderr='')
            with patch.object(c.runner, 'check', return_value=result):
                c.cli('submit', error='scoped-git-check-output-limit' if extra else None)
        c.original_and_index()


    def test_total_counts_the_check_input(self):
        c = self.case
        names = ['value.ts'] + [f'other{i}.ts' for i in range(7)]
        for name in names[1:]:
            (c.root / name).write_bytes(b'input\n')
        c.command('add', '--', *names[1:])
        c.command('commit', '-qm', 'Synthetic targets', '--', *names[1:])
        c.index = (c.root / '.git/index').read_bytes()
        git = str(c.git.executable)
        targets = [arg for name in names for arg in ('--target', name)]
        plan = c.cli('plan', '--synthetic-opt-in', *targets, '--title', 'Check all inputs',
                     '--input', 'check.ts', '--arg', 'check.ts', '--mxc', git, '--agent', git, '--checker', git)
        c.cli('approve', '--receipt', plan['receipt'], '--statement', 'Approve synthetic paths')
        def start(directory, plan):
            for name in names:
                with (directory / 'editing' / name).open('wb') as f:
                    f.truncate(rules.LIMIT)
            return dict(protected=True, closed=True, child='closed', probe_sha256='b' * 64)
        with patch.object(c.runner, 'start', start):
            c.cli('start')
        p = c.projection()
        with p.open('ab') as stream:
            stream.truncate(rules.LIMIT - c.checker.stat().st_size + 1)
        result = c.cli('submit', error='scoped-git-total-bytes')
        self.assertIn('32 MiB', result['message'])
        with p.open('ab') as stream:
            stream.truncate(rules.LIMIT - c.checker.stat().st_size)
        with patch.object(c.runner, 'check', return_value=dict(exit=1, stdout='', stderr='')) as check:
            c.cli('submit', error='scoped-git-check-failed')
            self.assertEqual(sum(map(len, check.call_args.args[-1].values())), rules.TOTAL_LIMIT)
        c.original_and_index()
