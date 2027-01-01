"""Keep a reviewed Work projection private, stable, and tied to its approval."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia import pseudonym_approved_copy as snapshot
from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.platforms.pptx_pseudonym_driver import PptxDriver
from colvia.platforms.windows_pseudonym_work import (
    inspect_grant, open_pseudonym_work, validate_grant_record,
)
from colvia.pseudonym_intake import (
    REVIEW_POSITIONS, commitment_for, encode_review_positions, request_copy,
)
from colvia.pseudonym_owner_review import start_after_owner_review
from colvia.pseudonym_review_session import review_existing_copy, review_new_copy
from colvia.storage.files import platform_files

from test_pseudonym_document_structure import cell, paragraph, row, table, word


def digest(data):
    return sha256(data).hexdigest()


@contextmanager
def confirm():
    def respond(frame):
        return {"action": "accept" if "accept" in dict(frame["actions"]) else "next"}
    yield respond


def approve(*args):
    return review_new_copy(*args, window=confirm)


def review(driver, **kwargs):
    return review_existing_copy(driver, window=confirm, **kwargs)


class ApprovedWorkCopyTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.source = self.base / "sample.docx"
        self.source.write_bytes(word(
            paragraph("River Shop", '<w:outlineLvl w:val="0"/>')
            + table(row(cell("Time"), cell("Limit")), row(cell(""), cell("2 hours")))
            + paragraph("Reader: owner@example.invalid")
            + "<w:p><w:r><w:drawing/></w:r></w:p>"))
        self.files = platform_files()
        self.authority = SimpleNamespace(files=self.files, root=self.base / "owner")
        self.files.create_directory(self.authority.root)
        self.project = self.base / "project"
        self.project.mkdir()
        self.registration = SimpleNamespace(sha256="a"*64)
        self.topology = SimpleNamespace(root=SimpleNamespace(path=self.project))
        self.target = "notes.md"
        self.work = "proposal"
        self.head = SimpleNamespace(ref="approved")
        self.plan = SimpleNamespace(ref="plan", payload={
            "work": self.work, "preimages": {self.target: {"entry": None}}, "title": "Prepare a summary"})
        self.chain = {"plan": self.plan, "approval": self.head}
        self.service = SimpleNamespace(
            authority=self.authority, current_binding=lambda: (self.registration, self.topology),
            get=lambda work: (self.head, self.chain), require_managed_admission=lambda _: None,
            input_bytes=lambda _: {}, start=Mock(side_effect=self.start),
        )
        self.previous = b""

    def make(self, *, callback=approve):
        with patch("colvia.ui_language.ui_language", return_value="ko"):
            result = request_copy(self.service, self.work, self.target, review=callback,
                                  select=lambda *_: (str(self.source), {"Vendor A": "River Shop"}, True))
        self.assertEqual(result["status"], "approved")
        self.assertNotIn("River Shop", repr(result))
        commitment = commitment_for(self.service, self.work, self.target)
        self.plan.payload["pseudonym_grant"] = commitment
        self.root, self.grant = inspect_grant(self.service, commitment, self.work, self.target)

    def start(self, operation, work, *, expected_approval):
        self.assertEqual(expected_approval, self.head.ref)
        with open_pseudonym_work(self.service, self.plan, lambda: None, lambda: self.previous,
                                 lambda *_: self.fail("used a fresh provider")) as active:
            result = active.prepare()
            self.assertEqual(result["status"], "ready")
            active.delivered_to("thread", "turn")
            self.assertEqual(active.read_part("thread", "turn", 1)["markdown"], result["markdown"])
            self.assertTrue(active.driver.safe_for_result("Vendor A"))
            self.assertFalse(active.driver.safe_for_result("River Shop"))
            self.assertFalse(active.driver.safe_for_result("owner@example.invalid"))
            return result

    def begin(self, callback=review):
        return start_after_owner_review(self.service, "begin", self.work, current_review=callback)

    def test_word_reopens_with_exact_original_positions_and_current_safety_checks(self):
        self.make()
        self.assertEqual(self.grant["approved_copy_version"], 1)
        preview = (self.root / snapshot.APPROVED).read_bytes()
        self.assertEqual(digest(preview), self.grant["preview_sha256"])
        reading = (self.root / snapshot.WORD).read_bytes()
        self.assertEqual(digest(reading), self.grant["approved_word_sha256"])
        self.assertIn(b"River Shop", reading)
        self.assertNotIn(b"River Shop", preview)
        self.assertNotIn(b"owner@", preview)
        self.assertIn("|  | 2 hours |".encode(), preview)
        self.assertIn("〔그림 · 텍스트 미추출〕".encode(), preview)
        self.assertFalse(list(self.project.iterdir()))
        with (patch.object(PptxDriver, "_extract_source", side_effect=AssertionError("re-extracted")),
              patch("colvia.ui_language.ui_language", return_value="en")):
            result = self.begin()
            self.assertEqual(result["markdown"].encode(), preview)
            self.assertNotIn("approved-word.json", repr(result))
            self.assertNotIn("owner@", repr(result))
            self.assertNotIn("River Shop", repr(result))
            self.assertIsNone(self.service.pseudonym_owner_review)

    def test_bound_grant_requires_the_approved_driver_and_unchanged_copy_until_delivery(self):
        self.make()
        provider = Mock(side_effect=AssertionError("unexpected fallback"))
        def opened():
            return open_pseudonym_work(self.service, self.plan, lambda: None, lambda: b"", provider)
        with self.assertRaises(RecordError), opened():
            self.fail("missing owner review")
        def change_during_start(*args, **kwargs):
            with opened() as active:
                (self.root / snapshot.APPROVED).write_bytes(b"Changed")
                active.prepare()
        self.service.start.side_effect = change_during_start
        with self.assertRaisesRegex(RecordError, snapshot.CHANGED):
            self.begin()
        self.assertIsNone(self.service.pseudonym_owner_review)
        provider.assert_not_called()

    def test_same_work_revision_rechecks_exact_predecessor_without_reextracting(self):
        self.make()
        self.previous = b"# Vendor A summary\n"
        former = self.head
        self.head = SimpleNamespace(ref="revision", payload={"number": 2})
        self.chain.update(revision=self.head)
        submitted = SimpleNamespace(ref=SimpleNamespace(version=4, sha256="b"*64))
        self.service.revision_predecessor = lambda *_: (submitted, None)
        self.service.reviewed_refs = lambda *_: {self.target: "readable"}
        self.service.raw = lambda _: self.previous

        def revised(driver, **kwargs):
            self.assertEqual(kwargs["previous"], (1, "b"*64, digest(self.previous)))
            self.assertEqual(self.chain["approval"], former)
            self.assertIn(("table", 1), [item[1:] for item in driver.source_sections])
            start = driver.document.source.index("2 hours")
            spans = ((start, start + 7),)
            return spans, driver.preview(spans), kwargs["previous"]

        with patch.object(PptxDriver, "_extract_source", side_effect=AssertionError("re-extracted")):
            with self.assertRaises(RecordError):
                self.begin(lambda d, **k: ((), d.preview(), (1, "c"*64, digest(self.previous))))
            self.service.start.assert_not_called()
            result = self.begin(revised)
        self.assertNotIn("2 hours", result["markdown"])
        self.assertEqual(result["previous_result_sha256"], digest(self.previous))
        self.assertIn(b"2 hours", (self.root / snapshot.APPROVED).read_bytes())

    def test_reopen_approved_copy_and_refuse_an_unsafe_previous_result(self):
        self.source = self.base / "sample.txt"
        self.source.write_text("담당 솔모람\n측정 7건\n", encoding="utf-8")
        with patch("colvia.ui_language.ui_language", return_value="ko"):
            result = request_copy(self.service, self.work, self.target, review=approve,
                                  select=lambda *_: (str(self.source), {"사람 A": "솔모람"}, True))
        self.assertEqual(result["status"], "approved")
        key = commitment_for(self.service, self.work, self.target)
        self.plan.payload["pseudonym_grant"] = key
        root, grant = inspect_grant(self.service, key, self.work, self.target)
        expected = "담당 사람 A\n측정 7건\n".encode()
        positions = (root / REVIEW_POSITIONS).read_bytes()
        self.assertEqual(grant["preview_sha256"], digest(expected))
        self.assertEqual((root / snapshot.APPROVED).read_bytes(), expected)
        self.service.start.side_effect = lambda *args, **kw: self.service.pseudonym_owner_review[1].candidate
        self.assertEqual(self.begin().encode(), expected)
        self.service.start.reset_mock()
        self.head = SimpleNamespace(ref="revision", payload={"number": 2})
        self.chain.update(revision=self.head)
        submitted = SimpleNamespace(ref=SimpleNamespace(version=4, sha256="b"*64))
        self.service.revision_predecessor = lambda *_: (submitted, None)
        self.service.reviewed_refs = lambda *_: {self.target: "readable"}
        self.service.raw = lambda _: self.previous
        self.previous = "솔모람님에게도 결과를 보냈습니다.".encode()
        with self.assertRaisesRegex(RecordError, "scoped-git-pseudonym-previous-review-unsafe"):
            self.begin()
        self.service.start.assert_not_called()
        self.previous = "사람 A님에게도 결과를 보냈습니다.".encode()
        self.assertEqual(self.begin().encode(), expected)
        self.assertEqual((root / snapshot.APPROVED).read_bytes(), expected)
        self.assertEqual((root / REVIEW_POSITIONS).read_bytes(), positions)

    def test_reuse_requires_fresh_owner_confirmation_but_not_a_fresh_word_parser(self):
        self.make()
        prior = self.plan.payload["pseudonym_grant"]
        calls = []
        def approved_again(*args):
            calls.append(args[0])
            return review_new_copy(*args, window=confirm, reused=True)
        with patch.object(PptxDriver, "_extract_source", side_effect=AssertionError("re-extracted")):
            for callback, expected in ((lambda *_: None, "closed"), (approved_again, "approved")):
                result = request_copy(self.service, "next", self.target, review=callback,
                                      select=lambda *_: self.fail(), reuse=(self.work, self.target))
                self.assertEqual(result["status"], expected)
        current = commitment_for(self.service, "next", self.target)
        self.assertNotEqual(prior, current)
        self.assertEqual(calls, ["next"])
        other, _ = inspect_grant(self.service, current, "next", self.target)
        for name in (snapshot.APPROVED, snapshot.WORD):
            self.assertEqual((other / name).read_bytes(), (self.root / name).read_bytes())

    def test_missing_or_changed_snapshot_never_reverts_to_extraction(self):
        self.make()
        for name in (snapshot.APPROVED, snapshot.WORD):
            path = self.root / name
            raw = path.read_bytes()
            with (self.subTest(name=name),
                  patch.object(PptxDriver, "_extract_source", side_effect=AssertionError("re-extracted"))):
                real = self.files.read
                def read(file, limit):
                    if file == path:
                        raise FileNotFoundError
                    return real(file, limit)
                with patch.object(self.files, "read", side_effect=read):
                    with self.assertRaisesRegex(RecordError, snapshot.CHANGED):
                        self.begin()
                path.write_bytes(raw + b" ")
                with self.assertRaisesRegex(RecordError, snapshot.CHANGED):
                    self.begin()
                path.write_bytes(raw)
        self.service.start.assert_not_called()

    def test_wrong_document_or_positions_or_binding_cannot_authorize_delivery(self):
        self.make()
        positions = self.root / REVIEW_POSITIONS
        encoded = positions.read_bytes()
        positions.write_bytes(encode_review_positions("Other", ()))
        with self.assertRaisesRegex(RecordError, snapshot.CHANGED):
            self.begin()
        positions.write_bytes(encoded)
        self.registration.sha256 = "e"*64
        with self.assertRaises(RecordError):
            self.begin()
        self.registration.sha256 = "a"*64
        self.source.write_bytes(word(paragraph("Different source")))
        self.assertEqual(self.begin()["status"], "source-changed")
        self.service.start.assert_not_called()

    def test_approval_does_not_disable_later_safety_checks(self):
        self.make()
        with patch.object(PptxDriver, "_safe_text", return_value=False):
            with self.assertRaises(RecordError):
                self.begin()
        self.service.start.assert_not_called()

    def test_non_word_keeps_only_the_approved_text_and_rechecks_it(self):
        self.source = self.base / "input.md"
        self.source.write_bytes(b"[River Shop](https://example.invalid/)\r\n")
        self.make()
        self.assertNotIn("approved_word_sha256", self.grant)
        self.assertFalse((self.root / snapshot.WORD).exists())
        self.assertEqual(self.begin()["markdown"], "[Vendor A](https://example.invalid/)\r\n")

    def test_invalid_version_or_cross_format_proof_is_rejected(self):
        self.make()
        for changes in ({"approved_copy_version": True}, {"approved_copy_version": 2},
                        {"source_type": ".txt"}, {"approved_word_sha256": None}):
            with self.subTest(changes=changes), self.assertRaises(RecordError):
                validate_grant_record(canonical_bytes(dict(self.grant, **changes)))
        raw = decode_canonical((self.root / snapshot.WORD).read_bytes())
        for changes in ({"source_sha256": "c"*64}, {"language": "de"}, {"locations": "3:0:2\n1:0:1"},
                        {"locations": "1:99:2"}, {"notices": [["bad", 1, []]]}):
            with self.subTest(changes=changes), self.assertRaises(RecordError):
                snapshot.decode_word(canonical_bytes(dict(raw, **changes)), self.grant["source_sha256"])

    def test_legacy_grant_does_not_silently_upgrade_a_different_projection(self):
        self.make()
        old = {key: value for key, value in self.grant.items()
               if key not in ("approved_copy_version", "approved_word_sha256")}
        raw = canonical_bytes(old)
        commitment = digest(raw)
        other = self.root.parent / commitment
        self.files.create_directory(other)
        self.files.create(other/"grant.json", raw)
        for name in ("source.pptx", "names.json", REVIEW_POSITIONS, "source-locator.json"):
            self.files.create(other/name, (self.root/name).read_bytes())
        self.plan.payload["pseudonym_grant"] = commitment
        self.assertEqual(validate_grant_record(raw), old)
        rendered = ("River Shop updated\n", "txt", {}, False, (), {})
        with patch.object(PptxDriver, "_extract_source", return_value=rendered):
            with self.assertRaisesRegex(RecordError, snapshot.CHANGED):
                self.begin()
        self.service.start.assert_not_called()
        self.assertFalse((other / snapshot.APPROVED).exists())
        self.assertFalse((other / snapshot.WORD).exists())


class ReturnedNameTests(unittest.TestCase):
    @staticmethod
    def prepared(original, alias="사람 A"):
        work = PptxDriver(original.encode(), {alias: original}, lambda: None, source_type=".txt")
        work.prepare()
        return work

    def test_short_name_with_korean_particles_in_result(self):
        from unicodedata import normalize

        driver = self.prepared("솔모람")
        self.assertEqual(driver.candidate, "사람 A")
        for tail in ("", "은", "에게는", "에게도", "에게만", "에게서도", "한테는", "한테서만",
                     "께", "께는", "께서도", "님께도", "님께서는", "과는", "으로만", "까지도",
                     "님에게", "님에게도", "님과", "님을", "님한테도", "님께선", "에겐", "에게까지",
                     "에게서부터", "께서까지", "으로부터", "한테까지", "하고", "이라도", "이랑도",
                     "한테선", "보다도", "처럼만", "님으로부터도", "님에게서부터", "님만의"):
            with self.subTest(tail=tail):
                sentence = f"검토한 내역을 솔모람{tail} 확인했습니다."
                self.assertFalse(driver.safe_for_result(sentence))
                self.assertFalse(driver.safe_for_result(normalize("NFD", sentence)))
                self.assertTrue(driver.safe_for_result(sentence.replace("솔모람", "사람 A")))
        with self.assertRaises(RecordError):
            driver.restore("솔모람에게도 보냈습니다.")
        self.assertTrue(driver.safe_for_agent(driver.candidate))

    def test_no_substring_matches_or_partial_particle_matches(self):
        driver = self.prepared("솔모람")
        for value in ("새솔모람에게도", "솔모람별에게만", "솔모람에너지", "솔모람에게도착",
                      "솔모람길", "솔모랑에게도", "솔모람의원", "솔모람나", "해솔모람님에게도",
                      "솔모람별님에게도", "자료 확인을 모두에게도 요청했다."):
            with self.subTest(value=value):
                self.assertTrue(driver.safe_for_result(value))
        short = self.prepared("눈")
        self.assertTrue(short.safe_for_result("첫눈이 내리면 눈사람에게도 목도리를 둘러 주세요."))

    def test_mixed_language_keeps_compound_edges_and_case_folding(self):
        driver = self.prepared("Ann", "Person A")
        for value in ("ANN에게도", "ann께서도", "Ann님에게도", "Ａｎｎ에게만", "To Ann.", "Ann's report",
                      "Ann-Marie", "Jo-Ann"):
            with self.subTest(value=value):
                self.assertFalse(driver.safe_for_result(value))
        for value in ("Annex", "Joann에게도", "Anne에게도", "Annual planning",
                      "Person A에게도", "Project announcement"):
            with self.subTest(value=value):
                self.assertTrue(driver.safe_for_result(value))
