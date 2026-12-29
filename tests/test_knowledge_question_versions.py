import unittest
from unittest.mock import patch

from colvia.knowledge import managed_lookup
from colvia.knowledge_portal import page
from colvia.knowledge_question import DecisionQuestion
from test_knowledge_decision_question import EXAMPLES
from test_knowledge_portal_setup_catalog import SetupCatalogTests

CORRECT = {
    "ko": "보고서 내보내기를 v0.7.1에 출시하기로 결정했다.",
    "en": "We decided to include report export in v0.7.1.",
}
OTHER = {
    "ko": "보고서 내보내기를 0.7.2에 출시하기로 결정했다.",
    "en": "We decided to include report export in 0.7.2.",
}
MISLEADING = {
    "ko": (
        "보고서 내보내기를 0.7.1에 출시하지 않기로 결정했다.",
        "“보고서 내보내기를 0.7.1에 출시하기로 함.”",
        "승인되면 보고서 내보내기를 0.7.1에 출시하기로 함.",
        "0.7.1 후기를 검토하고 보고서 내보내기를 출시하기로 결정했다.",
        "보고서 내보내기를 0.7.1 이후 출시하기로 결정했다.",
        "보고서 내보내기를 [출시](./r/0.7.1)하기로 결정했다.",
        "보고서 내보내기를 0.7.1에 출시하기로 결정했다. 문서 상태: 검토 중.",
        "보고서 내보내기 문서를 검토했으며 세금 계산을 0.7.1에 출시하기로 결정했다.",
        "세금 계산을 0.7.1에 출시하기로 결정했다.",
    ),
    "en": (
        "We decided not to include report export in 0.7.1.",
        "“The team decided to include report export in 0.7.1.”",
        "The team decided to review whether to include report export in 0.7.1.",
        "After 0.7.1 we decided to release report export.",
        "We decided to release report export in 0.7.1 or later.",
        "We decided to release report export with the [release guide](./r/0.7.1).",
        "We decided to include report export in 0.7.1. Status: pending.",
        "We decided to include invoice matching in 0.7.1 and review report export.",
        "We decided to include invoice matching in 0.7.1.",
    ),
}


class VersionEvidenceTests(unittest.TestCase):
    def run_lookup(self, case, language, version):
        question,_,_=EXAMPLES[language]
        query=question.replace("0.7",version)
        lookup=managed_lookup(case.entry,case.root)[0]
        data=lookup.snapshot().lookup(query,decision_view=True)
        self.assertEqual(lookup.snapshot().lookup(query)["results"],data["results"])
        return lookup,data,data["decision_view"]["question_evidence"]["release"]

    def test_exact_wrong_only_mixed_and_series_in_local_portal(self):
        for language,(query,files,_) in EXAMPLES.items():
            with self.subTest(language=language):
                case=SetupCatalogTests();case.setUp()
                try:
                    (case.docs/"Split.md").write_text(files["Separation.md"])
                    wrong=case.docs/"Mismatch.md"
                    wrong.write_text("# Release scope\n\n"+OTHER[language]+"\n")
                    selected=case.cli("select","--folder","docs")
                    case.cli("select","--folder","docs","--receipt",selected["receipt"])
                    _,initial,entries=self.run_lookup(case,language,"0.7.1")
                    self.assertEqual([],entries)
                    with patch("colvia.ui_language.ui_language",return_value=language):
                        initial_html=page(initial,"Synthetic release scope")
                    expected=("질문에 적힌 판의 출시 결정 근거를 찾지 못했습니다." if language=="ko"
                              else "No release decision was found for the version requested.")
                    self.assertIn(expected,initial_html)

                    revision=case.docs/"Exact.md"
                    revision.write_text("# Release scope\n\n"+CORRECT[language]+"\n")
                    (case.docs/"OtherSeries.md").write_text("# Release scope\n\n"+OTHER[language].replace("0.7.2","0.8.1")+"\n")
                    (case.docs/"Preview.md").write_text("# Release scope\n\n"+CORRECT[language].replace("v0.7.1","0.7.1-rc.2")+"\n")
                    for index,line in enumerate(MISLEADING[language]):
                        (case.docs/f"Note{index}.md").write_text("# "+files["Separation.md"].splitlines()[0][2:]+"\n\n"+line+"\n")
                    lookup,data,entries=self.run_lookup(case,language,"0.7.1")
                    self.assertEqual(["v0.7.1"],[row["release_version"] for row in entries])
                    only,=entries
                    source=lookup.snapshot(source=only["source"]["id"]).open(only["source"]["id"])
                    self.assertEqual("Exact.md",source["path"].split("/")[-1])
                    self.assertEqual(CORRECT[language],source["excerpt"])
                    with patch("colvia.ui_language.ui_language",return_value=language):
                        html=page(data,"Synthetic release scope")
                    self.assertIn("출처에 적힌 출시판 v0.7.1" if language=="ko" else "Release version in source v0.7.1",html)
                    self.assertIn("#passage",html)
                    self.assertEqual(["0.7.1-rc.2"],[row["release_version"] for row in self.run_lookup(case,language,"0.7.1-rc.2")[2]])
                    self.assertEqual({"v0.7.1","0.7.2","0.7.1-rc.2"},
                                     {row["release_version"] for row in self.run_lookup(case,language,"0.7")[2]})
                finally:
                    case.doCleanups()

    def test_scoped_clauses_and_families_do_not_borrow_neighbor_versions(self):
        change={
            "ko":"0.7.1을 검토했지만 보고서 내보내기를 0.7.2에 출시하기로 결정했다.",
            "en":"We considered 0.7.1, but decided to include report export in 0.7.2.",
        }
        for language,(query,_,_) in EXAMPLES.items():
            with self.subTest(language=language):
                make=lambda version: DecisionQuestion.parse(query.replace("0.7",version),deadline=float("inf"))
                exact=make("0.7.1")
                other=make("0.7.2")
                family=make("0.7")
                self.assertEqual([],list(exact.release_passages(change[language])))
                self.assertEqual(["0.7.2"],[version for _,version in other.release_passages(change[language])])
                self.assertEqual(["0.7.2"],[version for _,version in family.release_passages(change[language])])
                for text in MISLEADING[language]:
                    self.assertEqual([],list(exact.release_passages(text)),text)
                same_family_and_exact=make("0.7.1 (0.7)")
                self.assertEqual([],list(same_family_and_exact.release_passages(OTHER[language])))

    def test_a_checklist_mention_does_not_turn_into_an_integration_reason(self):
        query = EXAMPLES["ko"][0]
        focus = DecisionQuestion.parse(query,deadline=float("inf"))
        focus.consider("release-log","장기 출시 계획",[
            "## 구현 체크리스트",
            "- [ ] 실행 통합. 보고서 내보내기를 입력해 수정과 수락 이유를 찾아보세요.",
        ],None)
        self.assertFalse(focus.results())
