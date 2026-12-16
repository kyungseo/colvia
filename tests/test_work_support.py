from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia import cli
from colvia.codec import RecordError
from colvia.storage.files import platform_files
from colvia.scope_addition import PathRefusal
from colvia.work_interruption import error_status
from colvia.work_support import render, report
from test_foundation_work import WorkFixture


_SECRET = (
    "sample-private-work-id", "PRIVATE-TEST-TITLE", "/private/project/notes.md",
    "WORK-BODY-CANARY", "ACCOUNT-CANARY@example.invalid", "TOKEN-CANARY",
    "RAW-LOG-CANARY", "DIRECTORY-CANARY", "scoped-git-account-canary",
)
_WORK, _TITLE, _PATH, _BODY, _ACCOUNT, _TOKEN, _LOG, _DIRECTORY, _CODE = _SECRET


class SupportDraftTests(unittest.TestCase):
    def assert_private(self, value):
        output = json.dumps(value, ensure_ascii=False) + render(value)
        for item in _SECRET:
            self.assertNotIn(item, output)

    def test_long_work_stop_and_runtime_change_provide_bilingual_next_actions(self):
        from colvia.presentation import failure, human_group_workers
        status = {'group':'pair','workers':{'a':{'reason':'windows-provider-output-closed'}},
                  'worker_outcomes':{'a':{'new_review':False,'next_action':'inspect-work'}}}
        for language, messages, guidance in (
            ('en',('Original files unchanged','No new review','connection closed','same journal'), 'approve a new plan'),
            ('ko',('원본 미반영','새 검토판 없음','통신이 종료','같은 기록 위치'), '새 계획을 검토하고 승인'),
        ):
            with (self.subTest(language=language),
                  patch('colvia.ui_language.ui_language',return_value=language),
                  patch('colvia.presentation.ui_language',return_value=language)):
                for message in messages:
                    self.assertIn(message,human_group_workers(status))
                self.assertIn(guidance,failure('scoped-git-codex-runtime-changed'))

    def test_protected_partial_and_previous_review_keep_only_fixed_status(self):
        raw = {"state": "effect", "work": _WORK, "title": _TITLE, "reviewed": {_PATH: _BODY},
               "account": _ACCOUNT, "token": _TOKEN, "log": _LOG,
               "interruption": {"stage": "apply", "project_application": "partial", "execution_status": "unknown",
                                "first_failure": "scoped-git-codex-work-unproven",
                                "first_failure_step": _CODE, "new_review": "none", "next_action": "inspect-application",
                                "previous_review": {"revision": 514724, "command": _PATH},
                                "changes": {"items": [_PATH]}, "action_command": _WORK},
               "pseudonym_status": {"local_restoration": "saved", "local_file": _PATH}}
        value = report(raw, mode="protected", channel="bug", language="ko",
                       os_name="windows", architecture="x64", sequence=19)
        self.assert_private(value)
        self.assertEqual(value["visibility"], "public")
        self.assertTrue(value["destination"].endswith("/issues"))
        diagnosis = value["diagnosis"]
        self.assertEqual(diagnosis["project_application"], "partial")
        self.assertEqual(diagnosis["earlier_review"], "available")
        self.assertEqual(diagnosis["new_review"], "none")
        self.assertEqual(diagnosis["first_failure"], "scoped-git-codex-work-unproven")
        self.assertNotIn("first_failure_step", diagnosis)
        self.assertIn("파일별 반영 상태", value["next_step"])
        self.assertEqual(diagnosis["local_restoration"], "saved")
        self.assertIn("로컬 원복본 · 저장됨", render(value))
        self.assertNotIn("local restoration", value["draft"]["body"])
        self.assertNotIn("원복", value["draft"]["body"])
        self.assertNotIn("514724", json.dumps(value))
        self.assertEqual(value["environment"]["release_sequence"], 19)

    def test_windows_pseudonym_report_keeps_fixed_callback_failure(self):
        for step in ("dynamic-tool-notification", "edit-notification-arguments", _TOKEN):
            with self.subTest(step=step):
                raw = {"state": "abandoned", "interruption": {
                    "stage": "edit", "project_application": "not-applied", "new_review": "none",
                    "execution_status": "closed", "next_action": "start-new-work",
                    "first_failure": "scoped-git-codex-file-callback-unproven",
                    "first_failure_step": step, "details": _PATH,
                }}
                result = report(raw, mode="protected", channel="bug", language="ko")
                self.assert_private(result)
                self.assertEqual(result["diagnosis"]["first_failure"],
                                 "scoped-git-codex-file-callback-unproven")
                self.assertEqual(result["diagnosis"].get("first_failure_step"),
                                 None if step == _TOKEN else step)

    def test_private_route_and_unconfirmed_restoration(self):
        value = report({"state": "start", "interruption": {"new_review": "unknown", "stage": _TOKEN,
                            "project_application": "check-required", "next_action": _BODY,
                            "first_failure": _CODE, "previous_review": {"revision": True}},
                        "pseudonym_status": {"local_restoration": _BODY}},
                       mode="protected", channel="security", language="en", os_name=_ACCOUNT,
                       architecture=_DIRECTORY, sequence=True)
        self.assert_private(value)
        self.assertTrue(value["destination"].endswith("/security/advisories/new"))
        self.assertEqual(value["visibility"], "private")
        self.assertNotIn("release_sequence", value["environment"])
        self.assertEqual(value["diagnosis"]["new_review"], "unknown")
        self.assertEqual(value["diagnosis"]["project_application"], "check-required")
        self.assertEqual(value["diagnosis"]["earlier_review"], "unknown")
        self.assertNotIn("local_restoration", value["diagnosis"])
        self.assertNotIn("first_failure", value["diagnosis"])
        self.assertIn("submit it yourself", render(value))

    def test_draft_route_reads_protected_view_once_and_has_no_write_or_network(self):
        store = Mock()
        entry = SimpleNamespace(workspace=Mock(return_value=(object(), store, object())),
                                home=SimpleNamespace(os_name="macos", architecture="arm64"),
                                lease=SimpleNamespace(hold=nullcontext, verified=SimpleNamespace(sequence=15)))
        command = ["--json", "work", "report-draft", _WORK, "--kind", "protected",
                   "--channel", "security", "--language", "en"]
        stdout = StringIO()
        with patch.object(cli, "dispatch", return_value={"state": "abandoned", "work": _WORK}) as view,              patch("socket.create_connection", side_effect=AssertionError("network attempted")),              patch("webbrowser.open", side_effect=AssertionError("browser attempted")), redirect_stdout(stdout):
            self.assertEqual(cli.main(command, entry=entry), 0)
        self.assertEqual(entry.workspace.call_count, 1)
        self.assertEqual(entry.workspace.call_args.kwargs, {"readonly": True, "allow_registration": False})
        self.assertEqual(view.call_count, 1)
        query = view.call_args.args[0]
        self.assertEqual((query.group, query.action, query.work, query.revision), ("scoped-git", "view", _WORK, None))
        store.close.assert_called_once_with()
        value = json.loads(stdout.getvalue())
        self.assert_private(value)
        self.assertEqual(value["source_status"], "available")

    def test_draft_dispatches_to_protected_metadata_without_paging_options(self):
        store = Mock()
        scoped = Mock()
        scoped.view.return_value = {"state":"abandoned","work":_WORK}
        entry = SimpleNamespace(workspace=Mock(return_value=(object(),store,object())),
                                home=SimpleNamespace(os_name="macos",architecture="arm64"),
                                lease=SimpleNamespace(hold=nullcontext,verified=SimpleNamespace(sequence=15)))
        command = ["--json","work","report-draft",_WORK,"--kind","protected",
                   "--channel","security","--language","en"]
        output = StringIO()
        with (
            patch("colvia.scoped_git.ScopedGitWork",return_value=scoped),
            patch("colvia.managed_scoped_git.managed_service",return_value=scoped),
            redirect_stdout(output),
        ):
            self.assertEqual(cli.main(command,entry=entry),0)
        scoped.view.assert_called_once_with(_WORK,None)
        scoped.view_content.assert_not_called()
        self.assert_private(json.loads(output.getvalue()))

    def test_lookup_failure_never_formats_internal_error(self):
        args = ["--json", "work", "report-draft", _WORK, "--kind", "ordinary", "--channel", "security"]
        for error in (PathRefusal(_CODE, _PATH), RecordError(_CODE), RuntimeError(_LOG)):
            entry = SimpleNamespace(workspace=Mock(side_effect=error))
            stdout = StringIO()
            with redirect_stdout(stdout):
                self.assertEqual(cli.main(args, entry=entry), 2)
            value = json.loads(stdout.getvalue())
            self.assert_private(value)
            self.assertEqual(value["source_status"], "unavailable")
            self.assertEqual(value["diagnosis"]["new_review"], "unknown")
            self.assertIn("기존 Work 상태를 확인하지 못했습니다", render(value))


