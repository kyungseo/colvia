"""Regression for owner-local review cards and applied mask rows."""

import unittest
from hashlib import sha256

from unittest.mock import patch

from colvia.pseudonym_review_cards import card_pages, display_cards, source_sections, title
from colvia.pseudonym_intake import render_review, review_positions
from colvia.pseudonym_review_session import Review, _missing, encode_review_positions
from test_pseudonym_person_fields import table_slide


def footnote_document():
    from io import BytesIO
    from zipfile import ZipFile

    base='http://schemas.openxmlformats.org/'
    word=base+'wordprocessingml/2006/main'
    def link(kind,path):
        return (f'<Relationships xmlns="{base}package/2006/relationships">'
                f'<Relationship Id="r1" Type="{base}officeDocument/2006/relationships/{kind}" '
                f'Target="{path}"/></Relationships>')
    raw=BytesIO()
    with ZipFile(raw,'w') as archive:
        archive.writestr('[Content_Types].xml','<Types/>')
        archive.writestr('_rels/.rels',link('officeDocument','word/document.xml'))
        archive.writestr('word/_rels/document.xml.rels',link('footnotes','footnotes.xml'))
        archive.writestr('word/document.xml',
            f'<w:document xmlns:w="{word}"><w:body><w:p><w:r><w:t>Cost 450</w:t>'
            '<w:footnoteReference w:id="1"/></w:r></w:p></w:body></w:document>')
        archive.writestr('word/footnotes.xml',
            f'<w:footnotes xmlns:w="{word}"><w:footnote w:id="1"><w:p><w:r>'
            '<w:t>Contact person@example.invalid</w:t></w:r></w:p></w:footnote></w:footnotes>')
    return raw.getvalue()


