from contextlib import contextmanager
import io
from pathlib import Path
import shutil  # Load argparse's lazy dependency before simulating sys.platform on another OS.
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia import group_owner_console as ui
from colvia.cli import command_readonly, main, parser


class LocalDecisionTests(unittest.TestCase):
    def test_cancel_and_separate_challenges(self):
        console = Mock()
        record = dict(head='first')
        reply = 'START-' + ui.digest(record)[:8]
        console.ask.return_value = ''
        self.assertFalse(ui.confirmed(console, 'START', record))
        console.ask.return_value = reply
        self.assertTrue(ui.confirmed(console, 'START', record))
        self.assertFalse(ui.confirmed(console, 'APPLY', record))
        self.assertFalse(ui.confirmed(console, 'START', dict(head='changed')))

    def test_untrusted_display_cannot_introduce_control_sequences(self):
        value = '한글\x1b[2J\r\n\u202e\u2066\x85\ud800'
        output = ui.rendered(value)
        self.assertIn('한글', output)
        for character in ('\x1b', '\r', '\u202e', '\u2066', '\x85', '\ud800'):
            self.assertNotIn(character, output)

    def test_select_uses_current_local_page(self):
        store, console = Mock(), Mock()
        console.ask.side_effect = ['N', '1']
        row = dict(kind='work-group', destination='here', member_count=2,
                   work_group='expected', title='Known locally', state='planned')
        with patch.object(ui, 'project_status', side_effect=[
            dict(items=[row | dict(destination='other')], next='cursor'),
            dict(items=[row], next=None),
        ]) as pages:
            self.assertEqual(ui.select_group(store, 'here', console), 'expected')
            self.assertEqual(pages.call_args.kwargs, dict(cursor='cursor'))

    def test_title_follows_registered_work_id(self):
        grouped = Mock()
        grouped.view.return_value = dict(head='h', state='planned', required_checks=['check'], members=[
            dict(work='a', title='Alpha'), dict(work='b', title='Beta')])
        plan = dict(group_head='h', target='dest', dispatch_receipt='receipt',
                    members=[dict(work=w, goal=w, source_path=w, scope=[w], plan=w) for w in ('b', 'a')])
        with patch.object(ui, 'dispatch_plan', return_value=plan):
            _, record = ui.prepare_plan(grouped, 'pair', {}, 'journal')
            console = Mock()
            ui.confirmed(console, 'START', record)
            console.show.assert_any_call('Work  "b"  "Beta"')
            console.show.assert_any_call('Work  "a"  "Alpha"')
            plan['members'][0]['work'] = 'other'
            with self.assertRaisesRegex(RecordError, 'group-worker-members-changed'):
                ui.prepare_plan(grouped, 'pair', {}, 'journal')

    def test_managed_cli_opens_the_workspace_and_exits_on_no_selection(self):
        import sys
        entry = Mock()
        entry.workspace.return_value = (Mock(), Mock(), Mock())
        with patch.object(sys, 'platform', 'win32'), patch('colvia.platforms.windows_architecture.require_group_architecture', return_value='x64'), patch('colvia.platforms.windows_owner_console.OwnerConsole'), patch.object(ui,'select_group',return_value=None):
            self.assertFalse(command_readonly(parser(managed=True).parse_args(['parallel'])))
            self.assertEqual(main(['parallel'], entry=entry), 0)
            self.assertEqual(entry.workspace.call_args.kwargs, {'readonly': False})

    def test_arm64_explains_individual_work_before_opening_console_or_workspace(self):
        import sys

        entry = Mock()
        with (patch.object(sys, 'platform', 'win32'),
              patch('colvia.platforms.windows_architecture.require_group_architecture', return_value='arm64'),
              patch('colvia.group_windows_runner.ManagedFileCheck.available', return_value=False),
              patch('colvia.platforms.windows_owner_console.OwnerConsole') as console,
              patch('colvia.ui_language.ui_language', return_value='en'),
              patch('sys.stdout', new_callable=io.StringIO) as error):
            self.assertNotEqual(main(['parallel'], entry=entry), 0)
            self.assertTrue('개별' in error.getvalue() or 'individual' in error.getvalue())
        console.assert_not_called()
        entry.workspace.assert_not_called()

    def test_incomplete_group_reopen_only_displays(self):
        entry, group, console = Mock(), Mock(), Mock()
        group.view.return_value = dict(state='approved', member_count=2, accepted=0,
                                       members=[dict(work='a', state='review'), dict(work='b',state='active')])
        with patch.object(ui,'journal_location',return_value=Path('local')), patch.object(ui,'Dispatch') as dispatch:
            self.assertEqual(ui.inspect_or_run(entry,group,'pair',console)['accepted'], 0)
            dispatch.return_value.run.assert_not_called()
            dispatch.return_value.resume.assert_not_called()
            console.ask.assert_not_called()

    def test_unverified_worker_instructions_stop_before_approval(self):
        from colvia.presentation import failure
        for lang, hint in (('ko','팀 규칙'),('en','team rules')):
            with patch('colvia.ui_language.ui_language', return_value=lang):
                self.assertIn(hint, failure('group-worker-managed-instruction-unverified'))
                self.assertIn('승인 범위' if lang == 'ko' else 'parallel scope',
                              failure('group-worker-instruction-in-write-scope'))
        entry, grouped, console = Mock(), Mock(), Mock()
        grouped.view.return_value = dict(state='planned',member_count=2,head='h')
        grouped._selected.return_value.ref.kind = 'group.plan'
        grouped._selected.return_value.ref.sha256 = 'h'
        with (patch('colvia.platforms.windows_group_workers.open_workers'),
              patch('colvia.platforms.windows_group_workers.check_instruction_inputs',
                    side_effect=RecordError('group-worker-managed-instruction-unverified')),
              patch.object(ui,'journal_location',return_value=Path('journal')),
              patch.object(ui,'Dispatch') as journal,
              patch.object(ui,'prepare_plan',return_value=({'members':[]},{})),
              patch.object(ui,'confirmed') as confirm):
            journal.return_value.path.exists.return_value = False
            with self.assertRaisesRegex(RecordError,'group-worker-managed-instruction-unverified'):
                ui.inspect_or_run(entry,grouped,'pair',console)
            confirm.assert_not_called()
            journal.return_value.run.assert_not_called()
            entry.home.files.create_directory.assert_not_called()

    def test_planned_group_keeps_the_verified_workers_through_dispatch(self):
        entry, grouped, console, worker = Mock(), Mock(), Mock(), Mock()
        grouped.view.return_value = dict(state='planned',member_count=2,head='h')
        grouped._selected.return_value.ref.kind = 'group.plan'
        grouped._selected.return_value.ref.sha256 = 'h'
        worker.executables = {'codex': {'path': 'canonical'}}
        plan = {'dispatch_receipt': 'review-receipt', 'members': []}
        proposal = {'required_checks': []}
        stages = []

        @contextmanager
        def open_workers(observed_entry,providers):
            self.assertIs(observed_entry,entry)
            self.assertEqual(providers,{'codex'})
            stages.append('held')
            yield worker
            stages.append('closed')

        def confirm(_console, action, display):
            self.assertEqual((stages,action,display),(['held'],'START',proposal))
            return True

        def dispatch(_plan, *, receipt, statement, native, first_dispatch_check):
            self.assertEqual(stages,['held'])
            self.assertEqual(receipt,plan['dispatch_receipt'])
            self.assertIs(native,worker)
            first_dispatch_check()
            return dict(ready_for_group_candidate=True,submitted=2)

        def checks(*args,**kwargs):
            self.assertEqual(stages,['held','closed'])
            return 'checked'

        with (patch('colvia.platforms.windows_group_workers.open_workers',side_effect=open_workers),
              patch.object(ui,'journal_location',return_value=Path('journal')),
              patch.object(ui,'Dispatch') as journal,
              patch.object(ui,'prepare_plan',return_value=(plan,proposal)) as prepare,
              patch.object(ui,'confirmed',side_effect=confirm),
              patch.object(ui,'check_results',side_effect=checks)):
            journal.return_value.path.exists.return_value = False
            journal.return_value.run.side_effect = dispatch
            self.assertEqual(ui.inspect_or_run(entry,grouped,'pair',console),'checked')
            self.assertEqual(prepare.call_count,2)
            self.assertIs(prepare.call_args.args[2],worker.executables)

    def test_changed_plan_is_refused_before_workers_open(self):
        entry, grouped, console = Mock(), Mock(), Mock()
        grouped.view.return_value = dict(state='planned', member_count=2, head='displayed')
        grouped._selected.return_value.ref.kind = 'group.plan'
        grouped._selected.return_value.ref.sha256 = 'replaced'
        with (patch.object(ui, 'journal_location', return_value=Path('journal')),
              patch.object(ui, 'Dispatch') as journal,
              patch('colvia.platforms.windows_group_workers.open_workers') as workers):
            journal.return_value.path.exists.return_value = False
            with self.assertRaisesRegex(RecordError, 'group-view-changed'):
                ui.inspect_or_run(entry, grouped, 'pair', console)
        workers.assert_not_called()
        console.ask.assert_not_called()

    def test_final_review_rejects_replaced_submission(self):
        group = Mock()
        member = dict(work='one', submission={'sha256':'fixed'}, revision=2, files=[{'path':'f'}])
        view = dict(state='review',stale=False,checks=[dict(status='passed')],members=[member])
        with patch.object(ui,'content',return_value=dict(submission={'sha256':'changed'},revision=2)):
            with self.assertRaisesRegex(RecordError,'group-submission-changed'):
                ui.finish(group,'group',view,Mock())
        group.execute.assert_not_called()

    def test_final_decline_cannot_publish(self):
        group, console = Mock(), Mock()
        console.ask.return_value = ''
        with patch.object(ui,'review_record',return_value=dict(head='fixed')):
            self.assertEqual(ui.finish(group,'g',{},console),dict(state='review',accepted=0))
        group.execute.assert_not_called()

    def test_only_windows_managed_parser_offers_entry(self):
        import sys
        from contextlib import redirect_stderr
        with patch.object(sys, 'platform', 'win32'):
            self.assertEqual(parser(managed=True).parse_args(['parallel']).group, 'parallel')
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser(managed=True).parse_args(['parallel','--approve'])
        with patch.object(sys,'platform','darwin'), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser(managed=True).parse_args(['parallel'])

