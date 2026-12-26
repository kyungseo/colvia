"""Exercise presentation at existing refusal boundaries without a Windows device."""

from contextlib import contextmanager, nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia import cli, manager_entry
from colvia.codec import RecordError
from colvia.presentation import failure
from colvia.platforms.windows_observation import Observer
from colvia.ui_language import set_ui_preference, ui_scope
from test_foundation_project_setup import SetupFixture
from test_foundation_windows_observation import IdentityDouble


class WindowsLocationResult(IdentityDouble):
    """Simulate the file-state result where the native handle would refuse."""

    def __init__(self, target, code):
        self.target = target
        self.code = code

    def state(self, handle, path, **options):
        if path == self.target:
            raise RecordError(self.code)
        return super().state(handle, path, **options)


PATH_FAILURES = (
    ('windows-reparse-or-changing-file', 'sync placeholder', '동기화 자리표시자'),
    ('windows-local-ntfs-required', 'local NTFS', '로컬 고정 NTFS'),
    ('windows-final-path-query-unavailable', 'final path', '실제 경로를 조회'),
    ('windows-final-path-response-invalid', 'path returned', '반환한 경로'),
    ('windows-final-path-mismatch', 'selected path', '선택한 경로'),
    ('windows-local-path-required', 'drive letter', '드라이브 문자'),
    ('windows-path-alias', 'name or alias', '이름이나 경로 별칭'),
    ('windows-path-noncanonical', 'spelling', '실제 이름'),
)


