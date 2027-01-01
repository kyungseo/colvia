"""A possible suffix is a local check, never permission to change a word."""
from unicodedata import normalize
from unittest import TestCase
from unittest.mock import patch

from colvia.pseudonym_document import Document, units
from colvia.pseudonym_review_checks import ReviewChecks
from colvia.pseudonym_review_session import Review
from colvia.pseudonym_work_recommendations import category


def pairs(source, part):
    return [(i, i + len(part)) for i in range(len(source)) if source.startswith(part, i)]


class AttachedNames(TestCase):
    def test_chat_only_lists_the_registered_prefix(self):
        for form in ('NFD', 'NFC'):
            for language in ('ko', 'en'):
                for base, tail in (('여울빛', '길'), ('유리', '씨가'), ('하늘정원', '본점'),
                                   ('여울빛', '씨앗'), ('여울빛', '에게도착'), ('Pine', '공원')):
                    with self.subTest(form=form, language=language, spelling=base, tail=tail):
                        name = normalize(form, base)
                        source = normalize(form, f'{base}. 🪴 {base}{tail}. 첫{base}{tail}.')
                        doc = Document(source, language)
                        if name not in doc.mapping.values():
                            doc.change('alias', 0, units(name), False)
                        selected = pairs(source, name)[1]
                        before = doc.text, dict(doc.mapping), doc.edits
                        checks = ReviewChecks(doc)
                        self.assertEqual(checks.pending.get(selected), 'possible-name')
                        self.assertNotIn(pairs(source, name)[2], checks.pending)
                        self.assertEqual(before, (doc.text, doc.mapping, doc.edits))
                        self.assertIn(normalize(form, base + tail), doc.text)
                        self.assertIn(selected, checks.private_spans)

    def test_shorter_name_does_not_win_or_persist_after_undo(self):
        doc = Document('누리. 누리별. 누리별길. Ann. Annex. 누리-별.', 'ko')
        for name in ('누리', '누리별', 'Ann'):
            start = doc.text.index(name + '.')
            doc.change('alias', units(doc.text[:start]), units(doc.text[:start + len(name)]), False)
        span = pairs(doc.original, '누리별')[1]
        checks = ReviewChecks(doc)
        self.assertIn(span, checks.pending)
        # A Korean hyphen separates repeated names. A Latin suffix is still part of Annex.
        self.assertEqual(checks.pending[pairs(doc.original, '누리')[-1]], 'repeat')
        self.assertNotIn(pairs(doc.original, 'Ann')[-1], checks.pending)
        doc.undo()
        doc.undo()
        self.assertNotIn(span, ReviewChecks(doc).pending)
        doc.redo()
        self.assertIn(span, ReviewChecks(doc).pending)

    def test_familiar_endings_remain_on_the_existing_review_path(self):
        from colvia.pseudonym_name_clues import attached_name_spans
        for form in ('NFD', 'NFC'):
            source = normalize(form, '유리에게도 여울빛님 여울빛팀장님은 여울빛이라는 '
                                     '여울빛길 여울빛등대 유리씨 뒤-유리문 Annex')
            names = ('유리', '여울빛', 'Ann')
            self.assertEqual([normalize('NFC', source[i:j])
                              for i, j in attached_name_spans(source, names)],
                             ['여울빛', '여울빛', '유리', '유리'])

    def test_mask_keep_and_undo(self):
        doc = Document('여울빛. 여울빛길.', 'en')
        doc.change('alias', 0, 3, False)
        chosen = pairs(doc.original, '여울빛')[1]
        for action in ('mask', 'keep'):
            start = doc.text.index('여울빛길')
            doc.change(action, units(doc.text[:start]), units(doc.text[:start+3]), False)
            self.assertNotIn(chosen, ReviewChecks(doc).pending)
            doc.undo()
            self.assertIn(chosen, ReviewChecks(doc).pending)

    def test_work_check_is_optional_and_keeps_text_and_positions(self):
        for lang in ('ko', 'en'):
            for name, tail in (('여울빛', '길'), ('유리', '팀장님'), ('정원연구소', '별관')):
                with self.subTest(lang=lang, name=name), patch(
                        'colvia.ui_language.language_status', return_value={'language': lang}):
                    original = f'{name}. {name}{tail}. 새{name}{tail}.'
                    review = Review(original.encode(), '.txt', {'사람 B': name}, None, None,
                                    scope='garden.md', editable_names=True)
                    source = review.driver.document.source
                    selected = pairs(source, name)[0]
                    hits = [r for r in review._visible_recommendations() if r.kind == 'attached-name']
                    self.assertEqual([r.span for r in hits], [selected])
                    self.assertIn('이름' if lang == 'ko' else 'name', category(hits[0].kind))
                    self.assertEqual(review.positions, set())
                    self.assertEqual(review.driver.document.source, source)
                    review.positions.add(selected)
                    self.assertNotIn(hits[0], review._visible_recommendations())

    def test_registered_prefix_cannot_split_an_existing_field(self):
        for field in ('시스템: 별샘물길', '회사명: 별샘물길', 'api_key=별샘물길. 확인 대기'):
            with self.subTest(field=field):
                text = '별샘물.\n' + field + '\n다른 곳은 별샘물정원.'
                review = Review(text.encode(), '.txt', {'사람 A': '별샘물'}, None, None,
                                scope='garden.md', editable_names=True)
                first, second = pairs(review.driver.document.source, '별샘물')
                offered = review._visible_recommendations()
                self.assertEqual([r.span for r in offered if r.kind == 'attached-name'], [second])
                possible = [r for group in review._available_name_suggestions(review.names)
                            for r in group.occurrences]
                self.assertTrue(any(r.start <= first[0] and r.end > first[1] for r in (*offered, *possible)))

    def test_complete_field_at_another_location_has_priority(self):
        for field in ('시스템', '회사명'):
            text = f'별샘물.\n{field}: 별샘물길\n다른 곳은 별샘물길.'
            review = Review(text.encode(), '.txt', {'사람 A': '별샘물'}, None, None,
                            scope='garden.md', editable_names=True)
            whole = pairs(review.driver.document.source, '별샘물길')
            offered = review._visible_recommendations()
            names = [r for group in review._available_name_suggestions(review.names)
                     for r in group.occurrences]
            self.assertEqual([r.span for r in offered if r.kind == 'attached-name'], [])
            self.assertTrue(set(whole) <= {r.span for r in (*offered, *names)})

    def test_location_uses_masks_on_both_sides_and_at_the_cutoff(self):
        for lang in ('ko', 'en'):
            with patch('colvia.ui_language.language_status', return_value={'language': lang}):
                for token in ('user@example.invalid', '010-0000-0000'):
                    private = 'x' * 48
                    text = f'별샘물.\n{private} 별샘물길 {token}'
                    review = Review(text.encode(), '.txt', {'사람 A': '별샘물'}, None, None,
                                    scope='garden.md', editable_names=True)
                    body = review.driver.document.source
                    review.positions.add(pairs(body, private)[0])
                    before = review.driver.preview(review.positions)
                    self.assertNotIn(token, before)
                    item, = [r for r in review._visible_recommendations() if r.kind == 'attached-name']
                    match = review._recommendation_location(item, {})
                    self.assertIn('⟦별샘물⟧길', match.passage)
                    self.assertNotIn(token, match.passage)
                    self.assertNotIn('xxx', match.passage)
                    self.assertEqual(match.passage.count('〔가림〕' if lang == 'ko' else '〔Masked〕'), 2)
                    self.assertEqual((match.start, match.end), item.span)
                    self.assertEqual(review.driver.preview(review.positions), before)
