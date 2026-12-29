"""Regression coverage for local copy keys, decision citations and format advice."""
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.knowledge_decisions import decision_lines, document_claims
from colvia.knowledge_match import Search
from colvia.presentation import pseudonym_limit_message
from colvia.pseudonym_document import Document, units


class LocalKeyRuleTests(unittest.TestCase):
    def test_multiword_fields_keep_the_whole_span_and_stronger_locks(self):
        value = 'Orange Bronze Park'
        for lang, label, locked in (('en', 'API key', True), ('en', 'Production key', False),
                                    ('ko', '운영 키', False)):
            with self.subTest(label=label):
                text = f'{label}: {value}| 8080'
                doc = Document(text, lang)
                start = text.index(value)
                hit = doc.detections[start, start + len(value)]
                self.assertEqual(locked, hit.locked)
                self.assertEqual(text.replace(value, doc.mask), doc.text)
                self.assertFalse(doc.mapping)

    def test_ambiguous_values_stay_local_and_can_be_kept_one_at_a_time(self):
        for lang, label, suffix in (
            ('ko', '운영 키', ' 교체'),
            ('ko', 'API 키', ' 교체'),
            ('en', 'Production key', ' rotation'),
            ('en', 'API key', ' rotation'),
        ):
            for value, context in (('AES-256-GCM', ''), ('2026-12-28', suffix)):
                with self.subTest(lang=lang, label=label, value=value):
                    text = f'{value}\n{label}: {value}{context}\n{value}'
                    document = Document.extract(text.encode(), '.md', lang)
                    start = text.index(value, len(value))
                    bounds = start, start + len(value)
                    self.assertEqual({bounds}, set(document.detections))
                    hit = document.detections[bounds]
                    self.assertEqual(('mask', True, False, False),
                                     (hit.kind, hit.uncertain, hit.locked, hit.bulk_allowed))
                    self.assertEqual(text[:start] + document.mask + text[bounds[1]:], document.text)
                    self.assertFalse(document.mapping)
                    displayed = units(document.text[:start]), units(document.text[:start] + document.mask)
                    with self.assertRaises(RecordError):
                        document.change('keep', *displayed, True)
                    document.change('keep', *displayed, False)
                    self.assertEqual(text, document.text)
                    self.assertFalse(document.masked_values())

    def test_clear_values_and_truncated_spellings_stay_locked_at_repeats(self):
        values = ('sk-' + 'X' * 20, 'gV4qL9yE2_iZ8n6R3tFsUw1m', 'synthetic_key_1...', 'prefix_2…')
        for lang, label in (('ko', '운영 키'), ('en', 'Production API key')):
            for value in values:
                with self.subTest(lang=lang, value=value):
                    text = f'{value}\n**{label}:** `{value}`\n{value}'
                    document = Document.extract(text.encode(), '.md', lang, allow_disclosure=True)
                    self.assertEqual(text.replace(value, document.mask), document.text)
                    self.assertEqual((value,), document.masked_values())
                    self.assertFalse(document.mapping)
                    self.assertEqual(3, len(document.detections))
                    self.assertTrue(all(h.locked and not h.exception_allowed for h in document.detections.values()))

    def test_independent_password_evidence_overrides_an_ambiguous_key(self):
        value = 'AES-256-GCM'
        text = f'API key: {value}; Password: "{value}"\n{value}'
        document = Document.extract(text.encode(), '.md', 'en', allow_disclosure=True)
        self.assertEqual(text.replace(value, document.mask), document.text)
        self.assertEqual(3, len(document.detections))
        self.assertTrue(all(h.locked and not h.exception_allowed for h in document.detections.values()))


class DecisionCodeRuleTests(unittest.TestCase):
    def test_open_tag_references_preserve_citation_lines(self):
        for tag in ('script', 'code', 'pre', 'style'):
            for reference in (f'<{tag}>', f'`<{tag}>`', f'``<{tag}> `example```', f'\\<{tag}>'):
                with self.subTest(tag=tag, reference=reference):
                    body = f'# 재시도 규칙\r\n사용자가 {reference} 태그를 볼 수 있다.\r\n'
                    body += '## 현재 결정\r\n재시도 횟수를 최대 3회로 제한한다.\r\n'
                    expected = [(4, 'current')]
                    claims = document_claims(body, Search('재시도 결정'))
                    self.assertEqual(expected, [(i['line'], i['role']) for i in claims])
                    self.assertEqual(list(map(len, body.splitlines())), list(map(len, decision_lines(body))))

    def test_code_does_not_promote_an_example_into_a_decision(self):
        faux = 'We decided to allow 99 retries.'
        for example in (
            f'<script>\n{faux}\n</script>',
            f'HTML tag: <script>\n<script>\n{faux}\n</script>',
            f'<pre><code>\n{faux}\n</code></pre>',
            f'```html\n<code>\n{faux}\n```',
            f'``<script>{faux}</script>``',
            f'<script>\nconst test = `\n{faux}\n`;',
        ):
            with self.subTest(example=example):
                body = '# Retry policy\n' + example + '\n## Current decision\nAllow 3 retries.\n'
                claims = document_claims(body, Search('retries decision'))
                self.assertEqual([(len(body.splitlines()), 'current')],
                                 [(i['line'], i['role']) for i in claims])


class SourceFormatRuleTests(unittest.TestCase):
    def test_hwp_and_hwpx_advice_points_to_word_in_both_languages(self):
        for lang, guidance in (('ko', 'HWP·HWPX는 Word(.docx)로 저장하세요.'),
                               ('en', 'Save HWP and HWPX files as Word (.docx).')):
            with self.subTest(lang=lang):
                with patch('colvia.ui_language.language_status', return_value={'language': lang}):
                    message = pseudonym_limit_message('source-unsupported')
                self.assertIn(guidance, message)
                self.assertNotIn('PDF', message)
