"""Replay dependency and revision decisions in a connected synthetic project."""
from contextlib import closing, redirect_stderr, redirect_stdout
from hashlib import sha256
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from colvia.cli import human_knowledge, main
from colvia.knowledge import accepted_locator
from colvia.knowledge_portal import Portal
import test_knowledge_work_acceptance as cases
import test_scoped_git_text_auto as data

REQUEST = "공개 검수에는 보호 Work의 수락된 판이 필요하다."


class ProtectedResumeJourney(unittest.TestCase):
    def test_exact_acceptance_unblocks_only_the_dependent_work(self):
        base = cases.PortalWorkAcceptanceTests()
        base.setUp()
        self.addCleanup(base.doCleanups)
        sample = base.sample
        work_a = sample.work_name
        work_b = "protected-publish-review"
        work_c = "independent-review"
        query = "Change synthetic answer"
        filename = os.getenv("COLVIA_JOURNEY_EVIDENCE")
        raw = Path(filename) if filename else None

        def trace(step, value):
            if raw is not None:
                with raw.open("a", encoding="utf-8") as destination:
                    print(json.dumps({"step":step,"value":value},ensure_ascii=False),file=destination)
        root_args = sample.scoped_args("view")[:-3]

        def cli(*args, expected=0, human=False):
            command = [entry for entry in root_args if entry != "--json" or not human]
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                status = main([*command,*args])
            if status != expected:
                self.assertEqual(expected,status,(args,out.getvalue(),err.getvalue()))
            value = out.getvalue() if human or status else json.loads(out.getvalue())
            trace("cli",{"args":args,"code":status,"result":value,"error":err.getvalue()})
            return value

        def status(work):
            return next(row for row in cli("project","status")["items"] if row["work"]==work)

        def prereq():
            return cli("dependency","show",work_b)["items"][0]["result"]

        def browse():
            expected = base.run_cli("search",query)
            with closing(sample.authority.store(readonly=True)) as store:
                lookup=base.lookup(store)
                with Portal(lookup.snapshot,"합성 보호 Work") as portal:
                    server=Thread(target=portal.run)
                    server.start()
                    try:
                        with closing(HTTPConnection("127.0.0.1",portal.server_port,timeout=4)) as connection:
                            connection.request("GET","/start/"+portal.token)
                            bootstrap=connection.getresponse()
                            self.assertEqual(303,bootstrap.status)
                            cookie=bootstrap.getheader("Set-Cookie").split(";",1)[0]
                            bootstrap.read()
                            for route in ("/api/search","/"):
                                connection.request("GET",route+"?"+urlencode({"q":query}),headers={"Cookie":cookie})
                                response=connection.getresponse()
                                self.assertEqual(200,response.status)
                                value=response.read().decode()
                                if route=="/api/search":
                                    self.assertEqual(expected,json.loads(value))
                                else:
                                    trace("portal",{"query":query,"title_returned":query in value,
                                          "waiting":"선행 수락 대기" in value,"accepted":"선행 수락 확인" in value})
                                    return next(hit for hit in expected["results"] if hit["id"]==work_a),value
                    finally:
                        portal.finish("test-closed")
                        server.join(4)

        sample.checker.write_bytes(data.CHECKER_LF)
        sample.target.write_bytes(data.ORIGINAL_CRLF)
        for filename in ("publish.ts","independent.ts"):
            (sample.root/filename).write_bytes(b"export const ready = false;\n")
        sample.command("add","--","publish.ts","independent.ts")
        sample.command("commit","-qm","Protect separate follow-up targets","--","publish.ts","independent.ts")
        sample.index=(sample.root/".git/index").read_bytes()
        base.write_catalog()
        initial=sample.submitted()
        checker=str(sample.git.executable)
        for work,target,title in ((work_b,"publish.ts","공개 전 검수"),(work_c,"independent.ts","독립 문서 검토")):
            plan=cli("scoped-git","plan",work,"--synthetic-opt-in","--target",target,"--title",title,
                     "--input","check.ts","--arg","check.ts","--mxc",checker,"--agent",checker,"--checker",checker)
            cli("scoped-git","approve",work,"--receipt",plan["receipt"],"--statement","승인한 파일만 수정한다.")
        link=cli("dependency","preview",work_b,"--add",work_a)
        cli("dependency","apply",work_b,"--add",work_a,"--basis",link["basis"],"--request",REQUEST,"--recorder","agent")
        evidence_before=cli("dependency","history",work_b)["items"]
        self.assertEqual(REQUEST,evidence_before[0]["request"])
        first_hit, first_html=browse()
        first_human=cli("knowledge","search",query,"--catalog",str(base.catalog),human=True)
        self.assertIn("선행 수락 대기",first_html)
        self.assertEqual([("waiting","선행 Work 결과 수락을 기다리기")],
                         [(link["status"],link["next_action"]) for link in first_hit["next_work"]])
        for row in (status(work_b),):
            self.assertEqual("선행 Work 결과 수락을 기다리기",row["next_action"])
            self.assertEqual(prereq(),row["dependencies"]["items"][0]["result"])
        self.assertEqual("승인한 범위에서 시작하기",status(work_c)["next_action"])
        self.assertIn("선행 Work 결과 수락을 기다리기",cli("project","status",human=True))
        self.assertFalse(prereq().get("decision"))

        def stage(directory, plan):
            name=plan["target"]
            (directory/"editing"/name).write_bytes(final_body if name=="value.ts" else b"export const ready = true;\n")
            return {"protected":True,"closed":True,"child":"closed","probe_sha256":"a"*64}
        # Explicit dependencies guide scheduling. Deliberately leave B approved here
        # and use its recorded next action before issuing a start after acceptance.
        trace("before-start-plan",{"work":work_b,"state":status(work_b)["state"],
                                    "dependency_is_advisory":True})
        second_body=b"export const answer = 46;\r\n"
        accepted_body=b"export const answer = 47;\r\n"
        current=initial
        with patch.object(sample.runner,"start",stage), patch.object(sample.runner,"check",return_value={
                "exit":0,"stdout":"synthetic sealed check","stderr":""}):
            for old_revision,final_body in enumerate((second_body,accepted_body),1):
                cli("scoped-git","revise",work_a,"--receipt",current["revise_receipt"],
                    "--statement",f"이전 {old_revision}판은 검수 조건을 충족하지 못했다.")
                event=cli("ordinary","history",work_a)["items"][0]
                self.assertEqual(("request-changes",old_revision,current["submission"]),
                                 (event["kind"],event["revision"],event["submission"]))
                self.assertEqual("waiting",prereq()["status"])
                cli("scoped-git","start",work_a)
                current=cli("scoped-git","submit",work_a)
                self.assertEqual("waiting",prereq()["status"])

            acceptance=sample.accept(current)
            self.assertEqual(accepted_body,sample.target.read_bytes())
            sample.target.write_bytes(b"export const answer = 99;\r\n")
            final_hit,final_html=browse()
            ready_human=cli("knowledge","search",query,"--catalog",str(base.catalog),human=True)
            gate=prereq()
            self.assertEqual("accepted",gate["status"])
            self.assertEqual("승인한 범위에서 시작하기",status(work_b)["next_action"])
            self.assertEqual(gate,status(work_b)["dependencies"]["items"][0]["result"])
            self.assertEqual(evidence_before,cli("dependency","history",work_b)["items"])
            accepted=cli("ordinary","accepted",work_a,"--revision","3","--submission",current["submission"])
            latest=cli("ordinary","history",work_a)["items"][0]
            self.assertEqual("accept",latest["kind"])
            self.assertEqual((3,current["submission"]),(latest["revision"],latest["submission"]))
            for item in (accepted,gate,final_hit["work"]):
                self.assertEqual((3,current["submission"],acceptance["acceptance"]),
                                 (item["revision"],item["submission"],item["decision"]))
            self.assertIn("선행 수락 확인",final_html)
            self.assertEqual(("accepted","승인한 범위에서 시작하기"),
                (final_hit["next_work"][0]["status"],final_hit["next_work"][0]["next_action"]))
            source=base.run_cli("source",accepted_locator(final_hit["work"],"value.ts"))
            self.assertEqual(sha256(accepted_body).hexdigest(),source["sha256"])
            self.assertNotIn("46;",source["excerpt"])
            body_hit=next(item for item in base.run_cli("search","answer = 47;")["results"]
                          if item["id"]==work_a)
            line=next(row for row in body_hit["rows"] if row["label"]=="3판 수락 본문")
            anchored=base.run_cli("source",line["sources"][0]["id"])
            self.assertEqual(("different",source["sha256"],accepted_body.decode().splitlines()[0]),
                             (anchored["current_file"],anchored["sha256"],anchored["excerpt"]))
            rejected=cli("ordinary","accepted",work_a,"--revision","2",expected=2)
            self.assertIn("accepted-result-changed",rejected)
            trace("accepted-source",source)
            trace("accepted-current-file-comparison",anchored)
            current_human=cli("knowledge","source",line["sources"][0]["id"],
                              "--catalog",str(base.catalog),human=True)
            note="# 가명 사본\n\n검증 뒤 반영한다.\n"
            reference = f' <!-- colvia-acceptance: {acceptance["acceptance"]} | value.ts -->'
            base.project_plan.write_text(note+f"적용 Work: {work_a} · 수락 3판{reference}\n")
            linked=base.run_cli("search","가명 사본")["results"][0]
            self.assertEqual("verified",linked["work_links"][0]["state"])
            base.project_plan.write_text(note)
            unlinked=base.run_cli("search","가명 사본")["results"][0]
            self.assertEqual("unlinked",unlinked["work"]["state"])
            self.assertNotIn("work_links",unlinked)
            trace("document-connection-removed",{"before":linked["work_links"][0]["state"],
                                                "after":unlinked["work"]["state"]})
            self.assertEqual("승인한 범위에서 시작하기",status(work_b)["next_action"])
            self.assertEqual("승인한 범위에서 시작하기",status(work_c)["next_action"])
            for work in (work_b,work_c):
                cli("scoped-git","start",work)
                outcome=cli("scoped-git","submit",work)
                self.assertEqual("submission",outcome["state"])
        self.assertNotEqual(sha256(sample.target.read_bytes()).hexdigest(),source["sha256"])
        sample.original_and_index()
        capture=cli("knowledge","search",query,"--catalog",str(base.catalog),human=True)
        trace("display-gap",{"shows_next_work":"기록으로 연결된 다음 Work" in capture})
        self.assertIn("선행 수락 대기",first_human)
        self.assertIn("공개 전 검수 · 선행 수락 확인 · 승인한 범위에서 시작하기",ready_human)
        self.assertIn("기록으로 연결된 다음 Work",capture)
        self.assertIn("현재 작업 파일의 본문은 이 수락판과 다릅니다.",current_human)

    def test_followup_text_preserves_remaining_wait_and_escapes_control_characters(self):
        model = {"kind":"knowledge-search","results":[{"match":"work-evidence","title":"A",
                 "rows":[],"work":{"state":"verified","revision":2},
                 "next_work":[{"title":"검수\x1b[31m\n후속","status":"accepted",
                               "next_action":"선행 Work 결과 수락을 기다리기"}]}]}
        rendered = human_knowledge(model)
        self.assertNotIn("\x1b",rendered)
        self.assertIn("후속 · 선행 수락 확인 · 선행 Work 결과 수락을 기다리기",rendered)