class EnvironmentGuidanceTests(SetupFixture, TestCase):
    def test_final_path_failures_keep_the_same_refusal_boundaries(self):
        from colvia.progress import FILE_ERRORS
        from colvia.pseudonym_intake import _SOURCE_PATH_REFUSALS

        for code, *_ in PATH_FAILURES:
            if code.startswith('windows-final-path-'):
                self.assertIn(code, FILE_ERRORS)
                self.assertIn(code, _SOURCE_PATH_REFUSALS)

    def setUp(self):
        box = tempfile.TemporaryDirectory(prefix='environment-guidance-')
        self.addCleanup(box.cleanup)
        self.base = Path(box.name).resolve()
        self.manager_fixture(self.base)
        self.root = self.base / 'OneDrive-fixture'
        self.root.mkdir()
        (self.root / 'report.md').write_text('synthetic project')
        capabilities = {'schema:connection.identity:1', 'schema:observation.snapshot:2'}
        verified = SimpleNamespace(read_capabilities=capabilities, write_capabilities=capabilities)
        lease = SimpleNamespace(hold=nullcontext, check=lambda: None, verified=verified)
        self.entry = SimpleNamespace(home=self.manager, lease=lease, git=lambda: None)

    def select_language(self, language):
        with ui_scope(self.manager):
            set_ui_preference(language)

    def call_connect_preview(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = manager_entry.main(['--json', 'connect-preview', str(self.root), '--save-plan'], entry=self.entry)
        return code, json.loads(output.getvalue())

    def test_connection_refuses_each_path_fault_before_preparing_files(self):
        before = set((self.manager.root / 'operations').iterdir())
        for language, column in (('en', 1), ('ko', 2)):
            self.select_language(language)
            for row in PATH_FAILURES:
                code = row[0]
                port = Observer(files=SimpleNamespace(api=WindowsLocationResult(self.root, code)))
                with self.subTest(language=language, code=code), patch('colvia.adapters.git.location', side_effect=port.location):
                    rc, result = self.call_connect_preview()
                    self.assertEqual(2, rc)
                    self.assertEqual({'error', 'message', 'operation'}, set(result))
                    self.assertEqual(code, result['error'])
                    self.assertIn(row[column], result['message'])
                    self.assertIsNone(result['operation'])
                    self.assertFalse((self.root / '.colvia-link.json').exists())
                    self.assertEqual(before, set((self.manager.root / 'operations').iterdir()))
                    self.assertEqual('synthetic project', (self.root / 'report.md').read_text())

        # A name alone does not trigger a cloud-product restriction.
        rc, result = self.call_connect_preview()
        self.assertEqual(0, rc)
        self.assertIn('receipt', result)
        self.assertIn('plan_path', result)
        self.assertFalse((self.root / '.colvia-link.json').exists())

    def test_request_copy_refuses_an_invalid_output_before_opening_the_picker(self):
        service = SimpleNamespace(current_binding=lambda: (Mock(), Mock()))
        self.entry.workspace = Mock(return_value=(Mock(), Mock(), object()))
        args = ['--json', '--root', str(self.root), 'scoped-git', 'request-copy',
                'report', '--target', '기밀.md']
        for language, detail in (('ko', '프로젝트 최상위'), ('en', 'project root')):
            self.select_language(language)
            with (self.subTest(language=language), ui_scope(self.manager),
                  patch('colvia.scoped_git.ScopedGitWork', return_value=service),
                  patch('colvia.pseudonym_owner_selection.choose_source', side_effect=AssertionError('picker')),
                  redirect_stdout(io.StringIO()) as stream):
                self.assertEqual(2, cli.main(args, entry=self.entry))
                result = json.loads(stream.getvalue())
                self.assertEqual('scoped-git-unsupported-filename', result['error'])
                self.assertIn('summary.md', result['message'])
                self.assertIn(detail, result['message'])
                self.assertNotIn('기밀', stream.getvalue())

    def test_initial_original_failure_preserves_json_and_shows_local_retry(self):
        selected = self.base / 'local-private-fixture.txt'
        selected.write_text('synthetic original')
        authority_path = self.base / 'synthetic-authority'
        authority_path.mkdir()
        lease_depth = 0

        @contextmanager
        def hold():
            nonlocal lease_depth
            lease_depth += 1
            try:
                yield
            finally:
                lease_depth -= 1

        self.entry.lease.hold = hold
        binding = (SimpleNamespace(sha256='a' * 64), SimpleNamespace(root=SimpleNamespace(path=self.root)))
        authority = SimpleNamespace(root=authority_path, files=self.manager.files)
        service = SimpleNamespace(authority=authority, current_binding=lambda: binding)
        store = Mock()
        self.entry.workspace = Mock(return_value=(authority, store, object()))
        self.entry.home.os_name = 'windows'
        self.entry.home.architecture = 'x64'
        # Select the real UI preference from our synthetic home. No native user or
        # model session is needed to assemble the owner-only window frame.
        args = ['--json', '--root', str(self.root), 'scoped-git', 'request-copy', 'report', '--target', 'report.md']
        for language, column in (('en', 1), ('ko', 2)):
            self.select_language(language)
            for row in PATH_FAILURES:
                code = row[0]
                port = Observer(files=SimpleNamespace(api=WindowsLocationResult(selected, code)))
                frames = []

                @contextmanager
                def window():
                    self.assertEqual(0, lease_depth)
                    yield frames.append

                with (
                    self.subTest(language=language, code=code),
                    patch('colvia.scoped_git.ScopedGitWork', return_value=service),
                    patch('colvia.pseudonym_intake.read_file', side_effect=port.read_file),
                    patch('colvia.pseudonym_owner_selection.choose_source', return_value=[str(selected), {}, True]),
                    patch('colvia.pseudonym_review_session.review_new_copy') as review,
                    patch('colvia.pseudonym_review_window.local_window', side_effect=window),
                    redirect_stdout(io.StringIO()) as stream,
                ):
                    rc = cli.main(args, entry=self.entry)
                result = json.loads(stream.getvalue())
                self.assertEqual(2, rc)
                self.assertEqual({'error', 'message'}, set(result))
                self.assertEqual(code, result['error'])
                self.assertIn(row[column], result['message'])
                self.assertIn('No copy was sent' if language == 'en' else '전달되지 않았습니다', result['message'])
                self.assertIn('same request' if language == 'en' else '같은 요청', result['message'])
                self.assertEqual(1, len(frames))
                self.assertEqual(result['message'], frames[0]['body'])
                self.assertNotIn(str(selected), stream.getvalue())
                self.assertNotIn(str(selected), repr(frames))
                review.assert_not_called()
                self.assertFalse(list((authority_path / 'pseudonym-work').glob('*.json')))
                self.assertEqual('synthetic original', selected.read_text())

        with (
            patch('colvia.scoped_git.ScopedGitWork', return_value=service),
            patch('colvia.pseudonym_intake.read_file', side_effect=RecordError('windows-local-ntfs-required')),
            patch('colvia.pseudonym_owner_selection.choose_source', return_value=[str(selected), {}, True]),
            patch('colvia.pseudonym_review_window.local_window', side_effect=RecordError('pseudonym-window-unavailable')),
            redirect_stdout(io.StringIO()) as stream,
        ):
            rc = cli.main(args, entry=self.entry)
        self.assertEqual(2, rc)
        self.assertEqual('windows-local-ntfs-required', json.loads(stream.getvalue())['error'])

    def test_install_update_remove_and_space_have_actionable_distinct_guidance(self):
        cases = (
            ('bootstrap-bundle-unavailable', 'prepared installation files', '준비 파일'),
            ('bootstrap-platform-unavailable', 'architecture', '아키텍처'),
            ('installation-origin-invalid', 'installation source', '배포 주소'),
            ('installation-channel-changed', 'release channel', '배포 채널'),
            ('update-target-unavailable', 'update target', '갱신 대상'),
            ('update-clock-rollback', 'system date and time', '시스템 날짜와 시간'),
            ('release-update-approval-changed', 'changed after review', '확인한 뒤'),
            ('release-cleanup-home-changed', 'does not match the cleanup record', '정리 기록과 일치하지 않습니다'),
            ('uninstall-standard-account-required', 'standard user account', '일반 사용자 계정'),
            ('uninstall-other-operation-pending', 'pending', '작업이 남아'),
            ('uninstall-resume-required', 'original operation ID', '원래 작업 번호'),
            ('backup-insufficient-space', 'backup destination', '백업을 저장할 위치'),
            ('git-object-durability-space', 'Git repository volume', 'Git 저장소가 있는 볼륨'),
            ('git-version-unavailable', 'Git version', 'Git 버전'),
            ('workspace-already-registered', 'already has a Colvia connection', '이미 Colvia 연결'),
            ('windows-project-launcher-unicode-path-unavailable', 'installation location', '설치 위치'),
            ('sqlite-version-unsupported', 'unsupported SQLite version', 'SQLite 버전'),
        )
        for language, column in (('en', 1), ('ko', 2)):
            self.select_language(language)
            with ui_scope(self.manager):
                fallback = failure('unrecognized-fixture')
                for row in cases:
                    with self.subTest(code=row[0], language=language):
                        result = failure(row[0])
                        self.assertNotEqual(fallback, result)
                        self.assertIn(row[column], result)

        common = ['--management-root', str(self.manager.root), '--bootstrap-stage', str(self.base / 'verified-stage'),
                  '--bootstrap-manifest-sha256', 'a' * 64]
        self.select_language('en')
        for command, refusal, expected, options in (
            ('bootstrap-install-or-update', 'bootstrap-bundle-unavailable', 'prepared installation files', []),
            ('bootstrap-uninstall-preview', 'uninstall-standard-account-required', 'standard user account',
             ['--operation', 'remove']),
        ):
            with (
                ui_scope(self.manager),
                patch('colvia.updates.installation.bootstrap', side_effect=RecordError(refusal)),
                redirect_stdout(io.StringIO()) as out,
            ):
                self.assertEqual(2, manager_entry.main([command, *common, *options]))
            self.assertIn(expected, out.getvalue())
