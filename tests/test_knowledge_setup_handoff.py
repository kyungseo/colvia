"""A project received from another installation keeps its settings and evidence."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tomllib
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlencode

from colvia import cli
from colvia.knowledge_chat import CLIENT_PATHS, PORTAL_INSTRUCTIONS, TOOL_NAME, ChatPortal, call, codex_section, configure
from colvia.knowledge_portal import serve
from colvia.ui_language import set_ui_preference, ui_scope
from test_knowledge_continue import Client
from test_knowledge_portable import accept, marker
import test_knowledge_portal_setup_catalog as catalog_cases


def command(fixture, *words, lang="en", output_json=True):
    args = ["--root",str(fixture.root),*(["--json"] if output_json else []),"knowledge",*words]
    with ui_scope(fixture.entry.home), redirect_stdout(StringIO()) as output:
        set_ui_preference(lang)
        code = cli.main(args,entry=fixture.entry)
    report = output.getvalue()
    if output_json and words[0] != "open":
        return code,json.loads(report)
    return code,report


def finish(fixture,*words):
    code,value = command(fixture,"chat-setup",*words)
    assert code==0,value
    return value


class SetupHandoffTests(TestCase):
    def fixture(self):
        sample = catalog_cases.SetupCatalogTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        return sample

    def setUp(self):
        self.old,self.new = self.fixture(),self.fixture()
        self.enterContext(patch("colvia.project_setup.ProjectSetup._entry",
                                lambda setup:(setup.home.root/"bin"/"colvia",{})))

    def seed(self, project):
        codex = project.root/CLIENT_PATHS["codex"]
        codex.parent.mkdir(exist_ok=True)
        codex.write_bytes(b'# team options\n[mcp_servers.reference]\ncommand = "reference"\n')
        claude = project.root/CLIENT_PATHS["claude"]
        claude.write_text('{"mcpServers":{"reference":{"command":"reference","args":["keep"]}}}')
        return codex,claude

    def transfer(self):
        prior = self.seed(self.old)
        current = self.seed(self.new)
        pending = finish(self.old)
        self.assertEqual("ready",pending["state"])
        self.assertIn("Git",pending["git_notice"])
        self.assertEqual("registered",finish(self.old,"--receipt",pending["receipt"])["state"])
        original = tuple(file.read_bytes() for file in prior)
        self.assertEqual("already-registered",finish(self.old)["state"])
        self.assertEqual(original,tuple(file.read_bytes() for file in prior))
        for data,destination in zip(original,current):
            destination.write_bytes(data)
        return current

    def test_preserves_both_files_and_shows_conflicts_and_format_errors(self):
        codex,claude = self.transfer()
        saved = codex.read_bytes(),claude.read_bytes()
        for lang,phrase in (("en","another installation"),("ko","다른 설치")):
            code, report = command(self.new,"chat-setup",lang=lang)
            self.assertEqual(2,code)
            self.assertEqual("knowledge-chat-settings-conflict",report["error"])
            self.assertEqual("blocked",report["state"])
            self.assertEqual(list(CLIENT_PATHS.values()),[row["path"] for row in report["settings"]])
            self.assertTrue(all(phrase in row["message"] for row in report["settings"]))
            self.assertIn("knowledge open",report["open_command"])
            self.assertNotIn("receipt",report)
            code,text = command(self.new,"chat-setup",lang=lang,output_json=False)
            self.assertEqual(2,code)
            self.assertIn(phrase,text)
            self.assertNotIn(str(self.old.home),text)
            self.assertNotIn(str(self.new.home),text)
        self.assertEqual(saved,(codex.read_bytes(),claude.read_bytes()))
        for malformed in ("", "{broken", '{"mcpServers":{"extra":NaN}}'):
            claude.write_text(malformed)
            code,report = command(self.new,"chat-setup")
            self.assertEqual(2,code)
            self.assertEqual(["knowledge-chat-settings-conflict","knowledge-chat-settings-invalid"],
                             [row["error"] for row in report["settings"]])
            self.assertEqual(malformed,claude.read_text())
            self.assertEqual(saved[0],codex.read_bytes())
            self.assertIn("JSON",report["settings"][1]["message"])
        broken_toml=b"[mcp_servers."
        codex.write_bytes(broken_toml)
        code, report = command(self.new,"chat-setup","--client","codex")
        self.assertEqual(2,code)
        self.assertEqual("knowledge-chat-settings-invalid",report["error"])
        self.assertIn("TOML",report["settings"][0]["message"])
        self.assertEqual(broken_toml,codex.read_bytes())
        self.assertIn("Git",PORTAL_INSTRUCTIONS)

    def test_partial_setup_reruns_preview_and_keeps_completed_file(self):
        project=self.new
        codex,claude=self.seed(project)
        before=claude.read_bytes()
        preview=finish(project)
        real_replace=project.entry.home.files.replace
        def update(path,*args,**kwargs):
            if Path(path)==claude:
                raise OSError("Fixture interruption")
            return real_replace(path,*args,**kwargs)

        with patch.object(project.entry.home.files,"replace",side_effect=update):
            code, result = command(project,"chat-setup","--receipt",preview["receipt"],lang="ko")
        self.assertEqual((2,"partially-applied"),(code,result["outcome"]))
        self.assertIn("일부 설정",result["message"])
        self.assertEqual(["registered","not-applied"],[row["state"] for row in result["settings"]])
        self.assertEqual(before,claude.read_bytes())
        applied=codex.read_bytes()
        self.assertEqual("knowledge-chat-setup-stale",command(project,"chat-setup","--receipt",preview["receipt"])[1]["error"])
        fresh=finish(project)
        self.assertEqual(["already-registered","ready"],[row["state"] for row in fresh["settings"]])
        self.assertEqual("registered",finish(project,"--receipt",fresh["receipt"])["state"])
        self.assertEqual(applied,codex.read_bytes())
        self.assertEqual(["keep"],json.loads(claude.read_text())["mcpServers"]["reference"]["args"])

    def test_direct_browser_then_reregister_and_copy_exact_accepted_evidence(self):
        codex,claude=self.transfer()
        project=self.new
        accepted=accept(project,title="Payment settlement",body="# Result\n\nReconciliationMarker was approved.\n",revised=True)
        document=project.docs/"Decision.md"
        document.write_text("# Payment decision\n\nReconciliationMarker explains the change.\n\n"+marker(accepted,"answer.md"))
        preview=project.cli("select","--folder","docs")
        project.cli("select","--folder","docs","--receipt",preview["receipt"])
        before=codex.read_bytes(),claude.read_bytes()

        observed=[]
        def launch(url):
            client=Client(url)
            response=client.request("GET","/?q=ReconciliationMarker")
            observed.append((response[0],"Payment decision" in response[2]))
            self.assertEqual(200,client.request("POST","/stop")[0])
        with ThreadPoolExecutor(max_workers=1) as worker:
            tasks=[]
            def browser_service(*args,**kwargs):
                return serve(*args,**kwargs,launch=lambda url:tasks.append(worker.submit(launch,url)),lifetime=8)

            with patch("colvia.knowledge_portal.serve",side_effect=browser_service):
                code,out=command(project,"open",output_json=False)
            for task in tasks:
                task.result()
        self.assertEqual((0,[(200,True)]),(code,observed))
        self.assertIn("portal",out.lower())
        self.assertEqual(before,(codex.read_bytes(),claude.read_bytes()))

        # These explicit fixture edits model the user's choice to remove only
        # the stale entry after keeping the original files above.
        foreign=json.loads(configure(self.old.entry,self.old.root,"claude"))
        section=codex_section(foreign).encode()
        self.assertEqual(1,codex.read_bytes().count(section))
        codex.write_bytes(codex.read_bytes().replace(section,b"",1))
        claude_content=json.loads(claude.read_text())
        self.assertEqual(foreign,claude_content["mcpServers"].pop("colvia_knowledge"))
        claude.write_text(json.dumps(claude_content))
        fresh=finish(project)
        self.assertEqual("registered",finish(project,"--receipt",fresh["receipt"])["state"])
        config = tomllib.loads(codex.read_text())
        self.assertIn("reference",config["mcp_servers"])
        self.assertNotIn(str(self.old.home),codex.read_text()+claude.read_text())
        self.assertEqual(json.loads(configure(project.entry,project.root,"claude")),
                         json.loads(claude.read_text())["mcpServers"]["colvia_knowledge"])
        urls=[]
        portal=ChatPortal(project.entry,project.root,project.binding,launch=urls.append)
        self.addCleanup(portal.close)
        self.assertFalse(call(portal,{"name":TOOL_NAME,"arguments":{}}).get("isError"))
        client=Client(urls[0])
        _,_,body=client.request("GET","/api/search?"+urlencode({"q":"ReconciliationMarker"}))
        value=json.loads(body)
        doc=next(row for row in value["results"] if row["title"]=="Payment decision")
        verified=doc["work_links"][0]
        self.assertEqual("verified",verified["state"])
        _,_,source=client.request("GET","/api/source?"+urlencode({"id":verified["source"]}))
        source=json.loads(source)
        self.assertEqual(2,source["work"]["revision"])
        self.assertIn("ReconciliationMarker was approved",source["excerpt"])
        selection=client.post("preview",{"ids":[verified["source"]]})
        confirm=client.post("confirm",{"ticket":selection["ticket"]})
        self.assertEqual(2,confirm["items"][0]["revision"])
        self.assertEqual(accepted["submission"],confirm["items"][0]["submission"])
        self.assertIn("they pasted in this chat",PORTAL_INSTRUCTIONS)


class EncodingGuidanceTests(TestCase):
    def test_preserve_old_encoding_and_search_copies(self):
        fixture=catalog_cases.SetupCatalogTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        originals=[("Legacy16.md","utf-16","한글정책표본"),("Legacy949.md","cp949","조달정책표본")]
        for name,encoding,term in originals:
            (fixture.docs/name).write_bytes(f"# Old\n\n{term}에 관한 합성 근거입니다.\n".encode(encoding))
        for lang, phrase in (("en","UTF-8 copy"),("ko","UTF-8 사본")):
            code, preview=command(fixture,"select","--folder","docs",lang=lang)
            self.assertEqual(0,code)
            self.assertEqual(["knowledge-document-invalid-text"]*2,[row["reason"] for row in preview["exclude"]])
            self.assertIn(phrase,command(fixture,"select","--folder","docs",lang=lang,output_json=False)[1])
        fixture.cli("select","--folder","docs","--receipt",preview["receipt"])
        portal=ChatPortal(fixture.entry,fixture.root,fixture.binding,launch=(urls:=[]).append)
        self.addCleanup(portal.close)
        self.assertFalse(call(portal,{"name":TOOL_NAME,"arguments":{}}).get("isError"))
        client=Client(urls[0])
        with ui_scope(fixture.entry.home):
            set_ui_preference("en")
        for name,encoding,term in originals:
            params=urlencode({"q":term})
            code,view=command(fixture,"search",term)
            self.assertEqual(0,code)
            self.assertEqual([],view["results"])
            self.assertIn("document-invalid-text",view["incomplete"])
            status,_,page=client.request("GET","/?"+params)
            self.assertEqual(200,status)
            self.assertIn("UTF-8 copy",page)
            path=fixture.docs/name
            original=path.read_bytes()
            copy=path.with_name("UTF8-"+name)
            copy.write_text(original.decode(encoding),encoding="utf-8")
            self.assertEqual(original,path.read_bytes())
            result=fixture.cli("search",term)
            self.assertEqual(1,len(result["results"]))
            source=result["results"][0]["rows"][0]["sources"][0]["id"]
            self.assertIn(term,fixture.cli("source",source)["excerpt"])
