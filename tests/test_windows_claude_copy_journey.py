"""Portable exercise of the local owner, Windows Claude SDK, submission and restoration."""
from contextlib import nullcontext
from pathlib import Path, PureWindowsPath
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from colvia import managed_scoped_git as managed
from colvia.codec import RecordError
from colvia.connection import workspace_key
from colvia.effects import PENDING
from colvia.platforms import windows_claude_copy as copy, windows_claude_copy_mxc as mxc
from colvia.protected_tools import ProtectedTools
from colvia.pseudonym_builtin_check import CHECK_BYTES, CHECK_FILE
from colvia.pseudonym_intake import commitment_for, request_copy
from colvia.pseudonym_owner_review import start_after_owner_review
from colvia.pseudonym_review_restore import restore_review
from colvia.records import link
from colvia.storage.files import PosixFiles
from test_pseudonym_builtin_check import review_first, review_again
from test_windows_claude_copy_records import Fixture, OBSERVED, TARGET, digest
from test_windows_claude_copy_sdk import call, payload, startup, terminal, Wire

FIRST = '기관 A 요구사항을 검토합니다.\n'
FINAL = '기관 A 요구사항을 확인했습니다.\n'
REVISED = '기관 A 요구사항을 재검토했습니다.\n'


class CopyJourney(TestCase):
    def prepare(self, architecture='x64', mode='new', *, local_effects=False):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        f = self.f = Fixture(architecture, mode=mode)
        svc = self.svc = f.service
        files = PosixFiles()
        f.entry.home = NS(root=root, os_name='windows', architecture=architecture, files=files)
        svc.authority = NS(root=root/'authorities'/'project', files=files)
        svc.authority.root.mkdir(mode=0o700, parents=True)
        svc.ws.root = root/'project'
        svc.ws.workspace = 'be75dae5-6d76-4290-b684-c5bb6ec1ff5e'
        svc.ws.root.mkdir()
        if mode == 'tracked':
            (svc.ws.root/TARGET).write_bytes(b'Original')
            if local_effects:
                (svc.ws.root/TARGET).chmod(0o644)
        registration, topology = svc.current_binding()
        topology.root = NS(path=svc.ws.root)
        svc.current_binding = lambda: (registration, topology)
        self.source = root/'external.txt'
        self.source.write_text('가상기관 겨울 요구사항\n연락처: owner@example.invalid\n', encoding='utf-8')
        result = request_copy(svc, 'copy', TARGET, review=review_first,
            select=lambda *_: (str(self.source), {'기관 A':'가상기관 겨울'}, True))
        self.assertEqual(result['status'], 'approved')
        self.private = svc.authority.root/'pseudonym-work'/commitment_for(svc, 'copy', TARGET)
        self.wires = []
        self.checks = []
        self.native(root)
        self.dispatch('plan')
        svc.tool_inspector = lambda _, role: f.tools[role]
        # Keep the normal body descriptors and publication checks over a
        # synthetic byte store and Git history.
        del svc.view, svc.obj, svc.raw
        heads = {workspace_key(svc.ws.workspace): registration}
        stored = self.stored = {}
        svc.ws.verify = lambda: (registration, None, None)
        svc.store.head.side_effect = heads.get
        svc.store.stage.side_effect = lambda _, pairs: stored.update(pairs)
        svc.store.load.side_effect = svc.store.side_effect = stored.__getitem__

        def commit(*, changes, expected, objects, validate, **kwargs):
            self.assertEqual(expected, {key:heads.get(key) for key in expected})
            stored.update(objects)
            validate(svc.store)
            heads.update(changes)

        svc.store.commit_heads.side_effect = commit
        if local_effects:
            del svc.port, svc.observe_originals, svc.planned_ancestors
        else:
            port = svc.port()
            pin = svc.observe_originals()[TARGET][0]
            port.root, port.root_identity = svc.ws.root, pin['root']
            port.inspect_target = lambda *_: (pin['entry'],pin['native'])
            self.enterContext(patch('colvia.managed_inputs.metadata', return_value=pin['metadata']))
            svc.port = lambda *_: port
        plan = svc.plan('op','copy',TARGET,'Synthetic copy',[],[],mxc='mxc',agent='agent',
                        checker='checker',pseudonym_grant=self.private.name)
        self.assertEqual(svc.get('copy')[0].ref.version,6 if mode == 'tracked' else 9)
        self.dispatch('approve').approve('approve','copy',plan['receipt'],'Approved')
        self.dispatch('start')

    def dispatch(self, action):
        svc = self.svc
        return managed.managed_service(self.f.entry, svc.authority, svc.store, svc.ws,
                                       action, 'copy', 'claude-code', pseudonym=True, service=svc)

    def native(self, root):
        f = self.f
        runner = copy.CopyRunner
        self.enterContext(patch.object(managed,'current_platform',return_value=f.key[:2]))
        self.enterContext(patch.object(runner,'architecture',return_value=f.key[1]))
        profile = root/'claude-home'
        profile.mkdir(mode=0o700)
        provisioned = Mock()
        provisioned.is_live_claude.return_value = True
        provisioned.claude_config.return_value = profile
        provisioned.find_live_claude.return_value = Path(f.tools['agent']['path'])
        provisioned.live_claude_version.return_value = OBSERVED
        self.enterContext(patch.object(runner,'_provisioned_tools',return_value=provisioned))
        self.enterContext(patch.object(runner,'_require_tool_runtime'))
        self.enterContext(patch.object(runner,'_signed_container_shell',return_value=Path('shell')))
        self.enterContext(patch.object(runner,'_additional_login_roots',return_value=[]))
        self.enterContext(patch.object(runner,'_sealed_check_budget',return_value=60))
        self.enterContext(patch.object(runner,'_final_check',side_effect=self.check))
        self.enterContext(patch.object(ProtectedTools,'verify_foundation'))
        self.enterContext(patch.object(ProtectedTools,'claude_login_root',return_value=profile))
        self.enterContext(patch('colvia.platforms.windows_scoped_git.opened_tool',
                                side_effect=lambda path, role, **_kw: nullcontext(f.tools[role])))
        self.enterContext(patch('colvia.platforms.windows_architecture.native_windows_architecture',
                                return_value=f.key[1]))
        self.enterContext(patch.object(copy,'windows_inventory',return_value=()))
        self.enterContext(patch('colvia.platforms.windows_group_workers.claude_managed_absent'))
        self.enterContext(patch.object(copy,'_host_env',return_value={'USERPROFILE':str(root/'user')}))
        self.enterContext(patch.object(mxc, 'run_auth', side_effect=self.auth))
        self.transport = self.enterContext(patch.object(mxc, 'run_sdk', side_effect=self.sdk))
        # Project only the synthetic POSIX scratch root onto a Windows drive.
        self.enterContext(patch('colvia.platforms.windows_claude_copy_sdk.PureWindowsPath',
                                 side_effect=self.drive_path))

    @staticmethod
    def drive_path(path):
        return PureWindowsPath('C:/',*path.parts[1:]) if isinstance(path, Path) else PureWindowsPath(path)

    def proof(self, kind, argv):
        return dict(mxc._fixed(kind, self.f.tools, self.f.key[1]), policy_sha256='1'*64, request_sha256='2'*64,
                    scope_sha256='3'*64, argv_sha256=copy._hash(argv), exit=0,
                    job=dict(active=0, root_exited=True, total=2))

    def auth(self, *, validate, profile, tools, **other):
        status = dict(loggedIn=True, authMethod='claude.ai', apiProvider='firstParty',
                      configDirectory=str(profile), subscriptionType='pro')
        proof = self.proof('auth',[tools['agent']['path'],'auth','status'])
        return validate(status,0), dict(proof, authenticated=True)

    def sdk(self, *, argv, directory, interact, denied, inputs, readback=True, **other):
        self.assertIn(self.source,denied)
        self.assertIn(self.svc.ws.root,denied)
        self.assertIn(self.svc.authority.root.parent,denied)
        self.assertEqual(inputs,{})
        session = argv[-1]
        rows = startup()
        rows[-1].update(session_id=session, cwd=str(self.drive_path(directory/'work')))
        rows += call(3,'prepare_copy')
        if self.wires:
            rows += call(4,'read_result',sha256=digest(FINAL.encode()))
            rows += call(5,'edit_copy',before_sha256=digest(FINAL.encode()),old_text='확인',markdown='재검토')
            rows += call(6,'read_result',sha256=digest(REVISED.encode()))
        else:
            rows += call(4,'edit_copy',markdown=FIRST)
            rows += call(5,'read_result',sha256=digest(FIRST.encode()))
            rows += call(6,'edit_copy',before_sha256=digest(FIRST.encode()),old_text='검토합니다',markdown='확인했습니다')
            if readback:
                rows += call(7,'read_result',sha256=digest(FINAL.encode()))
        wire = Wire(rows+[dict(terminal(),session_id=session)])
        self.wires.append(wire)
        return interact(wire), self.proof('sdk',argv)

    def check(self, sealed, scratch, config, argv, proof, seconds):
        # Simulate only the child invocation and its preload marker. Both
        # input sealing and post-exit checks run through the product.
        self.assertEqual(argv[-1],CHECK_FILE)
        self.assertEqual({item.name for item in sealed.iterdir()},{TARGET,CHECK_FILE})
        self.assertEqual((sealed/CHECK_FILE).read_bytes(),CHECK_BYTES)
        self.checks.append((sealed/TARGET).read_bytes())
        token = re.search(rb'"([0-9a-f]{32})",\{flag:',proof.read_bytes()).group(1)
        (scratch/'check-entry').write_bytes(token)
        return NS(code=0,stdout=b'colvia-pseudonym-format-v1-ok\n',stderr=b'')

    def submit(self, number, text):
        svc = self.svc
        started = start_after_owner_review(svc,'start-'+str(number),'copy',current_review=review_again)
        self.assertEqual(started['state'],'session',started)
        for private in ('가상기관 겨울','owner@example.invalid',str(self.source)):
            self.assertNotIn(private,str(self.wires[-1].output))
        self.assertIn('기관 A',payload(self.wires[-1].output[6])['markdown'])
        self.assertEqual(payload(self.wires[-1].output[-1])['markdown'],text)
        submitted = self.dispatch('submit').submit('submit-'+str(number),'copy')
        self.assertEqual(submitted['reviewed'],{TARGET:text})
        self.assertEqual(submitted['revision'],number)
        self.assertEqual(submitted['submission_version'],4)
        self.dispatch('accept').verify_sealed_review(svc.get('copy')[1])
        return submitted

    def two_reviews(self):
        first = self.submit(1,FINAL)
        self.dispatch('revise').revise('revise','copy',first['revise_receipt'],'Adjust summary')
        self.dispatch('start')
        second = self.submit(2,REVISED)
        self.assertEqual(payload(self.wires[0].output[10])['markdown'],FIRST)
        self.assertEqual(payload(self.wires[1].output[8])['markdown'],FINAL)
        self.assertIn('Adjust summary',payload(self.wires[1].output[6])['task'])
        self.assertEqual(self.checks,[FINAL.encode(),REVISED.encode()])
        return first, second

    def test_owner_to_exact_revision_and_local_restore(self):
        self.prepare()
        first, second = self.two_reviews()
        self.assertEqual(restore_review(self.svc,'copy',1,second['submission'],
                                      confirm=lambda *_: True)['status'],'denied')
        self.assertFalse(list(self.private.glob('v4-*.md')))
        for number, submitted in enumerate((first,second),1):
            result = restore_review(self.svc,'copy',number,submitted['submission'],confirm=lambda *_: True,
                                    review_names=lambda *_a, **_kw: True)
            self.assertEqual(result['status'],'saved',result)
        self.assertEqual({file.read_bytes() for file in self.private.glob('v4-*.md')},
                         {text.replace('기관 A','가상기관 겨울').encode() for text in (FINAL,REVISED)})
        self.assertFalse((self.svc.ws.root/TARGET).exists())

    def accept_second(self, architecture, mode):
        # Exercise Windows admission and SDK records with the host's APFS writer.
        self.prepare(architecture, mode, local_effects=True)
        original = self.source.read_bytes()
        first, second = self.two_reviews()
        svc = self.dispatch('accept')
        target = svc.ws.root/TARGET
        before = {target:b'Original'} if mode == 'tracked' else {}
        self.assertEqual({p:p.read_bytes() for p in svc.ws.root.iterdir()},before)
        with self.assertRaisesRegex(RecordError,'scoped-git-receipt-changed'):
            svc.apply('stale','copy',first['receipt'],'Reject stale review')
        # A current receipt still requires a valid sealed check output.
        output = link(svc.get('copy')[1]['submission'],'output')
        with patch.dict(self.stored,{output:b'changed check output'}):
            with self.assertRaisesRegex(RecordError,'object-identity-mismatch'):
                svc.apply('changed','copy',second['receipt'],'Reject changed proof')
        self.assertEqual(svc.view('copy')['state'],'submission')
        self.assertIsNone(svc.store.head(PENDING))
        self.assertEqual({p:p.read_bytes() for p in svc.ws.root.iterdir()},before)
        accepted = svc.apply('accept','copy',second['receipt'],'Accept revision two')
        self.assertEqual(accepted['state'],'acceptance')
        self.assertEqual(accepted['revision'],2)
        self.assertEqual(accepted['submission'],second['submission'])
        self.assertEqual(accepted['reviewed'],{TARGET:REVISED})
        self.assertEqual(accepted['protection_profile'],self.f.admission['profile'])
        self.assertIsNone(svc.store.head(PENDING))
        self.assertEqual(target.read_bytes(),REVISED.encode())
        self.assertFalse(list(self.private.glob('v4-*.md')))
        result = restore_review(svc,'copy',2,second['submission'],confirm=lambda *_: True,
                                review_names=lambda *_a, **_kw: True)
        self.assertEqual(result['status'],'saved',result)
        restored, = self.private.glob('v4-*.md')
        self.assertEqual(restored.read_bytes(),REVISED.replace('기관 A','가상기관 겨울').encode())
        # Check the same accepted revision through both user-facing read paths.
        from colvia.pseudonym_review_restore import open_restored
        from colvia.support_diagnostics import _work

        ask = Mock(side_effect=[{'action':'open'}, {'action':'cancel'}])
        with patch('colvia.pseudonym_review_window.local_window', return_value=nullcontext(ask)):
            status = open_restored(svc,'copy',2,second['submission'],result['result_id'])
        self.assertEqual(status,{'status':'opened'})
        shown = ask.call_args_list[-1].args[0]
        self.assertTrue(shown['privateResult'])
        self.assertEqual(shown['body'].encode(),restored.read_bytes())
        self.assertEqual(_work(svc,'copy'),dict(
            state='acceptance',status='pass',project_application='applied',review='available',
            planned=dict(os='windows',architecture=architecture,agent='claude-code')))

        self.assertEqual(list(svc.ws.root.iterdir()),[target])
        self.assertEqual(target.read_bytes(),REVISED.encode())
        self.assertEqual(self.source.read_bytes(),original)
        self.assertEqual(svc.view('copy')['acceptance'],accepted['acceptance'])
        self.assertEqual(svc.view('copy',1)['submission'],first['submission'])
        self.assertEqual(self.transport.call_count,2)
        self.assertEqual(len(self.checks),2)

    @skipUnless(sys.platform == 'darwin', 'Local APFS effects')
    def test_x64_accepts_only_second_copy_and_restores_privately(self):
        self.accept_second('x64','new')

    @skipUnless(sys.platform == 'darwin', 'Local APFS effects')
    def test_arm64_accepts_only_second_copy_and_restores_privately(self):
        self.accept_second('arm64','tracked')

    def test_changed_source_before_first_frame_stops_the_turn(self):
        self.prepare()

        def changed(**kwargs):
            self.source.write_bytes(b'Changed')
            return self.sdk(**kwargs)

        self.transport.side_effect = changed
        with self.assertRaisesRegex(RecordError,'session-abandoned'):
            start_after_owner_review(self.svc,'start','copy',current_review=review_again)
        self.assertEqual(self.wires[0].output,[])
        self.assertEqual(self.svc.view('copy')['state'],'abandoned')
        self.assertFalse(self.checks)

    def test_changed_edit_after_readback_does_not_reach_check(self):
        self.prepare()
        svc = self.svc
        start_after_owner_review(svc,'start','copy',current_review=review_again)
        session,chain = svc.get('copy')
        (svc.edit_root(chain['start'])/'editing'/TARGET).write_bytes(b'Other text')
        with self.assertRaisesRegex(RecordError,'pseudonym-copy-unproven'):
            self.dispatch('submit').submit('changed','copy')
        self.assertEqual(svc.get('copy')[0].ref,session.ref)
        self.assertFalse(self.checks)

    def test_owner_declines_revision_before_reserving_another_turn(self):
        self.prepare('arm64','tracked')
        first = self.submit(1,FINAL)
        self.assertEqual((self.svc.ws.root/TARGET).read_bytes(),b'Original')
        self.assertNotIn('Original',payload(self.wires[0].output[6])['markdown'])
        self.dispatch('revise').revise('revise','copy',first['revise_receipt'],'Adjust summary')
        self.dispatch('start')
        result = start_after_owner_review(self.svc,'start-2','copy',current_review=lambda *_a, **_kw: None)
        self.assertEqual(result['status'],'closed')
        self.assertEqual(self.svc.view('copy')['state'],'revision')
        self.transport.assert_called_once()
        self.assertEqual(self.checks,[FINAL.encode()])

    def test_intermediate_readback_does_not_cover_a_later_edit(self):
        self.prepare()
        self.transport.side_effect = lambda **kw: self.sdk(readback=False, **kw)
        with self.assertRaisesRegex(RecordError,'session-abandoned'):
            start_after_owner_review(self.svc,'start','copy',current_review=review_again)
        self.assertEqual(payload(self.wires[0].output[10])['markdown'],FIRST)
        self.assertEqual(self.svc.view('copy')['state'],'abandoned')
        self.assertFalse(self.checks)

    def test_failed_sealed_check_cannot_publish_a_submission(self):
        self.prepare('arm64')
        start_after_owner_review(self.svc,'start','copy',current_review=review_again)
        session = self.svc.get('copy')[0]
        failed = NS(code=1, stdout=b'', stderr=b'format refused')
        with patch.object(copy.CopyRunner,'_final_check',return_value=failed) as checker:
            with self.assertRaisesRegex(RecordError,'scoped-git-check-failed'):
                self.dispatch('submit').submit('submit','copy')
        checker.assert_called_once()
        self.assertEqual(self.svc.get('copy')[0].ref,session.ref)
        self.assertNotIn('submission',self.svc.view('copy'))
