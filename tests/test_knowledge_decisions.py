from pathlib import Path
import unittest

from colvia.knowledge_decisions import changed_passages, decision_panel, document_claims
from colvia.knowledge_match import Search
from colvia.knowledge_relations import references, work_declarations


class DecisionPanelTests(unittest.TestCase):
    def test_prior_reason_and_current_require_a_written_source(self):
        body = """# Retry guidance v2
## Earlier proposal
Allow 5 retries for the preview.
## Why we changed
Retrying 5 times delayed failure recovery.
## Current decision
Allow 3 retries for the preview.
~~~txt
## Current decision
Allow 20 retries for the preview.
~~~
> ## Current decision
> Allow 50 retries.
"""
        claims = document_claims(body,Search("retries preview"))
        self.assertEqual({"proposal","reason","current"},{item["role"] for item in claims})
        self.assertEqual(7,next(item["line"] for item in claims if item["role"]=="current"))
        self.assertFalse(document_claims("# Retry guidance v9 dated 2026-12-10\nAllow 8 retries",Search("retries")))
        self.assertEqual(["related"],[row["role"] for row in document_claims("# Current decision draft\nAllow 9 retries",Search("retries"))])

    def test_work_declarations_and_replacement_in_examples_are_inert(self):
        body = """# Draft
~~~md
Colvia Work: unrelated
Supersedes: [unrelated](old.md)
~~~
<!--
Colvia Work: commented
-->
> Colvia Work: quoted
Colvia Work: follow-up
"""
        self.assertEqual([{"id":"follow-up","line":10}],work_declarations(body))
        origin=Path("/project/Draft.md")
        target=origin.with_name("old.md")
        self.assertEqual(([],[]),references(body,origin,{target:"old"},{}))

    def test_work_conflict_renders_both_sources_without_falsely_qualifying_followup(self):
        html = decision_panel({"claims":[],"replacements":[],"work":[dict(id="retry",state="conflict",title="Retry timeout",
                              revision=1,accepted={"revision":2},declaration={"id":"document-line"},
                              source="work-source",following=[{"title":"should not be recommended"}])]},
                              lambda key,**_: "/source?id="+key)
        self.assertIn("document-line",html)
        self.assertIn("work-source",html)
        self.assertNotIn("should not be recommended",html)

    def test_competing_active_replacements_and_unactivated_draft(self):
        import json
        from tempfile import TemporaryDirectory

        from colvia.knowledge import Lookup

        with TemporaryDirectory() as directory:
            root=Path(directory)
            catalog=root/"catalog.json"
            old=root/"original.md"
            draft=root/"draft.md"
            newer=root/"new.md"
            old.write_text("# Retry guidance\n## Current decision\nKeep 5 retries.\n")
            draft.write_text("# Retry draft\n## Earlier proposal\nUse 3 retries.\nSupersedes: [Original](original.md)\n")
            newer.write_text("# Retry change\n## Current decision\nUse 4 retries.\nSupersedes: [Original](original.md)\n")
            catalog.write_text(json.dumps({"version":1,"documents":[{"id":name.stem,"path":str(name)}
                                                                      for name in (old,draft,newer)]}))
            service=Lookup(project="p",instance="i",authority=None,workspace=None,source_catalog=catalog)
            first=service.snapshot().lookup("retries",decision_view=True)["decision_view"]
            self.assertEqual(["Retry change"],[row["title"] for row in first["claims"] if row["role"]=="current"])
            self.assertEqual(["Retry guidance"],[row["title"] for row in first["claims"] if row["role"]=="superseded"])
            self.assertFalse(any(edge["conflict"] for edge in first["replacements"]))
            draft.write_text(draft.read_text().replace("## Earlier proposal","## Current decision"))
            second=service.snapshot().lookup("retries",decision_view=True)["decision_view"]
            self.assertFalse(any(row["role"]=="current" for row in second["claims"]))
            self.assertEqual(2,sum(edge["conflict"] for edge in second["replacements"]))

    def test_document_changed_during_evidence_read_does_not_reuse_old_relations(self):
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from colvia.knowledge import Lookup

        with TemporaryDirectory() as directory:
            root=Path(directory)
            document=root/"decision.md"
            catalog=root/"catalog.json"
            document.write_text("# Decision v2\n## Current decision\nKeep the preview.\n")
            catalog.write_text(json.dumps({"version":1,"documents":[{"id":"decision","path":str(document)}]}))
            service=Lookup(project="p",instance="i",authority=None,workspace=None,source_catalog=catalog)
            snapshot=service.snapshot()
            original=snapshot.file
            reads=0

            def change_on_second(key, *, search=None, target=None):
                nonlocal reads
                reads += 1
                if reads == 2:
                    document.write_text("# Decision v3\n## Current decision\nWithdraw the preview.\n")
                return original(key, search=search, target=target)

            with patch.object(snapshot,"file",side_effect=change_on_second):
                result=snapshot.lookup("preview",decision_view=True)
            self.assertTrue(result["results"])
            self.assertIsNone(result["decision_view"])

    def test_line_comparison_keeps_both_sides_and_bounds_the_size(self):
        result = changed_passages("Title\nOriginal\nKeep\n","Title\nNew\nKeep\n")
        self.assertEqual([dict(accepted_line=2,current_line=2,accepted=["Original"],current=["New"])],result["changes"])
        self.assertIsNone(changed_passages("x"*140_000,"x"))
