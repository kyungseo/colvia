"""An accepted external source commitment also controls older knowledge registrations."""
from hashlib import sha256
import json
import unittest
from colvia.codec import canonical_bytes
import test_knowledge_portal_setup_catalog as cases


class ExternalPrivacyTests(unittest.TestCase):
    def test_existing_external_and_same_body_copy_are_withheld(self):
        sample = cases.SetupCatalogTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        original = sample.sample.fixture.base / "external-confidential-sample.txt"
        body = "# Synthetic record\n\n비밀 식별어를 보관합니다.\n".encode()
        original.write_bytes(body)
        duplicate = original.with_name("derived.md")
        duplicate.write_bytes(body)
        preview = sample.cli("select","--file",str(original),"--file",str(duplicate))
        sample.cli("select","--file",str(original),"--file",str(duplicate),"--receipt",preview["receipt"])
        fresh = sample.cli("search","비밀 식별어")
        previous = [row["rows"][0]["sources"][0]["id"] for row in fresh["results"]]
        self.assertEqual(2,len(previous))
        handle = sample.entry.home.authority(sample.binding[0])
        files = sample.entry.home.files
        owner = handle.root / "pseudonym-work"
        files.create_directory(owner)
        locator = canonical_bytes(str(original))
        evidence = canonical_bytes({"source_sha256":sha256(body).hexdigest(),
                                    "source_locator_sha256":sha256(locator).hexdigest()})
        grant = owner / sha256(evidence).hexdigest()
        files.create_directory(grant)
        files.create(grant/"grant.json",evidence)
        files.create(grant/"source-locator.json",locator)
        after = sample.cli("search","비밀 식별어")
        self.assertEqual([],after["results"])
        self.assertNotIn(original.name,json.dumps(after))
        for identifier in previous:
            self.assertEqual({"title":"문서 미확인","status":"knowledge-protected-path"},sample.cli("source",identifier))
        denied = sample.cli("select","--file",str(original),"--file",str(duplicate))
        self.assertEqual([{"path":"[보호 자료]","reason":"knowledge-protected-path"}]*2,denied["exclude"])
