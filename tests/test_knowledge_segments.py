"""Large local sources remain searchable without expanding the chat scope."""
from hashlib import sha256
from pathlib import Path
from time import monotonic
from unittest import TestCase
from urllib.parse import urlencode
import resource

from colvia.codec import RecordError
from colvia.knowledge_chat import ChatPortal, TOOL_NAME, call
from colvia.knowledge import managed_lookup
from colvia.knowledge_protection import ProtectedSources
from colvia.knowledge_segments import scan
from test_knowledge_continue import Client
from test_knowledge_portable import accept
import test_knowledge_portal_setup_catalog as fixtures

MIB=1024**2
CUES=("AmberOpeningPhrase","TamarindMiddlePhrase","ObsidianClosingPhrase")


def body_file(path, size, *, style="md"):
    middle = size//2
    lead = f'# Release evidence\n{CUES[0]} verifies the approval.\n'.encode()
    join = f'\n{CUES[1]} confirms the decision.\n'.encode()
    tail = f'\n{CUES[2]} proves the final requirement.\n'.encode()
    if style=="json":
        lead=('{"first":"'+CUES[0]+'","filler":"').encode()
        join=('","middle":"'+CUES[1]+'","details":"').encode()
        tail=('","tail":"'+CUES[2]+'"}\n').encode()
    word=(b'\\u0061'*17+b'x') if style=="json" else b'Review completed and filed.\n'
    block=(word*(65536//len(word)))
    with path.open("wb") as output:
        def fill(length):
            while length>=len(block):
                output.write(block); length-=len(block)
            output.write((b'x' if style=="json" else b' ')*length)
        output.write(lead)
        fill(middle-len(lead))
        output.write(join)
        fill(size-middle-len(join)-len(tail))
        output.write(tail)
    assert path.stat().st_size==size


class SegmentedJourneyTests(TestCase):
    def setup_project(self):
        f=fixtures.SetupCatalogTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        return f

    def search(self,f,tag):
        started=monotonic()
        results=f.cli("search",tag)
        sources=[s for row in results["results"] for group in row["rows"] for s in group["sources"]
                 if tag in s.get("excerpt","")]
        self.assertTrue(sources, (tag, results.get("incomplete"),results.get("registered")))
        return sources[0],monotonic()-started

    def browser(self, f, pin, tag):
        urls=[]
        portal=ChatPortal(f.entry,f.root,f.binding,launch=urls.append)
        self.addCleanup(portal.close)
        self.assertFalse(call(portal,{"name":TOOL_NAME,"arguments":{}}).get("isError"))
        client=Client(urls[0])
        url="/source?"+urlencode({"id":pin,"q":tag})
        started=monotonic()
        status,_,html=client.request("GET",url)
        elapsed=monotonic()-started
        self.assertEqual(200,status)
        self.assertIn('id="passage"',html)
        self.assertIn(tag,html)
        if pin.startswith("text-segment-"):
            self.assertIn('data-document-window',html)
            self.assertIn('data-no-continue',html)
            denied=client.post("preview",{"ids":[pin]},409)
            self.assertIn("message",denied)
            self.assertNotIn(tag,str(denied))
        self.assertIn("data-search-back",html)
        return client,elapsed

    def test_accepted_first_middle_last_at_and_above_one_mib(self):
        for size in (MIB-1,MIB,MIB+1,4*MIB+1,16*MIB+1):
            with self.subTest(size=size):
                f=self.setup_project()
                path=f.root/"reference.txt"
                body_file(path,size)
                raw=path.read_bytes()
                expected=sha256(raw).hexdigest()
                chosen=accept(f,body=raw.decode(),revised=True)
                del raw
                path.unlink()
                (f.root/"answer.md").write_text("CurrentWorkingFileMarker")
                search_times=[]
                for cue in CUES:
                    hit,elapsed=self.search(f,cue)
                    search_times.append(round(elapsed,3))
                    text=f.cli("source",hit["id"])
                    self.assertEqual(expected,text["sha256"])
                    self.assertEqual((chosen["submission"],2,"different"),
                                     (text["work"]["submission"],text["work"]["revision"],text["current_file"]))
                    self.assertIn(cue,text["excerpt"])
                    self.assertNotIn("CurrentWorkingFileMarker",text["excerpt"])
                _,opened=self.browser(f,hit["id"],CUES[-1])
                if size==MIB+1:
                    time_start=monotonic()
                    lookup,_,_=managed_lookup(f.entry,f.root,expected=f.binding)
                    accepted_link=f.cli("search","Acceptance report")["results"][0]["work"]["source"]["id"]
                    page=lookup.snapshot().open(accepted_link,document=True)
                    pages=0
                    seen=sha256()
                    while page:
                        self.assertEqual(expected,page["sha256"])
                        seen.update(page["document"].encode())
                        pages+=1
                        next_id=page.get("window",{}).get("next")
                        page=lookup.snapshot().open(next_id,document=True) if next_id else None
                    self.assertGreater(pages,16)
                    self.assertEqual(expected,seen.hexdigest())
                    print(dict(accepted_full_pages=pages,full_read_s=round(monotonic()-time_start,3)),flush=True)
                rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                print(dict(kind="accepted",bytes=size,search_s=search_times,browser_s=round(opened,3),max_rss=rss),flush=True)

    def test_local_scan_completes_one_large_file_within_the_request_budget(self):
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from colvia.knowledge import Lookup, QUERY_SECONDS, portal_read
        from colvia import knowledge_longtext

        with TemporaryDirectory() as directory, patch.object(knowledge_longtext, "LOCAL_TEXT_LIMIT", 1024):
            root = Path(directory).resolve()
            catalog = root / "catalog.json"
            docs = []
            for i, text in enumerate(("", "FirstCue", "SecondCue")):
                path = root / f"item{i}.md"
                path.write_text((text + " content\n") * 200 if text else "")
                docs.append({"id": f"entry{i}", "path": str(path)})
            catalog.write_text(json.dumps({"version": 1, "documents": docs}))
            lookup = Lookup(project="p", instance="i", authority=None, workspace=None, source_catalog=catalog)
            # The segment verifier experiences a delay without a real sleep.
            with patch("colvia.knowledge_segments.monotonic", return_value=monotonic()+QUERY_SECONDS+1):
                first = lookup.snapshot().lookup("FirstCue")
                self.assertIn("FirstCue", str(first["results"]))
                self.assertIn("document-scan-limit", first["incomplete"])
                with portal_read(monotonic()+1):
                    late = lookup.snapshot().lookup("FirstCue")
                self.assertNotIn("FirstCue", str(late["results"]))
                self.assertIn("document-scan-limit", late["incomplete"])

    def test_last_segment_cannot_publish_after_cancellation_or_deadline(self):
        from unittest.mock import patch
        from colvia.knowledge_match import Search
        def read(**options):
            return scan([b"EndMarker"], Path("one.txt"), ProtectedSources(None, None),
                        search=Search("EndMarker"), **options)
        with patch("colvia.knowledge_segments.monotonic", side_effect=(1, 3)):
            with self.assertRaisesRegex(RecordError, "knowledge-segment-read-limit"):
                read(deadline=2)
        checks = []
        def cancelled():
            checks.append(1)
            if len(checks) == 2:
                raise InterruptedError("cancel requested at completion")
        with self.assertRaises(InterruptedError):
            read(checkpoint=cancelled)

    def test_document_formats_exceed_original_limits(self):
        for style,size,tracked in (("md",16*MIB+1,True),("txt",16*MIB+1,False),("json",4*MIB+1,False)):
            with self.subTest(style=style,size=size):
                f=self.setup_project()
                path=f.docs/("record."+style)
                body_file(path,size,style=style)
                args=("--folder","docs","--format",style) if tracked else ("--file",str(path))
                if tracked:
                    args=("--folder","docs")
                start=monotonic()
                preview=f.cli("select",*args)
                self.assertTrue(preview["include"],preview.get("exclude"))
                f.cli("select",*args,"--receipt",preview["receipt"])
                registered=monotonic()-start
                search_times=[]
                for cue in CUES:
                    hit,elapsed=self.search(f,cue)
                    search_times.append(round(elapsed,3))
                    self.assertTrue(hit["id"].startswith("text-segment-"))
                    text=f.cli("source",hit["id"])
                    self.assertIn(cue,text["excerpt"])
                client,opened=self.browser(f,hit["id"],CUES[-1])
                with path.open("ab") as handle:
                    handle.write(b"\nChanged after pin.\n")
                self.assertEqual("knowledge-passage-changed",f.cli("source",hit["id"])["status"])
                self.assertIn("message",client.post("preview",{"ids":[hit["id"]]},409))
                rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                print(dict(kind=style,bytes=size,register_s=round(registered,3),search_s=search_times,
                           browser_s=round(opened,3),max_rss=rss),flush=True)
                path.unlink()

    def test_transformed_protection_at_end_of_stream_and_oversize_agent_selection(self):
        f=self.setup_project()
        binary=b'OpenText\r\n'+b'reviewed\r\n'*550000
        boundary=ProtectedSources(None,None)
        boundary.digests.add(sha256(b"\xef\xbb\xbf"+binary.replace(b"\r\n",b"\n")).hexdigest())
        from colvia.knowledge_match import Search
        raw=(binary[i:i+65535] for i in range(0,len(binary),65535))
        with self.assertRaisesRegex(RecordError,"knowledge-protected-path"):
            scan(raw,Path("copy.txt"),boundary,search=Search("OpenText"))
        with self.assertRaisesRegex(RecordError,"knowledge-document-invalid-text"):
            scan(iter((b"OpenText\n",b"\xf0")),Path("broken.md"),ProtectedSources(None,None),search=Search("OpenText"))
        path=f.docs/"public.json"
        body_file(path,4*MIB+1,style="json")
        preview=f.cli("select","--file",str(path),"--agent")
        self.assertFalse(preview["include"])
        self.assertTrue(preview["exclude"])
        path.unlink()

    def test_match_crossing_long_line_boundary_and_clean_adjacent_windows(self):
        from colvia.knowledge_match import Search
        from colvia.knowledge_segments import WINDOW_CHARS
        prefix=b"x"*(WINDOW_CHARS-6)+b" "
        raw=prefix+CUES[1].encode()+b" "+b"x"*(WINDOW_CHARS+25)+b"\n"
        path=Path("synthetic.json")
        boundary=ProtectedSources(None,None)
        blocks=lambda: (raw[i:i+65536] for i in range(0,len(raw),65536))
        hits=scan(blocks(),path,boundary,search=Search(CUES[1]))
        self.assertTrue(any(CUES[1] in part["excerpt"] for part in hits["matches"]))
        left=scan(blocks(),path,boundary,target=0)
        right=scan(blocks(),path,boundary,target=1)
        self.assertEqual(raw[:2*WINDOW_CHARS].decode(),left["document"]+right["document"])
        self.assertEqual(sha256(raw).hexdigest(),left["sha256"])
