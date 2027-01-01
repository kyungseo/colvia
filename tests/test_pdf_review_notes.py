"""Only the reader's annotations may populate PDF review notes."""
from importlib.util import find_spec
from unittest.mock import patch
import unittest

from colvia import ui_language
from colvia.platforms import pdf_owner_text
from colvia.pseudonym_intake import encode_review_positions, render_review
from colvia.pseudonym_review_session import Review


def _stream(value, args=""):
    return f"<< /Length {len(value)} {args} >>\nstream\n{value}\nendstream"


def _garden(*pages):
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               _stream("FF>", "/Type /XObject /Subtype /Image /Width 1 /Height 1 "
                       "/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /ASCIIHexDecode")]
    refs = []
    for page in pages:
        objects.append(_stream(page))
        refs.append(f"{len(objects)+1} 0 R")
        objects.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 240 160] "
                       "/Resources << /Font << /Plain 3 0 R >> /XObject << /Scan 4 0 R >> >> "
                       f"/Contents {len(objects)} 0 R >>")
    objects[1] = f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(refs)}] >>"
    data = "%PDF-1.7\n"
    offsets = ["0000000000 65535 f \n"]
    for index, value in enumerate(objects, 1):
        offsets.append(f"{len(data):010d} 00000 n \n")
        data += f"{index} 0 obj\n{value}\nendobj\n"
    start = len(data)
    data += f"xref\n0 {len(offsets)}\n" + "".join(offsets)
    return (data + f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n").encode("ascii")


_NORMAL = "BT /Plain 10 Tf 10 80 Td (Garden) Tj ET "
_SCAN = "q 10 0 0 10 190 15 cm /Scan Do Q "


@unittest.skipUnless(find_spec("pdfplumber"), "PDF reader dependencies required")
class PDFReviewNotes(unittest.TestCase):
    def setUp(self):
        self.language = "en"
        self.frames = []
        self.enterContext(patch.object(ui_language, "ui_language", lambda: self.language))
        self.enterContext(patch.object(pdf_owner_text, "available", return_value=True))
        self.enterContext(patch.object(pdf_owner_text, "extract", self.read))

    @staticmethod
    def read(raw, checkpoint, *, language, with_sections, **options):
        report = pdf_owner_text._report(raw, english=language == "en", **options)
        notes = {index: (page, note) for index, page, note in report["notes"]}
        sections = {index: ("page", page) for page, index in enumerate(report["sections"], 1)}
        return report["text"], notes, sections

    def review(self, raw):
        def cancel(frame):
            self.frames.append(frame)
            return {"action": "cancel"}
        return Review(raw, ".pdf", {}, None, cancel, scope="local", editable_names=True)

    def frame(self, review):
        self.frames.clear()
        self.assertIsNone(review.finish())
        self.assertEqual(len(self.frames), 1)
        return self.frames[0]

    def test_actual_image_and_scan(self):
        source = _garden(_SCAN + _NORMAL, _SCAN)
        for language in ("ko", "en"):
            with self.subTest(language=language):
                self.language = language
                expected = [entry[2] for entry in pdf_owner_text._report(
                    source, english=language == "en")["notes"]]
                self.assertEqual(len(expected), 2)
                review = self.review(source)
                frame = self.frame(review)
                self.assertIn("missing", dict(frame["actions"]))
                for note in expected:
                    self.assertIn(note, frame["body"])
                    self.assertEqual(review.source_review_notes().count(note), 1)
                for note in expected[:2]:
                    self.assertIn(note, frame["hint"])

    def test_typed_annotation_is_ordinary_text(self):
        for language in ("ko", "en"):
            self.language = language
            for label in ("[Check original page 1: image omitted]",
                          "[Check original slide 1. Image content omitted.]",
                          "〔원본 1쪽 확인 · 그림 내용 제외〕"):
                with self.subTest(language=language, label=label):
                    # A reader can return the same text as ordinary source prose.
                    with patch.object(pdf_owner_text, "extract", return_value=(
                            label + "\n", {}, {1: ("page", 1)})):
                        review = self.review(_garden(_NORMAL))
                        frame = self.frame(review)
                    self.assertIn(label, frame["body"])
                    self.assertNotIn(label, frame["hint"])
                    self.assertNotIn("missing", dict(frame["actions"]))
                    self.assertFalse(review.source_review_notes())

    def test_authored_copy_of_real_note_is_not_repeated(self):
        note = "[Check original page 1: image omitted]"
        raw = _garden("BT /Plain 7 Tf 5 120 Td (" + note + ") Tj ET " + _SCAN)
        review = self.review(raw)
        self.assertEqual(review.driver.document.source.count(note), 2)
        self.assertEqual(review.source_review_notes().count(note), 1)
        self.assertEqual(self.frame(review)["hint"].count(note), 1)

    def test_multisection_hint_follows_the_page(self):
        raw = _garden(*([_SCAN + _NORMAL] * 16))
        review = self.review(raw)
        review.page = 1
        frame = self.frame(review)
        self.assertIn("page 15: image omitted", frame["hint"])
        self.assertNotIn("page 1: image omitted", frame["hint"])
        self.assertIn("page 1: image omitted", review.source_review_notes())

    def test_previous_positions_and_masked_copy_unchanged(self):
        raw = _garden(_SCAN + _NORMAL)
        for language in ("en", "ko"):
            self.language = language
            review = self.review(raw)
            text = review.driver.document.source
            start = text.index("Garden")
            positions = ((start, start+6),)
            masked = review.driver.preview(positions)
            stored = encode_review_positions(text, positions)
            self.language = "ko" if language == "en" else "en"
            driver = render_review(raw, ".pdf", {}, stored, manual_review=True)
            self.assertEqual(driver.document.source, text)
            self.assertEqual(driver.preview(positions), masked)
            self.assertEqual(encode_review_positions(driver.document.source, positions), stored)
            self.assertEqual(driver.reconfigure({}).preview(positions), masked)

    def test_literal_from_a_different_page_never_redirects_local_hint(self):
        first = "[Check original page 1: image omitted]"
        typed = "BT /Plain 7 Tf 5 120 Td (" + first + ") Tj ET "
        raw = _garden(_SCAN + _NORMAL, *([_NORMAL] * 13), typed + _SCAN)
        review = self.review(raw)
        review.page = 1
        frame = self.frame(review)
        self.assertIn(first, frame["body"])
        self.assertNotIn(first, frame["hint"])
        self.assertIn("page 15: image omitted", frame["hint"])

    def test_omission_remains_local_after_owner_masks_the_annotation(self):
        raw = _garden(_SCAN + _NORMAL)
        review = self.review(raw)
        note = "[Check original page 1: image omitted]"
        start = review.driver.document.source.index(note)
        review.positions = {(start, start+len(note))}
        preview = review.driver.preview(review.positions)
        frame = self.frame(review)
        self.assertEqual(preview, frame["body"])
        self.assertNotIn(note, preview)
        self.assertIn(note, frame["hint"])
        self.assertIn("missing", dict(frame["actions"]))

    def test_two_cards_in_one_section_cannot_share_a_note_match(self):
        from colvia.pseudonym_review_cards import card_pages
        for lang in ("en", "ko"):
            self.language = lang
            def note(n):
                return (f"[Check original page {n}: image omitted]" if lang == "en" else
                        f"〔원본 {n}쪽 확인 · 그림 내용 제외〕")
            for typed in (False, True):
                with self.subTest(lang=lang, typed=typed):
                    review = self.review(_garden(_SCAN + _NORMAL))
                    review.driver.pdf_notes = tuple((n, note(n)) for n in (1, 2, 16))
                    pages = ["Text\n" + (note(n) + "\n" if n in (1, 2) else "") for n in range(1, 15)]
                    pages += [(note(16) if typed else "~" * len(note(16))) + "\n",
                              "Title\n" + "x" * 11996 + "\n" + note(16) + "\n"]
                    text = "".join(pages)
                    sections = [(sum(map(len, pages[:i])), "page", i+1) for i in range(len(pages))]
                    cards = list(card_pages(text, sections, (), budget=12000))
                    self.assertEqual(len(cards[1]), 2)
                    self.assertEqual(cards[1][1][1], "Title\n")
                    self.assertIn(note(16), cards[-1][-1][1])
                    def local(group):
                        return review._omissions("".join(body for _, body in group), group)
                    self.assertEqual(local(cards[1]), [])
                    self.assertEqual(local(cards[-1]), [note(16)])
                    self.assertEqual(review._omissions(text), [note(n) for n in (1, 2, 16)])
