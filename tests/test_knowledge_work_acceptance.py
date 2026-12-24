"""The portal reads exact ordinary and protected acceptances, never checkout bytes."""
from contextlib import closing, redirect_stdout
from hashlib import sha256
from http.client import HTTPConnection
from io import StringIO
import json
import unittest
from unittest.mock import patch
from threading import Thread
from urllib.parse import urlencode

from colvia import work_dependencies
from colvia.cli import main, read_locator
from colvia.knowledge import Lookup, accepted_locator, visible
from colvia.knowledge_portal import Portal, page
from colvia.project_status import project_status
from colvia.workspace import LocalWorkspace
import test_scoped_git_text_auto as git_fixture
import test_knowledge_portal as portal_fixture


def setUpModule():
    from unittest import addModuleCleanup
    from unittest.mock import patch

    korean = patch("colvia.ui_language.ui_language", return_value="ko")
    korean.start()
    addModuleCleanup(korean.stop)


class PortalWorkAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.sample = git_fixture.TextAutoCases()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)
        self.addCleanup(self.sample.tearDown)
        self.sample.add_eol_fixture()
        self.catalog = self.sample.home / "catalog.json"
        self.project_plan = self.sample.root / "Plan.md"
        self.project_plan.write_text("# 가명 사본\n\n## README 배치\n\n검증 뒤 반영\n", encoding="utf-8")
        self.external = self.sample.home / "architecture-excerpt.md"
        self.external.write_text("# Architecture v0.5.0\n\n## 74쪽\n\n합성 외부 근거\n", encoding="utf-8")
        self.external_review = self.sample.root / "Review.md"
        self.external_review.write_text("# 검토\n\n## 재개 조건\n\n수락 뒤 공개 예제 검증\n", encoding="utf-8")

    def test_crlf_is_a_line_break_in_verified_content(self):
        self.sample.accept(self.sample.submitted())
        self.write_catalog()
        with closing(self.sample.authority.store(readonly=True)) as store:
            lookup = self.lookup(store).snapshot()
            row = next(item for item in lookup.lookup('')['results'] if item['id'] == self.sample.work_name)
            source = lookup.open(row['rows'][0]['sources'][0]['id'], document=True)
        expected = git_fixture.REVIEWED_CRLF
        self.assertEqual(sha256(expected).hexdigest(), source['sha256'])
        self.assertEqual(expected.decode().replace('\r\n', '\n'), source['excerpt'])
        self.assertEqual(r'enable\u000dsafe', visible('enable\rsafe'))
        self.assertEqual(r'keep\u202etext', visible('keep\u202etext'))

    def write_catalog(self, *topics):
        self.catalog.write_text(json.dumps({"version":1,"documents": [
            {"id": "plan", "path": str(self.project_plan)},
            {"id": "architecture", "path": str(self.external)},
            {"id": "review", "path": str(self.external_review)},
        ], "topics":topics}, ensure_ascii=False), encoding="utf-8")

    def run_cli(self, *args):
        base = self.sample.scoped_args("view")[:-3]
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(0, main([*base, "knowledge", *args, "--catalog", str(self.catalog)]), out.getvalue())
        return json.loads(out.getvalue())

    def lookup(self, store):
        sample = self.sample
        workspace = LocalWorkspace(store, sample.root, sample.workspace, git=sample.git,
                                  locator_reader=lambda: read_locator(sample.root, sample.git))
        return Lookup(project=store.project, instance=store.instance, authority=sample.authority,
                      workspace=workspace, source_catalog=self.catalog)

    def assert_browser_parity(self, expected, source_id, source):
        with closing(self.sample.authority.store(readonly=True)) as store:
            lookup = self.lookup(store)
            with Portal(lookup.snapshot, self.sample.root.name) as portal:
                worker = Thread(target=portal.run)
                worker.start()
                try:
                    def fetch(path, *, method="GET", headers=None):
                        with closing(HTTPConnection("127.0.0.1", portal.server_port, timeout=4)) as client:
                            client.request(method, path, headers=headers or {})
                            reply = client.getresponse()
                            return reply.status, dict(reply.getheaders()), reply.read()

                    status, headers, _ = fetch("/start/" + portal.token)
                    self.assertEqual(303, status)
                    auth = {"Cookie": headers["Set-Cookie"].split(";", 1)[0]}
                    status, _, response = fetch("/api/search", headers=auth)
                    self.assertEqual((200, expected), (status, json.loads(response)))
                    status, _, response = fetch("/api/source?" + urlencode({"id": source_id}), headers=auth)
                    self.assertEqual((200, source), (status, json.loads(response)))
                    status, _, _ = fetch("/stop", method="POST", headers=dict(auth, Origin=portal.origin))
                    self.assertEqual(200, status)
                finally:
                    portal.finish("test-closed")
                    worker.join(4)
                    self.assertFalse(worker.is_alive())

    def test_protected_followup_waits_and_reopens_the_same_acceptance(self):
        sample = self.sample
        first = sample.work_name
        followup = "protected-follow-up"
        check = str(sample.git.executable)
        base = sample.scoped_args("view")[:-3]
        sample.checker.write_bytes(git_fixture.CHECKER_LF)
        sample.target.write_bytes(git_fixture.ORIGINAL_CRLF)
        target = sample.root / "followup.ts"
        target.write_bytes(b"export const followup = false;\n")
        sample.command("add", "followup.ts")
        sample.command("commit", "-qm", "Synthetic follow-up target", "--", "followup.ts")
        sample.index = (sample.root / ".git/index").read_bytes()

        def cli(*args):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(0, main([*base, *args]), out.getvalue())
            return json.loads(out.getvalue())

        def row():
            return next(item for item in cli("project", "status")["items"] if item["work"] == followup)

        def latest_relation():
            return cli("dependency", "show", followup)["items"][0]["result"]

        self.write_catalog()
        review = sample.submitted()
        plan = cli("scoped-git", "plan", followup, "--synthetic-opt-in", "--target", "followup.ts",
                   "--title", "Approved protected follow-up", "--input", "check.ts", "--arg", "check.ts",
                   "--mxc", check, "--agent", check, "--checker", check)
        cli("scoped-git", "approve", followup, "--receipt", plan["receipt"], "--statement", "Approve B only")
        relation = cli("dependency", "preview", followup, "--add", first)
        cli("dependency", "apply", followup, "--add", first, "--basis", relation["basis"],
            "--request", "Wait for accepted A before B", "--recorder", "agent")
        self.assertEqual(("waiting", "선행 Work 결과 수락을 기다리기"),
                         (latest_relation()["status"], row()["next_action"]))
        self.assertEqual([], self.run_cli("search")["results"])

        cli("scoped-git", "revise", first, "--receipt", review["revise_receipt"],
            "--statement", "Return A for a new reviewed change")
        event, *_ = cli("ordinary", "history", first)["items"]
        self.assertEqual(("request-changes", 1, review["submission"]),
                         (event["kind"], event["revision"], event["submission"]))
        self.assertEqual(("waiting", "선행 Work 결과 수락을 기다리기"),
                         (latest_relation()["status"], row()["next_action"]))

        updated = b"export const answer = 44;\r\n"

        def revise(directory, _plan):
            (directory / "editing" / "value.ts").write_bytes(updated)
            return {"protected": True, "closed": True, "child": "closed", "probe_sha256": "a" * 64}

        def seal(directory, _scratch, _plan, inputs):
            self.assertEqual(inputs["value.ts"], (directory / "value.ts").read_bytes())
            return {"exit": 0, "stdout": "synthetic sealed check", "stderr": ""}

        with patch.object(sample.runner, "start", revise), patch.object(sample.runner, "check", seal):
            cli("scoped-git", "start", first)
            revision = cli("scoped-git", "submit", first)
        self.assertNotEqual(review["submission"], revision["submission"])
        self.assertEqual("waiting", latest_relation()["status"])
        accepted = sample.accept(revision)

        selected = cli("ordinary", "accepted", first, "--revision", "2", "--submission", revision["submission"])
        found, = self.run_cli("search")["results"]
        result = latest_relation()
        self.assertEqual("accepted", result["status"])
        self.assertEqual("승인한 범위에서 시작하기", row()["next_action"])
        for item in (found["work"], result, selected):
            self.assertEqual((2, revision["submission"], accepted["acceptance"]),
                             (item["revision"], item["submission"], item["decision"]))
        exact = cli("scoped-git", "view", first, "--revision", "2")
        self.assertEqual(selected["submission"], exact["submission"])
        source = self.run_cli("source", found["work"]["source"]["id"])
        self.assertEqual(sha256(updated).hexdigest(), source["sha256"])
        self.assert_browser_parity(self.run_cli("search"), found["work"]["source"]["id"], source)

        def resume(directory, _plan):
            (directory / "editing" / "followup.ts").write_bytes(b"export const followup = true;\n")
            return {"protected": True, "closed": True, "child": "closed", "probe_sha256": "b" * 64}

        with patch.object(sample.runner, "start", resume), patch.object(sample.runner, "check", return_value={
                "exit": 0, "stdout": "synthetic sealed follow-up", "stderr": ""}):
            cli("scoped-git", "start", followup)
            outcome = cli("scoped-git", "submit", followup)
        self.assertEqual("submission", outcome["state"])
        self.assertEqual(b"export const followup = false;\n", target.read_bytes())
        sample.original_and_index()

    def test_accepted_list_source_parity_conflict_and_followup(self):
        sample = self.sample
        protected = sample.work_name
        review = sample.submitted()
        self.write_catalog()
        self.assertEqual([], self.run_cli("search")["results"])
        with closing(sample.authority.store()) as store:
            successor = "demo-follow-up"
            service = sample.work(store)
            service.plan(operation="follow-up-plan", work=successor, title="공개 예제 검증",
                         goal="선행 수락판 확인 뒤 예제 검증", scope=["example.md"], checks=["기준판 확인"])
            basis = work_dependencies.preview(store, successor, None, protected)["basis"]
            work_dependencies.apply(store, successor, None, protected, basis=basis,
                                    request="선행 수락판 확인 뒤 예제 검증", recorder="agent", operation="follow-up-link")
            waiting = work_dependencies.show(store, successor)["items"][0]["result"]
            self.assertEqual("waiting", waiting["status"])
        accepted = sample.accept(review)
        sample.target.write_bytes(b"Different current file\n")
        listing = self.run_cli("search")
        listed, = listing["results"]
        self.assertEqual("accepted-work", listed["match"])
        row = listed["work"]
        self.assertEqual((protected, 1, review["submission"], accepted["acceptance"]),
                         (row["id"], row["revision"], row["submission"], row["decision"]))
        source = self.run_cli("source", row["source"]["id"])
        self.assertEqual(visible(git_fixture.REVIEWED_CRLF.decode()), source["excerpt"])
        self.assertEqual(sha256(git_fixture.REVIEWED_CRLF).hexdigest(), source["sha256"])
        self.assertNotEqual(sha256(sample.target.read_bytes()).hexdigest(), source["sha256"])
        for denied in ("report.md", "names.json", "restored.md"):
            unknown_source = self.run_cli("source", accepted_locator(row, denied))
            self.assertEqual("unverified", unknown_source["status"])
            self.assertNotIn("excerpt", unknown_source)
        forged = self.run_cli("source", accepted_locator(dict(row, decision="a"*64), "value.ts"))
        self.assertEqual("unverified", forged["status"])
        self.assertNotIn("excerpt", forged)
        self.assert_browser_parity(listing, row["source"]["id"], source)
        self.assertIn("Work 수락 이력", page(listing, sample.root.name))
        topic = {"id":"copy","title":"가명 사본","terms":["가명 사본"],"rows":[
            {"role":"current","label":"계획","text":"","sources":[
                {"document":"plan","label":"Plan","heading":"README 배치"}]},
            {"role":"basis","label":"외부 발췌","text":"","sources":[
                {"document":"architecture","label":"Architecture 74쪽","heading":"74쪽"}]},
            {"role":"next","label":"다음 행동","text":"공개 예제 검증 계획을 확인한다.","sources":[
                {"document":"review","label":"Review","heading":"재개 조건"}]},
        ], "work":{"id":protected,"path":"value.ts","revision":1,"decision":row["decision"]}}
        self.write_catalog(topic)
        result, = self.run_cli("search", "가명 사본")["results"]
        self.assertEqual(source, self.run_cli("source", result["work"]["source"]["id"]))
        for reference in result["rows"]:
            evidence = self.run_cli("source", reference["sources"][0]["id"])
            self.assertEqual("verified", evidence["status"])
        topic["work"]["revision"] = 2
        self.write_catalog(topic)
        conflict = self.run_cli("search", "가명 사본")["results"][0]["work"]
        self.assertEqual(("conflict", 2, 1), (conflict["state"], conflict["revision"], conflict["local_revision"]))
        self.assertNotIn("source", conflict)
        del topic["work"]
        self.write_catalog(topic)
        from colvia.cli import human_knowledge

        unlinked = self.run_cli("search", "가명 사본")
        self.assertEqual("unlinked", unlinked["results"][0]["work"]["state"])
        for rendered in (page(unlinked, sample.root.name), human_knowledge(unlinked)):
            self.assertIn("Work 적용 미확인", rendered)
        with closing(sample.authority.store(readonly=True)) as store:
            next_work = next(item for item in project_status(store, sample.workspace)["items"] if item["work"] == successor)
            gate = work_dependencies.show(store, successor)["items"][0]["result"]
            self.assertEqual(("accepted", accepted["acceptance"]), (gate["status"], gate["decision"]))
            self.assertEqual(("planned", "계획과 범위 살펴보기"), (next_work["state"], next_work["next_action"]))


