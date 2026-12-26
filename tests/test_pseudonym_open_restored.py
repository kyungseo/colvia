"""One bound, read-only local view. A caller receives status only."""
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
import io
import json
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia import cli, pseudonym_review_restore as restore, pseudonym_review_window as window
from colvia.codec import RecordError
import test_pseudonym_retention_contract as fixture


# Synthetic frames only. Exercise AppKit's own controls without bringing the
# window forward, saving images or interacting with other applications.
_APPKIT = r"""
function run() {
    var actions=['cancel','open','cancel'], replies=[];
    actions.forEach(function(action,index) {
        reply=null;
        var frame=nextRequest(), view=render(frame);
        window.layoutIfNeeded;
        view.layoutSubtreeIfNeeded;
        view.displayIfNeeded;
        if (window.isVisible || !!frame.privateResult !== (index === 2))
            throw Error('Unexpected screen');
        if (frame.privateResult) {
            var display=activeScroll.documentView;
            // Short documents can put the heading and body in a common scroll view.
            if (!display.isKindOfClass($.NSTextView)) {
                var children=display.subviews;
                for (var j=0;j<children.count;j++) {
                    var item=children.objectAtIndex(j);
                    if (item.isKindOfClass($.NSTextView)) {display=item; break;}
                }
            }
            if (!display.isKindOfClass($.NSTextView) || display.editable || display.selectable || display.richText ||
                display.automaticLinkDetectionEnabled || ObjC.unwrap(display.string) !== frame.body)
                throw Error('Unexpected private display');
        }
        var i=buttons.findIndex(function(button) {return button[0]===action;});
        if (i<0 || !controls[i].enabled) throw Error('Button unavailable');
        controls[i].performClick(null);
        if (!reply || reply.action!==action || reply.values.length || reply.selected.length)
            throw Error('Unexpected response');
        replies.push(reply.action);
    });
    window.orderOut(null);
    return JSON.stringify(replies);
}
"""


class OpenRestoredTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('colvia.ui_language.language_status', return_value={'language':'ko'}))
        self.case = case = fixture.PseudonymRetentionTests('test_cancel_wrong_revision_and_independent_restore_proofs')
        case.setUp()
        case.service.view = lambda _, n: dict(case.reviewed[n], review_restoration=(
            restore.review_restoration_status(case.service,case.plan,case.reviewed[n])))
        self.saved = case.restore(1)['result_id']
        self.frames = []

    @contextmanager
    def answer(self, *actions, change=None):
        replies = iter(actions)

        @contextmanager
        def dialog():
            def ask(frame):
                self.frames.append(window._review_frame(frame))
                if change:
                    change()
                return {'action':next(replies)}
            yield ask

        with patch.object(window, 'local_window', dialog):
            yield

    def open(self, **overrides):
        arguments = dict(service=self.case.service,work=self.case.work,revision=1,
                         submission=self.case.reviewed[1]['submission'],result_id=self.saved)
        return restore.open_restored(**dict(arguments, **overrides))

    def test_explicit_open_then_close_and_cancel_before_display(self):
        self.case.restore(2)
        before = dict(self.case.files.saved)
        with self.answer('cancel'):
            self.assertEqual(self.open(),{'status':'closed'})
        with self.answer('open','cancel'):
            self.assertEqual(self.open(),{'status':'opened'})
        prompt, again, body = self.frames
        self.assertEqual(prompt, again)
        self.assertEqual(set(dict(prompt['actions'])),{'open','cancel'})
        self.assertNotIn('가상청연상점',str(prompt))
        self.assertNotIn(str(self.case.owner),str(self.frames))
        self.assertNotIn(self.saved,str(self.frames))
        self.assertEqual(body['body'].encode(),self.case.body())
        self.assertTrue(body['privateResult'])
        self.assertEqual(body['actions'],(('cancel','닫기'),))
        self.assertEqual(before,self.case.files.saved)

    @unittest.skipUnless(sys.platform=='darwin','requires AppKit')
    def test_owner_controls_in_hidden_appkit_window(self):
        for language in ('ko','en'):
            with self.subTest(language=language), patch('colvia.ui_language.language_status',
                                                        return_value={'language':language}):
                self.frames.clear()
                with self.answer('cancel','open','cancel'):
                    self.assertEqual(self.open(),{'status':'closed'})
                    self.assertEqual(self.open(),{'status':'opened'})
                program = window._mac_review_script()
                program = program[:program.rindex('function run(args)')] + _APPKIT
                data = ''.join(json.dumps(frame,ensure_ascii=True)+'\n' for frame in self.frames)
                run = subprocess.run(['/usr/bin/osascript','-l','JavaScript','-e',program],
                                     input=data.encode('ascii'),capture_output=True,timeout=15,
                                     env={'PATH':'/usr/bin:/bin'})
                self.assertEqual(run.returncode,0,run.stderr.decode(errors='replace'))
                self.assertEqual(json.loads(run.stdout),['cancel','open','cancel'])

    def test_missing_changed_conflicting_or_ambiguous_never_reaches_viewer(self):
        case = self.case
        second = case.restore(2)['result_id']
        with patch.object(window,'local_window') as start:
            for bad in (dict(work='other'),dict(revision=True),dict(revision=2),
                        dict(submission='2'*64),dict(result_id=second),dict(result_id=None),
                        dict(result_id='../../other.md'),dict(result_id=self.saved+' ')):
                with self.subTest(field=next(iter(bad))):
                    self.assertEqual(self.open(**bad),{'status':'unavailable'})
            for path in (*case.paths(),case.grant_root/'grant.json',case.grant_root/'names.json'):
                with self.subTest(file=path.suffix), patch.dict(case.files.saved):
                    case.files.saved[path] += b'!'
                    self.assertEqual(self.open(),{'status':'unavailable'})
            with patch.dict(case.files.saved):
                del case.files.saved[case.paths()[0]]
                self.assertEqual(self.open(),{'status':'unavailable'})
            with patch.dict(case.reviewed[1], submission_version=3):
                self.assertEqual(self.open(),{'status':'unavailable'})
            with patch.dict(case.reviewed[1]['reviewed'], other='second target'):
                self.assertEqual(self.open(),{'status':'unavailable'})
            start.assert_not_called()

    def test_confirmation_revalidates_bytes_proof_and_project(self):
        case = self.case
        for changed in (*case.paths(),case.grant_root/'names.json'):
            self.frames.clear()
            with patch.dict(case.files.saved), self.answer('open',change=lambda:case.files.saved.pop(changed)):
                self.assertEqual(self.open(),{'status':'unavailable'})
            self.assertEqual(len(self.frames),1)
        self.frames.clear()
        with self.answer('open',change=lambda:setattr(case.registration,'sha256','f'*64)):
            self.assertEqual(self.open(),{'status':'unavailable'})
        self.assertEqual(len(self.frames),1)

    def test_legacy_bytes_checked_without_repair_or_publication(self):
        files = self.case.files
        del files.saved[self.case.paths()[1]]
        before = dict(files.saved)
        with self.answer('open','cancel'):
            self.assertEqual(self.open(),{'status':'opened'})
        self.assertEqual(files.saved,before)

    def test_navigation_shows_only_the_verified_bytes(self):
        case = self.case
        case.reviewed[2]['reviewed'][case.target] = '업체 A' + 'x'*12000 + '\n'
        saved = case.restore(2)
        with self.answer('open','next','prev','cancel'):
            self.assertEqual(self.open(revision=2,submission='2'*64,result_id=saved['result_id']),
                             {'status':'opened'})
        _,first,second,previous = self.frames
        self.assertEqual(first,previous)
        self.assertEqual((first['body']+second['body']).encode(), case.files.saved[case.paths(2)[0]])
        for frame in self.frames[1:]:
            self.assertTrue(frame['privateResult'])
            self.assertFalse(frame['inputs'] or frame['rows'])
            self.assertLessEqual(set(dict(frame['actions'])),{'prev','next','cancel'})

    def test_private_reply_or_interactive_frame_is_rejected(self):
        class Child:
            stdin = io.BytesIO()
            stdout = io.BytesIO(b'{"action":"open","values":[],"selected":[]}\n'
                                b'{"action":"cancel","values":["bad"],"selected":[]}\n')
            def wait(self, timeout):
                return 0

        with patch.object(window,'_launch',return_value=(['fixed'],{})), patch.object(
                window.subprocess,'Popen',return_value=nullcontext(Child())) as spawn:
            self.assertEqual(self.open(),{'status':'unavailable'})
        self.assertEqual(spawn.call_args.args, (['fixed'],))
        self.assertIs(spawn.call_args.kwargs['stderr'],subprocess.DEVNULL)
        with self.answer('open','cancel'):
            self.open()
        body = self.frames[-1]
        for change in ({'inputs':[('invalid','','')]},{'editor':True},{'actions':[('save','Save')]}):
            with self.assertRaises(RecordError):
                window._review_frame(dict(body,**change))

    def invoke(self, *, extra=(), human=False):
        case = self.case
        stores = []

        def workspace(*_,**options):
            self.assertEqual(options,dict(readonly=True,observe_git=True,allow_registration=False))
            store = Mock(project='project',instance='instance',generation='initial',identity=(1,2))
            stores.append(store)
            return case.service.authority,store,SimpleNamespace(workspace='workspace')

        entry = SimpleNamespace(
            home=SimpleNamespace(os_name='windows',architecture='x64'),
            workspace=workspace,
            lease=SimpleNamespace(hold=nullcontext))
        out,err = io.StringIO(),io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch(
                'colvia.scoped_git.ScopedGitWork', return_value=case.service), patch.object(
                    cli,'_notify_after') as notify:
            code = cli.main([*(() if human else ('--json',)),'scoped-git','open-restored',case.work,
                             '--revision','1','--submission','1'*64,'--result-id',self.saved,*extra],entry=entry)
        self.assertEqual(err.getvalue(),'')
        notify.assert_not_called()
        for store in stores:
            store.close.assert_called_once_with()
        return code,out.getvalue() if human else json.loads(out.getvalue())

    def test_managed_cli_returns_status_only_including_failures(self):
        with self.answer('open','cancel'):
            self.assertEqual(self.invoke(),(0,{'status':'opened'}))
        with self.answer('cancel'):
            self.assertEqual(self.invoke(),(0,{'status':'closed'}))
        with self.answer('open','cancel'):
            self.assertEqual(self.invoke(human=True),(0,'이 기기에서 원복본을 열었습니다.\n'))
        with patch.object(window, 'local_window', side_effect=OSError(str(self.case.owner))):
            self.assertEqual(self.invoke(),(2,{'status':'unavailable'}))
        with patch.object(window, 'local_window', side_effect=RuntimeError('private')):
            self.assertEqual(self.invoke(),(2,{'status':'unavailable'}))
        with patch.object(window, 'local_window') as start:
            self.assertEqual(self.invoke(extra=('--path','private')),(2,{'status':'unavailable'}))
            start.assert_not_called()
        with patch.object(cli,'dispatch',return_value={'status':'opened','path':'private','text':'sensitive'}):
            self.assertEqual(self.invoke(),(0,{'status':'opened'}))
        with patch.object(cli,'dispatch',return_value={'status':'private'}):
            self.assertEqual(self.invoke(),(2,{'status':'unavailable'}))

    @unittest.skipUnless(sys.platform=='darwin','requires local APFS storage')
    def test_lease_and_database_are_released_at_both_windows(self):
        for change, status, count in (('cancel','closed',1),('selection','unavailable',1),
                                      ('generation','unavailable',2),('display','opened',2)):
            with self.subTest(change=change):
                self._managed_open(change,status,count)

    def _managed_open(self,change,status,count):
        import sqlite3
        from colvia.storage.authority import Authority
        from colvia.storage.sqlite import runtime_capabilities
        from colvia.updates.lease import RuntimeLease, open_managed_store
        from test_foundation_slots import SlotTests

        # Real leases and read-only databases. Only the V4 service and the
        # local dialog are doubles. A new generation even has the same root.
        fixture = SlotTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        caps = tuple(c for c in runtime_capabilities() if c!='foundation-v1')
        current = fixture.slot('current',3,extra=caps)
        future = fixture.slot('future',4,extra=caps)
        slots = fixture.manager
        slots.activate(current,expected_selection=slots.selection()[0],read_requirements=[])
        lease = RuntimeLease(slots,expected_pointer=current)
        auth = Authority.create(fixture.base/'records',project='synthetic',instance='instance',generation='initial')
        opened,stages = [],[]

        def workspace(root,**options):
            self.assertEqual(root,fixture.base)
            self.assertEqual(options,dict(readonly=True,observe_git=True,allow_registration=False))
            store = open_managed_store(auth,slots,readonly=True)
            opened.append(store)
            return auth,store,SimpleNamespace(workspace='workspace')

        def ask(frame):
            body = bool(frame.get('privateResult'))
            stages.append('display' if body else 'approval')
            for store in opened:
                with self.assertRaises(sqlite3.ProgrammingError):
                    store.db.execute('SELECT 1')
            with slots.files.exclusion(slots.root/'runtime.lock',timeout=.04):
                pass
            if body:
                self.assertEqual(frame['body'].encode(),self.case.body())
            if change=='generation':
                candidate = auth.prepare_empty('next')
                try:
                    root = candidate.root().ref
                finally:
                    candidate.close()
                auth.activate('switch',target_generation='next',expected_root=root,
                              validate_effects=lambda _:None,validate_target=lambda _:None)
            elif change=='selection' or body:
                slots.activate(future,expected_selection=lease.expected,read_requirements=runtime_capabilities())
            return {'action':'cancel' if body or change=='cancel' else 'open'}

        entry = SimpleNamespace(home=SimpleNamespace(os_name='macos',architecture='arm64'),
                                workspace=workspace,lease=lease)
        output,errors = io.StringIO(),io.StringIO()
        with patch.object(window,'local_window',return_value=nullcontext(ask)), patch(
                'colvia.scoped_git.ScopedGitWork',return_value=self.case.service), redirect_stdout(
                    output), redirect_stderr(errors):
            code = cli.main(['--root',str(fixture.base),'--json','scoped-git','open-restored',self.case.work,
                             '--revision','1','--submission','1'*64,'--result-id',self.saved],entry=entry)
        self.assertEqual(len(opened),count)
        self.assertEqual(stages,['approval','display'] if status=='opened' else ['approval'])
        self.assertEqual((code,json.loads(output.getvalue()),errors.getvalue()),
                         (2 if status=='unavailable' else 0,{'status':status},''))
        for store in opened:
            with self.assertRaises(sqlite3.ProgrammingError):
                store.db.execute('SELECT 1')
        if change=='generation':
            self.assertEqual(auth.pointer_value()['generation'],'next')
        if change in ('selection','display'):
            self.assertEqual(slots.selection()[1]['selected'],future)
            with self.assertRaisesRegex(RecordError,'runtime-selection-changed'):
                lease.check()

    def test_explicit_revision_submission_and_result_required_once(self):
        parser = cli.parser(managed=True)
        fields = ('--revision','1','--submission','1'*64,'--result-id',self.saved)
        for index in (0,2,4):
            for invalid in (fields[:index]+fields[index+2:], fields+fields[index:index+2]):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    parser.parse_args(['scoped-git','open-restored','requirements',*invalid])

    @unittest.skipUnless(sys.platform=='darwin','requires local APFS storage')
    def test_sealed_historical_submission_and_linked_file_refusal(self):
        # The existing synthetic journey uses recorded SDK frames and a real
        # local result file. No provider, login, or external model runs here.
        from test_windows_claude_copy_journey import CopyJourney, FINAL

        journey = CopyJourney()
        self.addCleanup(journey.doCleanups)
        journey.prepare()
        first,second = journey.two_reviews()
        service = journey.svc
        saved = restore.restore_review(service,'copy',1,first['submission'],confirm=lambda *_:True,
                                       review_names=lambda *_,**kw:True)
        history = service.view('copy',1)
        self.assertEqual(history['review_restoration'],saved)
        args = service,'copy',1,history['submission'],saved['result_id']
        with self.answer('open','cancel'):
            self.assertEqual(restore.open_restored(*args),{'status':'opened'})
        leaf, = journey.private.glob('v4-*.md')
        self.assertEqual(self.frames[-1]['body'],FINAL.replace('기관 A','가상기관 겨울'))
        self.assertEqual(self.frames[-1]['body'].encode(),leaf.read_bytes())
        (journey.private/'linked.md').hardlink_to(leaf)
        with patch.object(window,'local_window') as show:
            self.assertEqual(restore.open_restored(*args),{'status':'unavailable'})
            show.assert_not_called()
        self.assertEqual(service.view('copy',2)['submission'],second['submission'])
        self.assertEqual(journey.transport.call_count,2)
