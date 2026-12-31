"""Synthetic chat records stay private and verifiable alongside protected Work."""
from codecs import BOM_UTF8
from hashlib import sha256
import os
from types import SimpleNamespace
import unittest

from colvia.codec import RecordError, decode_canonical, require
from colvia.knowledge import managed_lookup
from colvia.knowledge_protection import ProtectedSources
from colvia.knowledge_select import read_previous, select
from colvia.platforms.windows_pseudonym_work import inspect_grant, validate_grant_record
from colvia.pseudonym_chat import restored, session
from colvia.pseudonym_chat_store import APPROVED, FORMAT, MASKS, validate_record
from colvia.pseudonym_intake import LOCATOR, commitment_for, request_copy
from colvia.updates.purge_inventory import _private_project_data, check_tree, fingerprint

import test_pseudonym_chat as chat
from test_pseudonym_approved_copy import approve
from test_pseudonym_document_structure import paragraph, word


@unittest.skipUnless(os.name == 'posix', 'Synthetic POSIX account')
class ChatRetentionTests(unittest.TestCase):
    def setUp(self):
        self.case = chat.LocalTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.f = self.case.f
        self.store = self.case.store
        self.files = self.f.home.files
        self.owner = self.f.authority.root / 'pseudonym-work'

    def copy_and_result(self):
        copy = self.case.create()
        text = restored('Summary\n' + copy.text, copy.mapping, 'ko')[0]
        self.assertNotIn('@', text)
        self.assertNotEqual(text, copy.text)
        result = self.store.save_result(copy, text.encode())
        self.assertEqual(sha256(result.read_bytes()).hexdigest(), result.with_suffix('.sha').read_text())
        return copy, result

    def inventory(self):
        """Apply only the product's private tree checks. Never remove anything."""
        approved = {}

        def claim(path, digest=None):
            info = fingerprint(self.files, path)
            if digest is not None:
                require(info.get('sha256') == digest, 'purge-owned-file-changed')
            if path.parent == self.f.home.root:
                self.assertEqual(path.name, 'knowledge-' + self.f.locator.project + '.json')
            elif path != self.owner:
                approved[path.relative_to(self.owner).as_posix()] = info
            return info

        _private_project_data(self.f.home, self.f.authority, self.f.locator.project, claim)
        return check_tree(self.owner, self.files, approved)

    def denied(self, files):
        for agent in (False, True):
            with self.subTest(agent=agent):
                preview = select(self.f.entry, self.f.root, (), files, agent=agent)
                self.assertEqual(preview['include'], [])
                self.assertEqual(preview['exclude'], [
                    {'path': '[보호 자료]', 'reason': 'knowledge-protected-path'}
                ] * len(files))
                self.assertEqual(preview['agent_documents'], 0)
                self.assertFalse(preview['agent_work'])

    def test_approve_reopen_and_protected_guidance_have_no_implicit_delivery(self):
        modes = []
        actions = iter(('approve', 'cancel', 'protected', 'cancel', 'cancel'))

        def send(frame):
            modes.append(frame['mode'])
            return chat.answer(next(actions))

        first = session(self.store, send, select=self.case.choose)
        self.assertEqual(set(first), {'copy_id', 'status'})
        self.assertEqual(first['status'], 'approved')
        self.assertEqual(first, session(self.store, send, commitment=first['copy_id']))
        self.assertEqual(modes, ['review', 'approved', 'approved', 'done', 'approved'])
        self.assertIsNone(read_previous(self.f.entry, self.f.locator.project))
        self.assertEqual(list(self.owner.iterdir()), [self.owner / first['copy_id']])
        self.assertEqual(len(self.inventory()), 6)

    def test_local_and_agent_selection_exclude_original_private_records_and_copies(self):
        copy, result = self.copy_and_result()
        local = (self.case.path, copy.root / 'grant.json', copy.root / APPROVED, copy.root / LOCATOR,
                 copy.root / 'names.json', copy.root / MASKS, result, result.with_suffix('.sha'))
        self.denied(local)
        for variant in ('exact', 'bom-crlf'):
            external = []
            for n, original in enumerate(local):
                raw = original.read_bytes()
                if variant == 'bom-crlf':
                    raw = BOM_UTF8 + raw.replace(b'\n', b'\r\n')
                path = self.f.base / f'{variant}-{n}.txt'
                path.write_bytes(raw)
                external.append(path)
            with self.subTest(variant=variant):
                self.denied(external)
        self.assertIsNone(read_previous(self.f.entry, self.f.locator.project))
        ordinary = self.f.base / 'unrelated.txt'
        ordinary.write_text('An independent report.')
        preview = select(self.f.entry, self.f.root, (), (ordinary,), agent=True)
        self.assertEqual((len(preview['include']), preview['agent_documents']), (1, 1))

    def test_an_existing_catalog_cannot_keep_showing_the_later_private_source(self):
        paths = [self.case.path, self.f.base / 'second.txt']
        paths[1].write_bytes(paths[0].read_bytes())
        preview = select(self.f.entry, self.f.root, (), paths, agent=True)
        registered = select(self.f.entry, self.f.root, (), paths, receipt=preview['receipt'], agent=True)
        self.assertEqual((registered['state'], registered['agent_documents']), ('registered', 2))

        def hits(agent):
            lookup, _, _ = managed_lookup(self.f.entry, self.f.root)
            return lookup.snapshot(agent=agent).lookup('설명은 유지한다')['results']

        for agent in (False, True):
            self.assertEqual(len(hits(agent)), 2)
        self.case.create()
        for agent in (False, True):
            self.assertEqual(hits(agent), [])

    def test_quiet_inventory_even_if_the_source_or_result_has_moved(self):
        copy, result = self.copy_and_result()
        grant = validate_record(decode_canonical((copy.root / 'grant.json').read_bytes()))
        self.assertEqual(grant['format'], FORMAT)
        self.assertEqual(grant['preview_sha256'], sha256(copy.text.encode()).hexdigest())
        self.assertEqual((copy.root / APPROVED).read_bytes(), copy.text.encode())
        self.assertFalse((copy.root / 'source.pptx').exists())
        initial = self.inventory()
        self.assertEqual(len(initial), 8)
        original = self.f.base / 'moved-source.txt'
        saved = self.f.base / 'moved-result.md'
        self.case.path.rename(original)
        result.rename(saved)
        with self.assertRaises((RecordError, OSError)):
            self.store.load(copy.commitment)
        self.denied([original, saved])
        with self.assertRaises(RecordError):
            check_tree(self.owner, self.files, initial)
        self.assertEqual(set(initial) - set(self.inventory()), {result.relative_to(self.owner).as_posix()})
        self.assertEqual(sha256(original.read_bytes()).hexdigest(), grant['source_sha256'])
        self.assertEqual(sha256(saved.read_bytes()).hexdigest(), result.with_suffix('.sha').read_text())

    def test_each_changed_record_refuses_load_and_fresh_inventory(self):
        copy = self.case.create()
        for name in ('grant.json', APPROVED, 'names.json', MASKS, LOCATOR):
            with self.subTest(name=name):
                item = copy.root / name
                known = self.inventory()
                before = item.read_bytes()
                item.write_bytes(before + b' ')
                with self.assertRaises(RecordError):
                    self.store.load(copy.commitment)
                with self.assertRaises(RecordError):
                    self.inventory()
                with self.assertRaises(RecordError):
                    check_tree(self.owner, self.files, known)
                item.write_bytes(before)
                self.assertEqual(copy, self.store.load(copy.commitment))

    def test_bad_restore_proof_and_unclaimed_files_stop_inventory(self):
        copy, result = self.copy_and_result()
        known = self.inventory()
        for item in (result, result.with_suffix('.sha')):
            before = item.read_bytes()
            item.write_bytes(b'0' * 64)
            with self.assertRaisesRegex(RecordError, 'knowledge-protection-unavailable'):
                ProtectedSources(self.f.home.root, self.files)
            with self.assertRaises(RecordError):
                self.inventory()
            item.write_bytes(before)
        extra = copy.root / 'other.txt'
        self.files.create(extra, b'Not owned')
        with self.assertRaisesRegex(RecordError, 'purge-unclaimed-account-item'):
            self.inventory()
        self.assertEqual(extra.read_bytes(), b'Not owned')
        self.assertEqual(len(known), 8)

    def test_chat_and_protected_word_consents_are_not_interchangeable(self):
        copy, _ = self.copy_and_result()
        with self.assertRaises(RecordError):
            validate_grant_record((copy.root / 'grant.json').read_bytes())
        path = self.f.base / 'second.docx'
        path.write_bytes(word(paragraph('River Shop')))
        with self.store.access() as (service, topology, registration):
            service.current_binding = lambda: (SimpleNamespace(sha256=registration), topology)
            args = (service, 'proposal', 'notes.md')
            status = request_copy(*args, select=lambda *_: (str(path), {'Vendor A': 'River Shop'}, True),
                                  review=approve)
            self.assertEqual(status['status'], 'approved')
            commitment = commitment_for(*args)
            root, grant = inspect_grant(service, commitment, 'proposal', 'notes.md')
        self.assertEqual(grant['approved_copy_version'], 1)
        self.assertNotEqual(commitment, copy.commitment)
        with self.assertRaises(RecordError):
            self.store.load(commitment)
        self.assertEqual(self.store.load(copy.commitment), copy)
        reading = root / 'approved-word.json'
        self.assertEqual(grant['approved_word_sha256'], sha256(reading.read_bytes()).hexdigest())
        detached = self.f.base / 'reading.txt'
        detached.write_bytes(reading.read_bytes())
        self.denied([detached])
        known = self.inventory()
        for folder in (root, copy.root):
            self.assertIn((folder / APPROVED).relative_to(self.owner).as_posix(), known)
        self.assertIn(reading.relative_to(self.owner).as_posix(), known)
        reading.write_bytes(b'Changed')
        with self.assertRaises(RecordError):
            self.inventory()
