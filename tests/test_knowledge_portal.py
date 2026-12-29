"""Focused local knowledge projection, existing Work, and portal boundary checks."""
from contextlib import closing, redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

from colvia.codec import RecordError
from colvia.knowledge import Lookup, document_bytes, register
from colvia.knowledge_chat import ChatPortal, TOOL_NAME, call, configure, report_stage, serve_stdio
from colvia.knowledge_portal import Portal, page, serve, source_page
from colvia.storage.files import platform_files
import test_foundation_cli
import test_foundation_managed_entry


def setUpModule():
    from unittest import addModuleCleanup
    from unittest.mock import patch

    korean = patch("colvia.ui_language.ui_language", return_value="ko")
    korean.start()
    addModuleCleanup(korean.stop)


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_foundation_cli.CLITests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.home
        self.management = self.fixture.home / 'knowledge-management'
        self.management.mkdir(mode=0o700)
        self.doc = self.fixture.root / "decision.md"
        self.doc.write_text("# 민감 문서 v5\n\n## README\n\n문서 v5의 참조입니다.\n", encoding="utf-8")
        self.proof = self.fixture.root / "evidence.json"
        self.proof.write_text('{"status":"passed"}', encoding="utf-8")
        self.catalog = self.fixture.root / "catalog.json"
        self.data = {"version": 1, "documents": [
            {"id": "plan", "path": str(self.doc)}, {"id": "test", "path": str(self.proof)}
        ], "topics": [{"id": "copy", "title": "가명 사본", "terms": ["가명 사본"], "rows": [
            {"role": "current", "label": "현재 계획", "text": "", "version": True, "preview": True,
             "sources": [{"document": "plan", "label": "원문", "heading": "README"}]},
            {"role": "basis", "label": "시험", "text": "", "sources": [{"document": "test", "label": "원본"}],
             "claim": {"document": "test", "sha256": sha256(self.proof.read_bytes()).hexdigest(),
                       "field": "status", "expected": "passed", "text": "합성 표본 통과"}},
        ]}]}
        self.write_catalog()

    def write_catalog(self):
        self.catalog.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf8")

    def search(self, query):
        return self.fixture.call("knowledge", "search", query, "--catalog", str(self.catalog))

    def test_existing_work_accept_and_exact_body(self):
        plan = self.fixture.plan("report")
        self.fixture.call("ordinary", "approve", "report", "--receipt", plan["receipt"], "--statement", "Proceed")
        self.fixture.call("ordinary", "start", "report")
        (self.fixture.root / "report.md").write_bytes(b"Accepted contents\n")
        self.fixture.call("ordinary", "submit", "report", "--summary", "Ready",
                          "--passed", "원본 보존::확인", "--passed", "집계 대조::확인")
        self.data["topics"][0]["work"] = {"id": "report", "path": "report.md"}
        self.write_catalog()
        self.assertEqual("unverified", self.search("가명 사본")["results"][0]["work"]["state"])
        review = self.fixture.call("ordinary", "review", "report")
        self.fixture.call("ordinary", "accept", "report", "--receipt", review["receipt"], "--statement", "Accept")
        accepted = self.fixture.call("ordinary", "accepted", "report")
        self.assertEqual("unverified", self.search("가명 사본")["results"][0]["work"]["state"])
        self.data["topics"][0]["work"]["decision"] = accepted["decision"]
        self.write_catalog()
        (self.fixture.root / "report.md").write_bytes(b"Later contents\n")
        work = self.search("가명 사본")["results"][0]["work"]
        self.assertEqual(("verified", "report", 1), (work["state"], work["id"], work["revision"]))
        source = self.fixture.call("knowledge", "source", work["source"]["id"], "--catalog", str(self.catalog))
        self.assertEqual("Accepted contents\n", source["excerpt"])
        self.assertEqual(work["submission"], source["work"]["submission"])
        self.data["topics"][0]["work"]["revision"] = 2
        self.write_catalog()
        work = self.search("가명 사본")["results"][0]["work"]
        self.assertEqual(("conflict", 2, 1), (work["state"], work["revision"], work["local_revision"]))
        self.assertNotIn("source", work)

    def test_registry_add_edit_replace_and_proof_scope(self):
        files = platform_files()
        (self.management / "management.lock").touch(mode=0o600)
        project = test_foundation_cli.P
        instance = test_foundation_cli.I
        register(self.management, project, instance, self.catalog, files)
        lookup = Lookup(project=project, instance=instance, authority=None, workspace=None, home=self.management)
        initial = lookup.snapshot().lookup("가명 사본")
        self.assertIn("합성 표본 통과", initial["results"][0]["rows"][1]["text"])
        self.doc.write_text("# 민감 문서 v6\n\n## README\n\n새 출처\n", encoding="utf-8")
        self.proof.write_text('{"status":"failed"}', encoding="utf-8")
        updated = lookup.snapshot().lookup("가명 사본")
        row = updated["results"][0]["rows"][0]
        self.assertEqual("현재 계획 v6", row["label"])
        self.assertEqual("edited", row["sources"][0]["status"])
        self.assertNotIn("합성 표본 통과", updated["results"][0]["rows"][1]["text"])
        self.assertIn("시험 결과 미확인", updated["results"][0]["rows"][1]["text"])
        replacement = self.root / "replacement.md"
        replacement.write_text("# Other v9", encoding="utf-8")
        os.replace(replacement, self.doc)
        self.assertEqual([],lookup.snapshot().lookup("가명 사본")["results"])
        old_source = initial["results"][0]["rows"][0]["sources"][0]["id"]
        self.assertEqual("knowledge-document-replaced",lookup.snapshot().open(old_source)["status"])
        other = self.fixture.root / "unindexed.md"
        other.write_text("# 보고서\n고유표식 계획", encoding="utf-8")
        self.assertEqual([], lookup.snapshot().lookup("고유표식")["results"])
        self.data["documents"].append(dict(id="extra", path=str(other)))
        self.write_catalog()
        register(self.management, project, instance, self.catalog, files)
        self.assertEqual("extra", lookup.snapshot().lookup("고유표식")["results"][0]["id"])
        with self.assertRaisesRegex(RecordError, "knowledge-binding-changed"):
            Lookup(project=project, instance=project, authority=None, workspace=None, home=self.management).snapshot()
        with self.assertRaisesRegex(RecordError, "knowledge-source-not-found"):
            lookup.snapshot().open("../decision.md")

    @unittest.skipUnless(os.name == "posix", "native POSIX link checks")
    def test_link_and_large_file_refused(self):
        alias = self.root / "alias.md"
        alias.symlink_to(self.doc)
        with self.assertRaises(OSError):
            document_bytes(alias, 1024)
        alias.unlink()
        os.link(self.doc, alias)
        with self.assertRaisesRegex(RecordError, "knowledge-document-unsafe"):
            document_bytes(alias, 1024)
        alias.unlink()
        with self.assertRaisesRegex(RecordError, "knowledge-document-too-large"):
            document_bytes(self.doc, 1)
        ancestor = self.root / "aliased"
        ancestor.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            document_bytes(ancestor / self.doc.name, 1024)

    def test_http_results_match_real_cli_and_authentication(self):
        lookup = Lookup(project=test_foundation_cli.P, instance=test_foundation_cli.I, authority=None,
                        workspace=None, source_catalog=self.catalog)
        with Portal(lookup.snapshot, "<script>project</script>") as portal:
            worker = threading.Thread(target=portal.run, daemon=True)
            worker.start()
            self.addCleanup(worker.join, 3)
            self.addCleanup(portal.finish, "test")
            def send(path, method="GET", **headers):
                conn = HTTPConnection("127.0.0.1", portal.server_port, timeout=3)
                try:
                    conn.request(method, path, headers=headers)
                    result = conn.getresponse()
                    return result.status, dict(result.headers), result.read()
                finally:
                    conn.close()
            self.assertEqual(403, send("/")[0])
            self.assertEqual(403, send("/", Host=f"localhost:{portal.server_port}")[0])
            start = "/start/" + portal.token
            status, headers, _ = send(start)
            self.assertEqual(303, status)
            self.assertEqual("no-referrer", headers["Referrer-Policy"])
            cookie = headers["Set-Cookie"].split(";")[0]
            self.assertEqual(403, send(start)[0])
            query = urlencode({"q": "가명 사본"})
            response = send("/api/search?" + query, Cookie=cookie)
            self.assertEqual(self.search("가명 사본"), json.loads(response[2]))
            html = send("/?" + query, Cookie=cookie)[2].decode()
            self.assertIn("&lt;script&gt;project&lt;/script&gt;", html)
            self.assertEqual(405, send("/stop", Cookie=cookie)[0])
            self.assertEqual(403, send("/stop", "POST", Cookie=cookie, Origin="null")[0])
            self.assertEqual(403, send("/stop", "POST", Cookie=cookie, Origin="http://127.0.0.1:1")[0])
            self.assertEqual(403, send("/stop", "POST", Cookie=cookie)[0])
            slow = socket.create_connection(("127.0.0.1", portal.server_port), timeout=2)
            self.addCleanup(slow.close)
            slow.sendall(b"GET / HTTP/1.1\r\n")
            self.assertEqual(200, send("/stop", "POST", Cookie=cookie, Origin=portal.origin)[0])
            worker.join(2)
            self.assertFalse(worker.is_alive())
            port = portal.server_port
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1)

    def test_authenticated_lookup_can_finish_after_input_deadline(self):
        lookup = Lookup(project=test_foundation_cli.P, instance=test_foundation_cli.I, authority=None,
                        workspace=None, source_catalog=self.catalog)
        entered = threading.Event()
        release = threading.Event()

        def snapshot():
            entered.set()
            if not release.wait(2):
                raise RuntimeError("test did not release snapshot")
            return lookup.snapshot()

        with (patch("colvia.knowledge_portal._REQUEST_INPUT_SECONDS", .4),
              patch("colvia.knowledge_portal._QUERY_RESPONSE_SECONDS", 2),
              Portal(snapshot, "test") as portal):
            worker = threading.Thread(target=portal.run, daemon=True)
            worker.start()
            self.addCleanup(worker.join, 3)
            self.addCleanup(portal.finish, "test")
            self.addCleanup(release.set)

            def request(client, path, **headers):
                client.request("GET", path, headers=headers)
                return client.getresponse()

            with closing(HTTPConnection("127.0.0.1", portal.server_port, timeout=3)) as client:
                denied = request(client, "/api/search")
                self.assertEqual(403, denied.status)
                denied.read()
                bootstrap = request(client, "/start/" + portal.token)
                self.assertEqual(303, bootstrap.status)
                cookie = bootstrap.getheader("Set-Cookie").split(";")[0]
                bootstrap.read()
                denied = request(client, "/api/search", Cookie=cookie, **{"Sec-Fetch-Site": "cross-site"})
                self.assertEqual(403, denied.status)
                denied.read()
                self.assertFalse(entered.is_set())
                client.request("GET", "/api/search", headers={"Cookie": cookie})
                self.assertTrue(entered.wait(2))
                with socket.create_connection(("127.0.0.1", portal.server_port), timeout=1.5) as incomplete:
                    incomplete.sendall(b"GET / HTTP/1.1\r\n")
                    self.assertEqual(b"", incomplete.recv(1))
                release.set()
                response = client.getresponse()
                self.assertEqual(200, response.status)
                self.assertEqual(self.search(""), json.loads(response.read()))

    def test_local_portal_binds_without_reverse_lookup(self):
        from colvia.knowledge_portal import Portal
        with patch('socket.getfqdn', side_effect=AssertionError('unneeded reverse lookup')):
            with Portal(None, 'sample') as portal:
                host, port = portal.socket.getsockname()
                self.assertEqual('127.0.0.1', host)
                self.assertEqual((host, port), (portal.server_name, portal.server_port))
                self.assertEqual(f'http://127.0.0.1:{port}', portal.origin)

    def test_managed_link_open_and_search_parser_paths(self):
        from colvia.cli import main
        from colvia.storage.authority import Authority
        (self.management / "management.lock").touch(mode=0o600)
        authority = Authority(self.fixture.authority, project=test_foundation_cli.P)
        workspace = SimpleNamespace(root=self.fixture.root, workspace=test_foundation_cli.W)
        entry = SimpleNamespace(home=SimpleNamespace(root=self.management, files=platform_files()))

        def connected(path, *, readonly, allow_registration=True, _portal_read=False, observe_git=False):
            self.assertEqual(self.fixture.root, path)
            self.assertTrue(readonly)
            return authority, authority.store(readonly=True), workspace
        def invoke(*args):
            with redirect_stdout(StringIO()) as output:
                status = main(["--root", str(self.fixture.root), "--json", "knowledge", *args], entry=entry)
            return status, [json.loads(line) for line in output.getvalue().splitlines()]
        entry.workspace = connected
        self.assertEqual(0, invoke("link", str(self.catalog))[0])
        status, output = invoke("search", "가명 사본")
        self.assertEqual(0, status)
        self.assertEqual("현재 계획 v5", output[0]["results"][0]["rows"][0]["label"])

        def sample(get_snapshot, name, *, notify, scope_manager, ui_home):
            self.assertIs(entry.home, ui_home)
            self.assertEqual(output[0], get_snapshot().lookup("가명 사본"))
            notify("http://127.0.0.1:1234")
            return "requested"
        with patch("colvia.knowledge_portal.serve", side_effect=sample):
            status, rows = invoke("open")
            self.assertEqual(0, status)
            self.assertEqual(["knowledge-portal-open", "knowledge-portal-closed"], [row["kind"] for row in rows])

        def unavailable(url):
            raise OSError("no launcher")
        with self.assertRaisesRegex(RecordError, "knowledge-default-browser-unavailable"):
            serve(None, "test", launch=unavailable)

    def test_inline_context_and_relation_vs_keyword(self):
        self.data["topics"][0]["related"] = [{"document": "plan", "label": "명시적 참고", "line": 3}]
        note = self.root / "note.md"
        note.write_text("# Other\n가명 사본 mentioned\n", encoding="utf8")
        self.data["documents"].append(dict(id="other", path=str(note)))
        self.write_catalog()
        result = self.search("가명 사본")
        self.assertEqual(["linked", "keyword"], [item["match"] for item in result["results"]])
        relation = result["results"][0]["related"][0]
        opened = self.fixture.call("knowledge", "source", relation["id"], "--catalog", str(self.catalog))
        self.assertIn("민감 문서 v5", opened["context"]["before"])
        self.assertIn("문서 v5의 참조", opened["context"]["after"])
        html = source_page(opened, "가명 사본")
        self.assertIn("<mark>## README</mark>", html)
        self.assertIn("문서 v5의 참조", html)
        self.assertIn("<details>", page(result, "test"))
        self.assertIn("검색어와 관련된 자료입니다. 채택 여부는 원문에서 확인하세요.", page(result, "test"))

    def test_idle_and_hard_cap(self):
        for idle, lifetime, expected in ((.03, 2, "idle"), (2, .03, "lifetime")):
            with Portal(None, "test", idle=idle, lifetime=lifetime) as portal:
                port = portal.server_port
                self.assertEqual(expected, portal.run())
            with self.assertRaises(OSError):
                socket.create_connection(("127.0.0.1", port), timeout=1)


