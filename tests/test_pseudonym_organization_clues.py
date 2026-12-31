"""Synthetic review of organization fields. No native windows or file writes."""

import unittest
from unittest.mock import patch

from colvia.pseudonym_chat import review
from colvia.pseudonym_chat_window import response
from colvia.pseudonym_document import Document, indices
from colvia.pseudonym_residuals import residuals
from colvia.pseudonym_review_checks import ReviewChecks


def hints(text):
    return [(text[a:b], kind) for a, b, kind in residuals(text)]


class OrganizationClues(unittest.TestCase):
    def test_only_complete_organization_values_expand(self):
        for text, value in (
            ('발주기관: 푸른섬 데이터 진흥원', '푸른섬 데이터 진흥원'),
            ('Client: University of Newfield', 'University of Newfield'),
            ('🔍 | 수행사 | 하늘빛 돌담 |', '하늘빛 돌담'),
            ('“Supplier”: “Grove and Wren”', 'Grove and Wren'),
            ('Ｖｅｎｄｏｒ： Ｎｏｒｔｈ Ｓｐａｒ', 'Ｎｏｒｔｈ Ｓｐａｒ'),
            ('Organisation = The House of the Five Reeds', 'The House of the Five Reeds'),
        ):
            with self.subTest(text=text):
                self.assertEqual([(value, 'context')], hints(text))

    def test_delimiters_assignments_and_existing_blanks(self):
        for suffix in ('\r\nOther Text', '\tOther Text', '       Other Text', ' (Other Text)',
                       ', Other Text', ' | Other Text', '; Other Text', '. Other Text',
                       ' Project Manager: Sam Brook', ' API Key:             ',
                       ' Client Secret:        ', ' Contact Name:       '):
            with self.subTest(suffix=suffix):
                self.assertEqual([('Harbor of Light', 'context')], hints('Client: Harbor of Light' + suffix))
        for label, kind in (('API Key:', 'sensitive'), ('Bearer', 'sensitive'),
                            ('User ID=', 'identifier'), ('Vendor:', 'context')):
            self.assertEqual([('Harbor of Light', 'context'), ('Quartz', kind)],
                             hints('Client: Harbor of Light ' + label + ' Quartz'))
        self.assertEqual([('꽃잎 배움터', 'context'), ('파랑 돌길', 'context')],
                         hints('발주처: 꽃잎 배움터, 수행사: 파랑 돌길'))

    def test_ambiguous_fields_do_not_expand_by_a_fixed_number_of_words(self):
        for text, first in (
            ('Contact: Robin Gray', 'Robin'), ('담당자: 하늘 대리', '하늘'),
            ('Client: Please send your offer by mail.', 'Please'),
            ('Client: Grove of Stars will confirm the dates.', 'Grove'),
            ('회사명: 아래 내용을 먼저 검토하세요.', '아래'),
            ('소속: 계약 담당자가 검토합니다', '계약'),
            ('Vendor: Red Blue Green Navy Pink Lime Silver', 'Red'),
            ('Client: Red       Meadow', 'Red'), ('Client: Red of', 'Red'),
        ):
            with self.subTest(text=text):
                self.assertEqual([(first, 'context')], hints(text))

    def test_next_visible_match_aliases_one_name_and_preserves_another_clue(self):
        for lang, prefix, name, field, other in (
            ('ko', '발주기관: ', '푸른섬 데이터 진흥원', '비밀번호', '제안사: 강바람 나눔 조합'),
            ('en', 'Client: ', 'University of Newfield', 'API Key', 'Client: Garden of Waves'),
        ):
            raw = f'{prefix}{name} {field}: Demo17\n{other}'
            for suffix in ('.txt', '.md'):
                with self.subTest(lang=lang, suffix=suffix):
                    doc = Document.extract(raw.encode(), suffix, lang, allow_disclosure=True)
                    before = doc.text
                    self.assertIn(name, before)
                    self.assertNotIn('Demo17', before)
                    pending = list(ReviewChecks(doc).pending)
                    self.assertEqual([name, other.split(': ')[1]], [raw[a:b] for a, b in pending])
                    actions = iter(('nextOpen', 'alias', 'approve'))
                    frames = []

                    def send(page):
                        frames.append(page)
                        start, end = page['focus']
                        return response(page, dict(action=next(actions), start=start, end=end, all=False, text=''))

                    with patch('colvia.ui_language.ui_language', return_value=lang):
                        self.assertTrue(review(doc, send))
                    self.assertEqual(3, len(frames))
                    self.assertEqual(name, before[slice(*indices(before, *frames[1]['focus']))])
                    self.assertNotIn(name, str(frames[0]['groups']))
                    label, = (k for k, v in doc.mapping.items() if v == name)
                    self.assertEqual(before.replace(name, label), doc.text)
                    self.assertEqual(raw, doc.original)
                    self.assertEqual({pending[1]: 'context'}, ReviewChecks(doc).pending)
                    doc.undo()
                    self.assertEqual(before, doc.text)

    def test_repeat_takes_precedence_and_mask_breaks_a_name(self):
        name = 'Garden of Waves'
        raw = 'Client: ' + name + '\nClient: ' + name
        doc = Document.extract(raw.encode(), '.md', 'en', allow_disclosure=True)
        start = raw.index(name)
        doc.change('alias', start, start + len(name), False)
        self.assertEqual({(raw.rindex(name), len(raw)): 'repeat'}, ReviewChecks(doc).pending)
        doc.undo()
        cut = raw.index('of')
        doc.change('mask', cut, cut + 2, False)
        self.assertFalse(any(i < cut + 2 and j > cut for i, j in ReviewChecks(doc).pending))


if __name__ == '__main__':
    unittest.main()
