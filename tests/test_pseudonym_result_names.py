"""Binding, formatting and local review of pseudonyms in a selected V4."""

from contextlib import contextmanager
from hashlib import sha256
from unicodedata import normalize
from unittest import TestCase
from unittest.mock import patch

from colvia import pseudonym_owner_selection as owner
from colvia import pseudonym_review_restore as restore
from colvia.codec import RecordError
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.presentation import pseudonym_restore_message
from colvia.pseudonym_result_names import restore_names
import test_pseudonym_retention_contract as fixture

ORDINARY = "프로젝트 API 설계, 제품 UI 개선, 프로젝트 ID 발급, Project ID, Vendor SDK, Product ERP."
NAME = "가상청연상점"
VARIANTS = "업체 A-담당자, 업체 A_연계, 업체  A, 업체\u00a0A"
RESTORED_VARIANTS = f"{NAME}-담당자, {NAME}_연계, {NAME}, {NAME}"
TABLE = "| 담당 | 출처 |\n|---|---|\n| **업체 A**의 요청 | 원본 8쪽 · 〔가림〕 |"
OTHER = "Vendor SDK's role, (업체 A), 업체 A와, `업체 A`."


def driver(mapping=None):
    source = f"{NAME}의 요구와 별도 가상남청공급의 계약은 논의합니다.".encode()
    check = PptxDriver(source, mapping or {"업체 A": NAME}, lambda: None, source_type=".md",
                       manual_review=True, owner_confirm=lambda d: ((), d.preview()))
    if not check.prepare() or not check.ready():
        raise AssertionError("Synthetic approval did not prepare a copy")
    return check


