"""First-use failures must keep preview, application and metadata checks distinct."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia import manager_entry as manager
from colvia.codec import RecordError
from colvia.storage.sqlite import runtime_capabilities
from colvia.updates.fetch import https_fetcher
from colvia.updates.trust import updater_factory
from test_foundation_project_setup import SetupFixture


class FirstUseTests(SetupFixture, unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.manager_fixture(base)
        self.root = base / 'new project'
        self.root.mkdir()
        caps = runtime_capabilities()
        lease = SimpleNamespace(hold=nullcontext, check=lambda: None,
                                verified=SimpleNamespace(read_capabilities=caps, write_capabilities=caps))
        self.entry = SimpleNamespace(home=self.manager, git=lambda: None, lease=lease)
        ready = patch('colvia.connect_readiness.preview_connection_readiness', return_value={})
        ready.start()
        self.addCleanup(ready.stop)

    def invoke(self, *args, status=2, lang='en'):
        output = StringIO()
        with redirect_stdout(output), patch('colvia.ui_language.ui_language', return_value=lang):
            code = manager.main(['--json', *map(str, args)], entry=self.entry)
        self.assertEqual(code, status, output.getvalue()[:100])
        return json.loads(output.getvalue())

    def test_non_json_alias_message_has_a_static_reason_only(self):
        path=self.root/'CLAUDE.md'
        path.symlink_to(self.root/'private-rules.md')
        with redirect_stdout(StringIO()) as shown:
            self.assertEqual(2,manager.main(['connect-preview',str(self.root)],entry=self.entry))
        self.assertIn('guide-needs-regular-file',shown.getvalue())
        self.assertNotIn('private-rules.md',shown.getvalue())
        self.assertTrue(path.is_symlink())

    def test_late_docs_suggestion_never_grants_access(self):
        from contextlib import contextmanager
        import os
        from colvia.knowledge_scope import initial_source_suggestions
        (self.root/'docs').mkdir()
        (self.root/'skip.txt').touch()
        (self.root/'README.md').write_text('Overview')
        scan=os.scandir
        @contextmanager
        def late(root):
            with scan(root) as rows:
                if root!=self.root:
                    yield rows
                    return
                items={item.name:item for item in rows}
                yield iter([items['skip.txt']]*2048+[items['docs']])
        with patch.object(os,'scandir',late):
            self.assertEqual(initial_source_suggestions(self.manager,self.root),['docs','README.md'])
        self.assertFalse(self.manager.projects())

    def test_discard_only_approved_preview(self):
        args = ('connect-preview', self.root, '--save-plan')
        first, second = (self.invoke(*args, status=0) for _ in range(2))
        path = Path(first['plan_path'])
        changed = first['receipt'][:-1]+('0' if first['receipt'][-1]!='0' else '1')
        self.invoke('connect-discard','--receipt',changed)
        self.assertTrue(path.exists())
        extra = path.with_name('unknown')
        extra.write_bytes(b'keep')
        self.invoke('connect-discard','--receipt',first['receipt'])
        self.assertEqual(extra.read_bytes(),b'keep')
        extra.unlink()
        self.invoke('connect-discard','--receipt',first['receipt'],status=0)
        self.assertFalse(path.parent.exists())
        self.assertTrue(Path(second['plan_path']).is_file())
        self.assertFalse(list(self.root.iterdir()))

    def test_override_and_long_files_warn_without_disclosing_contents(self):
        for name, data in [('AGENTS.override.md',b'private'),('AGENTS.md',b'private'*5000)]:
            path = self.root/name
            path.write_bytes(data)
            summary = self.invoke('connect-preview',self.root,status=0)
            self.assertIn('Codex',summary['question'])
            self.assertNotIn('private',summary['question'])
            path.unlink()

    def test_stop_before_overflow_and_avoid_raw_messages(self):
        path = self.root/'CLAUDE.md'
        for data,code in [(b'X'*(1024*1024-1),'guide-size-limit'),(b'X\0Y','guide-encoding')]:
            path.write_bytes(data)
            for lang,word in [('ko','미리보기'),('en','preview')]:
                result = self.invoke('connect-preview',self.root,lang=lang)
                self.assertEqual(code,result['error'])
                self.assertIn(word,result['message'])
            self.assertEqual(path.read_bytes(),data)

    def test_summary_protects_existing_instructions_and_cannot_authorize(self):
        from base64 import b64encode
        from colvia.codec import canonical_bytes
        bodies = [b'synthetic-private-rule-number-one', b'synthetic-private-rule-number-two']
        for name, body in zip(('AGENTS.md', 'CLAUDE.md'), bodies):
            (self.root / name).write_bytes(body)
        operations = self.manager.root / 'operations'
        before = set(operations.iterdir())
        for flags in ([], ['--save-plan']):
            shown = self.invoke('connect-preview', self.root, *flags, status=0)
            self.assertNotIn('plan', shown)
            self.assertEqual(bool(flags), 'plan_path' in shown)
            self.assertEqual(bool(flags), 'receipt' in shown)
            if not flags:
                self.assertEqual(before, set(operations.iterdir()))
            for body in bodies:
                self.assertNotIn(body, canonical_bytes(shown))
                self.assertNotIn(b64encode(body)[:32], canonical_bytes(shown))
        ready = dict(os='macos', architecture='arm64', git={'message':'ready'}, profiles=[])
        with (redirect_stdout(StringIO()) as out,
              patch('colvia.connect_readiness.preview_connection_readiness',return_value=ready)):
            self.assertEqual(0,manager.main(['connect-preview',str(self.root)],entry=self.entry))
        self.assertIn('--save-plan',out.getvalue())
        for body in bodies:
            self.assertNotIn(body.decode(),out.getvalue())
            self.assertNotIn(b64encode(body).decode()[:32],out.getvalue())
        plan = Path(shown['plan_path'])
        for body in bodies:
            self.assertIn(b64encode(body), plan.read_bytes())
        summary = self.root.parent / 'summary.json'
        summary.write_bytes(canonical_bytes(shown))
        request = ['--receipt', shown['receipt'], '--statement', 'Test', '--operation', 'refused']
        for lang in ('ko','en'):
            result = self.invoke('connect','--plan',summary,*request,lang=lang)
            self.assertEqual('connection-summary-not-plan',result['error'])
            self.assertIn('--save-plan',result['message'])
        (self.root / 'AGENTS.md').write_bytes(b'changed rules')
        self.invoke('connect','--plan',plan,*request)
        self.assertEqual(b'changed rules',(self.root / 'AGENTS.md').read_bytes())
        self.assertFalse((self.root / '.colvia-link.json').exists())

    def test_save_denied_then_new_preview_and_approved_apply(self):
        import errno
        args = ('connect-preview', self.root, '--save-plan')
        for err, lang, word in [(errno.EPERM, 'ko', '저장'), (errno.EACCES, 'en', 'save')]:
            with patch.object(manager.ProjectSetup, 'management',
                              side_effect=PermissionError(err, 'not for display')) as lock:
                result = self.invoke(*args, lang=lang)
                lock.assert_called_once()
            self.assertEqual(result['error'], 'connection-preview-save-denied')
            self.assertEqual(result['diagnostic'], {'errno': err})
            self.assertIn(word, result['message'])
            self.assertNotIn('not for display', result['message'])
            self.assertIsNone(result['operation'])
            self.assertNotIn('receipt', result)
            self.assertNotIn('plan_path', result)
        self.assertFalse(list((self.manager.root / 'operations').glob('connect-plan-*')))
        with patch.object(manager, 'save_plan', side_effect=PermissionError(13, 'private')):
            self.assertEqual(self.invoke(*args)['error'], 'connection-preview-save-denied')
        self.assertFalse(self.manager.projects())
        self.assertFalse(list(self.root.iterdir()))
        saved = self.invoke(*args, status=0)
        self.assertFalse(self.manager.projects())
        self.assertFalse(list(self.root.iterdir()))
        command = ['connect', '--plan', saved['plan_path'], '--receipt', '0' * 64,
                   '--statement', 'approved this preview', '--operation', 'first-test']
        self.assertEqual(self.invoke(*command)['error'], 'connect-review-changed')
        self.assertFalse(self.manager.projects())
        other = self.invoke(*args, status=0)
        self.assertNotEqual(other['receipt'], saved['receipt'])
        command[4] = other['receipt']
        self.assertEqual(self.invoke(*command)['error'], 'connect-review-changed')
        self.assertFalse(self.manager.projects())
        command[4] = saved['receipt']
        with patch.object(manager.ProjectSetup, 'management', side_effect=PermissionError(13, 'private')):
            before = self.invoke(*command)
        self.assertEqual(before['error'], 'connection-start-access-denied')
        self.assertIsNone(before['operation'])
        self.assertFalse((self.manager.root / 'operations' / 'first-test').exists())
        self.assertFalse(list(self.root.iterdir()))
        with patch.object(manager.ProjectSetup, 'resume', side_effect=PermissionError(13, 'private')):
            failure = self.invoke(*command)
        self.assertEqual(failure['error'], 'connection-apply-access-denied')
        self.assertEqual(failure['operation'], 'first-test')
        self.assertIn('first-test', failure['message'])
        self.assertEqual(self.invoke('connect-resume', 'first-test', status=0)['state'], 'connected')

    def test_access_outside_save_is_not_classified_as_save_failure(self):
        with patch.object(manager.ProjectSetup, 'preview', side_effect=PermissionError(13, 'private')):
            result = self.invoke('connect-preview', self.root, '--save-plan')
        self.assertEqual(result['error'], 'manager-access-unavailable')

    def test_metadata_network_denial_is_not_an_unknown_write(self):
        import urllib3
        from tuf.api.exceptions import DownloadError
        origin = 'https://example.invalid/'
        client = https_fetcher(metadata_url=origin, target_url=origin)
        self.addCleanup(client.close)
        with patch.object(client.pool, 'request', side_effect=urllib3.exceptions.HTTPError('private')) as get:
            with self.assertRaises(DownloadError) as error:
                list(client._fetch(origin + 'timestamp.json'))
            get.assert_called_once()
        with patch.object(manager, 'run', side_effect=error.exception):
            value = self.invoke('update-check')
        self.assertEqual(value['error'], 'update-download-failed')
        self.assertIsNone(value['operation'])
        self.assertIn('network', value['message'])
        self.assertNotIn('private', value['message'])

    def test_timestamp_downgrade_remains_blocked(self):
        from tuf.ngclient import Updater
        from tuf.api.exceptions import BadVersionNumberError
        with patch.object(Updater, '__init__', return_value=None):
            probe = updater_factory(transient=True)
        with patch.object(Updater, '_load_timestamp', side_effect=BadVersionNumberError):
            with self.assertRaisesRegex(RecordError, 'update-version-rollback'):
                probe._load_timestamp()

    def test_update_rejections_are_distinct(self):
        from tuf.api.exceptions import ExpiredMetadataError, UnsignedMetadataError, BadVersionNumberError
        for exc, code in [(RecordError('update-version-rollback'), 'update-version-rollback'),
                          (ExpiredMetadataError(), 'update-metadata-expired'),
                          (BadVersionNumberError(), 'update-trust-verification-failed'),
                          (UnsignedMetadataError(), 'update-trust-verification-failed')]:
            for lang in ('en', 'ko'):
                with patch.object(manager, 'run', side_effect=exc):
                    result = self.invoke('update-check', lang=lang)
                self.assertEqual(result['error'], code)
                self.assertIsNone(result['operation'])
                self.assertTrue(result['message'])

    def test_preview_text_code_in_both_languages(self):
        for lang in ('ko', 'en'):
            text = StringIO()
            with redirect_stdout(text), patch('colvia.ui_language.ui_language', return_value=lang), \
                    patch.object(manager.ProjectSetup, 'management', side_effect=PermissionError(13, 'private-secret-path')):
                self.assertEqual(manager.main(['connect-preview', str(self.root), '--save-plan'], entry=self.entry), 2)
            self.assertIn('[connection-preview-save-denied]', text.getvalue())
            self.assertNotIn('private-secret-path', text.getvalue())

    def test_permission_after_reservation_started_does_not_promise_no_changes(self):
        saved = self.invoke('connect-preview', self.root, '--save-plan', status=0)
        with patch.object(manager.ProjectSetup, '_prepare_connection', side_effect=PermissionError(13, 'private')):
            result = self.invoke('connect', '--plan', saved['plan_path'], '--receipt', saved['receipt'],
                                 '--statement', 'approved this preview', '--operation', 'during')
        self.assertTrue((self.manager.root / 'operations' / 'during' / 'connect.json').is_file())
        self.assertEqual(result['error'], 'connection-reservation-unknown')
        self.assertEqual(result['operation'], 'during')

    def test_signed_timestamp_replay_with_real_verifier(self):
        from datetime import datetime, timedelta, timezone
        from securesystemslib.signer import CryptoSigner
        from tuf.api import metadata
        from tuf.api.exceptions import UnsignedMetadataError, ExpiredMetadataError
        from tuf.ngclient.fetcher import FetcherInterface

        signer = CryptoSigner.generate_ed25519()
        now = datetime.now(timezone.utc)
        future = now + timedelta(days=1)
        root = metadata.Root(expires=future)
        for role in ('root', 'timestamp', 'snapshot', 'targets'):
            root.add_key(signer.public_key, role)

        def signed(payload, key=signer):
            value = metadata.Metadata(payload)
            value.sign(key)
            return value.to_bytes()

        class OnlyTimestamp(FetcherInterface):
            def _fetch(inner, url):
                self.assertEqual(url, 'https://example.invalid/timestamp.json')
                yield inner.data

        fetcher = OnlyTimestamp()
        directory = self.root / 'metadata'
        directory.mkdir()
        local = signed(metadata.Timestamp(version=30, expires=future))
        (directory / 'timestamp.json').write_bytes(local)
        for data, error in [
            (signed(metadata.Timestamp(version=19, expires=future)), RecordError),
            (signed(metadata.Timestamp(version=19, expires=future), CryptoSigner.generate_ed25519()), UnsignedMetadataError),
            (signed(metadata.Timestamp(version=31, expires=now - timedelta(days=1))), ExpiredMetadataError),
        ]:
            fetcher.data = data
            probe = updater_factory(transient=True, metadata_dir=str(directory),
                                    metadata_base_url='https://example.invalid/', fetcher=fetcher, bootstrap=signed(root))
            with self.assertRaises(error) as failure:
                probe._load_timestamp()
                probe._trusted_set._check_final_timestamp()
            if error is RecordError:
                self.assertEqual(failure.exception.code, 'update-version-rollback')
            self.assertEqual((directory / 'timestamp.json').read_bytes(), local)
