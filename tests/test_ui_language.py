import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia import manager_entry, ui_language
from colvia.codec import RecordError
from colvia.notice_routes import notice_presentation
from colvia.pseudonym_owner_selection import _review_positions
from colvia.storage.files import platform_files
from colvia.updates.completion import print_completion


class DisplayLanguageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.home = SimpleNamespace(root=self.root, files=platform_files())
        self.home.files.create(self.root / "management.lock", b"")
        self.display = self.enterContext(patch.object(ui_language, "_system_name", return_value="ko-KR"))

    def test_automatic_uses_first_os_language_and_has_an_english_fallback(self):
        for name, expected in (("ko-Kore-KR", "ko"), ("ko_KR", "ko"), ("en-GB", "en"),
                               ("de-DE", "en"), ("kok-IN", "en"), (None, "en")):
            with self.subTest(name=name), ui_language.ui_scope(self.home):
                self.display.return_value = name
                self.assertEqual(ui_language.ui_language(), expected)
        self.assertFalse((self.root / "ui-language.json").exists())

    def test_explicit_choice_survives_another_invocation_until_auto(self):
        with ui_language.ui_scope(self.home):
            self.assertEqual(ui_language.set_ui_preference("en"), {"preference": "en", "language": "en"})
        with ui_language.ui_scope(self.home):
            self.assertEqual(ui_language.ui_language(), "en")
            self.assertEqual(ui_language.set_ui_preference("auto")["language"], "ko")
        self.display.return_value = "en-US"
        with ui_language.ui_scope(self.home):
            self.assertEqual(ui_language.set_ui_preference("ko")["language"], "ko")
        with ui_language.ui_scope(self.home):
            self.assertEqual(ui_language.ui_language(), "ko")
            self.assertEqual(ui_language.set_ui_preference("auto")["language"], "en")

    def test_invalid_or_unreadable_setting_uses_os_and_never_rewrites_on_read(self):
        path = self.root / "ui-language.json"
        raw = b'{"language":"arbitrary","version":1}'
        self.home.files.create(path, raw)
        with ui_language.ui_scope(self.home):
            self.assertEqual(ui_language.ui_preference(), "auto")
            self.assertEqual(ui_language.ui_language(), "ko")
            with self.assertRaisesRegex(RecordError, "ui-language-invalid"):
                ui_language.set_ui_preference("fr")
        self.assertEqual(path.read_bytes(), raw)

    def test_management_command_changes_only_owner_local_preference(self):
        entry = SimpleNamespace(home=self.home, lease=Mock())
        def invoke(*args):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(manager_entry.main(["--json", "language", *args], entry=entry), 0)
            return json.loads(stream.getvalue())
        self.assertEqual(invoke(), {"preference": "auto", "language": "ko"})
        self.assertEqual(invoke("en"), {"preference": "en", "language": "en"})
        self.assertEqual(invoke(), {"preference": "en", "language": "en"})
        files = {p.name for p in self.root.iterdir()}
        self.assertEqual(files, {"ui-language.json", "management.lock"})

    def test_notification_keeps_source_data_and_machine_values(self):
        original = dict(kind="submitted", title="한글 Work", summary="Original summary: 검토",
                        files=["폴더/경로.md"], state="review", revision=2)
        current = dict(state="review", revision=3, current_matches=False)
        with ui_language.ui_scope(self.home):
            korean = notice_presentation(original, current, connected=True)
            ui_language.set_ui_preference("en")
            english = notice_presentation(original, current, connected=True)
            disconnected = notice_presentation(original, current, connected=False)
            interrupted = notice_presentation(
                dict(kind="executed", status="interrupted", document_write_effect="unknown",
                     work_submitted=False), current, connected=True)
        self.assertEqual(set(english), set(korean))
        for key in ("version", "tone", "title", "result", "files", "additional_files"):
            self.assertEqual(english[key], korean[key])
        self.assertIn("Earlier revision", english["status"])
        self.assertIn("Notified revision 2", english["revision"])
        self.assertIn("Check the project connection", disconnected["next_action"])
        self.assertIn("did not submit a new review", interrupted["review"])
        self.assertIn("could not be confirmed", interrupted["source_impact"])

    def test_mask_candidate_details_translate_only_generated_positions(self):
        hits = [SimpleNamespace(location="사본 2줄", passage="내부 서버 sample.invalid"),
                SimpleNamespace(location="사본 3행", passage="공개 예제 sample.invalid")]
        page = [(("hostname", "sample.invalid"), hits)]
        for choice, system, labels in (
            ("en", "ko-KR", ("Copy line 2", "Copy row 3")),
            ("ko", "en-US", ("사본 2번째 줄", "사본 3번째 행")),
        ):
            with self.subTest(choice=choice), ui_language.ui_scope(self.home):
                self.display.return_value = system
                ui_language.set_ui_preference(choice)
                decide = Mock(return_value=1)
                self.assertTrue(_review_positions(page, 0, decide))
                body = decide.call_args.args[0]["review"]["body"]
                for hit, label in zip(hits, labels, strict=True):
                    self.assertIn(f"{label} · {hit.passage}", body)
                if choice == "en":
                    self.assertNotIn("사본", body)
                decide.return_value = 0
                self.assertFalse(_review_positions(page, 0, decide))
        self.assertEqual([hit.location for hit in hits], ["사본 2줄", "사본 3행"])

    def test_update_summary_chooses_the_same_language_without_mutating_completion(self):
        completion = {"previous": {"release": "0.6.4"}, "installed": {"release": "0.7.0"},
                      "highlights": {"ko": ["한글"], "en": ["English"]},
                      "release_notes_url": "https://example.invalid/releases"}
        with ui_language.ui_scope(self.home):
            ui_language.set_ui_preference("en")
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                print_completion(completion)
        self.assertIn("update complete", stream.getvalue())
        self.assertIn("• English", stream.getvalue())
        self.assertEqual(completion["highlights"]["ko"], ["한글"])


if __name__ == "__main__":
    unittest.main()
