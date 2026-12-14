from pathlib import Path
import unittest
from unittest.mock import patch

from colvia.knowledge import managed_lookup
from colvia.knowledge_portal import page
from test_knowledge_portal_setup_catalog import SetupCatalogTests

EXAMPLES = {
    "ko": (
        "보고서 내보내기를 왜 분리했다가 통합했고, 왜 0.7에 포함했지?",
        {
            "Separation.md": "# 보고서 내보내기 분리 검토\n\n## 분리를 지지하는 근거\n\n"
                             "보고서 내보내기는 문서 접근 권한을 별도로 검토하기 쉬워 처음에는 분리했다.\n",
            "Integration.md": "# 보고서 내보내기 통합 검토\n\n## 무엇이 바뀌었나\n\n"
                              "내보내기 권한 검사를 별도로 구현하면 기존 승인 검사와 중복되기 때문이다.\n"
                              "\n0.7에 넣으면 Windows 검증 일정이 늘어나므로 0.8 후보로 둔다.\n",
            "Release.md": "# 출시 범위\n\n보고서 내보내기를 0.7에 출시하기로 결정했다.\n",
        },
        {"separation":"별도로 검토하기", "integration":"승인 검사와 중복",
         "candidate":"0.8 후보", "release":"0.7에 출시하기로 결정했다"},
    ),
    "en": (
        "Why did we split report export, then merge it back and include it in 0.7?",
        {
            "Separation.md": "# Report export separation\n\n## Reasons for separation\n\n"
                             "We split report export because it was easier to review document access on its own.\n",
            "Integration.md": "# Report export integration\n\n## What changed\n\n"
                              "A standalone check would duplicate the existing approval checks.\n"
                              "\nWe considered 0.7, but Windows validation would cost time, so we kept 0.8 as a candidate.\n",
            "Release.md": "# Release scope\n\nWe decided to include report export in 0.7.\n",
        },
        {"separation":"easier to review", "integration":"duplicate the existing",
         "candidate":"0.8 as a candidate", "release":"decided to include"},
    ),
}

DECOYS = {
    "Manual-scope.md": "# Installation and verification\n\n## Integration acceptance checks\n\n"
                       "Report export appears in a list of examples; installation can fail because a file was missing.\n"
                       "\nWe decided to release invoice matching in 0.7. Report export is a separate example.\n",
    "Draft.md": "# Draft release decision\nStatus: draft\n\nWe decided to include report export in 0.7.\n",
    "Pending.md": "# Test note\n\nWe decided to release report export in 0.7 is an unapproved example.\n",
    "Notes.md": "# Other excerpts\n\n> We decided to include report export in 0.7.\n"
                "\nThe example says report export.\n",
}


class DecisionQuestionTests(unittest.TestCase):
    def test_all_four_topics_open_exact_lines_and_leave_order_and_authority_alone(self):
        for language,(query,files,expected) in EXAMPLES.items():
            with self.subTest(language=language):
                case=SetupCatalogTests()
                case.setUp()
                try:
                    added={**files,**DECOYS}
                    for name,content in added.items():
                        (case.docs/name).write_text(content)
                    command=("select","--folder","docs")
                    receipt=case.cli(*command)["receipt"]
                    case.cli(*command,"--receipt",receipt)
                    lookup=managed_lookup(case.entry,case.root)[0]
                    normal=lookup.snapshot().lookup(query)
                    guided=lookup.snapshot().lookup(query,decision_view=True)
                    self.assertEqual(normal["results"],guided["results"])
                    focus=guided["decision_view"]["question_evidence"]
                    self.assertEqual(list(expected),list(focus))
                    self.assertFalse(guided["decision_view"]["work"])
                    for stage,phrase in expected.items():
                        self.assertIn(phrase,focus[stage][0]["source"]["excerpt"])
                        for item in focus[stage]:
                            source=item["source"]
                            opened=lookup.snapshot(source=source["id"]).open(source["id"],document=True)
                            self.assertEqual(opened["excerpt"],source["excerpt"])
                            self.assertEqual(opened["start"],source["line"])
                            self.assertIn(Path(opened["path"]).name,files)
                    with patch("colvia.ui_language.ui_language",return_value=language):
                        result=page(guided,"Synthetic report export")
                    title="질문의 주요 근거" if language=="ko" else "Evidence for this question"
                    self.assertIn(title,result)
                    self.assertIn("#passage",result)
                    unrelated=lookup.snapshot().lookup("Why did we split blueberry ledger and merge it into 0.7?",decision_view=True)
                    self.assertFalse((unrelated.get("decision_view") or {}).get("question_evidence"))
                    agent=lookup.snapshot(agent=True).lookup(query,decision_view=True)
                    self.assertNotIn("decision_view",agent)
                finally:
                    case.doCleanups()

    def test_missing_release_does_not_fill_from_draft_or_quoted_example(self):
        case=SetupCatalogTests();case.setUp()
        try:
            query,docs,_=EXAMPLES["en"]
            for name,content in {**docs,**DECOYS}.items():
                if name!="Release.md":
                    (case.docs/name).write_text(content)
            preview=case.cli("select","--folder","docs")
            case.cli("select","--folder","docs","--receipt",preview["receipt"])
            result=managed_lookup(case.entry,case.root)[0].snapshot().lookup(query,decision_view=True)
            view=result["decision_view"]
            self.assertTrue(view["question_evidence"]["candidate"])
            self.assertEqual([],view["question_evidence"]["release"])
        finally:
            case.doCleanups()
