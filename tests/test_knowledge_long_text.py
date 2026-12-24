"""Local long source windows keep the same whole-file protection boundary."""
from hashlib import sha256
import json
import unittest

from colvia.codec import canonical_bytes, RecordError
from colvia.knowledge import DOCUMENT_LIMIT, managed_lookup
from colvia.knowledge_longtext import LOCAL_TEXT_LIMIT, WINDOW_CHARACTERS, lines, window
from colvia.knowledge_portal import source_page
import test_knowledge_scope as fixture


MARKER = "chartreuse kiln is the last approval record."
NEXT = "The following reading segment continues the record."


def book_text():
    paragraph = "Synthetic entry. " + "X"*2030 + "\n\n"
    return "# Deployed settings\n\n"+paragraph*2100+"## Evidence at the end\n\n"+MARKER+"\n\n"+paragraph*150+"\n"+NEXT+"\n"


class LongTextTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture.ScopeTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f=self.fixture

    def snapshot(self):
        return managed_lookup(self.f.entry,self.f.root,expected=self.f.binding)[0].snapshot()

    def test_late_match_opens_bounded_sections_and_rechecks_mutation(self):
        self.f.change("add","docs")
        book=self.f.docs/"book.md"
        original=book_text()
        book.write_text(original)
        self.assertGreater(book.stat().st_size,DOCUMENT_LIMIT)
        self.assertLess(book.stat().st_size,LOCAL_TEXT_LIMIT)
        result=self.f.cli("search","chartreuse kiln")
        hit,=result["results"]
        cite=hit["rows"][0]["sources"][0]
        self.assertEqual("Evidence at the end",cite["heading"])
        self.assertEqual(MARKER,cite["excerpt"])
        opened=self.snapshot().open(cite["id"],document=True)
        self.assertLessEqual(len(opened["document"]),WINDOW_CHARACTERS+1)
        self.assertIn(MARKER,opened["document"])
        self.assertIn("previous",opened["window"])
        page=source_page(opened,"chartreuse kiln")
        self.assertIn('id="passage"',page)
        self.assertIn('data-document-window',page)
        self.assertNotIn("document",self.f.cli("source",cite["id"]))
        adjacent=opened["window"]["next"]
        next_part=self.snapshot().open(adjacent,document=True)
        self.assertGreater(next_part["start"],opened["window_line"])
        self.assertNotEqual(next_part["document"],opened["document"])
        with self.assertRaisesRegex(RecordError,"knowledge-source-not-found"):
            self.snapshot().open(adjacent)
        book.write_text(original+"\nEdited note.\n")
        stale=self.snapshot().open(adjacent,document=True)
        self.assertEqual({"title":"book.md","status":"knowledge-passage-changed"},stale)
        self.f.change("pause","docs")
        with self.assertRaisesRegex(RecordError,"knowledge-source-not-found"):
            self.snapshot().open(cite["id"],document=True)

    def test_large_source_copy_and_saved_windows_are_blocked_by_existing_protection(self):
        external=self.f.root.parent/"example-source.txt"
        copy=external.with_name("example-copy.md")
        body=book_text().encode()
        external.write_bytes(body)
        copy.write_bytes(b"\xef\xbb\xbf"+body.replace(b"\n",b"\r\n"))
        self.f.approved("--file",str(external),"--file",str(copy))
        self.assertFalse(self.f.cli("search","chartreuse kiln","--agent")["results"])
        deny=self.f.cli("select","--file",str(external),"--agent")
        self.assertFalse(deny["include"])
        self.assertIn("4 MiB",deny["exclude"][0]["reason"])
        prior=self.f.cli("search","chartreuse kiln")
        self.assertEqual(2,len(prior["results"]))
        ids=[hit["rows"][0]["sources"][0]["id"] for hit in prior["results"]]
        windows=[self.snapshot().open(key,document=True)["window"]["previous"] for key in ids]

        authority=self.f.entry.home.authority(self.f.binding[0])
        files=self.f.entry.home.files
        owner=authority.root/"pseudonym-work"
        files.create_directory(owner)
        locator=canonical_bytes(str(external))
        evidence=canonical_bytes({"source_sha256":sha256(body).hexdigest(),
                                 "source_locator_sha256":sha256(locator).hexdigest()})
        grant=owner/sha256(evidence).hexdigest()
        files.create_directory(grant)
        files.create(grant/"grant.json",evidence)
        files.create(grant/"source-locator.json",locator)
        after=self.f.cli("search","chartreuse kiln")
        self.assertFalse(after["results"])
        self.assertNotIn(external.name,json.dumps(after))
        for identifier in [*ids,*windows]:
            self.assertEqual({"title":"문서 미확인","status":"knowledge-protected-path"},
                             self.snapshot().open(identifier,document=True))

    def test_window_boundaries_preserve_lines_and_split_oversized_single_line(self):
        text="row\r\n"*400+"X"*(WINDOW_CHARACTERS*3)+"\nfinal\n"
        self.assertEqual(text.splitlines(),list(lines(text)))
        first=window(text,0)
        second=window(text,first["next"])
        self.assertEqual(241,second["first_line"])
        giant=window(text,text.index("final")-5)
        self.assertLessEqual(giant["end"]-giant["offset"],WINDOW_CHARACTERS+1)
        self.assertEqual(401,giant["first_line"])