class ReviewCardsTests(unittest.TestCase):
    def test_display_metadata_never_changes_copy(self):
        original = "contact = confidential\n\n" + "requirements and terms " * 50
        start = original.index("confidential")
        end = start + len("confidential")
        boundary = original.index("requirements")
        approved = original[:start] + '〔가림〕' + original[end:]
        pages = tuple(card_pages(approved, ((0, 'slide', 1), (boundary, 'slide', 2)),
                                 ((start, end),), budget=80))
        cards = tuple(card for page in pages for card in page)
        self.assertEqual(''.join(body for _, body in cards), approved)
        self.assertEqual(len({label for label, _ in cards}), len(cards))
        self.assertGreater(len(pages), 3)

    def test_slide_header_is_hidden_only_in_the_window(self):
        generated = '슬라이드 1\n'
        authored = '슬라이드 1\nSource requirement.\n'
        preview = generated + authored
        sections = ((0, 'slide', 1),)
        for language, caption in (('ko', '슬라이드 1'), ('en', 'Slide 1')):
            with self.subTest(language=language), patch(
                    'colvia.ui_language.language_status', return_value={'language': language}):
                cards = next(card_pages(preview, sections, (), budget=100))
                self.assertEqual(cards, ((caption, preview),))
                self.assertEqual(display_cards(cards, sections), ((caption, authored),))
                self.assertEqual(''.join(body for _, body in cards), preview)
                self.assertEqual(display_cards(((caption, '〔가림〕\n' + authored),), sections),
                                 ((caption, '〔가림〕\n' + authored),))
                non_slide = ((title('paragraph', 1), authored),)
                self.assertEqual(display_cards(non_slide, ((0, 'paragraph', 1),)), non_slide)

    def test_english_slide_title_only_hidden_once_and_omissions_visible(self):
        with patch('colvia.ui_language.ui_language',return_value='en'):
            review=Review(table_slide(),'.pptx',{},None,None,scope='summary.md',editable_names=True)
            preview, pages, chunks=review._preview()
            self.assertTrue(preview.startswith('Slide 1\n'))
            self.assertIn('〔Masked〕. | 450',preview)
            self.assertEqual(''.join(chunks),preview)
            sections=source_sections(review.driver)
            shown=display_cards(pages[0],sections)
            self.assertEqual(shown,(('Slide 1',preview.removeprefix('Slide 1\n')),))
            double=(('Slide 1','Slide 1\nSlide 1\nAuthored'),)
            self.assertEqual(display_cards(double,sections),(('Slide 1','Slide 1\nAuthored'),))
            note='[Check original slide 1. Image content omitted.]'
            self.assertEqual(_missing(preview+note),[note])
            self.assertTrue(_missing('[Check the original. Some tables, images or other content are missing from this copy.]'))

    def test_long_english_copy_keeps_whole_slides_when_they_fit(self):
        from colvia.platforms.windows_pseudonym_work import _copy_parts

        body=''.join(f'Slide {n}\n'+('A'*3000)+'\n' for n in range(1,7))
        parts=_copy_parts(body,{},english_slides=True)
        self.assertEqual(''.join(parts),body)
        self.assertEqual([p.splitlines()[0] for p in parts],['Slide 1','Slide 3','Slide 5'])
        self.assertNotEqual(parts,_copy_parts(body,{}))

    def test_suggested_number_stays_visible_until_its_location_is_selected(self):
        for lang,label,title in (('ko','선택 반영','추천 가림 위치 확인'),
                                 ('en','Apply choices','Review suggested mask locations')):
            with self.subTest(language=lang), patch('colvia.ui_language.ui_language',return_value=lang):
                frames=[]
                def ask(frame):
                    frames.append(frame)
                    if len(frames)==1:
                        self.assertIn('suggestions',dict(frame['actions']))
                        self.assertIn('+1 (202) 555-0100',frame['body'])
                        return {'action':'suggestions'}
                    if len(frames)==2:
                        self.assertEqual(title,frame['heading'])
                        self.assertEqual(label,dict(frame['actions'])['apply'])
                        row, = frame['rows']
                        self.assertIn('⟦+1 (202) 555-0100⟧',row[0])
                        self.assertEqual(row[1:],(False,True))
                        return {'action':'apply','selected':[True]}
                    return {'action':'accept'}
                reviewed=Review(b'Account contact +1 (202) 555-0100\n','.txt',{},None,ask,
                                scope='summary.md',editable_names=True).finish()
                self.assertEqual(reviewed.preview,'Account contact '+('〔가림〕' if lang=='ko' else '〔Masked〕')+'\n')

    def test_correct_marker_width_before_a_section_boundary(self):
        data=b'# First\nAsk person@example.invalid.\n# Second\nKeep this section.\n'
        with patch('colvia.ui_language.ui_language',return_value='en'):
            review=Review(data,'.md',{},None,None,scope='summary.md',editable_names=True)
            preview, pages, _=review._preview()
            self.assertEqual(pages[0][0],('Section 1','# First\nAsk 〔Masked〕.\n'))
            self.assertEqual(pages[0][1],('Section 2','# Second\nKeep this section.\n'))
            self.assertEqual(preview,''.join(body for _,body in pages[0]))

    def test_replay_uses_approved_bytes_when_display_language_changes(self):
        for language, later, marker in (('ko','en','〔가림〕'),('en','ko','〔Masked〕')):
            for source,kind in ((table_slide(),'.pptx'),(footnote_document(),'.docx'),
                                (b'Private: user@example.invalid\nCost: 450\n','.txt')):
                with self.subTest(language=language,kind=kind):
                    with patch('colvia.ui_language.ui_language',return_value=language):
                        initial=Review(source,kind,{},None,None,scope='summary.md',editable_names=True)
                        pos=initial.driver.document.source.index('450')
                        spans=((pos,pos+3),)
                        stored=encode_review_positions(initial.driver.document.source,spans)
                        approved=initial.driver.preview(spans)
                        self.assertEqual(approved.count(marker),2)
                        if kind=='.docx':
                            self.assertEqual(approved.count('[각주 1]' if language=='ko' else '[Footnote 1]'),2)
                    def check(driver):
                        locations=review_positions(stored,driver.document.source)
                        self.assertEqual(locations,spans)
                        return locations,approved
                    with patch('colvia.ui_language.ui_language',return_value=later):
                        driver=render_review(source,kind,{},stored,preview_sha256=sha256(approved.encode()).hexdigest(),
                                             manual_review=True,owner_confirm=check)
                        self.assertEqual(driver.prepare(),approved)
                        self.assertTrue(driver.ready())
                        self.assertEqual(driver.language,language)
                        self.assertEqual(driver.reconfigure({}).preview(spans),approved)
                        self.assertEqual(encode_review_positions(driver.document.source,spans),stored)

    def test_registered_heading_word_requires_the_exact_stored_document(self):
        from colvia.platforms.pptx_pseudonym_driver import MissingOriginalNames

        for source,kind,ko,en in ((table_slide(),'.pptx','슬라이드','Slide'),
                                  (footnote_document(),'.docx','각주','Footnote')):
            for language,later,word in (('ko','en',ko),('en','ko',en)):
                mapping={'Organization A':word}
                with self.subTest(kind=kind,language=language):
                    with patch('colvia.ui_language.ui_language',return_value=language):
                        prior=render_review(source,kind,mapping,None,manual_review=True)
                        stored=encode_review_positions(prior.document.source,())
                        approved=prior.preview()
                    with patch('colvia.ui_language.ui_language',return_value=later):
                        replay=render_review(source,kind,mapping,stored,manual_review=True,
                                             preview_sha256=sha256(approved.encode()).hexdigest())
                        self.assertEqual(replay.preview(),approved)
                        with self.assertRaises(MissingOriginalNames):
                            render_review(source,kind,mapping,b'x'*32,manual_review=True)

    def test_csv_lone_carriage_return_offsets(self):
        content = (('Field,Note\r' + 'item,ordinary\r' * 42).encode())
        review = Review(content, '.csv', {}, None, None, scope='result.md', editable_names=True)
        starts = source_sections(review.driver)
        self.assertEqual([row for _, _, row in starts], [1, 21, 41])
        preview, _, parts = review._preview()
        self.assertEqual(preview, ''.join(parts))

    def test_applied_mask_remains_listed_after_reopening(self):
        content = b'Private: internal.example\nPublic: internal.example\n'
        review = Review(content, '.txt', {}, None, None, scope='result.md', editable_names=True)
        span = review._find_phrase('internal.example')[0]
        stored = encode_review_positions(review.driver.document.source, (span,))
        frames = []

        def dismiss(frame):
            frames.append(frame)
            return {'action': 'discard', 'values': [], 'selected': []}

        resumed = Review(content, '.txt', {}, stored, dismiss, scope='result.md', editable_names=True)
        self.assertEqual(resumed.find(), 'back')
        panels = frames[0]['editor']['panels']
        self.assertIn('Private: internal.example', panels[1][1][0][0])
        self.assertNotIn('Public: internal.example', panels[1][1][0][0])
        self.assertEqual(resumed.positions, {span})
        self.assertEqual(resumed.driver.preview(resumed.positions).count('internal.example'), 1)
