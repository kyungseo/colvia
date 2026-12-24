"""Exercise one project-owned registration for two host settings."""
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from colvia.codec import RecordError
from colvia.knowledge_chat import codex_section, configure, setup, setup_hint
import test_knowledge_portal_setup_catalog as catalog_cases


class CombinedSetupTests(unittest.TestCase):
    def setUp(self):
        self.fixture = catalog_cases.SetupCatalogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.entry = self.fixture.entry
        self.candidate = self.fixture.candidate
        self.cli = self.fixture.cli

    def test_register_both_preserves_host_approval_and_previous_bytes(self):
        codex = self.root / ".codex/config.toml"
        codex.parent.mkdir()
        codex_start = b'# keep this comment\r\napproval_policy = "on-request"\r\n'
        codex.write_bytes(codex_start)
        claude = self.root / ".mcp.json"
        claude.write_text('{"mcpServers":{"other":{"command":"existing"}}}')
        profile = self.root / ".claude/settings.local.json"
        profile.parent.mkdir()
        profile.write_text('{"permission":{"example":"keep"}}')
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            preview = self.cli("chat-setup")
            self.assertEqual(["ready", "ready"], [r["state"] for r in preview["settings"]])
            apply = self.cli("chat-setup", "--receipt", preview["receipt"])
            self.assertEqual("registered", apply["state"])
            self.assertTrue(codex.read_bytes().startswith(codex_start))
            self.assertIn('"existing"', claude.read_text())
            self.assertEqual('{"permission":{"example":"keep"}}', profile.read_text())
            def stamps():
                return [(item.stat().st_ino,item.stat().st_mtime_ns,item.read_bytes()) for item in (codex,claude)]

            before = stamps()
            already = self.cli("chat-setup")
            self.assertEqual("already-registered", already["state"])
            self.assertEqual("already-registered", self.cli("chat-setup","--receipt",already["receipt"])["state"])
            self.assertEqual(before, stamps())
            self.assertEqual("already-registered", self.cli("chat-setup", "--client", "claude")["state"])
            self.assertIn(r".\colvia.cmd knowledge chat-setup", setup_hint("windows"))
            self.assertIn("./colvia knowledge chat-setup", setup_hint("macos"))

    def test_rebind_refreshes_only_known_registrations_and_rejects_foreign_home(self):
        import json

        codex = self.root / ".codex/config.toml"
        codex.parent.mkdir()
        claude = self.root / ".mcp.json"
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            current = json.loads(configure(self.entry, self.root, "claude"))
            project, _, workspace = current["args"][-1].split(":")
            old = {**current, "args":[*current["args"][:-1], f"{project}:{uuid4()}:{workspace}"]}
            prefix = b'# keep\r\n[projects.example]\r\ntrust_level = "trusted"\r\n\r\n'
            old_toml = codex_section(old).replace("\n","\r\n").encode()
            codex.write_bytes(prefix + old_toml)
            claude.write_text(json.dumps({"mcpServers":{"colvia_knowledge":old,"unrelated":{"command":"other"}}}))
            ready = self.cli("chat-setup")
            self.cli("chat-setup", "--receipt", ready["receipt"])
            self.assertEqual(prefix + codex_section(current).replace("\n","\r\n").encode(), codex.read_bytes())
            servers = json.loads(claude.read_bytes())["mcpServers"]
            self.assertEqual({"colvia_knowledge":current,"unrelated":{"command":"other"}}, servers)
            servers["colvia_knowledge"]["command"] = str(self.root/"foreign"/"colvia")
            claude.write_text(json.dumps({"mcpServers":servers}))
            before = codex.read_bytes(), claude.read_bytes()
            with self.assertRaisesRegex(RecordError, "knowledge-chat-settings-conflict"):
                setup(self.entry, self.root)
            self.assertEqual(before, (codex.read_bytes(),claude.read_bytes()))

    def test_management_lock_excludes_competing_writer_until_registration_finishes(self):
        files = self.entry.home.files
        lock = self.entry.home.root / "management.lock"
        paths = {self.root / ".codex/config.toml", self.root / ".mcp.json"}
        checked = set()
        original = files.create

        def create(path, data, *args, **kwargs):
            if Path(path) in paths:
                with self.assertRaisesRegex(RecordError, "lifecycle-busy"):
                    with files.exclusion(lock, shared=True, timeout=0):
                        self.fail("registration released the exclusive lock before writing")
                checked.add(Path(path))
            return original(path, data, *args, **kwargs)

        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            receipt = setup(self.entry, self.root)["receipt"]
            with files.exclusion(lock):
                with self.assertRaisesRegex(RecordError, "lifecycle-busy"):
                    setup(self.entry, self.root, receipt=receipt)
            self.assertFalse(any(p.exists() for p in paths))
            with patch.object(files, "create", side_effect=create):
                setup(self.entry, self.root, receipt=receipt)
            self.assertEqual(paths, checked)
            self.assertEqual("already-registered", setup(self.entry, self.root)["state"])

    def test_unreadable_after_partial_setup_releases_lock_without_claiming_success(self):
        from colvia.knowledge_chat import read_configuration
        files = self.entry.home.files
        lock = self.entry.home.root / "management.lock"
        first, second = self.root / ".codex/config.toml", self.root / ".mcp.json"
        original = files.create
        failed = False

        def create(path, data, *args, **kwargs):
            nonlocal failed
            if Path(path) == second:
                failed = True
                raise OSError("synthetic write failure")
            return original(path, data, *args, **kwargs)

        def read(owner, path):
            if failed and Path(path) == first:
                with self.assertRaisesRegex(RecordError, "lifecycle-busy"):
                    with files.exclusion(lock, shared=True, timeout=0):
                        self.fail("lock released while checking the interrupted write")
                raise OSError("synthetic verification failure")
            return read_configuration(owner, path)

        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            token = setup(self.entry, self.root)["receipt"]
            with patch.object(files, "create", side_effect=create), patch(
                    "colvia.knowledge_chat.read_configuration", side_effect=read):
                value = setup(self.entry, self.root, receipt=token)
            self.assertEqual("verification-required", value["outcome"])
            self.assertEqual(["unconfirmed", "not-applied"], [row["state"] for row in value["settings"]])
            with files.exclusion(lock, timeout=0):
                saved = first.read_bytes()
                self.assertFalse(second.exists())
            fresh = setup(self.entry, self.root)["receipt"]
            self.assertEqual("registered", setup(self.entry, self.root, receipt=fresh)["state"])
            self.assertEqual(saved, first.read_bytes())

    def test_partial_apply_reports_per_file_and_fresh_preview_converges(self):
        codex = self.root / ".codex/config.toml"
        claude = self.root / ".mcp.json"
        original = self.entry.home.files.create
        def create(path, data, *args, **kwargs):
            if Path(path) == claude:
                raise OSError("synthetic interruption")
            return original(path,data,*args,**kwargs)
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            preview = setup(self.entry,self.root)
            with patch.object(self.entry.home.files,"create",side_effect=create):
                result = setup(self.entry,self.root,receipt=preview["receipt"])
            self.assertEqual("unconfirmed",result["state"])
            self.assertEqual(["registered","not-applied"],[r["state"] for r in result["settings"]])
            self.assertTrue(codex.is_file())
            self.assertFalse(claude.exists())
            with self.assertRaisesRegex(RecordError, "knowledge-chat-setup-stale"):
                setup(self.entry,self.root,receipt=preview["receipt"])
            fresh = setup(self.entry,self.root)
            self.assertEqual(["already-registered","ready"],[r["state"] for r in fresh["settings"]])
            self.assertEqual("registered",setup(self.entry,self.root,receipt=fresh["receipt"])["state"])

    def test_preflight_change_in_claude_does_not_write_codex(self):
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            preview = setup(self.entry,self.root)
            claude = self.root / ".mcp.json"
            claude.write_text('{"mcpServers":{"other":{"command":"user-changed"}}}')
            with self.assertRaisesRegex(RecordError, "knowledge-chat-setup-stale"):
                setup(self.entry,self.root,receipt=preview["receipt"])
            self.assertFalse((self.root/".codex/config.toml").exists())



    def test_symlinked_claude_settings_cannot_apply_either_registration(self):
        data = self.root / "external-settings.json"
        original = '{"mcpServers":{"other":{"command":"existing"}}}'
        data.write_text(original)
        (self.root / ".mcp.json").symlink_to(data)
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            with self.assertRaises((RecordError, OSError)):
                setup(self.entry, self.root)
        self.assertFalse((self.root / ".codex/config.toml").exists())
        self.assertEqual(original, data.read_text())


    def test_single_host_receipt_leaves_other_host_untouched(self):
        other = self.root / ".mcp.json"
        other.write_text('{"mcpServers":{"unrelated":{"command":"local"}}}')
        before = other.read_bytes(), other.stat().st_mtime_ns
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            preview = self.cli("chat-setup","--client","codex")
            applied = self.cli("chat-setup","--client","codex","--receipt",preview["receipt"])
        self.assertEqual(("codex","registered"),(applied["client"],applied["state"]))
        self.assertEqual(before,(other.read_bytes(),other.stat().st_mtime_ns))

    def test_hand_edited_stale_entry_is_never_replaced(self):
        import json
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.candidate, {})):
            actual = json.loads(configure(self.entry,self.root,"claude"))
            project,_,workspace = actual["args"][-1].split(":")
            actual["args"][-1] = f"{project}:{uuid4()}:{workspace}"
            actual["env"] = {"PERSONAL": "keep"}
            existing = self.root/".mcp.json"
            existing.write_text(json.dumps({"mcpServers":{"colvia_knowledge":actual}}))
            raw=existing.read_bytes()
            with self.assertRaisesRegex(RecordError,"knowledge-chat-settings-conflict"):
                setup(self.entry,self.root)
            self.assertEqual(raw,existing.read_bytes())
            self.assertFalse((self.root/".codex/config.toml").exists())
