"""Only the selected approved Work copy can supply a joined identifier."""
from hashlib import sha256
import unittest

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.pseudonym_chat import restored
from colvia.pseudonym_reply import candidates
from colvia.pseudonym_result_names import UnresolvedReferences, restore_names
from colvia.pseudonym_review_restore import restore_review
import test_pseudonym_retention_contract as fixture


class JoinedRestore(unittest.TestCase):
    def bind(self, label, original, approved, *, legacy=False):
        case = fixture.PseudonymRetentionTests()
        case.setUp()
        names = canonical_bytes({label: original})
        case.grant.update(manual_review=True, names_sha256=sha256(names).hexdigest(),
                          preview_sha256=sha256(approved.encode()).hexdigest())
        if not legacy:
            case.grant['approved_copy_version'] = 1
        grant = canonical_bytes(case.grant)
        key = sha256(grant).hexdigest()
        case.plan['pseudonym_grant'] = key
        case.grant_root = case.owner/'pseudonym-work'/key
        for name, data in (('grant.json', grant), ('names.json', names), ('approved.txt', approved.encode())):
            case.files.saved[case.grant_root/name] = data
        self.case = case

    def attempt(self, text, review=None, confirm=lambda *_: True):
        c = self.case
        c.reviewed[1]['reviewed'][c.target] = text
        return restore_review(c.service, c.work, 1, c.reviewed[1]['submission'],
                              confirm=confirm, review_names=review)

    def test_approved_spelling_still_requires_review_and_save(self):
        for label, original, copy in (
                ('사람 A', '윤가온', '제안서_사람 A.pptx 사람 A_v2 **__사람 A_prod__** 사람 A_v2'),
                ('Person A', 'Jo', 'plan_Person A.pptx Person A-v2 **__Person A_prod__** Person A-v2')):
            with self.subTest(label=label):
                self.bind(label, original, copy)
                answer = '→ ' + copy
                self.assertEqual('restore-names-review-required', self.attempt(answer)['reason'])
                self.assertEqual('closed', self.attempt(answer, lambda *a, **k: False)['status'])
                def accept(target, revision, text, locations, *, blocked):
                    self.assertFalse(blocked)
                    self.assertEqual([label]*4, [text[x.start:x.end] for x in locations])
                    return True
                self.assertEqual('closed', self.attempt(answer, accept, lambda *_: False)['status'])
                self.assertEqual([], self.case.files.published)
                self.assertEqual('saved', self.attempt(answer, accept)['status'])
                path, proof = self.case.paths()
                raw = answer.replace(label, original).encode()
                self.assertEqual(raw, self.case.files.saved[path])
                self.assertEqual(sha256(raw).hexdigest().encode(), self.case.files.saved[proof])
                self.assertEqual('saved', self.case.status())

    def test_changed_or_repeated_joins_never_offer_save(self):
        for label, original in (('사람 A', '윤가온'), ('Person A', 'Jo')):
            self.bind(label, original, f'{label}_v2 plan_{label}.pptx **__{label}-alpha__**')
            for answer in (f'{label}_prod', f'{label}_v2.zip', f'{label}_v2 {label}_v2',
                           f'plan_{label}.docx', f'draft_{label}.pptx', f'{label}.pptx',
                           f'{label}-v2', f'{label}-alpha', f'**__{label}-alpha_v2__**',
                           f'**__{label}-alpha__**.', f'{label}-1', f'{label}1', f'{label.lower()}_v2'):
                with self.subTest(answer=answer):
                    blocked = []
                    def review(*args, **kwargs):
                        blocked.append(kwargs['blocked'])
                        return True
                    result = self.attempt(answer, review, lambda *_: self.fail('Unexpected save'))
                    self.assertEqual('restore-names-unresolved', result.get('reason'))
                    self.assertEqual([True], blocked)
                    self.assertEqual([], self.case.files.published)

    def test_legacy_preview_digest_and_stray_file_never_supply_a_join(self):
        self.bind('업체 A', '가상청연상점', '업체 A_v2', legacy=True)
        self.assertEqual('restore-names-unresolved', self.attempt('업체 A_v2')['reason'])
        self.assertEqual('saved', self.attempt('업체 A')['status'])
        self.assertEqual('saved', self.case.status())
        self.assertEqual('가상청연상점'.encode(), self.case.files.saved[self.case.paths()[0]])

    def test_bound_copy_rechecked_before_save(self):
        self.bind('업체 A', '가상청연상점', '업체 A_v2')
        def change(*_):
            self.case.files.saved[self.case.grant_root/'approved.txt'] = b'changed'
            return True
        self.assertEqual('denied', self.attempt('업체 A_v2', lambda *a, **k: True, change)['status'])
        self.assertEqual([], self.case.files.published)

    def test_driver_only_uses_the_confirmed_projection(self):
        for label, original in (('업체 A', '가상청연상점'), ('Vendor A', 'Blue Store')):
            source = (original + '.pptx').encode()
            d = PptxDriver(source, {label: original}, lambda: None, source_type='.md',
                           manual_review=True, owner_confirm=lambda review: ((), review.preview()))
            copy = d.prepare()
            self.assertIn(label + '.pptx', copy)
            self.assertEqual(copy.replace(label, original).encode(), d.restore(copy))
            with self.assertRaises(RecordError):
                d.restore(copy.replace('.pptx', '.pdf'))

    def test_unregistered_or_split_references_never_gain_permission_by_repetition(self):
        for text in ('사람 A1', '팀사람 A', '사람  A_v2', '사람 Ａ_v2', '사람 A-1', '사람 **A**'):
            with self.subTest(text=text), self.assertRaises(UnresolvedReferences):
                restore_names(text, {'사람 A': '윤가온'}, input_size=len(text.encode()),
                              max_bytes=1000, approved_text=text)

    def test_collision_scan_includes_readable_and_joined_occurrences(self):
        from colvia.pseudonym_result_names import joined_label_spans
        text = '사람 A_v2 __사람 A__ 사람 A_팀 사람  A 사람 A-1 사람 B Person A-prod'
        spans = joined_label_spans(text, {'사람 A', 'Person A'})
        self.assertEqual(['사람 A', '사람 A', '사람 A', '사람  A', 'Person A'],
                         [text[a:b] for a, b in spans])

    def test_chat_exact_markers_keep_their_own_lookup_rules(self):
        for language, label, original in (('ko', '사람 A', '윤가온'), ('en', 'Person A', 'Jo')):
            with self.subTest(language=language):
                token = f'⟦{label}·0123456789ab⟧'
                other = f'⟦{label}·0123456789ac⟧'
                names = {token: original}
                text = f'**__{token}_v2__** file_{token}.pptx {label}_prod {other}'
                body, _, unknown, warnings = restored(text, names, language)
                self.assertEqual(text.replace(token, original), body)
                self.assertEqual(1, unknown)
                self.assertGreaterEqual(warnings, 1)
                self.assertEqual([], list(candidates(text, names)))
                self.assertEqual([token], [x.label for x in candidates(label, names)])

    def test_inner_work_label_never_resolves_a_chat_code(self):
        for label, original in (('사람 A', '윤가온'), ('Person A', 'Jo')):
            code = label + '·cafe12345678'
            for text in (f'⟦{code}⟧', f'⟦⟦{code}⟧⟧', f'⟦{code}', f'{code}⟧', f'[{code}]',
                         code, f'⟦{label}·cafe…⟧', f'{label} ⟦{code}⟧'):
                with self.subTest(text=text):
                    self.bind(label, original, label)
                    result = self.attempt(text, lambda *a, **kw: True)
                    self.assertEqual(('denied', 'restore-names-unresolved'),
                                     (result['status'], result.get('reason')))
                    self.assertEqual([], self.case.files.published)
            self.bind(label, original, label)
            self.assertEqual('saved', self.attempt(f'⟦note⟧ {label} · item')['status'])

    def test_legacy_brackets_and_already_saved_bytes_are_preserved(self):
        self.bind('사람 A', '윤가온', '⟦사람 A⟧', legacy=True)
        self.assertEqual('saved', self.attempt('⟦사람 A⟧')['status'])
        self.assertEqual('⟦윤가온⟧'.encode(), self.case.files.saved[self.case.paths()[0]])
        self.bind('사람 A', '윤가온', '사람 A', legacy=True)
        text = '⟦사람 A·cafe12345678⟧'
        self.assertEqual('restore-names-unresolved', self.attempt(text)['reason'])
        path, proof = self.case.paths()
        raw = '⟦윤가온·cafe12345678⟧'.encode()
        self.case.files.saved[path] = raw
        self.case.files.saved[proof] = sha256(raw).hexdigest().encode()
        self.assertEqual('saved', self.case.status())
        self.case.files.saved[proof] = b'0'*64
        self.assertEqual('unknown', self.case.status())
        self.assertEqual('denied', self.attempt(text)['status'])
        self.assertEqual([], self.case.files.published)

    def test_numbered_key_role_and_emphasis_keep_prior_review(self):
        names = {'사람 A': '윤가온', '사람 A-1': '한가람'}
        copy = '사람 A_팀 사람 A-팀 **__사람 A__** 사람 A-1 사람 A-1_v2'
        raw, size, notes = restore_names(copy, names, input_size=len(copy.encode()),
                                         max_bytes=1000, approved_text=copy)
        self.assertEqual('윤가온_팀 윤가온-팀 **__윤가온__** 한가람 한가람_v2'.encode(), raw)
        self.assertEqual(len(raw), size)
        self.assertEqual(['사람 A', '사람 A', '사람 A', '사람 A-1'],
                         [copy[n.start:n.end] for n in notes])
        with self.assertRaises(UnresolvedReferences):
            restore_names(copy, {'사람 A': '윤가온'}, input_size=len(copy.encode()),
                          max_bytes=1000, approved_text=copy)

    def test_old_copy_code_proof_pins_either_particle_spelling(self):
        text = '⟦사람 A·cafe12345678⟧ 사람 A가 검토'
        for ending in ('가', '이'):
            for state in ('complete', 'interrupted'):
                with self.subTest(ending=ending, state=state):
                    self.bind('사람 A', '윤가온', '사람 A')
                    self.case.reviewed[1]['reviewed'][self.case.target] = text
                    path, proof = self.case.paths()
                    saved = f'⟦윤가온·cafe12345678⟧ 윤가온{ending} 검토'.encode()
                    self.case.files.saved[proof] = sha256(saved).hexdigest().encode()
                    if state == 'complete':
                        self.case.files.saved[path] = saved
                        self.assertEqual('saved', self.case.status())
                    self.assertEqual('saved', self.attempt(text)['status'])
                    self.assertEqual(saved, self.case.files.saved[path])
                    self.assertEqual([path] if state == 'interrupted' else [], self.case.files.published)
                    self.case.files.saved[proof] = b'0'*64
                    self.assertEqual('unknown', self.case.status())
                    self.assertEqual('denied', self.attempt(text)['status'])
                    self.assertEqual(saved, self.case.files.saved[path])

    def test_filename_after_korean_suffix_needs_exact_approved_count(self):
        for label, filename in (('사람 A', '사람 A_이력서.pdf.'), ('업체 A', '업체 A-제안서.pptx.'),
                                ('Person A', 'Person A_이력서.PDF.')):
            with self.subTest(label=label):
                self.bind(label, '윤가온', filename)
                for changed in (filename + ' ' + filename, filename[:-1], filename + 'zip', 'x/' + filename):
                    result = self.attempt(changed, lambda *a, **kw: True)
                    self.assertEqual('restore-names-unresolved', result.get('reason'))
                    self.assertEqual([], self.case.files.published)
                self.assertEqual('restore-names-review-required', self.attempt(filename)['reason'])
                self.assertEqual('saved', self.attempt(filename, lambda *a, **kw: True)['status'])
                self.assertEqual(filename.replace(label, '윤가온').encode(),
                                 self.case.files.saved[self.case.paths()[0]])
                self.assertEqual('saved', self.case.status())

    def test_role_suffix_and_older_saved_filename_remain_readable(self):
        self.bind('사람 A', '윤가온', '사람 A')
        self.assertEqual('restore-names-review-required', self.attempt('사람 A_팀')['reason'])
        self.assertEqual('saved', self.attempt('사람 A_팀', lambda *a, **kw: True)['status'])
        self.bind('사람 A', '윤가온', '사람 A')
        text = '사람 A_이력서.pdf.'
        self.assertEqual('restore-names-unresolved', self.attempt(text)['reason'])
        path, proof = self.case.paths()
        saved = '윤가온_이력서.pdf.'.encode()
        self.case.files.saved.update({path: saved, proof: sha256(saved).hexdigest().encode()})
        self.assertEqual('saved', self.case.status())
        self.assertEqual('saved', self.attempt(text, lambda *a, **kw: True)['status'])
        self.assertEqual([], self.case.files.published)
