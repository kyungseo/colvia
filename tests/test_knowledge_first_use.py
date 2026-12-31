"""Verify that first-use copy identifies what a user can actually do next."""
from unittest.mock import Mock, patch
import unittest

from colvia.knowledge import agent_projection, managed_lookup
from colvia.knowledge_portal import page, result_anchor, source_page
import test_knowledge_portal_setup_catalog as cases


def setUpModule():
    from unittest import addModuleCleanup
    from unittest.mock import patch

    korean = patch("colvia.ui_language.ui_language", return_value="ko")
    korean.start()
    addModuleCleanup(korean.stop)


class FirstUseTests(unittest.TestCase):
    def setUp(self):
        self.fixture = cases.SetupCatalogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.cli = self.fixture.cli

    def approve(self, *args):
        preview = self.cli("select",*args)
        return self.cli("select",*args,"--receipt",preview["receipt"])

    def test_search_guidance_distinguishes_empty_results_and_partial_reasons(self):
        entry = {"query":"가명 + 사본","results":[],"registered":1,"page":2}
        empty = page(entry,"연습",scope_manager=True,selected_scope="source")
        self.assertIn('<textarea id="query" name="q"', empty)
        self.assertIn('placeholder="질문이나 문서에 나온 문장을 붙여넣으세요"', empty)
        self.assertIn('<label for="query">검색</label>',empty)
        self.assertIn('href="/?q=%EA%B0%80%EB%AA%85+%2B+%EC%82%AC%EB%B3%B8"',empty)
        self.assertNotIn("이 검색어로 전체에서 다시 검색",page(entry,"연습",scope_manager=True))
        limited = page({**entry,"incomplete":["document-list-limit"]},"연습",
                       scope_manager=True,selected_scope="source")
        self.assertIn("일부 자료만 검색했습니다",limited)
        self.assertIn("현재 확인한 결과 0건",limited)
        self.assertIn('/scope?q=%EA%B0%80%EB%AA%85+%2B+%EC%82%AC%EB%B3%B8#scope-exclusions',limited)
        self.assertNotIn("이 검색어로 전체에서 다시 검색",limited)
        self.assertNotIn("일치하는 결과가 없습니다",limited)
        other_limits = page({**entry,"incomplete":["document-scan-limit"],
                             "accepted_partial":True},"연습",scope_manager=True)
        self.assertIn("관련 출처를 하나 골라",other_limits)
        self.assertIn("해당 Work의 상세와 수락 이력",other_limits)
        self.assertNotIn('#scope-exclusions',other_limits)

    def test_scope_counts_keep_matches_distinct_from_registered_and_searchable_text(self):
        html = page(dict(query="",results=[],registered=0),"연습",scope_manager=True)
        self.assertLess(html.index("검색할 문서 선택"),html.index('id="query"'))
        entry = {"query":"기록","results":[],"registered":6,"searched_documents":4,
                 "incomplete":["document-scan-limit"]}
        rows = [dict(id="work",label="프로젝트 기록",count=0,status="work",partial=True),
                dict(id="files",label="파일",count=6,status="files")]
        current = page(entry,"연습",scope_rows=rows,scope_manager=True)
        self.assertIn("이번 범위의 문서 6개 중 본문 검색 4개",current)
        self.assertIn("집계 미완료",current)
        self.assertIn("등록 6개",current)
        self.assertNotIn("0+",current)
        filtered = page(entry,"연습",scope_rows=rows,scope_manager=True,selected_scope="files")
        self.assertIn("미조회",filtered)
        self.assertNotIn("집계 미완료",filtered)

    def test_scope_and_results_in_english_use_distinct_counts_and_units(self):
        (self.fixture.docs/"Plan.md").write_text("EnglishMarker.")
        self.approve("--folder","docs")
        with patch("colvia.ui_language.ui_language",return_value="en"):
            for n,suffix in ((1,""),(3,"s")):
                if n==3:
                    for name in ("Other","Notes"):
                        (self.fixture.docs/f"{name}.md").write_text("Other document.")
                lookup,_,_ = managed_lookup(self.fixture.entry,self.fixture.root)
                snapshot = lookup.snapshot()
                value = snapshot.lookup("EnglishMarker",decision_view=True)
                html = page(value,"Sample",scope_rows=snapshot.scope_rows(),scope_manager=True,continuation="preview")
                self.assertIn(f"docs <small>· {n} document{suffix}</small>",html)
                self.assertIn("1 result on this page · 1 document · 0 Work records · 1 selectable passage ·",html)
                self.assertIn(f"Searched {n} of {n} document{suffix} in scope",html)

    def test_source_return_does_not_treat_reordered_result_as_the_previous_record(self):
        result = {"query":"결정","results":[],"registered":1}
        anchor = result_anchor({"id":"first","match":"keyword"})
        html = source_page({"title":"문서 미확인","status":"knowledge-document-unavailable"},
                           result["query"],anchor=anchor)
        self.assertIn("파일 위치와 권한",html)
        self.assertIn("back="+anchor+"#"+anchor,html)
        self.assertIn("이전에 보던 결과가 현재 페이지에 없습니다",
                      page(result,"연습",back_anchor=anchor))
        self.assertNotIn("autofocus",page({**result,"query":""},"연습",back_anchor=anchor))
        self.assertIn("autofocus",page({**result,"query":""},"연습"))

    def test_empty_local_search_and_unconnected_result(self):
        result = self.cli("search","재시도")
        self.assertEqual(0,result["registered"])
        self.assertNotIn("문서는 선택 사항입니다.",page(result,"연습"))
        for language,start,records in (("ko","이 프로젝트에서 문서 선택","Work 기록부터 찾으세요"),
                                       ("en","Choose documents for this project","Start with Work records")):
            with patch("colvia.ui_language.ui_language",return_value=language):
                for count in (0,1):
                    rows = [dict(id="work",label="프로젝트 기록",count=count,status="work")]
                    empty = page({**result,"query":""},"연습",scope_manager=True,scope_rows=rows)
                    self.assertIn(records if count else start,empty)
                    self.assertNotIn(start if count else records,empty)
                    self.assertIn('href="/scope"',empty)
                    self.assertEqual(bool(count),"autofocus" in empty)
                limited = page({**result,"query":"","incomplete":["document-scan-limit"]},"연습",scope_manager=True)
                self.assertNotIn(start,limited)
        with patch("colvia.knowledge_portal.sys.platform","win32"):
            self.assertIn(r".\colvia.cmd knowledge select --folder docs",page({**result,"query":""},"연습"))
        path = self.fixture.docs/"Plan.md"
        path.write_text("# 재시도 초안\n최대 세 번 다시 시도한다.\n")
        self.approve("--folder","docs")
        results = self.cli("search","재시도")
        rendered = page(results,"연습")
        self.assertNotIn("검색할 문서를 고르세요",rendered)
        self.assertIn("검색 결과 1건",rendered)
        self.assertIn("문서에 연결된 수락판 없음",rendered)
        self.assertNotIn("수락본 열기",rendered)
        self.assertIn("일치하는 결과가 없습니다",page(self.cli("search","무관한용어"),"연습"))

    def test_declared_but_unaccepted_state_is_visible_in_collapsed_heading(self):
        hit = {"query":"재시도","registered":1,"results":[{"id":"decision","title":"재시도 결정",
                "match":"keyword","work":{"state":"unlinked"},"rows":[],
                "work_links":[{"line":4,"title":"연결된 수락 기록 없음","state":"unconfirmed"}]}]}
        rendered = page(hit,"연습")
        self.assertIn("<summary>문서에 적힌 Work와 수락 이력 · 수락판 확인 필요</summary>",rendered)
        self.assertNotIn("수락본 열기",rendered)

    def test_verified_revision_without_direct_source_has_work_lookup_hint(self):
        hit = {"query":"재시도","registered":1,"results":[{"id":"proof","title":"계획 이력",
                "match":"work-evidence","work":{"state":"verified","source":None},"rows":[]}]}
        self.assertIn("수락 본문은 Work 조회에서 확인해 주세요.",page(hit,"연습"))

    def test_chat_without_opt_in_does_not_run_a_lookup(self):
        snapshot = Mock(documents={},allow_work=False)
        outcome = agent_projection(snapshot,"재시도")
        snapshot.lookup.assert_not_called()
        self.assertEqual("local-only",outcome["status"])
        self.assertEqual([],outcome["results"])

    def test_local_results_remain_after_chat_revocation(self):
        path = self.fixture.docs/"Decision.md"
        path.write_text("# 재시도 결정\n재시도는 대기 시간을 줄이기 위해 최대 세 번으로 정한다.\n")
        self.approve("--folder","docs")
        outside = self.cli("search","재시도","--agent")
        self.assertEqual(("local-only",[]),(outside["status"],outside["results"]))
        self.approve("--file",str(path),"--agent")
        self.assertEqual("matches",self.cli("search","재시도","--agent")["status"])
        self.assertEqual("no-match",self.cli("search","무관한용어","--agent")["status"])
        self.approve("--agent-clear")
        self.assertEqual("local-only",self.cli("search","재시도","--agent")["status"])
        self.assertTrue(self.cli("search","재시도")["results"])
