"""Decision headings never promote an unresolved or unrelated action."""
import unittest

from colvia.knowledge_decisions import document_claims
from colvia.knowledge_match import Search


class DecisionGuardTests(unittest.TestCase):
    def test_unresolved_bilingual_status_and_negation(self):
        cases = [
            ("현재 결정 없음", "재시도 횟수는 미정이다.", "재시도 횟수"),
            ("No current decision", "The retry count remains undecided.", "retry count"),
            ("현재 결정", "재시도 5회로 바꾸자는 제안은 아직 미승인이다.", "재시도"),
            ("현행 결정", "캐시 정책은 철회됐다.", "캐시 정책"),
            ("Current decision", "The cache policy was withdrawn.", "cache policy"),
            ("Current decision", "The cache policy is no longer in effect.", "cache policy"),
            ("현행 결정", "보존 정책을 승인하지 않았다.", "보존 정책"),
            ("Current decision", "The backup policy has not been approved.", "backup policy"),
            ("현행 결정", "보고서 형식을 검토 중이다.", "보고서 형식"),
            ("Current decision", "File retention is under review.", "file retention"),
            ("Current decision", "Enable weekend backups if the policy is approved.", "weekend backups"),
            ("현행 결정", "상태: 미승인.\n\n백업 정책을 확정한다.", "백업 정책"),
        ]
        for heading,body,query in cases:
            with self.subTest(heading=heading,body=body):
                result=document_claims(f"# Project\n## {heading}\n{body}",Search(query))
                self.assertEqual(["related"],[row["role"] for row in result])

    def test_only_search_relevant_operative_clause_is_current(self):
        mixed="# Retry count\n## Current decision\nPublish the finance report monthly. The retry count remains a separate issue."
        result=document_claims(mixed,Search("retry count"))
        self.assertEqual(["related"],[row["role"] for row in result])
        current="# File retention\n## Current decision\nSet file retention to 30 days."
        self.assertEqual(["current"],[row["role"] for row in document_claims(current,Search("file retention"))])
        korean="# 외부 공유\n## 현재 결정\n문서 외부 공유를 금지한다."
        self.assertEqual(["current"],[row["role"] for row in document_claims(korean,Search("외부 공유"))])
