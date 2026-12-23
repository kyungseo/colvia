"""Project status is an independent opt-in, even in a connected portal chat."""
from contextlib import chdir, redirect_stdout, redirect_stderr
from pathlib import Path
from io import BytesIO, StringIO
import json
import sys
import tomllib
import unittest
from unittest.mock import patch

from colvia import knowledge_chat as portal, status_chat as status
from colvia.cli import main
from colvia.codec import RecordError
import test_knowledge_portal_setup_catalog as fixtures


class StatusChatTests(unittest.TestCase):
    def setUp(self):
        sample = fixtures.SetupCatalogTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.entry, self.root, self.binding = sample.entry, sample.root, sample.binding
        self.enterContext(chdir(self.root))
        self.enterContext(patch("colvia.project_setup.ProjectSetup._entry", return_value=(sample.candidate, {})))
        self.cfg = self.root / ".codex/config.toml"
        self.client = status.Status(self.entry, self.binding)

    def register(self, receipt=None, remove=False):
        return portal.setup(self.entry, self.root, "codex", receipt=receipt,
                            status_action="remove" if remove else "register")

    def enable(self):
        preview = self.register()
        self.assertEqual("ready", preview["state"])
        self.assertEqual("registered", self.register(preview["receipt"])["state"])

    def query(self):
        return self.client.call({"name": status.NAME, "arguments": {}})

    def denied(self):
        result = self.query()
        self.assertTrue(result["isError"])
        self.assertNotIn("structuredContent", result)
        self.assertNotIn("secret", str(result))
        self.assertNotIn(str(self.root), str(result))

    def test_independent_receipts_and_disconnect(self):
        self.denied()
        a = portal.setup(self.entry, self.root, "codex")
        b = self.register()
        self.assertFalse(self.cfg.exists())
        with self.assertRaisesRegex(RecordError, "stale"):
            self.register(a["receipt"])
        with self.assertRaisesRegex(RecordError, "stale"):
            portal.setup(self.entry, self.root, "codex", receipt=b["receipt"])
        portal.setup(self.entry, self.root, "codex", receipt=a["receipt"])
        keep = self.cfg.read_bytes()
        self.denied()
        with self.assertRaisesRegex(RecordError, "stale"):
            self.register(b["receipt"])
        self.enable()
        servers = tomllib.loads(self.cfg.read_text())["mcp_servers"]
        self.assertEqual(servers[status.SERVER]["enabled_tools"], [status.NAME])
        self.assertEqual(servers[portal.SERVER_NAME]["enabled_tools"], [portal.TOOL_NAME])
        self.assertFalse((self.root / ".mcp.json").exists())
        self.assertIn("structuredContent", self.query())
        before = self.cfg.read_bytes()
        detach = self.register(remove=True)["receipt"]
        self.cfg.write_bytes(before + b"# user setting\n")
        with self.assertRaisesRegex(RecordError, "stale"):
            self.register(detach, remove=True)
        self.register(self.register(remove=True)["receipt"], remove=True)
        self.assertEqual(self.cfg.read_bytes(), keep + b"# user setting\n")
        self.denied()

    def test_same_server_checks_live_git_slot_and_workspace_each_time(self):
        self.enable()
        with patch.object(self.entry, "workspace", wraps=self.entry.workspace) as opened:
            self.assertIn("structuredContent", self.query())
            opened.assert_called_once_with(self.root, readonly=True, allow_registration=False, observe_git=True)
        with patch("colvia.managed_entry.observation_git_for", side_effect=RecordError("secret")):
            self.denied()
        with patch("colvia.managed_entry.require_registered", side_effect=RecordError("workspace-registration-required")):
            self.denied()
        self.assertIn("structuredContent", self.query())
        slot = self.entry.lease.verified
        Path(slot.product).write_bytes(b"mismatch")
        self.denied()

    def test_second_project_and_disconnection(self):
        self.enable()
        self.assertIn("structuredContent", self.query())
        wrong = self.binding[:-1] + ("00000000-0000-0000-0000-000000000000",)
        with patch.object(self.client, "binding", wrong):
            self.denied()
        with chdir(self.root / "docs"):
            self.denied()
        (self.root / ".colvia-link.json").unlink()
        self.denied()

    def test_settings_revoked_during_read(self):
        self.enable()
        original = status.resume_status

        def revoke(*args):
            value = original(*args)
            self.cfg.write_bytes(b"")
            return value

        with patch.object(status, "resume_status", revoke):
            self.denied()
        self.denied()

    def test_links_and_conflicts_preserve_user_settings(self):
        self.cfg.parent.mkdir()
        other = self.root / "docs/config.toml"
        other.write_bytes(b"# user\n")
        self.cfg.symlink_to(other)
        with self.assertRaises(RecordError):
            self.register()
        self.denied()
        self.cfg.unlink()
        self.cfg.parent.rmdir()
        self.cfg.parent.symlink_to(other.parent)
        with self.assertRaises(RecordError):
            self.register()
        self.denied()
        self.assertEqual(other.read_bytes(), b"# user\n")
        self.cfg.parent.unlink()
        self.cfg.parent.mkdir()
        conflict = b'[mcp_servers.colvia_status]\ncommand="foreign"\n'
        self.cfg.write_bytes(conflict)
        with self.assertRaises(RecordError):
            self.register()
        self.denied()
        self.assertEqual(self.cfg.read_bytes(), conflict)

    def test_only_fixed_tool_never_opens_portal_or_reads_on_bad_arguments(self):
        with patch.object(self.client, "lookup") as lookup:
            for args in (None, False, [], {"root": "/"}, {"cursor": "a"}, {"work": "a"},
                         {"command": "accept"}, {"view": "scope"}):
                self.assertTrue(self.client.call({"name": status.NAME, "arguments": args})["isError"])
            self.assertTrue(self.client.call({"name": portal.TOOL_NAME})["isError"])
            lookup.assert_not_called()
        self.enable()
        reqs = [("initialize", {"protocolVersion": portal.PROTOCOL}), ("tools/list", {}),
                ("tools/call", {"name": portal.TOOL_NAME}), ("tools/call", {"name": status.NAME})]
        raw = "".join(json.dumps(dict(id=i, method=m, params=params, jsonrpc="2.0"))+"\n"
                      for i, (m, params) in enumerate(reqs))
        output = StringIO()
        with patch.object(sys, "stdin") as stdin, redirect_stdout(output):
            stdin.buffer = BytesIO(raw.encode())
            self.assertEqual(0, status.serve(self.entry, ":".join(self.binding)))
        init, tools, bad, ok = [json.loads(line)["result"] for line in output.getvalue().splitlines()]
        self.assertEqual(init["serverInfo"]["name"], "colvia-status")
        self.assertEqual(tools["tools"], [status.TOOL])
        self.assertTrue(bad["isError"])
        self.assertFalse(ok["structuredContent"]["current"]["partial"])

    def test_anonymous_projection_preserves_page_gaps(self):
        row = {"title": "secret", "work": "secret", "submission": "secret", "revision": 3}
        a = dict(items=[dict(row, group="review")], partial=False, next="secret")
        b = dict(items=[dict(row, group="previously-accepted", last_accepted=dict(row, revision=2)),
                        dict(row, group="accepted")], partial=True, next=None)
        view = status.summary(dict(current=a, accepted=b))
        self.assertNotIn("secret", str(view))
        self.assertTrue(view["current"]["partial"] and view["accepted"]["partial"])
        self.assertEqual(1, view["current"]["counts"]["review"])
        self.assertEqual([2,3], [r["revision"] for r in view["accepted"]["revisions"]])
        b["items"][1]["revision"] = True
        with self.assertRaises(RecordError):
            status.summary(dict(current=a, accepted=b))

    @unittest.skipUnless(sys.platform == "darwin", "Mac only")
    def test_managed_commands_are_separate(self):
        def command(*args):
            with redirect_stdout(StringIO()) as stream:
                rc = main(["--json", "project", "status-setup", *args], entry=self.entry)
                self.assertEqual(0, rc, stream.getvalue())
                return json.loads(stream.getvalue())
        for options, state in (([], "registered"), (["--remove"], "removed")):
            preview = command(*options)
            self.assertEqual(status.NAME, preview["tool"])
            self.assertEqual(state, command(*options, "--receipt", preview["receipt"])["state"])
        with patch.object(self.entry, "workspace") as workspace:
            self.assertEqual(2, main(["--root",str(self.root),"project","status-mcp","x"], entry=self.entry))
            workspace.assert_not_called()

    def test_crlf_status_first_then_portal_and_explicit_rebinding(self):
        from uuid import uuid4
        self.cfg.parent.mkdir()
        prefix = b'# keep\r\n[projects.sample]\r\ntrust_level = "trusted"\r\n'
        self.cfg.write_bytes(prefix)
        self.enable()
        registered = self.cfg.read_bytes()
        self.assertTrue(registered.startswith(prefix))
        self.assertNotIn(b"\n", registered.replace(b"\r\n", b""))
        ticket = portal.setup(self.entry, self.root, "codex")
        portal.setup(self.entry, self.root, "codex", receipt=ticket["receipt"])
        self.assertTrue(self.cfg.read_bytes().startswith(registered))
        before = self.cfg.read_bytes()
        old = before.replace(":".join(self.binding).encode(),
                             ":".join((self.binding[0], str(uuid4()), self.binding[2])).encode())
        self.cfg.write_bytes(old)
        self.denied()
        ticket = portal.setup(self.entry, self.root, "codex")
        portal.setup(self.entry, self.root, "codex", receipt=ticket["receipt"])
        self.assertTrue(self.cfg.read_bytes().startswith(old[:len(registered)]))
        self.denied()
        self.enable()
        self.assertEqual(before, self.cfg.read_bytes())
        self.assertIn("structuredContent", self.query())
        with patch("colvia.project_setup.ProjectSetup._entry", return_value=(self.root / "foreign", {})):
            self.denied()
            for remove in (False, True):
                with self.assertRaises(RecordError):
                    self.register(remove=remove)
        self.assertEqual(before, self.cfg.read_bytes())

    def test_locks_released_and_old_guide_recognized(self):
        from colvia import guide_blocks, project_setup
        self.assertNotEqual(project_setup.BLOCK, project_setup.SIGNED_BLOCK)
        self.assertIn(status.NAME.encode(), project_setup.BLOCK)
        self.assertTrue(guide_blocks.recognized(project_setup.SIGNED_BLOCK))
        self.enable()
        for _ in range(2):
            self.assertIn("structuredContent", self.query())
            for lock in ("management.lock", "runtime/runtime.lock"):
                with self.entry.home.files.exclusion(self.entry.home.root / lock, timeout=0):
                    pass
        self.register(self.register(remove=True)["receipt"], remove=True)
        self.assertEqual(b"", self.cfg.read_bytes())

    @unittest.skipUnless(sys.platform == "darwin", "Mac only")
    def test_exact_entry_and_platform(self):
        argv = ["project", "status-mcp", ":".join(self.binding)]
        with patch.object(status, "serve", return_value=0) as serve:
            self.assertEqual(0, main(argv, entry=self.entry))
            serve.assert_called_once_with(self.entry, argv[-1])
        with patch("colvia.cli.sys.platform", "win32"), redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit) as rejected:
                main(argv, entry=self.entry)
            self.assertEqual(rejected.exception.code, 2)
