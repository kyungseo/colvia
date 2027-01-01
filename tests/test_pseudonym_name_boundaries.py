"""Compare fresh copies, local review locations and the protected delivery checks."""
import unittest
from unicodedata import normalize
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.pseudonym_chat import _conversation, prepare_question, restored
from colvia.pseudonym_document import Document, units
from colvia.pseudonym_review_checks import ReviewChecks
from colvia.pseudonym_review_session import Review


def local(text, name, language):
    doc = Document(text, language, kind='md')
    if name not in doc.mapping.values():
        start = doc.text.index(name)
        doc.change('alias', units(doc.text[:start]), units(doc.text[:start+len(name)]), True)
    return doc


def driver(text, mapping, language):
    work = PptxDriver(text.encode(), mapping, lambda: None, language=language,
                      source_type='.md', manual_review=True,
                      owner_confirm=lambda d: ((), d.preview()))
    work._render()
    return work


class NameBoundaries(unittest.TestCase):
    def test_round_trip_and_reject_returned_original(self):
        for lang, name, label, filename in (
                ('en', 'Jo', 'Person A', 'minutes_Jo_v2.docx'),
                ('en', 'Northwind Data Agency', 'Vendor A',
                 'Northwind Data Agency_RFP-2031-017_new_service_v1.2.docx'),
                ('ko', '가람데이터진흥원', '기관 A',
                 '가람데이터진흥원_ABC-2031-017_자료정리_제안요청서_v1.2.docx'),
                ('ko', '윤가온', '사람 A', '제안서-윤가온.pptx'),
                ('ko', '한빛', '업체 B', '한빛_제안서_v3.pptx')):
            for spelling in ('NFD', 'NFC'):
                with self.subTest(lang=lang, spelling=spelling, filename=filename):
                    value = normalize(spelling, name)
                    line = normalize(spelling, filename)
                    text = f'{value}.\n{line}\n'
                    doc = local(text, value, lang)
                    self.assertNotIn(value, doc.text)
                    self.assertEqual(restored(doc.text, doc.mapping, lang)[0], text)
                    self.assertGreater(restored(line, doc.mapping, lang)[3], 0)
                    self.assertNotIn(value, prepare_question(line, doc.mapping, lang))
                    work = driver(text, {label: value}, lang)
                    copy = work.prepare()
                    self.assertIn(line.replace(value, label), copy)
                    self.assertTrue(work.safe_for_agent(copy))
                    self.assertTrue(work.safe_for_result(copy))
                    self.assertEqual(work.restore(copy), text.encode())
                    self.assertFalse(work.safe_for_result(copy + line))
                    self.assertFalse(work.safe_for_agent(line))

    def test_joined_names_require_review_before_delivery(self):
        for lang, name, label, forms in (
                ('en', 'Jo', 'Person A', ('Jo-Ann', 'report-Jo.pdf', 'Jo4', '１２Jo', 'ⅡJo')),
                ('ko', '윤가온', '사람 A', ('윤가온2차', '2윤가온', 'Ⅴ윤가온')),
                ('en', 'Fernhill Systems', 'Vendor A',
                 ('Fernhill-Systems-proposal.pdf', 'Fernhill_Systems_RFP.docx', 'FernhillSystems_bid.pdf')),
                ('ko', '가람 데이터진흥원', '기관 A',
                 ('가람_데이터진흥원_제안요청서.docx', '가람-데이터진흥원.pdf', '가람데이터진흥원.hwp'))):
            for form in forms:
                with self.subTest(form=form), patch('colvia.ui_language.ui_language', return_value=lang):
                    text = f'{name}.\n{form}\n'
                    doc = local(text, name, lang)
                    self.assertIn(form, doc.text)
                    start = text.index(form)
                    self.assertTrue(any(i < start+len(form) and j > start
                                        for i,j in ReviewChecks(doc).pending))
                    self.assertGreater(restored(form, doc.mapping, lang)[3], 0)
                    frames = []
                    review = Review(text.encode(), '.md', {label:name}, None,
                                    lambda f: frames.append(f) or {'action':'cancel'},
                                    scope='summary.md', editable_names=True)
                    masks = tuple(item.span for item in review._visible_recommendations())
                    self.assertTrue(masks)
                    self.assertIsNone(review.finish())
                    self.assertNotIn('accept', dict(frames[0]['actions']))
                    self.assertIn('suggestions', dict(frames[0]['actions']))
                    self.assertIn('등록한' if lang == 'ko' else 'registered', frames[0]['heading'])
                    work = review.driver
                    self.assertFalse(work.safe_for_result(form))
                    self.assertFalse(work.safe_for_agent(form))
                    with self.assertRaises(RecordError):
                        work.preview()
                    self.assertNotIn(form, work.preview(masks))

    def test_unrelated_words_stay_visible(self):
        for lang, name, control in (('en', 'Jo', 'Journal Joint'), ('en', 'HR', 'Chrome'),
                                     ('ko', '한빛', '한빛나래'), ('en', 'Ann', 'Annual planning')):
            with self.subTest(name=name):
                text = f'{name}.\n{control}\n'
                doc = local(text, name, lang)
                self.assertIn(control, doc.text)
                work = driver(text, {'Vendor A':name}, lang)
                self.assertIn(control, work.prepare())
                self.assertTrue(work.safe_for_result(control))

    def test_mixed_markup_and_particles(self):
        for lang, name, label in (('en', 'Jo', 'Person A'), ('ko', '윤가온', '사람 A')):
            forms = [f'**_{name}_**', f'＿{name}＿', f'__{name} __{name}__ {name}__',
                     f'____{name}에게도____', f'__{name}_v2']
            if lang == 'ko':
                forms.append(f'_담당_{name}팀장님은_')
            phrase = ' '.join(forms)
            with self.subTest(lang=lang):
                work = driver(name + '.\n' + phrase, {label:name}, lang)
                self.assertNotIn(name, work.prepare())
                self.assertFalse(work.safe_for_result(phrase))
                self.assertNotIn(name, local(name + '.\n' + phrase, name, lang).text)

    def test_literal_alias_cannot_become_a_restoration_target(self):
        for literal in ('file_Person A_v2.docx', 'Person A_prod', 'Person A_팀'):
            with self.subTest(literal=literal):
                work = driver('Jo.\n' + literal, {'Person A':'Jo'}, 'en')
                self.assertTrue(any(h.kind == 'label-collision' for h in work.hits))
                self.assertNotIn(literal, work.prepare())

    def test_numbered_alias_cannot_replace_a_shorter_one(self):
        with self.assertRaises(RecordError):
            driver('Jo. Kate. Jo-1', {'Person A':'Jo','Person A-1':'Kate'}, 'en')

    def test_follow_up_points_out_the_visible_spelling(self):
        for name, spelling, lang in (('Jo', 'report-Jo.pdf', 'en'), ('윤가온', '윤가온2차', 'ko')):
            with self.subTest(name=name), patch('colvia.ui_language.language_status',
                                                return_value={'language':lang}):
                doc = local(name + '.', name, lang)
                copy = Mock(code=doc.code, mapping=doc.mapping, commitment='id')
                store = Mock()
                store.load.return_value = copy
                store.filters.return_value = (), ()
                with patch('colvia.pseudonym_chat._copy', return_value=True) as clip:
                    self.assertEqual(('copied', False), _conversation(
                        lambda page: {'action':'paste','text':spelling}, store, copy, True))
                self.assertEqual(spelling, clip.call_args.args[3])
                self.assertIn('공유 전에' if lang == 'ko' else 'Check before sharing',
                              clip.call_args.kwargs['summary'])
                self.assertTrue(clip.call_args.kwargs['marks'])

    def test_suggestion_and_replacement_cover_the_same_two_locations(self):
        for name, lang, key in (('가람데이터진흥원', 'ko', '발주기관'),
                                ('Northwind Data Agency', 'en', 'Client')):
            with self.subTest(lang=lang), patch('colvia.ui_language.ui_language', return_value=lang):
                source = f'{key}: {name}\n{name}_RFP-2031-017.docx\n'
                review = Review(source.encode(), '.md', {}, None, lambda page: {'action':'cancel'},
                                scope='summary.md', editable_names=True)
                item, = (i for i in review._available_name_suggestions({}) if i.original == name)
                self.assertEqual(2, len(item.occurrences))
                work = review.driver.reconfigure({item.label:name})
                self.assertIsNone(review._unconfirmed_suggestions(work, {item.label:item}))
                self.assertNotIn(name, work.preview())

    def test_korean_short_forms_are_review_locations_only(self):
        name, short = '가람데이터진흥원', '가람원'
        for definition in ('(이하 "가람원")', '(이하 가람원이라 한다)', '(이하 “가람원”이라 한다)',
                           "(이하 '가람원')", '(약칭 가람원)', '(가람원)', '(이하 "가람원"이라 칭함)',
                           '(이하 "가람원"이라 한다)'):
            with self.subTest(definition=definition):
                source = f'발주기관: {name}\n{name}{definition}은 발주한다.\n가람원이 검수한다.'
                doc = Document(source, 'ko', kind='md')
                self.assertEqual(2, doc.text.count(short))
                pending = ReviewChecks(doc).pending
                for start in (source.index(short), source.rindex(short)):
                    self.assertIn((start, start+len(short)), pending)