class AliasContract(TestCase):
    def setUp(self):
        self.case = fixture.PseudonymRetentionTests()
        self.case.setUp()

    def text(self, value, revision=1):
        self.case.reviewed[revision]['reviewed'][self.case.target] = value

    def restore(self, **kwargs):
        case = self.case
        return restore.restore_review(case.service, case.work, 1, case.reviewed[1]['submission'],
                                      confirm=kwargs.pop('confirm', lambda *_: True), **kwargs)

    def test_reproduced_ordinary_technical_language_and_markup(self):
        text = ORDINARY + "\n" + TABLE + "\n" + OTHER
        expected = text.replace("업체 A", NAME)
        candidate = driver()
        self.assertTrue(candidate.safe_for_result(text))
        self.assertEqual(expected.encode(), candidate.restore(text))
        self.text(text)
        self.assertEqual('saved',self.restore()['status'])
        path, proof = self.case.paths()
        self.assertEqual(expected.encode(), self.case.files.saved[path])
        self.assertEqual(sha256(expected.encode()).hexdigest().encode(), self.case.files.saved[proof])
        self.assertEqual('saved',self.case.status())

    def test_spacing_and_joiners_ask_the_owner_then_replace_every_location(self):
        self.assertEqual(RESTORED_VARIANTS.encode(),driver().restore(VARIANTS))
        self.text(VARIANTS)
        result = self.restore()
        self.assertEqual('denied',result['status'])
        self.assertEqual('restore-names-review-required',result.get('reason'))
        self.assertEqual([],self.case.files.published)
        found = []
        def local(file, revision, text, locations, *, blocked):
            self.assertEqual((self.case.target,1,VARIANTS,False),(file,revision,text,blocked))
            found.extend(text[hit.start:hit.end] for hit in locations)
            return True
        self.assertEqual('closed',self.restore(review_names=lambda *a,**kw:False)['status'])
        self.assertEqual([],self.case.files.published)
        result = self.restore(review_names=local)
        self.assertEqual('saved',result['status'])
        self.assertCountEqual(found,["업체 A","업체 A","업체  A","업체\u00a0A"])
        leaf,mark = self.case.paths()
        self.assertEqual([mark,leaf],self.case.files.published)
        self.assertEqual(RESTORED_VARIANTS.encode(),self.case.files.saved[leaf])
        self.assertEqual('saved',self.case.status())

    def test_unresolved_number_type_case_split_and_embedded_alias_are_not_saved(self):
        for value in ("업체 B","업체 A-1","업체 A-10","업체 A1","업체 A_prod","일반업체 A",
                      "업체 API 개발","업체 **A**","**업체** A","업체\nA","업체 a","업체 Ａ",
                      "업체 A-1영문","업체 A–2","업체A","업체\u2028A",normalize("NFD","업체 A")):
            with self.subTest(value=value):
                self.text(value)
                locations = []
                def inspect(file,revision,text,found,*,blocked):
                    self.assertTrue(blocked)
                    locations.extend(text[x.start:x.end] for x in found)
                    return True
                returned = self.restore(review_names=inspect,
                                        confirm=lambda *_:self.fail('A blocked name opened Save'))
                self.assertEqual({'status':'denied','result_id':None,'reason':'restore-names-unresolved'},returned)
                self.assertTrue(locations)
                self.assertNotIn(value,str(returned))
                self.assertEqual([],self.case.files.published)
        self.assertIsNone(self.case.files.saved.get(self.case.paths()[0]))

    def test_registered_number_and_acronym_are_whole_identifiers(self):
        mapping = {"업체 A":NAME,"업체 A-1":"가상남청공급"}
        candidate = driver(mapping)
        text = "업체 A가, 업체 A-1의, 업체 A-1_연계"
        self.assertEqual(f"{NAME}가, 가상남청공급의, 가상남청공급_연계".encode(),candidate.restore(text))
        for unknown in ("업체 A-11","업체 AA","업체 A-partner"):
            with self.assertRaises(RecordError):
                candidate.restore(unknown)
        acronym = driver({"Project ID":NAME})
        self.assertEqual(f"{NAME}'s plan".encode(),acronym.restore("Project ID's plan"))
        with self.assertRaises(RecordError):
            acronym.restore("Project API")
        self.assertFalse(candidate.safe_for_result(f"{NAME} · 〔가림〕"))

    def test_particles_only_change_in_the_new_local_document(self):
        text = '업체 A는 업체 A가 맡은 일을 업체 A를 통해 업체 A와 함께 업체 A로 보냅니다. 〔Masked〕'
        expected = f'{NAME}은 {NAME}이 맡은 일을 {NAME}을 통해 {NAME}과 함께 {NAME}으로 보냅니다. 〔Masked〕'
        self.text(text)
        self.assertEqual('closed',self.restore(confirm=lambda *_:False)['status'])
        self.assertEqual([],self.case.files.published)
        self.assertEqual('saved',self.restore()['status'])
        self.assertEqual(expected.encode(),self.case.files.saved[self.case.paths()[0]])
        self.assertEqual(text,self.case.reviewed[1]['reviewed'][self.case.target])
        self.assertEqual('saved',self.case.status())

    def test_particle_endings_and_ambiguous_contexts(self):
        for name, tail, expected in (('가람','는','은'), ('가람','가','이'), ('가람','로','으로'),
                                     ('누리','은','는'), ('누리','이','가'), ('누리','을','를'),
                                     ('누리','과','와'), ('누리','으로','로'), ('가을','으로','로'),
                                     ('A12','으로','으로'), ('Acme','이','이'), ('가람','이름','이름'),
                                     ('가람','가는','가는'), ('누리','이라는','이라는')):
            with self.subTest(name=name,tail=tail):
                text = 'Person B' + tail
                result = (name + expected).encode()
                args = (text,{'Person B':name})
                self.assertEqual((result,len(result),()), restore_names(
                    *args,input_size=len(text.encode()),max_bytes=len(result)))
                self.assertEqual((None,len(result),()), restore_names(
                    *args,input_size=len(text.encode()),max_bytes=len(result)-1))
        code = '`업체 A는 상태`\n~~~text\n업체 A는 상태\n~~~\n업체 A는, 업체 A는지'
        self.assertEqual(driver().restore(code),code.replace('업체 A',NAME).encode())

    def test_pre_correction_file_or_proof_pins_original_bytes(self):
        old = f'{NAME}는 다음과 같습니다.'.encode()
        for part in ('complete','file','proof'):
            with self.subTest(part=part):
                self.case.setUp()
                self.text('업체 A는 다음과 같습니다.')
                leaf,proof=self.case.paths()
                if part != 'proof':
                    self.case.files.saved[leaf] = old
                    self.assertEqual('saved',self.case.status())
                if part != 'file':
                    self.case.files.saved[proof] = sha256(old).hexdigest().encode()
                self.assertEqual('saved',self.restore()['status'])
                self.assertEqual('saved',self.case.status())
                self.assertEqual(old,self.case.files.saved[leaf])
                self.assertEqual(sha256(old).hexdigest().encode(),self.case.files.saved[proof])
                self.assertEqual({'complete':[], 'file':[proof], 'proof':[leaf]}[part],self.case.files.published)

    def test_old_completed_and_old_partial_remain_byte_identical(self):
        leaf,proof = self.case.paths()
        original = self.case.body()
        self.case.files.saved[leaf] = original
        self.case.files.saved[proof] = sha256(original).hexdigest().encode()
        self.assertEqual('saved',self.case.status())
        self.assertEqual('saved',self.restore()['status'])
        self.assertEqual([],self.case.files.published)
        self.text(VARIANTS)
        old = VARIANTS.encode()
        digest = sha256(old).hexdigest().encode()
        self.case.files.saved[leaf] = old
        self.case.files.saved[proof] = digest
        self.assertEqual('unknown',self.case.status())
        self.assertEqual('restore-file-conflict',self.restore(review_names=lambda *a,**kw:True)['reason'])
        self.assertEqual((old,digest),(self.case.files.saved[leaf],self.case.files.saved[proof]))
        self.assertEqual([],self.case.files.published)

    def test_bilingual_pages_and_blocks_never_expose_mapping(self):
        text = '\n'.join(['업체  A']*13)
        self.text(text)
        for language, title, next_, close in (('ko','되돌릴 이름과 위치','다음 위치','저장하지 않았습니다'),
                                             ('en','Check the names','Next locations','was not saved')):
            frames = []
            @contextmanager
            def window():
                def press(frame):
                    frames.append(frame)
                    ids = {key for key,_ in frame['actions']}
                    return {'action':'details' if 'details' in ids else 'next' if 'next' in ids else 'cancel'}
                yield press
            with patch('colvia.ui_language.ui_language',return_value=language),patch('colvia.pseudonym_review_window.local_window',window):
                outcome = self.restore(review_names=owner.review_restore_names)
                self.assertEqual('closed',outcome['status'])
                self.assertEqual(3,len(frames))
                self.assertIn(title,frames[0]['heading'])
                self.assertIn('13',frames[0]['body'])
                self.assertIn(next_,dict(frames[1]['actions'])['next'])
                self.assertIn('13',frames[2]['body'])
                self.assertNotIn(NAME,str(frames))
                self.assertNotIn('names.json',str(frames))
                self.assertIn(close,pseudonym_restore_message({'status':'denied','reason':'restore-names-unresolved'}))
        self.assertEqual([],self.case.files.published)
