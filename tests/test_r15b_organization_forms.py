"""Review linked organization spellings without editing or combining them."""

import unittest
from unittest.mock import patch

from colvia.pseudonym_chat import restored
from colvia.pseudonym_copy_editor import navigation
from colvia.pseudonym_document import Document
from colvia.pseudonym_review_checks import ReviewChecks


class OrganizationFormsTests(unittest.TestCase):
    def check_read_only(self, doc, expected):
        before = doc.text, doc.edits, dict(doc.mapping), tuple(doc.history)
        checks = ReviewChecks(doc)
        marked = {pair for pair, kind in checks.pending.items() if kind == 'possible-name'}
        self.assertTrue(set(expected) <= marked)
        urgent = {}
        _, groups = navigation(doc, checks, urgent=urgent)
        for i, j in expected:
            start, end = doc._focus(i, j)
            self.assertIn((start, end), urgent)
            self.assertTrue(any(a == start and b == end for _, rows in groups for a, b, _ in rows))
        self.assertEqual(before, (doc.text, doc.edits, doc.mapping, tuple(doc.history)))

    def test_parenthetical_partner_is_a_visible_hint_in_both_directions(self):
        for lang, full, short in (
            ('ko', '나래기술진흥원', '나진원'),
            ('en', 'Alder Field Council', 'AFC'),
        ):
            for action in ('mask', 'alias'):
                for edit, other in ((full, short), (short, full)):
                    with self.subTest(lang=lang, action=action, edit=edit):
                        source = f'🌿\n{full} ({short})\n{other}\n'
                        doc = Document(source, lang)
                        here, later = source.index(other), source.rindex(other)
                        locations = [(i, i+len(other)) for i in (here, later)]
                        self.assertFalse(set(locations) & ReviewChecks(doc).pending.keys())
                        start = source.index(edit)
                        doc.change(action, *doc._focus(start, start+len(edit)), False)
                        self.check_read_only(doc, locations)
                        self.assertIn(other, doc.text)
                        self.assertTrue(doc.undo())
                        self.assertFalse(set(locations) & ReviewChecks(doc).pending.keys())
                        self.assertTrue(doc.redo())
                        self.check_read_only(doc, locations)

    def test_legal_affix_and_exact_core_keep_independent_edit_targets(self):
        for lang, full, short in (
            ('ko', '(주)구름결소재', '구름결소재'),
            ('ko', '솔빛정밀(주)', '솔빛정밀'),
            ('en', 'Alder Field Holdings Co., Ltd.', 'Alder Field Holdings'),
            ('en', 'Juniper Ridge Labs LLC', 'Juniper Ridge Labs'),
        ):
            for formal_edited in (True, False):
                with self.subTest(lang=lang, full=formal_edited):
                    source = f'🌿\n{full}\n{short}\n'
                    formal = source.index(full)
                    core = source.rindex(short)
                    forms = ((formal, formal+len(full)), (core, core+len(short)))
                    # Some of these formal forms are already hidden by the regular
                    # detector. Exercise the state where one spelling is still visible.
                    with patch('colvia.pseudonym_document.detect', return_value=()):
                        doc = Document(source, lang)
                    selected, other = forms if formal_edited else forms[::-1]
                    doc.change('alias', *doc._focus(*selected), False)
                    self.check_read_only(doc, (other,))
                    doc.change('alias', *doc._focus(*other), False)
                    self.assertEqual(set(doc.mapping.values()), {full, short})
                    self.assertEqual(restored(doc.text, doc.mapping, lang)[0], source)
                    self.assertNotIn(other, ReviewChecks(doc).pending)

    def test_unique_definition_does_not_join_two_organizations_or_code(self):
        full, short = 'Alder Field Council', 'AFC'
        other_full = 'Arbor Ferry Committee'
        source = f'{full} ({short})\n{other_full} ({short})\n{short}\n`{short}`\n'
        doc = Document(source, 'en', kind='md')
        span = source.index(full), source.index(full)+len(full)
        doc.change('alias', *doc._focus(*span), False)
        first = source.index(short)
        marked = {pair for pair, kind in ReviewChecks(doc).pending.items() if kind == 'possible-name'}
        self.assertEqual(marked, {(first, first+len(short))})
        self.assertEqual(set(doc.mapping.values()), {full})

    def test_unrelated_technical_abbreviation_and_lowercase_legal_word(self):
        source = 'Backup Path (BP)\nAlder Field\nAlder Field limited access.\n'
        with patch('colvia.pseudonym_document.detect', return_value=()):
            doc = Document(source, 'en')
        start = source.index('Backup Path')
        doc.change('alias', *doc._focus(start, start+len('Backup Path')), False)
        start = source.index('Alder Field')
        doc.change('alias', *doc._focus(start, start+len('Alder Field')), False)
        hints = [source[i:j] for (i, j), kind in ReviewChecks(doc).pending.items() if kind == 'possible-name']
        self.assertNotIn('BP', hints)
        self.assertNotIn('Alder Field limited', hints)
