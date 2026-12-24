import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.graph import AuditBudget, GraphAudit
from colvia.presentation import failure
from colvia.storage.authority import Authority
from colvia.storage.sqlite import GenerationStore, StorageError
from colvia.storage.sqlite_path import (_MAC_BUILTIN_SQLITE, macos_sqlite_path_limit,
                                        require_macos_sqlite_path)


@unittest.skipUnless(sys.platform=='darwin', 'native macOS SQLite path handling')
class SQLitePathTests(unittest.TestCase):
    def setUp(self):
        temporary=TemporaryDirectory(prefix='sqlite-path-')
        self.addCleanup(temporary.cleanup)
        self.base=Path(temporary.name).resolve()

    def deeper(self, minimum):
        result=self.base
        while len(os.fsencode(result)) < minimum:
            result/='한글 경로 Some Work'
        result.mkdir(parents=True)
        return result

    def test_actual_vfs_budget_includes_rollback_journal(self):
        limit=macos_sqlite_path_limit()
        if limit is None:
            self.skipTest('the runtime does not expose the SQLite VFS symbols')
        self.assertGreaterEqual(limit,512)
        near=self.base/('a'*min(100,512-len(os.fsencode(self.base))-9))
        require_macos_sqlite_path(near)
        long=Path('/'+('a'*(limit-9)))
        require_macos_sqlite_path(long)
        with self.assertRaisesRegex(RecordError,'store-path-too-long'):
            require_macos_sqlite_path(long.with_name(long.name+'a'))

    def test_verified_builtin_enforces_exact_path_before_writing(self):
        import hashlib

        with open(sys.executable,'rb') as executable:
            if hashlib.file_digest(executable,'sha256').hexdigest() != _MAC_BUILTIN_SQLITE[1]:
                self.skipTest('requires the verified bundled Mac executable')
        self.assertEqual(512,macos_sqlite_path_limit())
        root=self.deeper(390)

        def path_with_length(label, length, *suffix):
            initial=(root/label).joinpath(*suffix)
            padding=length-len(os.fsencode(initial))
            self.assertGreater(padding,0)
            return root/(label+'x'*padding)

        audit_ok=path_with_length('audit-good',504)
        budget=AuditBudget(10,10,65536)
        GraphAudit(audit_ok,budget).close()
        audit_too_deep=path_with_length('audit-oversize',505)
        with self.assertRaisesRegex(RecordError,'audit-path-too-long'):
            GraphAudit(audit_too_deep,budget)
        self.assertFalse(audit_too_deep.exists())

        suffix=('stores','active','state.sqlite3')
        authority_ok=path_with_length('authority-good',504,*suffix)
        authority=Authority.create(authority_ok,project='project',instance='one',generation='active')
        store=authority.store(readonly=True)
        try:
            self.assertEqual(0,store.root().sequence)
        finally:
            store.close()
        authority_too_deep=path_with_length('authority-oversize',505,*suffix)
        with self.assertRaisesRegex(RecordError,'store-path-too-long'):
            Authority.create(authority_too_deep,project='project',instance='two',generation='active')
        self.assertFalse(authority_too_deep.exists())

        direct_too_deep=path_with_length('store-oversize',505)
        with self.assertRaisesRegex(RecordError,'store-path-too-long'):
            GenerationStore.create(direct_too_deep,project='project',instance='one',
                                   generation='active',active_check=lambda:None)
        self.assertFalse(direct_too_deep.exists())

    def test_unfit_new_store_and_backup_scratch_leave_no_candidate_files(self):
        root=self.deeper(535)
        with patch('colvia.storage.sqlite_path.macos_sqlite_path_limit',return_value=512):
            with self.assertRaisesRegex(RecordError,'store-path-too-long'):
                Authority.create(root/'authority',project='project',instance='one',generation='active')
            with self.assertRaisesRegex(RecordError,'store-path-too-long'):
                GenerationStore.create(root/'state.sqlite3',project='project',instance='one',
                                       generation='active',active_check=lambda:None)
            with self.assertRaisesRegex(RecordError,'audit-path-too-long'):
                GraphAudit(root/'verification.db',AuditBudget(10,10,65536))
        self.assertEqual([],list(root.iterdir()))

    def test_existing_export_and_selected_generation_are_preserved(self):
        source=Authority.create(self.base/'records',project='project',instance='one',generation='active')
        root=self.deeper(535)
        moved=root/'records'
        source.root.rename(moved)
        state=moved/'stores'/'active'/'state.sqlite3'
        export=root/'saved.colvia-export'
        export.write_bytes(b'preserved synthetic export')
        before={p:p.read_bytes() for p in (state,moved/'active.json',export)}
        authority=Authority(moved,project='project')
        with patch('colvia.storage.sqlite_path.macos_sqlite_path_limit',return_value=512):
            with self.assertRaisesRegex(RecordError,'store-path-too-long'):
                authority.store(readonly=True)
            with self.assertRaisesRegex(RecordError,'store-path-too-long'):
                authority.prepare_empty('candidate')
        self.assertFalse((moved/'stores'/'candidate').exists())
        self.assertEqual(before,{p:p.read_bytes() for p in before})

    def test_both_languages_show_path_and_keep_records_guidance(self):
        for lang, phrases in [('en', ('too long','Keep')), ('ko', ('경로','보존'))]:
            with patch('colvia.ui_language.ui_language',return_value=lang):
                for code in ('store-path-too-long','audit-path-too-long'):
                    message=failure(code)
                    self.assertTrue(all(phrase in message for phrase in phrases),message)

    def test_unknown_sqlite_open_failure_is_classified_without_reusing_candidate(self):
        with patch('colvia.storage.sqlite.sqlite3.connect',
                   side_effect=sqlite3.OperationalError('synthetic unavailable')):
            with self.assertRaisesRegex(StorageError,'store-io-unavailable') as error:
                GenerationStore.create(self.base/'new.sqlite3',project='project',instance='one',
                                       generation='active',active_check=lambda:None)
        self.assertEqual('open',error.exception.diagnostic['stage'])
        self.assertTrue((self.base/'new.sqlite3').is_file())
