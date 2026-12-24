"""Regress approved folders, historic private entries and bounded chat excerpts."""
from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from colvia import work_dependencies
from colvia.cli import main
from colvia.codec import canonical_bytes
from colvia.knowledge import profile_path
from colvia.knowledge_portal import page, source_page
from colvia.work import WorkService
import test_knowledge_portal_setup_catalog as cases


def setUpModule():
    from unittest import addModuleCleanup
    from unittest.mock import patch

    korean = patch("colvia.ui_language.ui_language", return_value="ko")
    korean.start()
    addModuleCleanup(korean.stop)


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.sample = cases.SetupCatalogTests()
        self.sample.setUp()
        self.addCleanup(self.sample.doCleanups)
        self.root = self.sample.root
        self.docs = self.sample.docs
        self.entry = self.sample.entry
        self.cli = self.sample.cli

    def approve(self,*argv):
        selection = self.cli("select",*argv)
        return self.cli("select",*argv,"--receipt",selection["receipt"])

    def test_approved_folder_tracks_add_edit_delete_and_explicit_replacement(self):
        original = self.docs/"v1.md"
        original.write_text("# 계획 v1\n\n## 요구 사항\n\n시장에서 수치를 제외합니다. 특별 사례 없음.\n")
        self.approve("--folder","docs")
        initial = self.cli("search","시장 수치를 제외")
        self.assertEqual(1,len(initial["results"]))
        previous = initial["results"][0]["rows"][0]["sources"][0]
        self.assertEqual("요구 사항",previous["heading"])
        self.assertIn("특별 사례 없음",self.cli("source",previous["id"])["context"]["after"])
        current = self.docs/"v2.md"
        current.write_text("# 계획 v2\n\n## 변경\n대체 대상: [계획 v1](v1.md)\n\n시장 수치를 제외합니다. 검증 뒤 반영합니다.\n")
        updated = self.cli("search","시장 수치를 제외")
        self.assertEqual(2,updated["registered"])
        new = next(row for row in updated["results"] if row["title"]=="계획 v2")
        self.assertEqual("supersedes",new["document_links"][0]["kind"])
        first = next(row for row in updated["results"] if row["title"]=="계획 v1")
        self.assertEqual("superseded-by",first["document_links"][0]["kind"])
        self.assertTrue(all(row["work"]["state"]=="unlinked" for row in updated["results"]))
        self.assertIn("#passage",page(updated,"시험"))
        original.write_text("# 계획 v1\n\n시장 수치가 바뀌었습니다.\n")
        self.assertEqual("knowledge-passage-changed",self.cli("source",previous["id"])["status"])
        original.unlink()
        after_delete = self.cli("search","시장 수치를 제외")
        self.assertEqual(1,after_delete["registered"])
        self.assertNotIn("document_links",after_delete["results"][0])
        self.docs.rename(self.root/"old-docs")
        self.docs.mkdir()
        (self.docs/"unapproved.md").write_text("시장 수치를 제외합니다.")
        refused = self.cli("search","시장")
        self.assertEqual(0,refused["registered"])
        self.assertTrue(refused["notices"])

    def test_circular_replacement_claims_are_marked_unconfirmed(self):
        (self.docs/"v1.md").write_text("# 검증 기록 1\n대체 대상: [계획 2](v2.md)\n\n동일 기능에서 입력을 확인한다.")
        (self.docs/"v2.md").write_text("# 검증 기록 2\n대체 대상: [계획 1](v1.md)\n\n동일 기능에서 입력을 확인한다.")
        self.approve("--folder","docs")
        hits = self.cli("search","동일 기능")
        self.assertEqual(2,len(hits["results"]))
        links = [link for hit in hits["results"] for link in hit["document_links"]]
        self.assertTrue(links)
        self.assertEqual({"replacement-conflict"},{link["kind"] for link in links})
        self.assertIn("대체 기록 충돌",page(hits,"시험"))

    def test_catalog_topics_obey_same_global_read_budget_as_documents(self):
        from colvia.knowledge import managed_lookup

        first = self.docs/"a.md"
        second = self.docs/"b.md"
        first.write_text("시험 근거 파일 " + "a"*100)
        second.write_text("시험 근거 파일 " + "b"*100)
        catalog = {
            "version":1,"documents":[{"id":"a","path":str(first)},{"id":"b","path":str(second)}],
            "topics":[{"id":"topic","title":"시험 근거","terms":["시험 근거"],"rows":[
                {"role":"document","label":"근거","text":"두 파일 확인",
                 "sources":[{"document":"a","label":"하나"},{"document":"b","label":"둘"}]}]}],
        }
        record = self.root/"budget.json"
        record.write_bytes(canonical_bytes(catalog))
        self.cli("link",str(record))
        lookup,_,_ = managed_lookup(self.entry,self.root)
        with patch("colvia.knowledge.DOCUMENT_SCAN_BYTES",first.stat().st_size+1):
            snap = lookup.snapshot()
            result = snap.lookup("시험 근거")
            self.assertLessEqual(snap.read_bytes,first.stat().st_size+1)
        self.assertIn("document-scan-limit",result["incomplete"])
        self.assertNotIn("topic",{hit["id"] for hit in result["results"]})

    def test_registered_external_selected_original_disappears_without_leaking_path(self):
        external = self.sample.sample.fixture.base/"external-confidential-sample.txt"
        original = "# Synthetic private original\n\n개인 입력 비밀 식별어\n".encode()
        external.write_bytes(original)
        self.approve("--file",str(external),"--agent")
        previous = self.cli("search","비밀 식별어")["results"][0]["rows"][0]["sources"][0]
        self.assertTrue(self.cli("search","비밀 식별어","--agent")["results"])
        duplicate = external.with_name("other-copy.txt")
        duplicate.write_bytes(original)
        authority = self.entry.home.authority(self.sample.binding[0])
        owner = authority.root/"pseudonym-work"
        self.entry.home.files.create_directory(owner)
        locator = canonical_bytes(str(external))
        grant = canonical_bytes({"source_sha256":sha256(original).hexdigest(),
                                 "source_locator_sha256":sha256(locator).hexdigest()})
        ready = owner/sha256(grant).hexdigest()
        self.entry.home.files.create_directory(ready)
        self.entry.home.files.create(ready/"grant.json",grant)
        self.entry.home.files.create(ready/"source-locator.json",locator)
        preview = self.cli("select","--file",str(external),"--file",str(duplicate))
        self.assertEqual([{"path":"[보호 자료]","reason":"knowledge-protected-path"}]*2,preview["exclude"])
        for flags in ((),("--agent",)):
            result = self.cli("search","비밀 식별어",*flags)
            self.assertEqual([],result["results"])
            self.assertNotIn(external.name,json.dumps(result))
        opened = self.cli("source",previous["id"])
        self.assertEqual({"title":"문서 미확인","status":"knowledge-protected-path"},opened)

    def test_agent_grant_is_exact_and_reversible_and_folder_is_local(self):
        source = self.docs/"approved.md"
        source.write_text("# 근거\n\n구성 경계 확인 문장입니다.")
        extra = self.docs/"local.md"
        extra.write_text("# 로컬\n\n구성 경계 확인 문장입니다.")
        self.approve("--folder","docs")
        self.assertFalse(self.cli("search","구성 경계","--agent")["results"])
        self.approve("--file",str(source),"--agent")
        allowed = self.cli("search","구성 경계","--agent")
        self.assertEqual(["근거"],[row["title"] for row in allowed["results"]])
        self.assertNotIn(str(self.root),json.dumps(allowed))
        source.write_text("# 근거\n\n구성 경계 확인은 갱신했습니다.")
        self.approve("--file",str(source))
        self.assertFalse(self.cli("search","구성 경계","--agent")["results"])
        self.approve("--file",str(source),"--agent")
        self.approve("--agent-clear")
        self.assertFalse(self.cli("search","구성 경계","--agent")["results"])
        self.assertTrue(self.cli("search","구성 경계")["results"])

    def test_sixth_accepted_file_and_record_reason_and_explicit_next(self):
        authority, store, workspace = self.entry.workspace(self.root,readonly=False)
        names = [f"material-{n}.md" for n in range(8)]
        for name in names:
            (self.root/name).write_text("이전 원본\n")
        with closing(store):
            service = WorkService(store,workspace)
            packet = service.plan(operation="plan-a",work="beta",title="검수 보고",goal="후보 기준을 충족하면 합의를 검수한다",
                                  scope=names,checks=["대조"])
            service.approve(operation="approve-a",work="beta",receipt=packet["receipt"],statement="검수 범위를 엄격히 고정한다")
            service.start(operation="start-a",work="beta")
            for n,name in enumerate(names):
                (self.root/name).write_text("승인 기준을 충족했다." if n!=6 else "## 사용 규칙\n\n재계산 금지 합의는 추적표로 관리한다.\n")
            review = service.submit(operation="submit-a",work="beta",summary="대조 완료",
                                    checks=[{"name":"대조","status":"passed","detail":"확인"}])
            service.accept(operation="accept-a",work="beta",receipt=review["receipt"],statement="잘못된 단가를 제외했기 때문에 수락한다")
            service.plan(operation="plan-b",work="delta",title="전달 전 검수",goal="공유 파일 확인",scope=["out.md"],checks=["확인"])
            rel = work_dependencies.preview(store,"delta",None,"beta")
            work_dependencies.apply(store,"delta",None,"beta",basis=rel["basis"],request="선행 결과 확인",
                                    recorder="agent",operation="link-b")
        (self.root/names[6]).write_text("현재 변경된 작업 파일")
        found = self.cli("search","재계산 금지 합의")
        item = next(hit for hit in found["results"] if hit["id"]=="beta")
        evidence = item["rows"][0]["sources"][0]
        self.assertEqual(3,evidence["line"])
        self.assertEqual("사용 규칙",evidence["heading"])
        support = self.cli("source",evidence["id"])
        self.assertEqual(names[6],support["path"])
        self.assertEqual("different",support["current_file"])
        self.assertEqual("재계산 금지 합의는 추적표로 관리한다.",support["excerpt"])
        self.assertIn('id="passage"',source_page(support,found["query"]))
        self.assertEqual("전달 전 검수",item["next_work"][0]["title"])
        self.assertEqual("accepted",item["next_work"][0]["status"])
        declared = self.docs/"decision.md"
        proof = ' <!-- colvia-acceptance: '+support["work"]["decision"]+' | '+names[6]+' -->'
        prefix = "# 문서 결정\n\n대조 표준을 확인한다.\n적용 Work: beta · 수락 "
        declared.write_text(prefix+"2판"+proof+"\n")
        self.approve("--folder","docs")
        wrong = self.cli("search","대조 표준")["results"][0]["work_links"][0]
        self.assertEqual(("conflict",2,1),(wrong["state"],wrong["revision"],wrong["local_revision"]))
        self.assertNotIn("source",wrong)
        declared.write_text(prefix+"1판"+proof+"\n")
        right = self.cli("search","대조 표준")["results"][0]["work_links"][0]
        self.assertEqual("verified",right["state"])
        self.assertEqual(names[6],self.cli("source",right["source"])["path"])

        decision = self.cli("search","잘못된 단가를 제외")
        history = next(hit for hit in decision["results"] if hit["id"]=="beta")
        record = self.cli("source",history["rows"][0]["sources"][0]["id"])
        self.assertEqual("accept",record["record"])
        self.assertIn("잘못된 단가를 제외",record["excerpt"])
