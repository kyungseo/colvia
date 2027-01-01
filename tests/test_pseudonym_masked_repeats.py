"""Owner previews must cover repeats without silently editing older approvals."""
from hashlib import sha256
import unittest
from unicodedata import normalize
from unittest.mock import patch

from colvia.platforms.pptx_pseudonym_driver import JoinedName, PptxDriver
from colvia.pseudonym_intake import encode_review_positions, render_review
from colvia.pseudonym_review_session import Review
from colvia.pseudonym_work_recommendations import category


class MaskedRepeats(unittest.TestCase):
    def test_automatic_spelling_in_text_and_filenames(self):
        for ext in ('.txt', '.md'):
            for lang, field, name, repeat in (
                    ('ko', '담당자', '윤가온', '윤가온에게도 전달'),
                    ('ko', '담당자', '윤가온', '윤가온팀장님은 확인'),
                    ('ko', '담당자', '윤가온', '회의록_윤가온_v2.docx'),
                    ('ko', '업체명', '다솔기획', '다솔기획_자료.pdf'),
                    ('en', 'Contact', 'Mira Fern', 'minutes_Mira Fern_v2.docx'),
                    ('en', 'Vendor', 'River Fern', 'River Fern_report.pdf')):
                for form in ('NFC', 'NFD'):
                    with self.subTest(ext=ext, lang=lang, repeat=repeat, form=form):
                        text = f'{field}: {name}\n\n{normalize(form, repeat)}\n'
                        d = PptxDriver(text.encode(), {}, lambda: None, language=lang,
                                       source_type=ext, manual_review=True,
                                       owner_confirm=lambda work: ((), work.preview()))
                        d._render()
                        preview = d.preview()
                        self.assertEqual(normalize('NFC', preview),
                                         normalize('NFC', text).replace(name, d.marker))
                        self.assertIsNotNone(d.prepare())
                        self.assertTrue(d.safe_for_agent(preview))
                        self.assertTrue(d.safe_for_result(preview))
                        self.assertFalse(d.safe_for_agent(repeat))
                        self.assertFalse(d.safe_for_result(repeat))
                        self.assertFalse(d.names_in_copy)

    def test_ambiguous_position_requires_a_real_mask_before_delivery(self):
        for lang, field, name, repeat in (
                ('ko', '담당자', '윤가온', '윤가온2차'),
                ('ko', '담당자', '윤가온', '2027윤가온'),
                ('en', 'Contact', 'Mira Fern', 'Mira Fern2'),
                ('en', 'Contact', 'Mira Fern', 'Mira_Fern.docx')):
            with self.subTest(repeat=repeat), patch('colvia.ui_language.ui_language', return_value=lang):
                text = f'{field}: {name}\n\n{repeat}\n'
                frames = []
                review = Review(text.encode(), '.txt', {}, None,
                                lambda page: frames.append(page) or {'action':'cancel'},
                                scope='summary.md', editable_names=True)
                d = review.driver
                with self.assertRaises(JoinedName):
                    d.preview()
                self.assertIsNone(review.finish())
                self.assertEqual(frames[0]['heading'], '이름이 남아 있을 수 있습니다' if lang == 'ko'
                                 else 'A name may still be visible')
                self.assertNotIn('accept', dict(frames[0]['actions']))
                self.assertIn('suggestions', dict(frames[0]['actions']))
                self.assertEqual(category('attached-name'), '이름과 같은 부분' if lang == 'ko'
                                 else 'Text matching a name')
                spans = tuple(item.span for item in review._visible_recommendations())
                start = text.rindex(repeat) + repeat.index('윤' if lang == 'ko' else 'M')
                self.assertIn((start, start+len(name)), spans)
                preview = d.preview(spans)
                self.assertEqual(preview.count(d.marker), 2)
                self.assertTrue(d.safe_for_agent(preview))
                self.assertFalse(d.safe_for_agent(repeat))
                self.assertFalse(d.safe_for_result(repeat))

    def test_read_only_names_do_not_promise_unavailable_suggestions(self):
        for lang in ('ko', 'en'):
            with self.subTest(lang=lang), patch('colvia.ui_language.ui_language', return_value=lang):
                frames = []
                review = Review(b'Contact: Mira Fern\n\nMira_Fern.docx\n', '.md', {}, None,
                                lambda page: frames.append(page) or {'action':'cancel'},
                                scope='summary.md', editable_names=False)
                self.assertIsNone(review.finish())
                actions = dict(frames[0]['actions'])
                self.assertNotIn('suggestions', actions)
                self.assertNotIn('가림 추천' if lang == 'ko' else 'Suggested masks', frames[0]['hint'])
                self.assertIn(actions['find'], frames[0]['hint'])

    def test_manual_mask_in_earlier_approval_requires_matching_digest(self):
        text = '담당자: 윤가온\n\n파일_윤가온_v2.txt\n'
        i = text.rindex('윤가온')
        positions = ((i, i+2),)
        stored = encode_review_positions(text, positions)
        old = '담당자: 〔가림〕\n\n파일_〔가림〕온_v2.txt\n'
        digest = sha256(old.encode()).hexdigest()
        with patch('colvia.ui_language.ui_language', return_value='ko'):
            for fingerprint, expected in ((digest, old), ('0'*64, old.replace('온_v2', '_v2'))):
                d = render_review(text.encode(), '.txt', {}, stored, manual_review=True,
                                  preview_sha256=fingerprint)
                self.assertEqual(d.preview(positions), expected)
                self.assertFalse(d.safe_for_result('파일_윤가온_v2.txt'))

    def test_existing_masks_and_registered_alias_stay_separate(self):
        text = '담당자: 윤가온\n\n윤가온에게도. 박여름. u@example.org\n'
        d = PptxDriver(text.encode(), {'사람 A':'박여름'}, lambda: None, source_type='.txt')
        d._render()
        self.assertEqual(d.preview().count(d.marker), 3)
        self.assertEqual(d.names_in_copy, {'사람 A':'박여름'})
        self.assertNotIn('u@example.org', d.preview())
        self.assertFalse(d.safe_for_result('u@example.org'))
