"""An owner can find a list of names without granting a bulk edit."""

import unittest

from colvia.codec import RecordError
from colvia.platforms.darwin_copy_review import MAC
from colvia.platforms.windows_copy_review import WINDOWS
from colvia.pseudonym_chat_window import response
from colvia.pseudonym_document import Document, indices, units
from colvia.pseudonym_name_lookup import _lookup
import test_pseudonym_copy_editor as editor


def row(n):
    def choose(page):
        lines = page['text'].splitlines(keepends=True)
        start = units(''.join(lines[:n]))
        return dict(start=start, end=start+units(lines[n]))
    return choose


def run(doc, *actions):
    return editor.LocalEditorTests().exercise(doc, list(actions) + [('review', 'approve')])[1]


class NameLookupTests(unittest.TestCase):
    def test_cancel_keeps_the_toolbar_and_only_a_jump_adds_back_to_reading(self):
        for lang in ('ko', 'en'):
            doc = Document('One · Two', lang)
            doc.focus = [0, 3]
            pages = run(doc, ('review', 'names'), ('names', 'cancel'),
                        ('review', 'names'), ('names', 'lookUp', dict(text='Two')),
                        ('nameHits', 'pickName', row(0)), ('review', 'names'),
                        ('nameHits', 'back'), ('review', 'returnSearch'))
            self.assertEqual(pages[0]['actions'], pages[2]['actions'])
            self.assertNotIn('returnSearch', dict(pages[2]['actions']))
            self.assertEqual([0, 0], pages[2]['focus'])
            self.assertIn('returnSearch', dict(pages[5]['actions']))
            self.assertEqual(pages[5]['actions'], pages[7]['actions'])
            self.assertTrue(pages[-1]['locate'])
            self.assertEqual([0, 0], pages[-1]['focus'])


    def test_search_return_never_takes_the_next_name_button_position(self):
        for language in ('ko', 'en'):
            pages = run(Document('North · South', language), ('review', 'names'),
                        ('names', 'lookUp', dict(text='North\nSouth')),
                        ('nameHits', 'pickName', row(0)), ('review', 'returnSearch'),
                        ('review', 'nextName'))
            before, after = [list(dict(frame['actions'])) for frame in pages[-2:]]
            self.assertNotIn('returnSearch', before)
            self.assertIn('returnSearch', after)
            self.assertEqual(before.index('nextName'), after.index('nextName'))
            self.assertEqual(before[:-2], after[:-3])
            self.assertEqual(after[-3:], ['returnSearch', 'approve', 'cancel'])

    def test_next_visits_each_spelling_once_even_with_separated_repeats(self):
        for lang in ('ko', 'en'):
            doc = Document('North · South · West', lang)
            pages = run(doc, ('review', 'names'),
                        ('names', 'lookUp', dict(text='South\nNorth\nSouth\nWest')),
                        ('nameHits', 'pickName', row(1)), ('review', 'nextName'))
            self.assertEqual('West', editor.selection(doc))
            self.assertFalse(doc.dirty)

    def test_repeat_line_is_visible_but_next_skips_same_name(self):
        for lang in ('ko', 'en'):
            d = Document('🌿 Cedar · Elm · cedar', lang)
            pages = run(d, ('review', 'names'),
                        ('names', 'lookUp', dict(text='Cedar\nNoMatchA\nNoMatchB\nCedar\nElm\ncedar')),
                        ('nameHits', 'pickName', row(1)), ('nameHits', 'pickName', row(0)),
                        ('review', 'nextName'), ('review', 'nextName'), ('review', 'nextName'))
            lines = pages[2]['text'].splitlines()
            self.assertEqual(len(lines), 6)
            marker = '1번과 같음' if lang == 'ko' else 'same as line 1'
            self.assertIn(marker, lines[3])
            self.assertEqual(1, pages[2]['text'].count(marker))
            self.assertIn('원본에서 찾지 못했습니다' if lang == 'ko' else 'not found in the original',
                          pages[3]['status'])
            for value in ('Cedar', 'NoMatchA', 'NoMatchB', 'cedar', 'Elm'):
                self.assertIn(value, pages[2]['text'])
                self.assertNotIn(value, pages[3]['status'])
            wrap = '목록 처음' if lang == 'ko' else 'Back at the start'
            self.assertIn(wrap, pages[-1]['status'])
            self.assertNotIn(wrap, pages[-2]['status'])
            for page, expected in zip(pages[4:], ('Cedar', 'Elm', 'cedar', 'Cedar'), strict=True):
                self.assertEqual(expected, page['text'][slice(*indices(page['text'], *page['focus']))])
            self.assertFalse(d.dirty)

    def test_manually_picked_repeat_moves_to_distinct_name_even_after_wrap(self):
        for lang in ('ko', 'en'):
            doc = Document('North · South', lang)
            pages = run(doc, ('review', 'names'), ('names', 'lookUp', dict(text='South\nNorth\nSouth')),
                        ('nameHits', 'pickName', row(2)), ('review', 'nextName'))
            self.assertEqual('North', editor.selection(doc))
            self.assertEqual(3, len(pages[2]['text'].splitlines()))
            self.assertFalse(doc.dirty)

    def test_exact_still_visible_then_choose_scope_undo_and_return(self):
        for lang in ('ko', 'en'):
            doc = Document('🪴 Zenith · Zenith · zenith', lang)
            pages = run(doc, ('review', 'names'),
                        ('names', 'lookUp', dict(text='MissingABC\r\n  Zenith  \r\nzenith')),
                        ('nameHits', 'pickName', row(0)), ('nameHits', 'pickName', row(1)),
                        ('review', 'alias'), ('batch', 'applyOne'),
                        ('review', 'names'), ('nameHits', 'pickName', row(1)),
                        ('review', 'mask'),
                        ('review', 'names'), ('nameHits', 'back'),
                        ('review', 'undo'), ('review', 'names'), ('nameHits', 'back'))
            self.assertFalse(any('MissingABC' in str(p) for p in pages if p['mode'] != 'nameHits'))
            results = [p for p in pages if p['mode'] == 'nameHits']
            self.assertTrue(results[1]['status'])
            self.assertEqual([0, 0], results[0]['focus'])
            for p, count in zip(results, (2, 2, 1, 0, 1), strict=True):
                if p is results[3]:
                    self.assertNotIn('Zenith', p['text'])
                    self.assertIn(doc.mask, p['text'])
                else:
                    self.assertIn('Zenith', p['text'])
                self.assertNotIn('Zenith', p['status'])
                line = p['text'].splitlines()
                self.assertTrue(line[0].endswith('0곳' if lang == 'ko' else '0'))
                self.assertIn('원본에서 2곳' if lang == 'ko' else 'Original 2', line[1])
                self.assertTrue(line[1].endswith(str(count)+('곳' if lang == 'ko' else '')))
                self.assertTrue(line[2].endswith('1곳' if lang == 'ko' else '1'))
            self.assertEqual('Zenith', pages[4]['text'][slice(*indices(pages[4]['text'], *pages[4]['focus']))])
            self.assertTrue(doc.text.endswith(' · Zenith · zenith'))
            self.assertEqual(1, len(doc.edits))
            self.assertNotIn('MissingABC', str(vars(doc)))
            second = run(doc, ('review', 'names'), ('names', 'cancel'))
            self.assertEqual('names', second[1]['mode'])
            self.assertEqual(['lookUp', 'cancel'], [a[0] for a in second[1]['actions']])
            self.assertEqual('검토로 돌아가기' if lang == 'ko' else 'Back to review',
                             dict(second[1]['actions'])['cancel'])

    def test_cancel_missing_new_list_and_clear_cannot_edit_previous_selection(self):
        for lang in ('ko', 'en'):
            doc = Document('Zulu', lang)
            doc.focus = [0, 4]
            pages = run(doc, ('review', 'names'), ('names', 'lookUp', dict(text='Missing')),
                        ('nameHits', 'names'), ('names', 'back'), ('nameHits', 'names'),
                        ('names', 'clearNames'), ('review', 'mask'),
                        ('review', 'names'), ('names', 'cancel'), ('review', 'alias'))
            self.assertNotIn('pickName', dict(pages[2]['actions']))
            self.assertEqual(pages[2]['text'], pages[4]['text'])
            self.assertEqual('이전 검색 결과로' if lang == 'ko' else 'Back to previous results',
                             dict(pages[3]['actions'])['back'])
            self.assertNotEqual(dict(pages[3]['actions'])['back'], dict(pages[3]['actions'])['cancel'])
            self.assertEqual('names', pages[8]['mode'])
            self.assertEqual([0, 0], doc.focus)
            self.assertEqual('Zulu', doc.text)
            self.assertFalse(doc.dirty)

    def test_edit_list_restores_only_safe_validated_terms_in_the_current_review(self):
        for language in ('ko', 'en'):
            doc = Document('Cedar · sample@example.invalid', language)
            pages = run(doc, ('review', 'names'),
                        ('names', 'lookUp', dict(text='Cedar\tUnknown\nsample@example.invalid\n\nCedar')),
                        ('nameHits', 'names'), ('names', 'back'), ('nameHits', 'names'),
                        ('names', 'lookUp', dict(text='Changed')), ('nameHits', 'names'),
                        ('names', 'clearNames'), ('review', 'names'), ('names', 'cancel'))
            self.assertEqual('Cedar\nUnknown\n\n\nCedar', pages[3]['text'])
            self.assertTrue(pages[3]['status'])
            self.assertEqual(pages[3]['text'], pages[5]['text'])
            self.assertEqual('Changed', pages[7]['text'])
            self.assertEqual('', pages[9]['text'])
            self.assertNotIn('sample@example.invalid', str(pages))
            self.assertNotIn('Unknown', str(vars(doc)))
            self.assertNotIn('Changed', str(vars(doc)))
            self.assertEqual('', run(doc, ('review', 'names'), ('names', 'cancel'))[1]['text'])

    def test_editing_list_after_manual_mask_never_prefills_the_masked_name(self):
        doc = Document('Cedar · Elm', 'en')
        pages = run(doc, ('review', 'names'),
                    ('names', 'lookUp', dict(text='Cedar\nElm')),
                    ('nameHits', 'pickName', row(0)), ('review', 'mask'),
                    ('review', 'names'), ('nameHits', 'names'),
                    ('names', 'lookUp', dict(text='X'*257)), ('names', 'cancel'))
        self.assertNotIn('Cedar', str(pages[4:]))
        self.assertEqual('\nElm', pages[6]['text'])
        self.assertEqual('', pages[7]['text'])
        self.assertEqual(1, pages[7]['errorLine'])

    def test_manual_mask_keeps_short_names_with_particles_out_of_results_and_drafts(self):
        for lang in ('ko', 'en'):
            for name in ('안여름', '단별', 'Eli'):
                with self.subTest(language=lang, name=name):
                    doc = Document(name, lang)
                    doc.change('mask', 0, units(doc.text), False)
                    terms = [name + ending for ending in ('에게', '에게도', '님께서만', '한테서는')]
                    if name == '안여름':
                        terms.extend(name + tail for tail in ('씨가', '팀장님은', '측에서도', '이라고'))
                    control = name + '매듭'
                    pages = run(doc, ('review', 'names'),
                                ('names', 'lookUp', dict(text='\t'.join([*terms, control]))),
                                ('nameHits', 'names'), ('names', 'cancel'))
                    rows = pages[2]['text'].splitlines()
                    self.assertEqual(len(terms)+1, len(rows))
                    for row_text in rows[:-1]:
                        self.assertNotIn(name, row_text)
                        self.assertIn(doc.mask, row_text)
                    self.assertIn(control, rows[-1])
                    self.assertEqual('\n'*len(terms)+control, pages[3]['text'])
                    self.assertEqual((name, doc.mask, {}, (name,)),
                                     (doc.original, doc.text, doc.mapping, doc.masked_values()))

    def test_tabbed_results_are_local_and_never_repeat_locked_values(self):
        for lang in ('ko', 'en'):
            doc = Document('sample@example.invalid · River', lang)
            pages = run(doc, ('review', 'names'),
                        ('names', 'lookUp', dict(text='River\tNoMatch\nsample@example.invalid')),
                        ('nameHits', 'pickName', row(0)))
            body = pages[2]['text']
            self.assertEqual(3, len(body.splitlines()))
            self.assertIn('NoMatch', body)
            self.assertNotIn('sample@example.invalid', body)
            self.assertEqual('River', editor.selection(doc))
            self.assertNotIn('NoMatch', str(pages[3:]))
            self.assertNotIn('NoMatch', str(vars(doc)))

    def test_all_input_lines_or_none_and_no_implicit_target(self):
        for bad in ('', ' \n\t', 'Zulu\n'+('X'*257), 'Zulu\n'*65, 'Zulu\nA\u200bB'):
            self.assertEqual((), _lookup('Zulu', bad, False)[0])
        matches = _lookup('Zulu', '\nZulu\n\nZulu\nMissing\n', False)[0]
        self.assertEqual(((2, 0, 4, 1), (4, 0, 4, 1), (5, -1, -1, 0)), matches)
        self.assertEqual(64, len(_lookup('Zulu', 'Zulu\n'*64, True)[0]))
        doc = Document('Zulu', 'en')
        pages = run(doc, ('review', 'names'), ('names', 'lookUp', dict(text='Zulu\n'*65)),
                    ('names', 'lookUp', dict(text='Zulu\nMissing')),
                    ('nameHits', 'pickName', dict(start=0, end=0)),
                    ('nameHits', 'pickName', dict(start=0, end=999)),
                    ('nameHits', 'pickName', lambda p: dict(start=0, end=len(p['text']))),
                    ('nameHits', 'back'), ('review', 'keep'))
        self.assertTrue(all(pages[n]['status'] for n in (2, 4, 5, 6)))
        self.assertFalse(doc.dirty)

    def test_name_dialog_rejects_a_whole_list_at_the_first_error_and_preserves_copy_context(self):
        for lang in ('ko', 'en'):
            doc = Document('Leaf · sample@example.invalid', lang)
            before = doc.text
            pages = run(doc, ('review', 'names'),
                        ('names', 'lookUp', dict(text='Leaf\tSecret\u200bLine')),
                        ('names', 'lookUp', dict(text='\nLeaf\r\n' + 'X'*257)),
                        ('names', 'lookUp', dict(text='Leaf\n'*65)),
                        ('names', 'lookUp', dict(text='Leaf\nMissingWord')),
                        ('nameHits', 'names'), ('names', 'back'), ('nameHits', 'back'))
            self.assertEqual([2, 3, 65], [p['errorLine'] for p in pages if 'errorLine' in p])
            for p in pages:
                self.assertNotIn('Secret', str(p))
                self.assertNotIn('sample@example.invalid', str(p))
                if p['mode'] == 'nameHits':
                    self.assertEqual(before, p['previewText'])
                    self.assertIn('MissingWord', p['text'])
                else:
                    self.assertNotIn('previewText', p)
                    if p['mode'] == 'names' and 'clearNames' in dict(p['actions']):
                        self.assertEqual('Leaf\nMissingWord', p['text'])
                    else:
                        self.assertNotIn('MissingWord', str(p))
            self.assertEqual(before, doc.text)
            self.assertFalse(doc.dirty)

    def test_direct_copy_labels_masks_and_partial_disclosures_are_not_targets(self):
        doc = Document('sample@example.invalid', 'en', allow_disclosure=True)
        a, b, _ = doc.spans[0]
        pages = run(doc, ('review', 'names'), ('names', 'lookUp', dict(text='sample\nMasked')),
                    ('nameHits', 'back'))
        self.assertNotIn('pickName', dict(pages[2]['actions']))
        doc.change('disclose', a, b, False)
        pages = run(doc, ('review', 'names'), ('names', 'lookUp', dict(text='sample')),
                    ('nameHits', 'pickName', row(0)), ('nameHits', 'back'))
        self.assertTrue(pages[3]['status'])
        self.assertEqual(*doc.focus)
        self.assertEqual('sample@example.invalid', doc.text)

    def test_name_after_contact_is_reachable_without_widening_the_selection(self):
        for lang in ('ko', 'en'):
            doc = Document('🌿 sample@example.invalid · sample', lang, allow_disclosure=True)
            a, b, _ = doc.spans[0]
            doc.change('disclose', a+1, b+1, False)
            pages = run(doc, ('review', 'names'), ('names', 'lookUp', dict(text='sample')),
                        ('nameHits', 'pickName', row(0)), ('review', 'nextName'))
            for page in pages[3:]:
                self.assertIn('2곳 남았습니다' if lang == 'ko' else '2 still visible', page['status'])
                self.assertEqual([units(doc.text)-6, units(doc.text)], page['focus'])
            self.assertEqual('sample', editor.selection(doc))
            self.assertEqual('disclosed', doc.edits[0].kind)
            self.assertEqual(1, len(doc.history))

    def test_bad_line_is_explained_without_repeating_names_or_applying_a_partial_list(self):
        for lang in ('ko', 'en'):
            for bad, number in (('Sprout\n' * 65, '64'), ('Sprout\n' + 'X' * 257, '2'),
                                ('Sprout\n\nHill\u200bSide', '3')):
                doc = Document('Sprout', lang)
                pages = run(doc, ('review', 'names'), ('names', 'lookUp', dict(text=bad)),
                            ('names', 'cancel'))
                self.assertIn(number, pages[2]['status'])
                self.assertFalse(any(word in str(pages[2]) for word in ('Sprout', 'Hill', 'Side')))
                self.assertNotIn('nextName', dict(pages[3]['actions']))
                self.assertFalse(doc.dirty)

    def test_review_counts_after_excluding_one_of_eight_in_eleven_literal_matches(self):
        for lang in ('ko', 'en'):
            doc = Document('📅 ' + ' | '.join(['2027'] * 8) + ' · 2027년 Y2027 20270', lang)
            doc.focus = [17, 21]
            pages = run(doc, ('review', 'mask'), ('batch', 'skip', row(2)),
                        ('batch', 'applyAll'), ('review', 'search', dict(text='2027')))
            self.assertIn('3곳 남음' if lang == 'ko' else 'applying: 3', pages[1]['title'])
            self.assertIn('4곳 남음' if lang == 'ko' else 'applying: 4', pages[2]['title'])
            self.assertIn('4곳' if lang == 'ko' else '4 matching', pages[3]['status'])
            self.assertEqual('사본에서 4곳 찾음 · 2번째' if lang == 'ko' else 'Copy · Match 2 of 4',
                             pages[4]['status'])
            self.assertEqual(4, doc.text.count('2027'))
            self.assertEqual(7, len(doc.edits))

    def test_next_name_wraps_without_choosing_a_hidden_value_or_a_missed_row(self):
        for lang in ('ko', 'en'):
            doc = Document('🍏 Willow · Elm · Cedar', lang)
            pages = run(doc, ('review', 'names'),
                        ('names', 'lookUp', dict(text='Cedar\nUnknown\nElm\nWillow')),
                        ('nameHits', 'pickName', row(0)), ('review', 'mask'),
                        ('review', 'nextName'), ('review', 'alias'),
                        ('review', 'nextName'), ('review', 'mask'),
                        ('review', 'nextName'), ('review', 'keep'), ('review', 'undo'),
                        ('review', 'nextName'))
            for n, word in ((3, 'Cedar'), (5, 'Elm'), (7, 'Willow'), (12, 'Willow')):
                page = pages[n]
                self.assertEqual(word, page['text'][slice(*indices(page['text'], *page['focus']))])
            self.assertNotIn('nextName', dict(pages[0]['actions']))
            self.assertEqual(*pages[9]['focus'])
            self.assertEqual(2, len(doc.edits))
            self.assertEqual('Willow', editor.selection(doc))

    def test_possible_secrets_first_then_all_open_places_with_no_sidebar_value(self):
        for lang in ('ko', 'en'):
            doc = Document('Xr87\nDemo$Only\nXr99', lang)
            pages = run(doc, *(('review', 'nextOpen') for n in range(4)))
            for page, value in zip(pages[1:], ('Demo$Only', 'Xr87', 'Xr99', 'Demo$Only'), strict=True):
                self.assertEqual(value, page['text'][slice(*indices(page['text'], *page['focus']))])
                self.assertNotIn(value, str(page['groups']))
            self.assertIn('2행' if lang == 'ko' else 'Line 2', pages[0]['groups'][0][0])
            self.assertFalse(doc.dirty)

    def test_native_reply_and_only_the_list_input_accepts_multiline_text(self):
        frame = dict(mode='names', actions=[['lookUp', 'Find matches']])
        valid = dict(action='lookUp', start=0, end=0, all=False, text='Zenith\n한글')
        self.assertEqual(valid, response(frame, valid))
        for bad in (dict(text='a\0'), dict(text='\udfff'), dict(text='🌱'*16385), dict(start=1), dict(all=True)):
            with self.assertRaises(RecordError):
                response(frame, {**valid, **bad})
        with self.assertRaises(RecordError):
            response(dict(mode='nameHits', actions=[['pickName', 'Go']]), dict(valid, action='pickName'))
        self.assertNotIn('addLocalMonitorForEventsMatchingMask', MAC)
        self.assertIn('ObjC.super(this).mouseDown(event)', MAC)
        self.assertIn("frame.mode==='nameHits'", MAC)
        self.assertRegex(WINDOWS, r"\$frame\.mode\s*-eq\s*'nameHits'")
        self.assertIn('$surface.Bounds=$form.ClientRectangle', WINDOWS)
