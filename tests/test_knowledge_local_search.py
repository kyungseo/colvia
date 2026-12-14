"""Local search must not carry permission or directory trust to another request."""
from hashlib import sha256
import os
from time import monotonic
import unittest
from unittest.mock import patch

from colvia import knowledge as k
from colvia.codec import RecordError, canonical_bytes
from colvia.knowledge_folders import folder_document
import test_knowledge_scope as cases


@unittest.skipUnless(os.name == "posix", "POSIX directory handles")
class LocalSearch(unittest.TestCase):
    def setUp(self):
        self.f = f = cases.ScopeTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.a, self.b = f.docs / "a.md", f.docs / "b.md"
        self.a.write_text("Synthetic first")
        self.b.write_text("Synthetic second")
        f.change("add", "docs")

    def scan(self):
        f = self.f
        return k.managed_lookup(f.entry, f.root, expected=f.binding)[0].snapshot()

    def request(self):
        return k.portal_read(monotonic()+20, search_window=True)

    def read(self, snap, path):
        return snap.file(folder_document(path)["id"])

    def test_reuse_only_in_one_scan_and_close_on_error(self):
        from colvia.platforms import posix
        with patch.object(os, "close", wraps=os.close) as close, self.assertRaisesRegex(
                RuntimeError, "stop"), self.request(), patch.object(
                posix, "descriptor_location", wraps=posix.descriptor_location) as check:
            snap = self.scan()
            self.assertEqual("Synthetic first", self.read(snap, self.a)["content"])
            fd = k._PORTAL_READ.get().local_parent[1]
            calls = check.call_count
            self.assertEqual("Synthetic second", self.read(snap, self.b)["content"])
            self.assertEqual(calls, check.call_count)
            raise RuntimeError("stop")
        close.assert_any_call(fd)
        self.f.change("pause", "docs")
        with self.request():
            self.assertFalse(self.scan().lookup("Synthetic")["results"])

    def test_folder_replaced_after_first_file(self):
        with self.request():
            snap = self.scan()
            self.read(snap, self.a)
            self.f.docs.rename(self.f.root / "old")
            self.f.docs.mkdir()
            self.b.write_text("Replacement")
            self.assertNotIn("content", self.read(snap, self.b))

    def test_replacement_during_read_is_not_returned(self):
        from colvia.platforms import posix
        with self.request():
            snap = self.scan()
            self.read(snap, self.a)
            original = posix.open_directory

            def replace(path):
                self.f.docs.rename(self.f.root / "moved")
                self.f.docs.mkdir()
                self.b.write_text("Changed")
                return original(path)

            with patch.object(posix, "open_directory", replace):
                self.assertNotIn("content", self.read(snap, self.b))

    def test_changed_permissions_links_and_new_content(self):
        with self.request():
            snap = self.scan()
            self.read(snap, self.a)
            self.b.chmod(0)
            self.assertNotIn("content", self.read(snap, self.b))
        self.b.chmod(0o600)
        with self.request():
            snap = self.scan()
            self.read(snap, self.a)
            self.b.unlink()
            self.b.symlink_to(self.a)
            self.assertNotIn("content", self.read(snap, self.b))
        self.b.unlink()
        self.b.write_text("Fresh result")
        with self.request():
            snap = self.scan()
            self.assertEqual("Fresh result", self.read(snap, self.b)["content"])

    def test_protected_copy_cannot_reopen_old_hit(self):
        with self.request():
            link = self.scan().lookup("Synthetic second")["results"][0]["rows"][0]["sources"][0]["id"]
        f = self.f
        files = f.entry.home.files
        area = f.entry.home.authority(f.binding[0]).root / "pseudonym-work"
        files.create_directory(area)
        proof = canonical_bytes({"source_sha256": sha256(self.b.read_bytes()).hexdigest()})
        grant = area / sha256(proof).hexdigest()
        files.create_directory(grant)
        files.create(grant / "grant.json", proof)
        with self.request():
            snap = self.scan()
            self.assertNotIn("content", self.read(snap, self.b))
        with k.portal_read(monotonic()+20, source=link):
            self.assertNotIn("excerpt", self.scan().open(link))

    def test_nested_files_do_not_borrow_parent(self):
        nested = self.f.docs / "notes"
        nested.mkdir()
        note = nested / "c.md"
        note.write_text("Approved")
        with self.request():
            snap = self.scan()
            with patch.object(k, "document_bytes", wraps=k.document_bytes) as read:
                self.read(snap, self.a)
                self.assertIsNotNone(read.call_args.kwargs["parent_fd"])
                self.assertEqual("Approved", self.read(snap, note)["content"])
                self.assertIsNone(read.call_args.kwargs.get("parent_fd"))

    def test_first_descriptor_must_match_the_pin(self):
        from colvia.platforms import posix
        from types import SimpleNamespace
        with self.request():
            snap = self.scan()
            old = posix.descriptor_location

            def mismatch(path, fd):
                observed, native = old(path, fd)
                return SimpleNamespace(volume=observed.volume, file_id="different"), native

            with patch.object(posix, "descriptor_location", mismatch):
                self.assertNotIn("content", self.read(snap, self.a))
            self.assertIsNone(k._PORTAL_READ.get().local_parent)
            for bad in (None, 1, [], {}, {"path": 4}):
                self.assertFalse(k._portal_child(self.a, self.f.root, bad))

    def test_home_and_symlinked_ancestor_are_rejected(self):
        link = self.f.root / "linked"
        link.symlink_to(self.f.docs, target_is_directory=True)
        with self.assertRaises(RecordError):
            k._checked_child(link / self.a.name, self.f.entry.home.root)
        with self.assertRaises(RecordError):
            k._checked_child(self.a, self.f.docs)
        variant = self.f.docs.with_name(self.f.docs.name.swapcase())
        if variant.exists() and variant.samefile(self.f.docs):
            with self.assertRaises(RecordError):
                k._checked_child(variant / self.a.name, self.f.docs)

    def test_external_folder_keeps_its_own_checks(self):
        outside = self.f.root.parent / "External"
        outside.mkdir()
        note = outside / "record.md"
        note.write_text("Public example")
        self.f.approved("--external-folder", str(outside))
        with self.request():
            snap = self.scan()
            self.assertEqual("Public example", self.read(snap, note)["content"])
            self.assertIsNone(k._PORTAL_READ.get().local_parent)
