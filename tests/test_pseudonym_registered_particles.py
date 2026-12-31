"""Keep approved local renderings stable while checking each new delivery."""
from hashlib import sha256
from unicodedata import normalize
import unittest

from colvia.codec import RecordError
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.pseudonym_approved_copy import CHANGED, encode_word
from colvia.pseudonym_intake import encode_review_positions, render_review, review_positions
from test_pseudonym_document_structure import word, paragraph


class RegisteredParticleTests(unittest.TestCase):
    mapping = {"사람 B": "여울빛"}

    @staticmethod
    def confirm(driver):
        return (), driver.preview()

    def create(self, data, kind=".txt", *, mapping=None, confirm=None):
        return PptxDriver(data, self.mapping if mapping is None else mapping, lambda:None,
                          source_type=kind, manual_review=True, owner_confirm=confirm or self.confirm)

    def reopen(self, data, source, *, kind=".txt", reading=None, offsets=()):
        positions = encode_review_positions(source, offsets)

        def accept(driver):
            spans = review_positions(positions, driver.document.source)
            self.assertEqual(tuple(spans), offsets)
            return spans, driver.preview(spans)

        return render_review(data, kind, self.mapping, positions, manual_review=True,
                             owner_confirm=accept, word=reading)

    def test_new_copy_and_reopen_with_registered_name_only_in_inflected_form(self):
        for suffix in ("에게도", "님에게도", "한테서만", "께서도", "님께서", "님은"):
            for kind in (".txt", ".md", ".csv", ".docx"):
                with self.subTest(suffix=suffix, kind=kind):
                    text = f"담당자가 여울빛{suffix} 설명했어요."
                    data = word(paragraph(text)) if kind == ".docx" else text.encode()
                    first = self.create(data, kind)
                    approved = first.prepare()
                    self.assertNotIn("여울빛", approved)
                    self.assertIn("사람 B"+suffix, approved)
                    saved = self.reopen(data, first.document.source, kind=kind, reading=encode_word(first))
                    self.assertEqual(saved.prepare(), approved)
                    self.assertFalse(saved.safe_for_agent(text))
                    self.assertFalse(saved.safe_for_result(text))

    def test_isolated_and_attached_spellings_do_not_change_other_words(self):
        for form in ("NFC","NFD"):
            text = normalize(form, "여울빛. 여울빛님에게도 자료를 보냈다. 여울빛길 별여울빛 여울빛에게도착")
            driver = self.create(text.encode())
            result = normalize("NFC", driver.prepare())
            self.assertEqual(result, "사람 B. 사람 B님에게도 자료를 보냈다. 여울빛길 별여울빛 여울빛에게도착")
            self.assertTrue(driver.ready())
            self.assertTrue(driver.safe_for_agent(result))

    def test_title_and_suffix_are_not_part_of_the_name(self):
        from colvia.pseudonym_chat import prepare_question, restored
        from colvia.pseudonym_document import Document, units

        for title in ("씨가", "씨에게도", "팀장님은", "박사께서", "측에서도", "등을", "이라고", "라고"):
            for form in ("NFC", "NFD"):
                with self.subTest(title=title, form=form):
                    name = normalize(form, "여울빛")
                    tail = normalize(form, title)
                    source = f"{name}. {name}{tail}."
                    work = self.create(source.encode(), mapping={"사람 B": name})
                    self.assertEqual(normalize("NFC", work.prepare()), f"사람 B. 사람 B{title}.")
                    self.assertFalse(work.safe_for_agent(name + tail))
                    self.assertFalse(work.safe_for_result(name + tail))
                    chat = Document.extract(source.encode(), ".txt", "ko")
                    if not chat.mapping:
                        chat.change("alias", 0, units(name), True)
                    self.assertNotIn(name, chat.text)
                    self.assertTrue(chat.text.endswith(tail + "."))
                    query = prepare_question(name + tail, chat.mapping, "ko")
                    self.assertNotIn(name, query)
                    self.assertTrue(query.endswith(tail))
                    self.assertTrue(restored(name + tail, chat.mapping, "ko")[-1])

    def test_title_fallback_leaves_other_words_and_short_spellings_intact(self):
        from colvia._copydesk.engine.copy_names import EXTRA_PARTICLES, key, word_pattern
        from colvia.pseudonym_document import _whole_matches

        for name, tail in (("가로", "등"), ("오이", "씨"), ("여울빛", "씨앗"),
                           ("여울빛", "측면"), ("여울빛", "팀장급여"), ("여울빛", "등대")):
            for form in ("NFC", "NFD"):
                spelling = normalize(form, name)
                text = normalize(form, name+tail)
                self.assertEqual(list(_whole_matches(text, spelling)), [])
                self.assertIsNone(word_pattern([key(spelling)], extra_particles=EXTRA_PARTICLES).search(key(text)))
        names = ["여울빛", "여울빛 팀장", "여울빛씨"]
        match = word_pattern([key(n) for n in names], extra_particles=EXTRA_PARTICLES)
        self.assertEqual([normalize("NFC", m[0]) for m in match.finditer(key("여울빛 팀장과 여울빛씨가"))], names[1:])

    def test_masked_spelling_with_a_title_is_private_without_an_alias(self):
        from colvia.pseudonym_chat import prepare_question, restored

        for lang in ("ko", "en"):
            for form in ("NFC", "NFD"):
                for suffix in ("씨", "팀장님께서", "측은", "등과", "이라고"):
                    text = normalize(form, "여울빛" + suffix)
                    hidden = ("여울빛",)
                    question = prepare_question(text, {}, lang, hidden=hidden)
                    self.assertNotIn("여울빛", normalize("NFC", question))
                    self.assertTrue(question.endswith(normalize(form, suffix)))
                    self.assertTrue(restored(text, {}, lang, hidden=hidden)[-1])
                for control in ("여울빛씨앗", "여울빛등대", "오이씨", "가로등"):
                    text = normalize(form, control)
                    self.assertEqual(prepare_question(text, {}, lang, hidden=("여울빛", "오이", "가로")), text)

    def test_reopen_retains_title_bytes_without_authorizing_redelivery(self):
        for title in ("씨가", "팀장님은", "측", "등", "이라고"):
            data = ("여울빛. 여울빛"+title+" 말씀드려요.").encode()
            old = "사람 B. 여울빛"+title+" 말씀드려요."
            review = self.reopen(data, old)
            self.assertEqual(review.preview(), old)
            self.assertFalse(review.safe_for_agent(old))
            self.assertFalse(review.safe_for_result(old))

    def test_old_review_retains_original_offsets_but_cannot_send_a_residual_name(self):
        data = "여울빛. 여울빛에게도 전달했어요.".encode()
        old = "사람 B. 여울빛에게도 전달했어요."
        review = self.reopen(data, old)
        self.assertEqual(review.document.source, old)
        self.assertEqual(review.preview(), old)
        self.assertFalse(review.safe_for_agent(old))
        with self.assertRaises(RecordError) as refusal:
            review.prepare()
        self.assertEqual(refusal.exception.code, CHANGED)
        self.assertFalse(review.ready())
        self.assertEqual(review.document.source, old)
        self.assertIsNone(review.candidate)
        self.assertEqual(self.create(data).prepare(), "사람 B. 사람 B에게도 전달했어요.")

    def test_old_masked_name_stays_masked_in_place(self):
        data = "여울빛. 여울빛에게도 전달했어요.".encode()
        old = "사람 B. 여울빛에게도 전달했어요."
        start = old.index("여울빛")
        saved = self.reopen(data, old, offsets=((start,start+3),))
        self.assertEqual(saved.document.source, old)
        self.assertNotIn("여울빛", saved.prepare())
        self.assertTrue(saved.ready())

    def test_masking_one_of_two_residual_names_stops_before_prepare(self):
        data = "여울빛. 여울빛에게도 여울빛께서도 알립니다.".encode()
        old = "사람 B. 여울빛에게도 여울빛께서도 알립니다."
        first = old.index("여울빛")
        last = old.rindex("여울빛")
        one, two = (first, first + 3), (last, last + 3)
        for incomplete in ((one,), (two,)):
            saved = self.reopen(data, old, offsets=incomplete)
            with self.assertRaises(RecordError) as outcome:
                saved.prepare()
            self.assertEqual(outcome.exception.code, CHANGED)
            self.assertFalse(saved.ready())
            self.assertIsNone(saved.candidate)
        complete = self.reopen(data, old, offsets=(one, two))
        self.assertNotIn("여울빛", complete.prepare())
        self.assertTrue(complete.ready())

    def test_reviewed_word_snapshot_cannot_authorize_a_new_projection(self):
        raw = word(paragraph("여울빛. 여울빛에게도 전달했어요."))
        driver = self.create(raw, ".docx")
        new = driver.prepare()
        self.assertEqual(new.count("사람 B"), 2)
        retained = new.replace("사람 B에게도", "여울빛에게도")
        snapshot = encode_word(driver)
        old = self.reopen(raw, retained, reading=snapshot, kind=".docx")
        self.assertEqual(old.preview(), retained)
        with self.assertRaises(RecordError):
            old.prepare()
        self.assertFalse(old.ready())
        with self.assertRaises(RecordError):
            self.reopen(raw, retained+"!", reading=snapshot, kind=".docx")
        current = self.reopen(raw, driver.document.source, reading=snapshot, kind=".docx")
        self.assertEqual(current.prepare(), new)
        self.assertEqual(sha256(new.encode()).digest(),sha256(current.candidate.encode()).digest())
