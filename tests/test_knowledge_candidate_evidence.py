
"""Compound search should distinguish release plans from candidate benchmarks."""
from unittest import TestCase

from colvia.knowledge_question import DecisionQuestion
from test_knowledge_decision_question import EXAMPLES


class CandidateEvidenceTests(TestCase):
    def test_benchmark_link_and_candidate_caption_do_not_displace_release_plan(self):
        rows = {
            "ko": (
                "보고서 내보내기 통합 검토",
                "0.7에 넣으면 Windows 검증 일정이 늘어나므로 0.8 후보로 둔다.",
                [
                    "보고서 내보내기 성능 기준과 비용을 줄이는 이유는 [0.7 후보 성능](./perf.md)에 둔다.",
                    "보고서 내보내기의 0.7 후보 성능 수치를 적은 이유는 비용 때문이다.",
                ],
            ),
            "en": (
                "Report export integration",
                "The Windows checks would cost time, so we kept 0.8 as a candidate.",
                [
                    "Report export test costs are compared in [0.7 candidate performance](./perf.md).",
                    "Report export cost appears in the 0.7 candidate performance results.",
                ],
            ),
        }
        for lang, (title,plan,misleading) in rows.items():
            with self.subTest(language=lang):
                query,*_=EXAMPLES[lang]
                focus=DecisionQuestion.parse(query,deadline=float("inf"))
                focus.consider("benchmark",title,misleading,None)
                self.assertFalse(focus.entries["candidate"])
                focus.consider("plan",title,[plan],None)
                [(strength,line,key,*_)]=focus.entries["candidate"]
                self.assertEqual(("plan",-1),(key,line))
