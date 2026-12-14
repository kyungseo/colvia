"""Keep knowledge usable as owner-local restoration records accumulate."""
from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from colvia import auto_notice, cli
from colvia.codec import RecordError, canonical_bytes
from colvia.knowledge_protection import ProtectedSources
from colvia.storage.windows import WindowsFiles
from colvia.ui_language import set_ui_preference, ui_scope

import test_auto_notice as notices
import test_knowledge_continue as continuation


def grant_for(home, project, original, names=None):
    owner = home.authority(project).root / "pseudonym-work"
    if not owner.exists():
        home.files.create_directory(owner)
    record = {"source_sha256": sha256(original).hexdigest()}
    if names is not None:
        record["names_sha256"] = sha256(names).hexdigest()
    raw = canonical_bytes(record)
    grant = owner / sha256(raw).hexdigest()
    home.files.create_directory(grant)
    home.files.create(grant/"grant.json", raw)
    return grant


def restore_file(grant, i, raw, *, proof=True):
    # These fixtures belong to the test owner and have no external origins.
    body = grant / f"v4-{i:032x}.md"
    body.write_bytes(raw)
    if proof:
        body.with_suffix(".sha").write_bytes(sha256(raw).hexdigest().encode("ascii"))
    return body


class ProtectionGrowthTests(TestCase):
    def setUp(self):
        self.case = continuation.ContinueTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.project = self.case.fixture
        self.home = self.project.entry.home

    def protected(self):
        return ProtectedSources(self.home.root, self.home.files)

    def grant(self, original=b"OriginalPseudonymMarker", names=b"NameMappingMarker"):
        return grant_for(self.home, self.project.binding[0], original, names)

    def refused(self, source, marker):
        self.assertFalse(self.project.cli("search", marker)["results"])
        self.assertFalse(self.project.cli("search", marker, "--agent")["results"])
        self.assertNotIn("excerpt", self.project.cli("source", source))

    def test_accumulated_bodies_and_more_than_8192_proofs_keep_general_search(self):
        grant = self.grant()
        for index in range(193):
            restore_file(grant, index, f"Restore {index}\n".encode().ljust(512*1024, b"x"))
        self.assertEqual(195, len(self.protected().digests))
        self.assertIn("JadeOrbitMarker", str(self.project.cli("search","JadeOrbitMarker")["results"]))
        # A moved result can leave its proof behind. The last one must be checked, too.
        for index in range(193, 8200):
            (grant/f"v4-{index:032x}.sha").write_text(sha256(f"ProofOnly{index}".encode()).hexdigest())
        protected = self.protected()
        self.assertEqual(8202, len(protected.digests))
        with self.assertRaisesRegex(RecordError,"knowledge-protected-path"):
            protected.check_contents(self.project.docs/"copy.md", b"ProofOnly8199")

    def test_old_links_agent_and_clipboard_hide_moved_and_copied_material(self):
        texts = {
            "LegacyRestoreMarker": b"LegacyRestoreMarker is local.\n",
            "MovedRestoreMarker": b"MovedRestoreMarker is local.\n",
            "OriginalPseudonymMarker": b"OriginalPseudonymMarker is local.\n",
            "NameMappingMarker": b"NameMappingMarker is local.\n",
        }
        targets = {}
        for index,(key,body) in enumerate(texts.items()):
            path = self.project.docs/f"editable-{index}.md"
            path.write_bytes(b"\xef\xbb\xbf"+body.replace(b"\n",b"\r\n"))
            targets[key] = path
            self.case.approve("--file", str(path), "--agent")
        ids = {key:self.case.source(key) for key in texts}
        client,_ = self.case.open()
        ticket = client.post("preview",{"ids":[ids["MovedRestoreMarker"]]})["ticket"]
        grant = self.grant(texts["OriginalPseudonymMarker"], texts["NameMappingMarker"])
        (grant/"restored.md").write_bytes(texts["LegacyRestoreMarker"])
        saved = restore_file(grant, 1, texts["MovedRestoreMarker"])
        saved.rename(self.project.docs/"moved.md")
        for key,source in ids.items():
            self.refused(source,key)
            status,_,body = client.request("GET","/api/source?id="+source)
            self.assertEqual(200,status)
            self.assertNotIn(key,body)
        self.assertNotIn("items",client.post("confirm",{"ticket":ticket},409))
        self.assertEqual(200,client.request("GET","/?q=JadeOrbitMarker")[0])

    def test_live_stamp_reuses_only_unchanged_content_and_corruption_fails_closed(self):
        grant = self.grant()
        path = restore_file(grant,42,b"RecordedRestore\n")
        files = self.home.files
        read_stream = files.read_stream
        body_reads = []

        @contextmanager
        def counted(*args,**kwargs):
            with read_stream(*args,**kwargs) as (stream, stamp):
                yield stream,stamp
                if stream.tell():
                    body_reads.append(stream.tell())

        with patch.object(files,"read_stream",counted):
            first = self.protected()
            self.assertEqual(first.digests,self.protected().digests)
            self.assertEqual([len(b"RecordedRestore\n")],body_reads)
            original = path.stat()
            path.write_bytes(b"TamperedRestore\n")
            os.utime(path,ns=(original.st_atime_ns,original.st_mtime_ns))
            with self.assertRaisesRegex(RecordError,"knowledge-protection-unavailable"):
                self.protected()
            self.assertEqual(2,len(body_reads))
            path.write_bytes(b"RecordedRestore\n")
            self.assertEqual(first.digests,self.protected().digests)
            path.with_suffix(".sha").write_bytes(b"damaged")
            with self.assertRaisesRegex(RecordError,"knowledge-protection-unavailable"):
                self.protected()
            path.with_suffix(".sha").write_bytes(sha256(b"RecordedRestore\n").hexdigest().encode())
            with patch.object(files,"read_stream",side_effect=PermissionError("internal path")):
                with self.assertRaisesRegex(RecordError,"^knowledge-protection-unavailable$"):
                    self.protected()

    def test_invalid_pair_returns_safe_bilingual_guidance_for_open_source_and_copy(self):
        query = "JadeOrbitMarker"
        source = self.case.source(query)
        client,_ = self.case.open()
        ticket = client.post("preview",{"ids":[source]})["ticket"]
        grant = self.grant()
        path = restore_file(grant,1,b"Confidential study A")
        path.write_bytes(b"Confidential study B")
        for language, notice in (("ko","보호 기록을 확인할 수 없어"),("en","could not verify the pseudonym protection records")):
            with ui_scope(self.home):
                set_ui_preference(language)
            with redirect_stdout(StringIO()) as out:
                code = cli.main(["--root",str(self.project.root),"--json","knowledge","search",query],
                                entry=self.project.entry)
            self.assertEqual(2,code)
            payload = json.loads(out.getvalue())
            self.assertEqual("knowledge-protection-unavailable",payload["error"])
            self.assertIn(notice,payload["message"])
            for endpoint in ("/?q="+query,"/source?id="+source):
                status,_,value = client.request("GET",endpoint)
                self.assertEqual(409,status)
                self.assertIn(notice,value)
                self.assertNotIn(query,value if endpoint.startswith("/source") else "")
            status,_,value = client.request("GET","/search/access")
            self.assertEqual(409,status)
            self.assertIn(notice,json.loads(value)["message"])
            body = client.post("preview",{"ids":[source]},409)
            self.assertIn(notice,body["message"])
        self.assertNotIn("items",client.post("confirm",{"ticket":ticket},409))


