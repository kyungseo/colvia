"""Exercise the native selection protocol without a window, network or clipboard."""

import unittest

from colvia.codec import RecordError
from colvia.pseudonym_chat_window import response
from colvia.pseudonym_document import Document
from colvia.pseudonym_review_checks import ReviewChecks
import test_pseudonym_copy_editor as editor


def run(doc, *actions):
    return editor.LocalEditorTests().exercise(doc, [*actions, ('review', 'approve')])[1]


def menu(choice):
    return ('review', 'options'), ('choices', choice)


class MenuPaths(unittest.TestCase):
    def test_numbered_runs_stay_out_of_the_outline_and_keep_utf16_offsets(self):
        for language, title, body, first, second, last, next_title in (
            ('ko', '1. 사업 개요', '본문', '1. 접수', '2. 검토', '3. 회신', '2. 제안 안내'),
            ('en', '1. Scope', 'Body', '1) Collect', '2) Review', '3) Reply', '2. Proposal'),
        ):
            with self.subTest(language=language):
                text = '\n'.join((title, body + ' 🌱', first, ' \t', second, '', last, next_title))
                doc = Document(text, language)
                raw = doc.text.encode('utf-16-le')
                self.assertEqual([title, next_title],
                                 [raw[2*a:2*b].decode('utf-16-le') for a, b, kind in doc.marks
                                  if kind == 'heading'])
                outline = run(doc)[0]['groups'][-1]
                self.assertEqual([title, next_title], [row[2] for row in outline[1]])
                self.assertEqual(text, doc.text)

    def test_long_numbered_neighbor_is_still_a_list_item(self):
        text = '# Top\n1. ' + 'x' * 170 + '\n2. End\nBody\n4. Section\n4.1 Subtitle\n[Appendix]'
        doc = Document(text, 'en')
        self.assertEqual(['# Top', '4. Section', '[Appendix]'],
                         [doc.text[i:j] for i, j, kind in doc.marks if kind == 'heading'])

    def test_choice_captions_describe_eligible_matches_and_visibility(self):
        for lang, word, single, here, leave, restore in (
            ('ko', '꽃밭', '가명으로 바꾸기', '여기만 가명으로', '사본에 그대로 두기…', '원래 글로 되돌리기…'),
            ('en', 'Flowerbed', 'Use an alias', 'Alias just this one', 'Leave as is in the copy…',
             'Restore original text…'),
        ):
            def captions(d):
                before = d.text, list(d.edits), set(d.kept)
                result = dict(run(d, *menu('cancel'))[1]['actions'])
                self.assertEqual(before, (d.text, list(d.edits), set(d.kept)))
                return result

            with self.subTest(language=lang):
                d = Document(word, lang)
                d.focus = editor.select(d, word)
                labels = captions(d)
                self.assertEqual(single, labels['aliasOne'])
                self.assertEqual(leave, labels['keep'])
                page = run(d, *menu('keep'), ('batch', 'back'))[2]
                self.assertTrue(page['title'].startswith(leave[:-1]), page['title'])
                d = Document(' '.join([word] * 3), lang)
                d.focus = editor.select(d, word)
                labels = captions(d)
                self.assertEqual(here, labels['aliasOne'])
                self.assertIn('3', labels['quickAlias'])
                for action in ('alias', 'mask'):
                    d = Document(word, lang)
                    d.change(action, 0, len(word), False)
                    d.focus = d._focus(0, len(word))
                    labels = captions(d)
                    self.assertEqual(restore, labels['keep'])
                    page = run(d, *menu('keep'), ('batch', 'back'))[2]
                    self.assertTrue(page['title'].startswith(restore[:-1]), page['title'])
                    if action == 'mask':
                        self.assertEqual(single, labels['aliasOne'])
                d = Document('Email: contact@example.invalid', lang, allow_disclosure=True)
                d.focus = editor.select(d, d.mask)
                self.assertEqual(restore, captions(d)['keep'])

    def test_unrelated_amounts_do_not_imply_repeated_text(self):
        d = Document('계약 금액: 12,345원\n계약 금액: 98,765원', 'ko')
        d.focus = editor.select(d, '12,345원')
        labels = dict(run(d, *menu('cancel'))[1]['actions'])
        self.assertIn('2곳', labels['quickAlias'])
        self.assertEqual('12,345원 · 가명으로 바꾸기', labels['aliasOne'])

    def test_revising_returns_to_saved_copy_even_after_recovery(self):
        from colvia.pseudonym_chat import review
        from colvia.pseudonym_chat_window import WINDOW, WindowInterrupted
        for lang in ('ko', 'en'):
            ko = lang == 'ko'
            doc = Document('Leaf', lang)
            doc.change('alias', 0, 4, False)
            frames = []

            def send(page):
                frames.append(page)
                if len(frames) == 1:
                    raise WindowInterrupted(WINDOW)
                action = {'recover': 'resume', 'review': 'cancel', 'discard': 'discard'}[page['mode']]
                return response(page, dict(action=action, start=0, end=0, all=False, text=''))

            self.assertFalse(review(doc, send, revising=True))
            self.assertEqual(['review', 'recover', 'review', 'discard'], [p['mode'] for p in frames])
            back = '앞서 만든 사본으로 돌아가기' if ko else 'Back to previous copy'
            discard = '수정 버리고 사본으로 돌아가기' if ko else 'Discard edits and return to copy'
            self.assertEqual(back, dict(frames[2]['actions'])['cancel'])
            self.assertEqual(discard, dict(frames[1]['actions'])['cancel'])
            self.assertEqual(discard, dict(frames[3]['actions'])['discard'])
            self.assertIn('앞서 만든 사본' if ko else 'saved copy', frames[1]['text'])
            self.assertIn('이어서' if ko else 'resume', frames[1]['hint'])

    def test_find_separates_visible_originals_from_matches_in_labels(self):
        for lang, word in (('ko', '이름'), ('en', 'Name')):
            ko = lang == 'ko'
            doc = Document('🍁 Leaf · ' + word + ' · ' + word, lang)
            doc.change('alias', *editor.select(doc, 'Leaf'), False)
            doc.focus = [0, 0]
            step = ('review', 'search', dict(text=word))
            pages = run(doc, step, step, *menu('quickAlias'), step,
                        ('review', 'searchOriginal', dict(text=word)))
            self.assertIn('원문 2곳' if ko else 'Original text 2', pages[1]['status'])
            self.assertIn('표시 포함 1곳' if ko else 'With alias or mask 1', pages[1]['status'])
            self.assertIn('1번째(표시 포함)' if ko else '1 of 3 (with mark)', pages[1]['status'])
            self.assertIn('2번째(원문)' if ko else '2 of 3 (original text)', pages[2]['status'])
            self.assertIn('2', dict(pages[3]['actions'])['quickAlias'])
            self.assertIn('표시 포함 3곳' if ko else 'With alias or mask 3', pages[4]['status'])
            self.assertIn('원문 0곳' if ko else 'Original text 0', pages[5]['status'])
            self.assertNotIn('표시 포함' if ko else 'With alias or mask', pages[6]['status'])
            self.assertEqual(3, doc.text.count(word))
            start = doc.original.index(word)
            self.assertEqual(0, doc.remaining(start, start + len(word)))
            self.assertEqual(2, len(doc.mapping))
            self.assertNotIn(doc.code, str([p.get('status') for p in pages]))

    def test_mask_label_mixed_match_and_disclosed_contact_are_counted_separately(self):
        for lang, word in (('ko', '가림'), ('en', 'Masked')):
            doc = Document('🍁 Leaf ' + word, lang)
            doc.change('mask', *editor.select(doc, 'Leaf'), False)
            step = lambda value: ('review', 'search', dict(text=value))
            pages = run(doc, step(word), step('🍁 ' + doc.mask), step('nothing here'))
            self.assertIn('원문 1곳' if lang == 'ko' else 'Original text 1', pages[1]['status'])
            self.assertIn('원문 0곳' if lang == 'ko' else 'Original text 0', pages[2]['status'])
            self.assertNotIn('표시 포함' if lang == 'ko' else 'With alias or mask', pages[3]['status'])
            self.assertEqual(*doc.focus)
            contact = Document('Contact: sample@example.invalid', lang, allow_disclosure=True)
            contact.change('disclose', *contact.spans[0][:2], False)
            result = run(contact, step('sample'))
            self.assertEqual('사본에서 1곳 찾음 · 1번째' if lang == 'ko' else 'Copy · Match 1 of 1',
                             result[1]['status'])

    def test_mask_confirms_the_whole_visible_value_after_a_partial_search(self):
        for lang in ('ko', 'en'):
            ko = lang == 'ko'
            for field, value, part in (('Email', 'sample@example.invalid', 'sample'),
                                       ('전화', '010-3145-6288', '3145'),
                                       ('주소', '서울시 푸른구 강빛로 28', '강빛로'),
                                       ('Date of birth', '1991-03-04', '1991')):
                with self.subTest(lang=lang, field=field):
                    doc = Document(f'🌱 {field}: {value} / extra', lang, allow_disclosure=True)
                    doc.change('disclose', *editor.select(doc, doc.mask), False)
                    doc.focus = [0, 0]
                    step = ('review', 'search', dict(text=part))
                    pages = run(doc, step, *menu('mask'), ('batch', 'back'))
                    self.assertEqual(part, editor.selection(doc))
                    self.assertEqual(value, pages[3]['text'])
                    self.assertIn('전체' if ko else 'whole', dict(pages[2]['actions'])['mask'])
                    self.assertIn('전체' if ko else 'whole', dict(pages[3]['actions'])['applyAll'])
                    self.assertEqual(doc.original, doc.text)
                    applied = run(doc, *menu('mask'), ('batch', 'applyAll'))
                    self.assertEqual(value, applied[2]['text'])
                    self.assertEqual(doc.original.replace(value, doc.mask), doc.text)
                    doc.undo()
                    self.assertEqual(doc.original, doc.text)
                    direct = run(doc, ('review', 'mask'), ('batch', 'back'))
                    self.assertEqual(value, direct[1]['text'])
                    self.assertEqual(doc.original, doc.text)

    def test_original_counts_both_hits_inside_one_mark_but_visits_it_once(self):
        for lang, name in (('ko', '단풍'), ('en', 'Leaf')):
            for how in ('mask', 'alias'):
                doc = Document(f'🌱 {name} {name} / {name}', lang)
                doc.change(how, *editor.select(doc, name + ' ' + name), False)
                doc.focus = [0, 0]
                search = ('review', 'searchOriginal', dict(text=name))
                pages = run(doc, search, search, search)
                self.assertEqual(pages[1]['focus'], pages[3]['focus'])
                self.assertNotEqual(pages[1]['focus'], pages[2]['focus'])
                for i, index in enumerate((1, 2, 1), start=1):
                    result = pages[i]['status']
                    self.assertIn('원본에서 3곳' if lang == 'ko' else '3 matches', result)
                    self.assertIn(f'사본 위치 {index}/2' if lang == 'ko' else f'Copy location {index} of 2', result)

    def test_match_across_label_edge_does_not_hide_an_overlapping_original(self):
        for lang in ('ko', 'en'):
            for how, bracket in (('mask', '〕'), ('alias', '⟧')):
                with self.subTest(lang=lang, how=how):
                    query = bracket * 2
                    doc = Document('🍃 Leaf' + query, lang)
                    doc.change(how, *editor.select(doc, 'Leaf'), False)
                    doc.focus = [0, 0]
                    step = ('review', 'search', dict(text=query))
                    pages = run(doc, step, step, step)
                    self.assertEqual(pages[1]['focus'], pages[3]['focus'])
                    self.assertEqual(pages[1]['focus'][0]+1, pages[2]['focus'][0])
                    self.assertEqual(editor.units(doc.text), pages[2]['focus'][1])
                    for page in pages[1:]:
                        self.assertIn('원문 1곳' if lang == 'ko' else 'Original text 1', page['status'])

    def test_preview_explains_local_scope_and_reveals_no_original_in_actions(self):
        for lang in ('ko', 'en'):
            d = Document('Client: Spring Group\nSpring Group', lang)
            d.focus = d.marks[0][:2]
            before = d.text
            pages = run(d, *menu('inspect'), ('original', 'back'))
            self.assertEqual('Spring Group', pages[2]['text'])
            self.assertNotIn('Spring Group', str(pages[1]))
            self.assertEqual(before, d.text)
            self.assertFalse(d.history)
            self.assertIn('AI', pages[0]['hint'])
            self.assertIn('자동으로' if lang == 'ko' else 'Colvia replaced', pages[0]['hint'])
            self.assertNotIn('quickAlias', dict(pages[1]['actions']))
            self.assertNotIn('aliasOne', dict(pages[1]['actions']))
            self.assertIn('자동으로 가린 내용이 없어요' if lang == 'ko' else 'didn’t hide anything',
                          run(Document('Plain text', lang))[0]['hint'])

    def test_all_is_explicit_and_reversible_in_a_single_step(self):
        for lang in ('ko', 'en'):
            d = Document('🌱 Leaf · Leaf · Leaf', lang)
            d.focus = editor.select(d, 'Leaf')
            pages = run(d, *menu('cancel'), *menu('quickAlias'), ('review', 'nextMatch'),
                        ('review', 'undo'), ('review', 'redo'))
            names = dict(pages[1]['actions'])
            self.assertEqual('quickAlias', next(iter(names)))
            self.assertEqual('3곳 모두 가명으로' if lang == 'ko' else 'Alias all 3 matches', names['quickAlias'])
            self.assertEqual(d.original, pages[2]['text'])
            self.assertEqual(3, len(d.edits))
            self.assertEqual(1, len(d.mapping))
            self.assertIn('nextMatch', dict(pages[4]['actions']))
            self.assertNotEqual(pages[4]['focus'], pages[5]['focus'])
            self.assertEqual(d.original, pages[6]['text'])
            self.assertNotIn('nextMatch', dict(pages[6]['actions']))
            self.assertEqual(d.text, pages[4]['text'])
            self.assertEqual(1, len(d.history))

    def test_here_only_and_next_visible_including_partial_matches(self):
        for lang in ('ko', 'en'):
            d = Document('🌱 Leaf · Leaf · Leaflet', lang)
            d.focus = editor.select(d, 'Leaf')
            pages = run(d, *menu('aliasOne'), ('review', 'nextMatch'), ('review', 'nextMatch'))
            self.assertNotIn('quickAlias', dict(pages[1]['actions']))
            self.assertIn('alias', dict(pages[1]['actions']))
            self.assertEqual(1, len(d.edits))
            self.assertEqual(2, d.text.count('Leaf'))
            self.assertIn('2', pages[2]['status'])
            self.assertNotEqual(pages[3]['focus'], pages[4]['focus'])
            self.assertEqual('Leaf', editor.selection(d))

    def test_quick_and_listed_alias_paths_preserve_previously_masked_values(self):
        for how in ('quickAlias', 'alias'):
            d = Document('Leaf Leaf Leaf Leaf', 'en')
            d.change('mask', 0, 4, True, excluded=((10, 14), (15, 19)))
            # Leaving two previously excluded names visible does not authorize a shortcut.
            d.focus = editor.select(d, 'Leaf')
            pages = run(d, *menu('cancel'))
            self.assertNotIn('quickAlias', dict(pages[1]['actions']))
            self.assertNotIn('alias', dict(pages[1]['actions']))
            self.assertEqual(2, len(ReviewChecks(d).excluded))
            run(d, *menu('aliasOne'))
            self.assertEqual(2, d.text.count(d.mask))
            self.assertEqual(1, len(d.mapping))
            d = Document('Leaf Leaf Leaf Leaf', 'en')
            d.change('mask', 0, 4, False)
            d.focus = editor.select(d, 'Leaf')
            more = [('batch', 'applyAll')] if how == 'alias' else []
            pages = run(d, *menu(how), *more)
            self.assertEqual(1, d.text.count(d.mask))
            self.assertEqual(3, sum(e.reversible for e in d.edits))
            self.assertIn('3', dict(pages[1]['actions'])['quickAlias'])

    def test_repeated_masks_and_disclosures_still_require_location_review(self):
        for lang in ('ko', 'en'):
            d = Document('Leaf · Leaf · Leaf', lang)
            d.focus = editor.select(d, 'Leaf')
            pages = run(d, *menu('mask'), ('batch', 'back'), *menu('mask'), ('batch', 'applyOne'))
            self.assertEqual(d.original, pages[3]['text'])
            self.assertEqual(1, d.text.count(d.mask))
            self.assertIn('가리기' if lang == 'ko' else 'Mask', dict(pages[2]['actions'])['applyOne'])
            kept = d.text
            run(d, *menu('keep'), ('batch', 'reset'), ('batch', 'applyAll'), ('confirmKeep', 'cancel'), ('batch', 'back'))
            self.assertEqual(kept, d.text)
            d = Document('Leaf', lang)
            d.focus = editor.select(d, 'Leaf')
            run(d, *menu('aliasOne'))
            before = d.text
            run(d, *menu('mask'), ('batch', 'back'))
            self.assertEqual(before, d.text)

    def test_ordinary_single_mask_is_immediate_and_undoable(self):
        for lang in ('ko', 'en'):
            d = Document('Leaf', lang)
            d.focus = editor.select(d, 'Leaf')
            pages = run(d, *menu('mask'), ('review', 'undo'), ('review', 'redo'))
            self.assertEqual(d.mask, pages[2]['text'])
            self.assertEqual('Leaf', pages[3]['text'])
            self.assertEqual(d.mask, pages[4]['text'])
            self.assertFalse(dict(pages[1]['actions'])['mask'].endswith('…'))

    def test_disclosed_contact_and_policy_confirmation(self):
        for lang in ('ko', 'en'):
            d = Document('Email: contact@example.invalid', lang, allow_disclosure=True)
            d.focus = editor.select(d, d.mask)
            run(d, *menu('keep'), ('reveal', 'cancel'))
            self.assertNotIn('contact@', d.text)
            run(d, *menu('keep'), ('reveal', 'revealOnce'), *menu('mask'), ('batch', 'back'))
            self.assertIn('contact@', d.text)
            run(d, *menu('mask'), ('batch', 'applyAll'))
            self.assertNotIn('contact@', d.text)
            d = Document('비밀번호 | 사용자지정', lang, allow_disclosure=True)
            d.focus = editor.select(d, d.mask)
            run(d, *menu('keep'), ('policy', 'back'))
            self.assertNotIn('사용자지정', d.text)
            d = Document('password: Sample#9876', lang, allow_disclosure=True)
            d.focus = editor.select(d, d.mask)
            self.assertEqual(2, len(run(d, ('review', 'options'))))
            self.assertFalse(d.history)

    def test_return_from_a_miss_restores_position_not_an_old_edit_target(self):
        for lang in ('ko', 'en'):
            d = Document('🌱 Leaf\nOther place\nLeaf', lang)
            d.focus = editor.select(d, 'Other')
            start = d.focus[0]
            pages = run(d, ('review', 'searchOriginal', dict(text='Leaf')),
                        ('review', 'search', dict(text='missing')), ('review', 'options'))
            self.assertEqual(*pages[2]['focus'])
            self.assertFalse(d.history)
            self.assertIn('returnSearch', dict(pages[2]['actions']))
            self.assertEqual('원본에서 찾기' if lang == 'ko' else 'Find in original',
                             dict(pages[0]['actions'])['searchOriginal'])
            self.assertEqual('사본에서 찾기' if lang == 'ko' else 'Find in copy',
                             dict(pages[0]['actions'])['search'])
            d.focus = editor.select(d, 'Other')
            pages = run(d, ('review', 'searchOriginal', dict(text='Leaf')),
                        ('review', 'search', dict(text='missing')), ('review', 'returnSearch'))
            self.assertEqual([start, start], d.focus)
            self.assertTrue(pages[-1]['locate'])
            self.assertNotIn('returnSearch', dict(pages[-1]['actions']))

    def test_check_possible_secrets_then_names_then_identifiers_without_duplicates(self):
        for lang in ('ko', 'en'):
            d = Document('Xr87\nBank details: Sample Bank, Valley Branch\nDemo$Only', lang)
            pages = run(d, *(('review', 'nextOpen') for _ in range(5)))
            expected = ['Demo$Only', 'Sample Bank', 'Valley Branch', 'Xr87', 'Demo$Only']
            actual = [p['text'].encode('utf-16-le')[2*p['focus'][0]:2*p['focus'][1]].decode('utf-16-le')
                      for p in pages[1:]]
            self.assertEqual(expected, actual)
            self.assertTrue(all(v not in str(pages[0]['groups']) for v in expected))

    def test_dismissal_and_local_inspection_preserve_return_but_not_a_cleared_selection(self):
        d = Document('Leaf Leaf Leaf', 'en')
        d.focus = editor.select(d, 'Leaf')
        pages = run(d, *menu('aliasOne'), ('review', 'searchOriginal', dict(text='Leaf')),
                    *menu('cancel'), ('review', 'returnSearch'), ('review', 'nextMatch'),
                    ('review', 'cancel', dict(start=0, end=0)), ('discard', 'back'))
        self.assertIn('returnSearch', dict(pages[5]['actions']))
        self.assertIn('nextMatch', dict(pages[6]['actions']))
        self.assertEqual([0, 0], pages[-1]['focus'])
        self.assertEqual(1, len(d.edits))
        d.focus = editor.select(d, next(iter(d.mapping)))
        pages = run(d, ('review', 'search', dict(text=next(iter(d.mapping)))),
                    *menu('inspect'), ('original', 'cancel'))
        self.assertIn('returnSearch', dict(pages[-1]['actions']))

    def test_company_spelling_check_does_not_merge_restorations(self):
        for lang, first, last in (('ko', '(주)단풍나루', '주식회사 단풍나루'),
                                  ('en', 'Blue Harbor, LLC', 'Blue Harbor Ltd.')):
            d = Document(first + '\n' + last, lang)
            for original in (first, last):
                if original in d.text:
                    d.change('alias', *editor.select(d, original), False)
            before = d.text, dict(d.mapping)
            self.assertEqual({first, last}, set(d.mapping.values()))
            self.assertEqual(2, len(ReviewChecks(d).conflicts))
            pages = run(d, ('review', 'nextCheck'), ('review', 'nextCheck'))
            self.assertNotEqual(pages[1]['focus'], pages[2]['focus'])
            self.assertEqual(before, (d.text, d.mapping))
            self.assertNotIn(first, str(pages[0]['groups']))
            self.assertNotIn(last, str(pages[0]['groups']))

    def test_reject_unoffered_edits_and_menu_supplied_text_or_ranges(self):
        d = Document('Leaf Leaf', 'en')
        d.focus = editor.select(d, 'Leaf')
        first, choices, _ = run(d, *menu('cancel'))
        empty = dict(action='quickAlias', start=0, end=0, text='', all=False)
        for frame, extra in ((first, {}), (choices, dict(all=True)), (choices, dict(end=2)),
                             (choices, dict(text='payload')), (choices, dict(action='inspect')),
                             (first, dict(action='options', text='payload'))):
            with self.assertRaises(RecordError):
                response(frame, empty | extra)
        self.assertFalse(d.history)
