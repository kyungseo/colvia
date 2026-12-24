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
from colvia.work_interruption import ordinary_status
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

    def test_draft_uses_product_codes_only_and_preserves_first_failure(self):
        from colvia import failure_guidance
        codes = ('scoped-git-claude-startup-unproven','scoped-git-codex-startup-unproven',
                 'scoped-git-claude-extension-inventory-unproven','scoped-git-claude-extensions-active',
                 'scoped-git-process-group-mismatch','managed-git-signature-invalid',
                 'managed-git-host-trust-unavailable','managed-git-final-path-mismatch',
                 'scoped-git-mac-claude-version-unsupported','scoped-git-windows-claude-print-start-unproven',
                 'policy-unproven','launch-preflight-failed','scoped-git-session-abandoned',
                 'workspace-access-unavailable','scoped-git-closed-session-required',
                 'scoped-git-codex-sealed-check-unproven','future-update-v2')
        unknown = (_CODE, _PATH, _ACCOUNT, 'never-defined-unproven', 'managed-git-signature-invalid\n',
                   'private--tag','scope_1','A-b','host-한글','a-'+'x'*128,'',None,[],{},42)
        with patch.dict(failure_guidance._SPECIFIC,{'future-update-v2':('예시','sample'),'A-b':('예시','sample')}):
            for code in (*codes,*unknown):
                for lang in ('ko','en'):
                    with self.subTest(code=code,language=lang):
                        raw={'state':'abandoned','interruption':{'first_failure':code,
                             'cleanup_failure':'execution-parent-not-reaped','details':_PATH}}
                        value=report(raw, mode='protected',channel='bug',language=lang)
                        self.assert_private(value)
                        self.assertNotIn('execution-parent-not-reaped',json.dumps(value))
                        if code in codes:
                            self.assertEqual(value['diagnosis']['first_failure'],code)
                            self.assertIn(code,value['draft']['body'])
                        else:
                            self.assertNotIn('first_failure',value['diagnosis'])
                            self.assertNotIn('first failure',value['draft']['body'])

    def test_startup_guidance_and_report_invitation(self):
        from colvia.presentation import failure, protected_interruption_message as display
        copy=dict(masking='confirmed',copy='not-delivered',local_restoration='unknown',v4_review='none')
        for lang,ordinary,unsent,caution,update in (
                ('ko','일반 Work','보내지 않았습니다','권한을 넓히거나','업데이트'),
                ('en','ordinary Work','were sent','Do not grant','update')):
            with (patch('colvia.ui_language.ui_language',return_value=lang),
                  patch('colvia.presentation.ui_language',return_value=lang)):
                for name,tool,proof in (('claude','Claude Code',dict(first_failure_step='darwin-active',last_passed_step='claude-startup-started')),
                                        ('codex','Codex',dict(first_failure_step='app-server-startup'))):
                    code=f'scoped-git-{name}-startup-unproven'
                    msg=failure(code)
                    for expected in (tool,update,caution,'work report-draft'):
                        self.assertIn(expected,msg)
                    self.assertNotIn(ordinary,msg)
                    self.assertNotIn(unsent,msg)
                    closed=dict(action='start',stage='start',work_state='abandoned',work='test',work_copy='unknown',
                                new_review='none',next_action='start-new-work',execution_status='closed',
                                project_application='not-applied',first_failure=code)
                    noted=dict(closed,**proof)
                    self.assertIn(ordinary,display(noted))
                    self.assertIn(unsent,display(noted))
                    self.assertNotIn(unsent,display(closed))
                    self.assertIn(unsent,display(dict(noted,pseudonym=copy)))
                    self.assertNotIn(unsent,display(dict(noted,pseudonym=dict(copy,copy='unknown'))))
                    self.assertNotIn(unsent,display(dict(noted,first_failure_step='claude-goal-send')))
                    self.assertNotIn(unsent,display(dict(noted,first_failure_step='windows-claude-print')))
                    self.assertNotIn(unsent,display(dict(noted,last_passed_step='claude-startup-read-verified')))
                    self.assertNotIn(unsent,display(dict(noted,first_failure='scoped-git-windows-claude-print-start-unproven')))
                    self.assertNotIn(unsent,display(dict(noted,last_passed_step='claude-goal-sent')))
                    self.assertNotIn(unsent,display(dict(noted,stage='edit')))
                    self.assertNotIn(unsent,display(dict(noted,pseudonym=dict(copy,copy='delivered'))))
                    for restricted in (dict(noted,pseudonym=copy),dict(noted,execution_status='unknown'),
                                       dict(noted,project_application='check-required')):
                        self.assertNotIn(ordinary,display(restricted))
                    self.assertEqual(display(dict(noted,pseudonym=copy)).count('work report-draft'),1)
                self.assertIn('work report-draft',failure('zzz'))
                for code in ('scoped-git-claude-extension-inventory-unproven','managed-git-signature-invalid',
                             'scoped-git-process-group-mismatch','unknown-unproven','scoped-git-codex-login-required'):
                    self.assertNotIn('work report-draft',failure(code))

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
        self.assertEqual(entry.workspace.call_args.kwargs,
                         {"readonly": True, "allow_registration": False, "observe_git": True})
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

    def test_boundary_diagnosis_names_only_the_approved_path(self):
        outside = self.root/'private-name.txt'
        outside.write_text('original')
        self.start(_WORK)
        outside.replace(self.root/'report.md')
        with self.assertRaisesRegex(RecordError,'outside-scope-change') as error:
            self.submit(_WORK)
        details = error.exception.details
        authority = SimpleNamespace(root=self.root.parent, files=platform_files())
        args = SimpleNamespace(group="ordinary", action="submit", work=_WORK,
                               ordinary_authority=authority, ordinary_service=self.service)
        for language, label in [('ko','같은 파일'),('en','same file')]:
            with patch("colvia.ui_language.ui_language", return_value=language):
                value = dict(error='outside-scope-change',details=details)
                cli.work_error(args,value)
                self.assertIn(label,value['message'])
                self.assertIn('report.md',value['message'])
                self.assertNotIn(outside.name,str(value))
                self.assertNotIn('outside_scope',value['interruption'])

    def test_diagnosis_distinguishes_a_recorded_refusal_from_a_guess(self):
        note = dict(action="submit", error="outside-scope-change")
        self.assertEqual(ordinary_status(_WORK, note=note, changed={})["file_status"], "changed-since-review")
        for other in (dict(note, error=None), dict(note, error="unknown"), dict(note, action="start")):
            self.assertEqual(ordinary_status(_WORK, note=other)["file_status"], "check-required")

    def test_refusal_without_a_reliable_file_list_does_not_imply_zero_changes(self):
        self.start(_WORK)
        authority = SimpleNamespace(root=self.root.parent, files=platform_files())
        args = SimpleNamespace(group="ordinary", action="submit", work=_WORK,
                               ordinary_authority=authority, ordinary_service=self.service)
        item = {"path": "guide.md", "change": "addition"}
        valid = dict(items=[item], total=1, omitted=0)
        for language, label in (("ko", "파일 목록은 확인할 수 없습니다"), ("en", "list of files changed")):
            with patch("colvia.ui_language.ui_language", return_value=language), patch("colvia.work_interruption.remember"):
                for details in (None, {}, {"items": []}, dict(valid, items=[{}]), dict(valid, total=0), valid):
                    with self.subTest(language=language, details=details):
                        failure = dict(error="outside-scope-change", details=details)
                        cli.work_error(args, failure)
                        note = failure["interruption"]
                        self.assertEqual(note["file_status"], "outside-scope-change")
                        self.assertEqual("outside_scope" in note, details == valid)
                        self.assertEqual("guide.md" in failure["message"], details == valid)
                        self.assertEqual(label in failure["message"], details != valid)

    def test_start_edited_file_and_failed_submit_reuse_the_recorded_comparison(self):
        self.start(_WORK)
        (self.root / "report.md").write_text(_BODY)
        damaged = "<!-- colvia:managed:start -->\n" + _PATH
        (self.root / "AGENTS.md").write_text(damaged)
        authority = SimpleNamespace(root=self.root.parent, files=platform_files())
        try:
            self.submit(_WORK)
        except RecordError as refused:
            self.assertEqual(refused.code, "outside-scope-change")
            args = SimpleNamespace(group="ordinary", action="submit", work=_WORK,
                                   ordinary_authority=authority, ordinary_service=self.service)
            failure = {"error": refused.code}
            cli.work_error(args, failure)
            self.assertEqual(failure["error"], "outside-scope-change")
            self.assertEqual(failure["interruption"]["file_status"], "outside-scope-change")
            self.assertNotIn("outside_scope", failure["interruption"])
            self.assertEqual(failure["interruption"]["new_review"], "none")
            self.assertNotIn(_PATH, failure["message"])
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
        self.assertNotIn("AGENTS.md", json.dumps(result))
        self.assertNotIn(_WORK, json.dumps(result))
        self.assertEqual(self.store.root().ref, before)
        self.assertEqual((self.root / "report.md").read_text(), _BODY)
        self.assertEqual((self.root / "AGENTS.md").read_text(), damaged)
