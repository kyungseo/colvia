"""Request boundaries for local CLI reads and native notification delivery."""
from contextlib import closing, redirect_stdout
from contextvars import copy_context
from io import StringIO
import json
import unittest
from unittest.mock import Mock, patch

from colvia import cli, knowledge
from colvia.codec import RecordError
from colvia.managed_entry import ManagedAuthority, single_pass_slots
from colvia.storage.windows import NoticeReaderFiles, WindowsFiles
from colvia.updates.slots import RuntimeSlots

import test_foundation_notices as notices
import test_foundation_windows_notices as windows
import test_foundation_windows_payload as payload
import test_knowledge_continuity as cases


class LocalReads(unittest.TestCase):
    def setUp(self):
        case = self.case = cases.ContinuityTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.file = case.docs / "plan.md"
        self.file.write_text("# Plan\n\nMauve orchard.\n")
        case.approve("--folder", "docs")

    def test_one_binding_per_command_and_new_request_reads_fresh_data(self):
        owner = ManagedAuthority.store
        opened = []

        def track(authority, **kwargs):
            self.assertTrue(kwargs["readonly"])
            opened.append(authority)
            return owner(authority, **kwargs)

        with patch.object(ManagedAuthority, "store", track):
            for args in (("search", "orchard"), ("source", "--query", "orchard"),
                         ("scope", "--file", "docs/plan.md")):
                opened.clear()
                result = self.case.cli(*args)
                self.assertEqual(1, len(opened), args)
                if args[0] == "scope":
                    self.assertEqual("included", result["status"])
                else:
                    self.assertIn("orchard", json.dumps(result))
            self.file.write_text("# New\n\nCobalt orchard.\n")
            self.assertIn("Cobalt", json.dumps(self.case.cli("search", "Cobalt")))

    def test_changed_root_refuses_output_and_discards_context(self):
        case = self.case
        original = knowledge.Snapshot.lookup

        def changed(snapshot, *args, **kw):
            result = original(snapshot, *args, **kw)
            with knowledge.read_store(snapshot.service.authority) as store:
                store.root = Mock(return_value=Mock(ref=object()))
            return result

        with patch.object(knowledge.Snapshot, "lookup", changed), redirect_stdout(StringIO()) as out:
            rc = cli.main(["--root", str(case.root), "--json", "knowledge", "search", "orchard"],
                          entry=case.entry)
        self.assertNotEqual(0, rc)
        self.assertNotIn("Mauve", out.getvalue())
        self.assertEqual("list-changed", json.loads(out.getvalue())["error"])
        self.assertTrue(case.cli("search", "orchard")["results"])

    def test_exact_authority_only_and_no_borrow_after_exception(self):
        case = self.case
        authority, store, _ = case.entry.workspace(case.root, readonly=True, allow_registration=False)
        other, second, _ = case.entry.workspace(case.root, readonly=True, allow_registration=False)
        second.close()
        with closing(store):
            with self.assertRaises(ValueError), knowledge.knowledge_read(authority, store):
                with knowledge.read_store(authority) as same, knowledge.read_store(other) as separate:
                    self.assertIs(store, same)
                    self.assertIsNot(store, separate)
                    copied = copy_context()
                raise ValueError("abandoned lookup")

            def fresh():
                with knowledge.read_store(authority) as reopened:
                    self.assertIsNot(store, reopened)
            fresh()
            copied.run(fresh)


class NoticeReads(unittest.TestCase):
    def test_no_read_lock_at_port_and_no_duplicate_after_ambiguous_send(self):
        case = notices.NoticeTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        case.finish()
        port = notices.RecordingPort(fail=True)
        seen = []

        def check(_):
            seen.append(case.store.db.in_transaction)

        def emit(event):
            check(event)
            raise OSError("lost acknowledgement")

        port.check = check
        port.emit = emit
        with patch.object(case.store, "_transaction", wraps=case.store._transaction) as tx:
            value = case.notices.emit(operation="once", delivery="handoff", port=port)
            self.assertEqual("unknown", value["notification"])
            self.assertLess(tx.call_count, 100)
            tx.reset_mock()
            self.assertFalse(case.details()["click_accepts"])
            self.assertLess(tx.call_count, 100)
        with self.assertRaisesRegex(RecordError, "already-attempted"):
            case.notices.emit(operation="twice", delivery="handoff", port=port)
        self.assertEqual([False, False], seen)

    def test_native_slot_is_checked_again_after_prepare(self):
        case = windows.WindowsNoticeTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        port = case.port()
        port.change(enable=True)
        with patch("colvia.managed_entry.single_pass_slots", wraps=single_pass_slots) as factory:
            port.check(port.receiver_identity)
            with patch.object(case.home.slots, "verify", side_effect=RecordError("changed-runtime")):
                with self.assertRaisesRegex(RecordError, "changed-runtime"):
                    port.emit_bound("1" * 32, "2" * 64)
            self.assertEqual(2, factory.call_count)

    def test_single_pass_receiver_detects_same_size_replacement(self):
        case = windows.WindowsNoticeTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        port = case.port()
        port.change(enable=True)
        slots = case.home.slots
        selected = slots.selection()[1]["selected"]
        verified = slots.verify(selected)
        location = slots.root / "slots" / verified.slot
        manifest = (location / "manifest.json").read_bytes()
        files = WindowsFiles(api=payload.NativeIdentityDouble())
        files.read = slots.files.read
        readers = []

        # Use the real pinned verifier on synthetic bytes. Only the platform
        # manifest selection and native handle API are replaced here.
        def verify(reader, value):
            self.assertEqual(selected, value)
            self.assertIs(type(reader.files), NoticeReaderFiles)
            readers.append(reader.files)
            reader.files.verify_runtime_inventory(
                location, json.loads(manifest)["inventory"], manifest, verified.manifest_sha256)
            return verified

        with patch.object(slots, "files", files), patch.object(slots, "os_name", "windows"), \
                patch.object(RuntimeSlots, "verify", verify), \
                patch.object(NoticeReaderFiles, "_stream_handle", payload.FileDouble._stream_handle):
            port.check(port.receiver_identity)
            target = location / "bin" / "colvia"
            target.write_bytes(b"x" * target.stat().st_size)
            with self.assertRaisesRegex(RecordError, "slot-inventory-mismatch"):
                port.emit_bound("1" * 32, "2" * 64)
        self.assertEqual(2, len(readers))
        self.assertIsNot(readers[0], readers[1])

        class CustomFiles(WindowsFiles):
            pass
        slots = RuntimeSlots(case.home.root, os_name="windows", architecture="x64",
                             files=CustomFiles(api=object()))
        self.assertIs(slots, single_pass_slots(slots))
        slots.files = WindowsFiles(api=object())
        a, b = single_pass_slots(slots), single_pass_slots(slots)
        self.assertIs(type(a.files), NoticeReaderFiles)
        self.assertIsNot(a.files, b.files)