class KnowledgeChatTests(unittest.TestCase):
    def setUp(self):
        # Existing manager, real read-only Authority and registered workspace.
        # Only the dedicated installed runtime's identity is a test fixture.
        self.fixture = test_foundation_managed_entry.ManagedEntryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.entry = self.fixture.entry
        self.root = self.fixture.root
        self.binding = self.fixture.locator.project, self.fixture.locator.instance, self.fixture.locator.workspace
        self.urls = []
        self.chat = ChatPortal(self.entry, self.root, self.binding, launch=self.urls.append)
        self.addCleanup(self.chat.close)

    def http(self, origin, path, method="GET", headers=None):
        address = urlsplit(origin)
        client = HTTPConnection(address.hostname, address.port, timeout=2)
        try:
            client.request(method, path, headers=headers or {})
            reply = client.getresponse()
            return reply.status, dict(reply.getheaders()), reply.read()
        finally:
            client.close()

    def enter_portal(self):
        result = call(self.chat, {"name": TOOL_NAME, "arguments": {}})
        self.assertEqual("browser-launch-requested", result["structuredContent"]["status"])
        url = urlsplit(self.urls[-1])
        origin = f"http://{url.netloc}"
        status, headers, _ = self.http(origin, url.path)
        self.assertEqual(303, status)
        return origin, headers["Set-Cookie"].split(";", 1)[0]

    def assert_closed(self, url):
        address = urlsplit(url)
        with self.assertRaises(OSError):
            socket.create_connection((address.hostname, address.port), timeout=1)

    def test_folder_hints_require_scope_and_never_open_or_echo_invalid_arguments(self):
        from unittest.mock import Mock
        from colvia.knowledge_chat import TOOL

        schema = TOOL['inputSchema']
        self.assertEqual({'folders':['view']}, schema['dependentRequired'])
        self.assertIn('view=scope', schema['properties']['folders']['description'])
        portal = Mock()
        for language, detail in (('ko','폴더 이름'), ('en','folder names')):
            with patch('colvia.ui_language.ui_language', return_value=language):
                for args in ({'folders':['private-fixture']}, {'folders':[]},
                             {'view':'search','folders':['private-fixture']},
                             {'view':'scope','folders':None}, {'view':'scope','folders':'docs'}):
                    result = call(portal,{'name':TOOL_NAME,'arguments':args})
                    self.assertTrue(result['isError'])
                    message = result['content'][0]['text']
                    self.assertIn('view=scope',message)
                    self.assertIn(detail,message)
                    self.assertNotIn('private-fixture',message)
        portal.open.assert_not_called()
        for language, detail in (('ko', '브라우저'), ('en', 'browser')):
            with patch('colvia.ui_language.ui_language', return_value=language):
                invalid = call(self.chat, {'name':TOOL_NAME,
                                          'arguments':{'view':'scope','folders':['docs/private-fixture']}})
                self.assertTrue(invalid['isError'])
                message = invalid['content'][0]['text']
                self.assertIn(detail,message)
                self.assertIn('view=scope',message)
                self.assertNotIn('private-fixture',message)
                self.assertFalse(self.urls)
        portal.open.return_value = {'status':'browser-launch-requested','message':'opened'}
        for args, options in (({},{}), ({'view':'scope'},{'hints':[]}),
                              ({'view':'scope','folders':[]},{'hints':[]}),
                              ({'view':'scope','folders':['docs']},{'hints':['docs']})):
            portal.open.reset_mock()
            result = call(portal,{'name':TOOL_NAME,'arguments':args})
            self.assertFalse(result.get('isError'))
            portal.open.assert_called_once_with(**options)

    def test_config_prints_one_scoped_registration_and_no_cwd(self):
        import tomllib
        launcher = self.fixture.home.root / "bin" / "colvia"
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(launcher, {})):
            spec = tomllib.loads(configure(self.entry, self.root))["mcp_servers"]["colvia_knowledge"]
        self.assertEqual(str(launcher), spec["command"])
        self.assertEqual([TOOL_NAME], spec["enabled_tools"])
        self.assertEqual(["--management-root", str(self.fixture.home.root), "knowledge", "mcp",
                          ":".join(self.binding)], spec["args"])
        self.assertEqual({"command", "args", "enabled_tools"}, spec.keys())
        with self.assertRaises(OSError):
            configure(self.entry, self.fixture.base)

    def test_same_browser_projection_and_explicit_close(self):
        source = self.fixture.base / "Plan.md"
        source.write_text("# Synthetic Plan v5\n\n## Position\n\nAdd the example after verification.\n", encoding="utf-8")
        catalog = self.fixture.base / "catalog.json"
        catalog.write_text(json.dumps(dict(version=1, documents=[dict(id="plan", path=str(source))],
            topics=[dict(id="copy", title="가명 사본", terms=["가명 사본"], rows=[
                dict(role="current", label="Plan", text="", version=True, preview=True,
                     sources=[dict(document="plan", label="Original", heading="Position")])])])), encoding="utf-8")
        register(self.fixture.home.root, *self.binding[:2], catalog, self.fixture.home.files)
        origin, cookie = self.enter_portal()
        credentials = {"Cookie": cookie}
        query = urlencode({"q": "가명 사본"})
        status, _, body = self.http(origin, "/api/search?" + query, headers=credentials)
        self.assertEqual(200, status)
        result = json.loads(body)["results"][0]["rows"][0]
        self.assertEqual("Plan v5", result["label"])
        status, _, body = self.http(origin, "/api/source?" + urlencode({"id": result["sources"][0]["id"]}),
                                    headers=credentials)
        self.assertEqual(200, status)
        self.assertIn("Add the example after verification.", json.loads(body)["excerpt"])
        reply = call(self.chat, {"name": TOOL_NAME, "_meta": {"client": "fixture"}})
        self.assertEqual("already-active", reply["structuredContent"]["status"])
        self.assertEqual(1, len(self.urls))
        status, _, closing_page = self.http(origin, "/stop", "POST", dict(credentials, Origin=origin))
        self.assertEqual(200, status)
        self.assertNotIn(b'/style.css', closing_page)
        self.assertNotIn(b'/reader.js', closing_page)
        self.chat.worker.join(2)
        self.assert_closed(origin)

    def test_refuses_another_binding_missing_project_and_copied_locator(self):
        absent = self.fixture.base / "absent"
        copied = self.fixture.base / "copied"
        absent.mkdir()
        copied.mkdir()
        (copied / ".colvia-link.json").write_bytes((self.root / ".colvia-link.json").read_bytes())
        for path, binding in ((self.root, self.binding[:-1] + ("other",)),
                              (absent, self.binding), (copied, self.binding)):
            with self.subTest(root=path):
                chat = ChatPortal(self.entry, path, binding, launch=self.urls.append)
                out = call(chat, {"name": TOOL_NAME})
                self.assertTrue(out["isError"])
                self.assertIsNone(chat.portal)
        self.assertEqual([], self.urls)

    def test_refuses_another_registered_project_with_copied_configuration(self):
        from uuid import uuid4
        from colvia.binding import Locator, ProjectBinding, WorkspaceRegistration, Topology
        from colvia.codec import canonical_bytes
        from colvia.connection import Connections
        from colvia.platforms.posix import location
        from colvia.storage.authority import Authority

        root = self.fixture.base / "different connected project"
        root.mkdir()
        project, instance, workspace = (str(uuid4()) for _ in range(3))
        authority = Authority.create(self.fixture.home.root / "authorities" / project,
                                     project=project, instance=instance, generation="first")
        locator = Locator(project, instance, 1, "b" * 64, workspace)
        (root / ".colvia-link.json").write_bytes(canonical_bytes(locator.payload()))
        topology = Topology("plain", location(root))
        store = authority.store()
        try:
            Connections(store).connect(operation="connect",
                binding=ProjectBinding(locator, "plain", topology.root), observed=topology,
                workspace=WorkspaceRegistration(workspace, topology.root, None),
                verify_topology=lambda: Topology("plain", location(root)))
        finally:
            store.close()
        other, store, _ = self.entry.workspace(root, readonly=True, allow_registration=False)
        store.close()
        self.assertEqual(project, other.project)
        chat = ChatPortal(self.entry, root, self.binding, launch=self.urls.append)
        self.assertTrue(call(chat, {"name": TOOL_NAME})["isError"])
        self.assertIsNone(chat.portal)
        self.assertEqual([], self.urls)

    def test_oversize_frame_closes_listener(self):
        from colvia.knowledge_chat import FRAME_LIMIT
        origin, _ = self.enter_portal()
        target = StringIO()
        serve_stdio(self.chat, BytesIO(b" " * (FRAME_LIMIT + 1) + b"\n"), target)
        self.assertEqual("", target.getvalue())
        self.assert_closed(origin)

    def test_detached_or_changed_connection_stops_existing_listener(self):
        origin, cookie = self.enter_portal()
        locator = self.root / ".colvia-link.json"
        locator.rename(self.root / ".colvia-link.moved")
        self.assertEqual(409, self.http(origin, "/api/search", headers={"Cookie": cookie})[0])
        self.chat.worker.join(2)
        self.assert_closed(origin)
        self.assertTrue(call(self.chat, {"name": TOOL_NAME})["isError"])

    def test_one_action_protocol_rejects_inputs_and_stops_on_eof(self):
        def request(id_, method, params=None):
            return dict(jsonrpc="2.0", id=id_, method=method, params=params)
        frames = [
            request(1, "tools/call", {"name": TOOL_NAME}),
            request(2, "initialize", {"protocolVersion": "2025-06-18"}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            request(3, "tools/list"),
            request(4, "tools/call", {"name": TOOL_NAME, "arguments": {"project": "another"}}),
            request(5, "tools/call", {"name": "shell", "arguments": {}}),
            request(6, "tools/call", {"name": TOOL_NAME, "arguments": [], "_meta": {"client": "fixture"}}),
            request(7, "tools/call", {"name": TOOL_NAME, "_meta": {"client": "fixture"}}),
        ]
        source = BytesIO(b"".join(json.dumps(frame).encode() + b"\n" for frame in frames))
        target = StringIO()
        serve_stdio(self.chat, source, target)
        results = {row["id"]: row for row in map(json.loads, target.getvalue().splitlines())}
        self.assertEqual(-32002, results[1]["error"]["code"])
        self.assertEqual("2025-06-18", results[2]["result"]["protocolVersion"])
        instructions = results[2]["result"]["instructions"]
        self.assertIn(TOOL_NAME + " with no arguments", instructions)
        self.assertIn("first action and skip the general Colvia CLI guide", instructions)
        self.assertIn("host approvals", instructions)
        tools = results[3]["result"]["tools"]
        self.assertEqual([TOOL_NAME], [tool["name"] for tool in tools])
        self.assertIn("as the first action", tools[0]["description"])
        self.assertIn("이 프로젝트 지식 검색 포털 띄워줘", tools[0]["description"])
        schema = tools[0]["inputSchema"]
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(["scope"], schema["properties"]["view"]["enum"])
        self.assertEqual({"view","folders"},set(schema["properties"]))
        for id_ in (4, 5, 6):
            self.assertTrue(results[id_]["result"]["isError"])
        self.assertEqual("browser-launch-requested", results[7]["result"]["structuredContent"]["status"])
        self.assertEqual(1, len(self.urls))
        self.assertNotIn(self.urls[0].split("/")[-1], target.getvalue())
        self.assertNotIn(str(self.root), target.getvalue())
        self.assert_closed(self.urls[0])

    def test_browser_and_binding_diagnostics_are_local_status_codes(self):
        def failed(url):
            self.urls.append(url)
            raise OSError(url)
        self.chat.launch = failed
        self.chat.report = report_stage
        with redirect_stderr(StringIO()) as log:
            reply = call(self.chat, {"name": TOOL_NAME})
            wrong = ChatPortal(self.entry, self.root, self.binding[:-1]+("other",), report=report_stage)
            wrong_reply = call(wrong, {"name": TOOL_NAME})
        self.assertTrue(reply["isError"])
        self.assertTrue(wrong_reply["isError"])
        self.assertEqual(["colvia-knowledge-chat: browser-handoff-failed",
                          "colvia-knowledge-chat: connection-binding-mismatch"], log.getvalue().splitlines())
        self.assertNotIn(str(self.root), log.getvalue())
        self.assertNotIn(self.urls[0], json.dumps(reply) + log.getvalue())
        self.assert_closed(self.urls[0])


if __name__ == "__main__":
    unittest.main()