class OrdinaryDraftTests(WorkFixture, unittest.TestCase):
    def test_paused_state_remains_confirmed_in_a_redacted_support_draft(self):
        self.start(_WORK)
        flags = ['--reason',_TOKEN]

        def lifecycle(action, decision, *options):
            parser = cli.parser(managed=True)
            args = parser.parse_args(['ordinary','lifecycle-'+action,_WORK,decision,*flags,*options])
            return cli.dispatch(args,self.store,self.workspace)

        pause = lifecycle('preview','pause')
        lifecycle('apply','pause','--receipt',pause['receipt'])
        root = self.store.root().ref
        view = self.service.view(_WORK)
        self.assertEqual('paused',view['state'])
        for language, label in (('ko','Work 상태 · 일시정지'), ('en','Work state · Paused')):
            with self.subTest(language=language):
                value = report(view,mode='ordinary',channel='bug',language=language)
                self.assertEqual('paused',value['diagnosis']['work_state'])
                self.assertIn(label,render(value))
                self.assertIn('- work state · `paused`',value['draft']['body'])
                self.assertNotIn(_TOKEN,json.dumps(value,ensure_ascii=False)+render(value))
        self.assertEqual(root,self.store.root().ref)

    def test_start_edited_file_and_failed_submit_reuse_the_recorded_comparison(self):
        self.start(_WORK)
        (self.root / "report.md").write_text(_BODY)
        (self.root / "source.csv").write_text(_PATH)
        authority = SimpleNamespace(root=self.root.parent, files=platform_files())
        try:
            self.submit(_WORK)
        except RecordError as refused:
            self.assertEqual(refused.code, "outside-scope-change")
            error_status(authority, self.service, _WORK, "submit", refused.code, refused.details)
        else:
            self.fail("The ordinary submission should stop on the outside change")
        before = self.store.root().ref
        args = cli.parser(managed=True).parse_args(["work", "report-draft", _WORK, "--kind", "ordinary",
                                                  "--channel", "bug", "--language", "ko"])
        self.assertTrue(cli.command_readonly(args))
        query = SimpleNamespace(group="ordinary", action="view", work=_WORK, operation="read-support")
        view = cli.dispatch(query, self.store, self.workspace, authority)
        result = report(view, mode=args.work_kind, channel=args.channel, language=args.language)
        self.assertEqual(result["diagnosis"]["file_status"], "outside-scope-change")
        self.assertEqual(result["diagnosis"]["comparison_basis"], "at-failed-submission")
        self.assertEqual(result["diagnosis"]["new_review"], "none")
        self.assertEqual(result["diagnosis"]["next_action"], "attribute-changes")
        self.assertNotIn("report.md", json.dumps(result))
        self.assertNotIn("source.csv", json.dumps(result))
        self.assertNotIn(_WORK, json.dumps(result))
        self.assertEqual(self.store.root().ref, before)
        self.assertEqual((self.root / "report.md").read_text(), _BODY)
        self.assertEqual((self.root / "source.csv").read_text(), _PATH)