class AccumulatedNoticeTests(TestCase):
    def test_actual_ordinary_review_preserves_public_details_above_96_mib(self):
        sample = notices.Alerts()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        auto_notice.set_mode(sample.home,"auto")
        sample.submit()
        event, = sample.port.calls
        grant = grant_for(sample.home,sample.store.project,b"Unrelated project original.")
        for index in range(193):
            restore_file(grant,index,f"Restore {index}\n".encode().ljust(512*1024,b"x"))
        original = sample.routes.details(event,sample.entry)["original"]
        self.assertEqual(["report.md"],original["files"])
        self.assertEqual("private summary",original["summary"])
        restore_file(grant,193,b"Correct").write_bytes(b"Changed")
        original = sample.routes.details(event,sample.entry)["original"]
        self.assertNotIn("files",original)
        self.assertNotIn("summary",original)
        self.assertTrue(original["protection_unavailable"])
        with ui_scope(sample.home):
            for lang, expected in (("ko","보호 기록을 확인할 수 없어"),
                                   ("en","could not verify the pseudonym protection records")):
                set_ui_preference(lang)
                self.assertIn(expected,auto_notice.presentation(original,None,True)["review"])


class NativeStampContractTests(TestCase):
    def test_windows_checks_current_handle_stamp_even_when_bytes_are_reused(self):
        from contextlib import nullcontext
        state = dict(identity=(1,"synthetic file",2),directory=False,links=1,size=5,write=10,change=20)
        api = SimpleNamespace(ancestors=lambda path:nullcontext(),opened=lambda *args,**kwargs:nullcontext("handle"),
                              state=lambda *args:dict(state),private=lambda handle:None)
        files = WindowsFiles(api=api)
        with patch.object(files,"_stream_handle",return_value=nullcontext(BytesIO(b"proof"))):
            with files.read_stream("fixture.md",64,with_stamp=True) as (stream,stamp):
                self.assertEqual(20,stamp[-1])
                self.assertEqual(0,stream.tell())
            with self.assertRaisesRegex(RecordError,"lifecycle-file-changed"):
                with files.read_stream("fixture.md",64,with_stamp=True):
                    state["change"] = 21
            with files.read_stream("fixture.md",64,with_stamp=True) as (_,changed):
                self.assertNotEqual(stamp,changed)
            state["change"] = 0
            with files.read_stream("fixture.md",64,with_stamp=True) as (_,unchecked):
                self.assertIsNone(unchecked)