class OrdinaryPortalWorkAcceptanceTests(unittest.TestCase):
    def test_ordinary_accepted_list_uses_the_same_source(self):
        fixture = portal_fixture.KnowledgeTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        plan = fixture.fixture.plan("report")
        call = fixture.fixture.call
        call("ordinary", "approve", "report", "--receipt", plan["receipt"], "--statement", "Approved")
        call("ordinary", "start", "report")
        (fixture.fixture.root / "report.md").write_bytes(b"Original acceptance\n")
        call("ordinary", "submit", "report", "--summary", "Ready",
             "--passed", "원본 보존::확인", "--passed", "집계 대조::확인")
        self.assertEqual([], fixture.search("")["results"])
        review = call("ordinary", "review", "report")
        call("ordinary", "accept", "report", "--receipt", review["receipt"], "--statement", "Accepted")
        checkout = fixture.fixture.root / "report.md"
        result = fixture.search("")
        accepted, = result["results"]
        from colvia.cli import human_knowledge
        with patch("colvia.ui_language.ui_language", return_value="en"):
            self.assertIn("Accepted revision 1", page(result, "Example"))
            self.assertIn("Accepted revision 1", human_knowledge(result))
        self.assertEqual("1판 수락본", accepted["rows"][0]["text"])
        locator = accepted["work"]["source"]["id"]
        arguments = ("knowledge", "source", locator, "--catalog", str(fixture.catalog))
        self.assertEqual("same", call(*arguments)["current_file"])
        checkout.unlink()
        self.assertEqual("unconfirmed", call(*arguments)["current_file"])
        other = checkout.with_name("other.md")
        other.write_bytes(b"Exact acceptance behind an alias\n")
        checkout.symlink_to(other.name)
        self.assertEqual("unconfirmed", call(*arguments)["current_file"])
        checkout.unlink()
        other.unlink()
        checkout.write_bytes(b"Different checkout\n")
        self.assertEqual("accepted-work", accepted["match"])
        source = call("knowledge", "source", accepted["work"]["source"]["id"], "--catalog", str(fixture.catalog))
        self.assertEqual(("report", 1, "Original acceptance\n"),
                         (source["work"]["id"], source["work"]["revision"], source["excerpt"]))
        self.assertEqual("different", source["current_file"])
        self.assertNotIn("Different checkout", str(source))
        view = call("ordinary", "view", "report")
        call("ordinary", "revise", "report", "--receipt", view["reopen_receipt"], "--statement", "Revise")
        stale = call("knowledge", "source", locator, "--catalog", str(fixture.catalog))
        self.assertEqual("unverified", stale["status"])
        self.assertNotIn("excerpt", stale)
        call("ordinary", "submit", "report", "--summary", "Ready again",
             "--passed", "원본 보존::확인", "--passed", "집계 대조::확인")
        review = call("ordinary", "review", "report")
        call("ordinary", "accept", "report", "--receipt", review["receipt"], "--statement", "Accept the update")
        stale = call("knowledge", "source", locator, "--catalog", str(fixture.catalog))
        self.assertEqual(("conflict", 1, 2), (stale["status"], stale["work"]["linked_revision"], stale["work"]["revision"]))
        self.assertNotIn("excerpt", stale)
