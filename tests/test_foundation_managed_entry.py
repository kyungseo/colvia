import contextlib,io,shutil,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from colvia.codec import RecordError,canonical_bytes
from colvia.management import ManagerHome
from colvia.managed_entry import ManagedEntry
from colvia.storage.authority import Authority
from colvia.storage.sqlite import runtime_capabilities
from colvia.binding import Locator,ProjectBinding,WorkspaceRegistration,Topology
from colvia.connection import Connections
from colvia.platforms.posix import location
from colvia.work import WorkService
from colvia.cli import main
import test_foundation_slots as slot_fixture
from test_foundation_binding import P,I,W

class ManagedEntryTests(unittest.TestCase):
    slot=slot_fixture.SlotTests.slot
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='managed-entry-');self.base=Path(self.tmp.name)
        self.home=ManagerHome.create(self.base/'home',os_name='macos',architecture='arm64');self.manager=self.home.slots
        caps=tuple(c for c in runtime_capabilities() if c!='foundation-v1')
        self.one=self.slot('one',1,extra=caps);self.two=self.slot('two',2,extra=caps);self.manager.initialize(self.one)
        self.authority=Authority.create(self.home.root/'authorities'/P,project=P,instance=I,generation='first')
        self.root=self.base/'project';self.root.mkdir();self.locator=Locator(P,I,1,'a'*64,W)
        (self.root/'.colvia-link.json').write_bytes(canonical_bytes(self.locator.payload()))
        topology=Topology('plain',location(self.root));store=self.authority.store()
        try:
            Connections(store).connect(operation='connect',binding=ProjectBinding(self.locator,'plain',topology.root),observed=topology,
                workspace=WorkspaceRegistration(W,topology.root,None),verify_topology=lambda:Topology('plain',location(self.root)))
        finally:store.close()
        self.runtime=(str(self.manager.root/'slots/one/python'),'3.14.7','3.54.0')
        with patch('colvia.managed_entry.process_runtime',return_value=self.runtime):
            self.entry=ManagedEntry(self.home.root,pointer=self.one)
    def tearDown(self):self.tmp.cleanup()
    @contextlib.contextmanager
    def readiness_boundary(self,entry):
        with contextlib.ExitStack() as stack:
            for target in ('colvia.managed_entry.discover','colvia.managed_entry.Git','colvia.cli.read_locator','subprocess.Popen','socket.socket','os.posix_spawn','os.fork','os.execve'):
                stack.enter_context(patch(target,side_effect=AssertionError('readiness side effect: '+target)))
            stack.enter_context(patch.object(entry,'workspace',side_effect=AssertionError('no project open')))
            yield

    @contextlib.contextmanager
    def windows_proof_fixture(self, *, create_entry=True, architecture='x64'):
        from copy import copy
        from types import SimpleNamespace
        from unittest.mock import Mock
        from colvia.storage.windows import WindowsFiles

        # Force the entry and lease composition without claiming native NTFS.
        files = WindowsFiles(api=object())
        (self.manager.root/'slots/one').chmod(0o700)
        for method in ('read', 'exists', 'directory_identity', 'private_directory', 'exclusion'):
            setattr(files, method, getattr(self.home.files, method))

        def identity(path):
            stat = path.lstat()
            return stat.st_dev, stat.st_ino

        files.identity = identity
        slots = copy(self.manager)
        slots.files = files
        home = SimpleNamespace(root=self.home.root, files=files, slots=slots,
                               os_name='windows', architecture=architecture)
        recheck, closed = Mock(), Mock()
        verified = self.entry.lease.verified

        def inventory(_, *, _retain_inventory=None):
            if _retain_inventory is not None:
                handles = contextlib.ExitStack()
                handles.callback(closed)
                _retain_inventory(handles, recheck)
            return verified

        with contextlib.ExitStack() as resources, patch(
                'colvia.managed_entry.current_platform', return_value=('windows', architecture)), patch(
                'colvia.managed_entry.ManagerHome', return_value=home), patch(
                'colvia.managed_entry.process_runtime', return_value=self.runtime), patch.object(
                slots, 'verify', side_effect=inventory) as verify:
            entry = ManagedEntry(home.root, pointer=self.one, _resources=resources) if create_entry else None
            yield entry, verify, recheck, closed

    def test_portal_open_rechecks_and_releases_before_serving(self):
        def serve(snapshot, name, **options):
            full.assert_called_once()
            confirm.assert_called_once_with()
            closed.assert_called_once_with()
            self.assertIsNone(entry._inventory)
            options['notify']("http://127.0.0.1:1234")
            return 'requested'

        with self.windows_proof_fixture() as (entry, full, confirm, closed), patch(
                'colvia.knowledge_portal.serve', side_effect=serve) as served, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, main(['--root', str(self.root), '--json', 'knowledge', 'open'], entry=entry))
            served.assert_called_once()

    def test_portal_open_never_serves_with_unconsumed_or_changed_inventory(self):
        for stage in ('before-store', 'during-recheck'):
            with self.subTest(stage=stage), self.windows_proof_fixture() as (entry, full, confirm, closed), patch(
                    'colvia.knowledge_portal.serve') as served, contextlib.redirect_stdout(io.StringIO()):
                with contextlib.ExitStack() as stack:
                    if stage == 'before-store':
                        stack.enter_context(patch('colvia.adapters.git.needs_git', side_effect=PermissionError()))
                    else:
                        confirm.side_effect = RecordError('slot-file-changed')
                    self.assertNotEqual(0, main(['--root', str(self.root), '--json', 'knowledge', 'open'], entry=entry))
                served.assert_not_called()
                self.assertIsNone(entry._inventory)
                closed.assert_called_once_with()
                self.assertEqual(int(stage == 'during-recheck'), confirm.call_count)

    def test_chat_checks_each_open_without_holding_startup_inventory(self):
        from colvia.knowledge_chat import ChatPortal
        binding = self.locator.project, self.locator.instance, self.locator.workspace

        def chat(entry, argument):
            self.assertIsNone(entry._inventory)
            closed.assert_called_once_with()
            client = ChatPortal(entry, self.root, binding)
            with patch('colvia.managed_entry._portal_slots', side_effect=lambda slots: slots) as route, patch.object(
                    client, 'open_verified', return_value={}) as opened:
                client.open()
                client.open()
                self.assertEqual(2, route.call_count)
                self.assertEqual(2, opened.call_count)
            return 0

        with self.windows_proof_fixture() as (entry, full, confirm, closed), patch(
                'colvia.knowledge_chat.main', side_effect=chat) as invoked:
            self.assertEqual(0, main(['knowledge', 'mcp', ':'.join(binding)], entry=entry))
            invoked.assert_called_once()
            self.assertEqual(3, full.call_count)
            confirm.assert_not_called()

    def test_connected_open_consumes_only_one_inventory_proof(self):
        from colvia.updates.lease import open_managed_store

        with self.windows_proof_fixture() as (entry, full, confirm, closed):
            from colvia.managed_entry import authority_for_project

            slots = entry.home.slots
            authority = authority_for_project(entry, P)
            with patch.object(slots.files, 'directory_identity', wraps=slots.files.directory_identity) as identity:
                for expected in (1, 2):
                    with contextlib.closing(open_managed_store(authority, slots,
                            expected_pointer=self.one, _entry=entry, readonly=True)) as store:
                        self.assertIsNotNone(store.root().ref)
                    self.assertEqual(expected, full.call_count)
                    confirm.assert_called_once_with()
                    closed.assert_called_once_with()
            self.assertEqual([entry.home.root, slots.root, slots.root/'slots/one'],
                             [call.args[0] for call in identity.call_args_list])

    def test_protected_and_pseudonym_commands_consume_proof_before_dispatch(self):
        import json

        statements = ['--receipt', 'fixture', '--statement', 'fixture']
        routes = (
            ['scoped-git', 'start', 'fixture'],
            ['scoped-git', 'submit', 'fixture'],
            ['scoped-git', 'revise', 'fixture', *statements],
            ['scoped-git', 'recovery-preview', 'fixture'],
            ['scoped-git', 'resolve-start', 'fixture'],
            ['scoped-git', 'resolve-effect', 'fixture', *statements],
            ['scoped-git', 'request-copy', 'fixture', '--target', 'notes.md'],
            ['scoped-git', 'restore-review', 'fixture', '--revision', '1', '--submission', '1' * 64],
        )
        for architecture in ('arm64', 'x64'):
            for argv in routes:
                with self.subTest(architecture=architecture, action=argv[1]), self.windows_proof_fixture(
                        architecture=architecture) as (entry, full, confirm, closed):
                    output = io.StringIO()

                    def dispatch(args, store, workspace, authority, **kwargs):
                        self.assertEqual((P, W), (store.project, workspace.workspace))
                        self.assertIsNone(entry._inventory)
                        confirm.assert_called_once_with()
                        closed.assert_called_once_with()
                        full.assert_called_once()
                        return {'status': 'closed'}

                    with patch('colvia.cli.dispatch', side_effect=dispatch) as delegated, contextlib.redirect_stdout(output):
                        self.assertEqual(0, main(['--root', str(self.root), '--json', *argv], entry=entry),
                                         output.getvalue())
                    self.assertEqual('closed', json.loads(output.getvalue())['status'])
                    delegated.assert_called_once()

    def test_delivery_resolves_workspace_and_transfers_proof_only_to_this_notification(self):
        with self.windows_proof_fixture() as (entry, full, confirm, closed):
            def send(actual_entry, project, delivery, *, scope, store):
                self.assertIs(entry, actual_entry)
                self.assertEqual((P, 'fixture'), (project, delivery))
                confirm.assert_called_once_with()
                self.assertTrue(scope.active)
                self.assertFalse(store.readonly)
                self.assertIsNone(entry._inventory)
                full.assert_called_once()
                return {'delivery': delivery, 'notification': 'emitted', 'accepted': False}

            with patch('colvia.notice_manager.send', side_effect=send) as sent, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, main(['--root', str(self.root), '--json', 'delivery', 'notify', 'fixture'], entry=entry))
                sent.assert_called_once()
            closed.assert_called_once_with()
            self.assertFalse(sent.call_args.kwargs['scope'].active)

    def test_interrupted_connected_open_releases_proof_and_next_open_runs_full_verification(self):
        with self.windows_proof_fixture() as (entry, full, confirm, closed):
            with patch('colvia.adapters.git.needs_git', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                entry.workspace(self.root, readonly=True)
            closed.assert_called_once_with()
            confirm.assert_not_called()
            self.assertIsNone(entry._inventory)
            _, store, _ = entry.workspace(self.root, readonly=True)
            store.close()
            self.assertEqual(2, full.call_count)
            confirm.assert_not_called()

    def test_plain_opens_never_touch_the_git_registry_or_launch_git(self):
        with (patch('colvia.git_registration._registered_git_locked', side_effect=AssertionError('provider')),
              patch.object(self.entry, 'git', side_effect=AssertionError('configured Git'))):
            for options in ({}, {'observe_git':True}, {'revalidate_git':True}, {'_portal_read':True}):
                for readonly in (True,False):
                    if not readonly and '_portal_read' in options:
                        continue
                    _,store,ws = self.entry.workspace(self.root, readonly=readonly,
                                                      allow_registration=False, **options)
                    with contextlib.closing(store):
                        self.assertIsNone(ws.git)
                        ws.verify()
            with contextlib.ExitStack() as stack:
                _,store,ws = self.entry.workspace(self.root, readonly=True, allow_registration=False,
                                                  observe_git=True, _setup_stack=stack)
                with contextlib.closing(store):
                    self.assertIsNone(ws.git)
                    (self.root/'.git').mkdir()
                    with self.assertRaisesRegex(RecordError,'git-prerequisite-required'):
                        ws.verify()

    def test_inventory_proof_cannot_be_transferred_to_another_process_or_foreign_store(self):
        from copy import copy
        from colvia.updates.lease import open_managed_store

        with self.windows_proof_fixture() as (entry, full, confirm, closed):
            authority = copy(self.authority)
            authority.files = entry.home.files
            # Forked or otherwise unrelated execution must verify for itself.
            with patch('colvia.managed_entry.os.getpid', return_value=entry._inventory_owner[0] + 1):
                with contextlib.closing(open_managed_store(authority, entry.home.slots,
                        expected_pointer=self.one, _entry=entry, readonly=True)):
                    pass
            confirm.assert_not_called()
            closed.assert_not_called()
            self.assertEqual(2, full.call_count)
            # The same project identifier alone cannot lend the proof to
            # a store object from a different file/ownership context.
            with contextlib.closing(open_managed_store(self.authority, entry.home.slots,
                    expected_pointer=self.one, _entry=entry, readonly=True)):
                pass
            self.assertEqual(3, full.call_count)
            confirm.assert_not_called()
            closed.assert_called_once_with()

    def test_inventory_proof_does_not_cross_threads_or_project_directories(self):
        from concurrent.futures import ThreadPoolExecutor
        from copy import copy
        from colvia.managed_entry import authority_for_project

        with self.windows_proof_fixture() as (entry, full, confirm, closed):
            authority = authority_for_project(entry, P)
            with ThreadPoolExecutor(max_workers=1) as worker:
                self.assertIsNone(worker.submit(
                    entry._take_verified_lease, authority, entry.home.slots, self.one).result(timeout=10))
            full.assert_called_once()
            confirm.assert_not_called()
            closed.assert_not_called()
            foreign = copy(authority)
            foreign.root = self.base / 'unrelated-authority'
            self.assertIsNone(entry._take_verified_lease(foreign, entry.home.slots, self.one))
            full.assert_called_once()
            confirm.assert_not_called()
            closed.assert_called_once_with()
            with contextlib.closing(authority.store(readonly=True)):
                pass
            self.assertEqual(2, full.call_count)
            confirm.assert_not_called()

    def test_manager_forwarding_releases_inventory_before_lifecycle_dispatch(self):
        with self.windows_proof_fixture() as (entry, full, confirm, closed):
            def manager(_, *, entry):
                closed.assert_called_once_with()
                self.assertIsNone(entry._inventory)
                return 0

            with patch('colvia.manager_entry.main', side_effect=manager) as delegated:
                self.assertEqual(0, main(['manage', 'status'], entry=entry))
            delegated.assert_called_once()
            full.assert_called_once()
            confirm.assert_not_called()

    def runtime_arguments(self):
        return ['--management-root', str(self.home.root), '--runtime-slot', self.one['slot'],
                '--runtime-manifest-sha256', self.one['manifest_sha256']]

    def test_product_entry_routes_runtime_inventory_only_to_connected_work(self):
        from colvia.managed_entry import main as product
        from colvia.updates.lease import open_managed_store

        cases = (
            ('ordinary', ['ordinary', 'view', 'demo'], True),
            ('group', ['group', '--destination', W, 'view', 'demo'], True),
            ('external initialization', ['--finish-plain-work', 'ordinary', 'view', 'demo'], False),
        )
        for route, argv, carries_proof in cases:
            with self.subTest(route=route), self.windows_proof_fixture(create_entry=False) as (_, full, confirm, closed):
                def open_store(entry):
                    self.assertEqual(carries_proof, entry._inventory is not None)
                    from colvia.managed_entry import authority_for_project

                    return open_managed_store(authority_for_project(entry, P), entry.home.slots,
                                              expected_pointer=entry.pointer, _entry=entry, readonly=True)

                def workspace(entry, root, *, readonly, observe_git):
                    self.assertTrue(observe_git)
                    self.assertTrue(readonly)
                    return self.authority, open_store(entry), object()

                def external(entry, args):
                    with contextlib.closing(open_store(entry)) as store:
                        self.assertIsNotNone(store.root().ref)
                    return {}

                with patch.object(ManagedEntry, 'workspace', autospec=True, side_effect=workspace), patch(
                        'colvia.cli.dispatch', return_value={}), patch(
                        'colvia.external_init.finish', side_effect=external), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, product(self.runtime_arguments() + argv))
                self.assertEqual(1 if carries_proof else 2, full.call_count)
                self.assertEqual(int(carries_proof), confirm.call_count)
                closed.assert_called_once_with()

    def test_native_manager_repair_and_notification_routes_do_not_take_product_proof(self):
        from colvia.manager_entry import main as manager

        prefix = self.runtime_arguments() + ['--json']
        for route, argv in (
                ('manager', ['status']),
                ('repair', ['--repair', 'repair-preview']),
                ('notification receiver', ['--receiver-source', str(self.base / 'receiver.exe'), 'notice-identity'])):
            with self.subTest(route=route), self.windows_proof_fixture(create_entry=False) as (_, full, confirm, closed):
                def dispatch(args, entry):
                    self.assertIsNone(entry._inventory)
                    return {'app': 'test.app', 'cls': 'test'}

                with patch('colvia.manager_entry.run', side_effect=dispatch) as run, patch(
                        'colvia.updates.repair.RecoveryManager') as recovery, contextlib.redirect_stdout(io.StringIO()):
                    recovery.return_value.preview.return_value = {}
                    self.assertEqual(0, manager(prefix + argv))
                self.assertEqual(int(route != 'repair'), full.call_count)
                self.assertEqual(int(route != 'repair'), run.call_count)
                self.assertEqual(int(route == 'repair'), recovery.call_count)
                confirm.assert_not_called()
                closed.assert_not_called()

    def test_inventory_proof_refuses_same_selection_executable_change(self):
        from colvia.updates.lease import open_managed_store

        with self.windows_proof_fixture() as (entry, full, confirm, closed):
            slots = entry.home.slots
            from colvia.managed_entry import authority_for_project

            authority = authority_for_project(entry, P)
            with patch.object(slots.files, 'identity', return_value=('different-file',)), self.assertRaisesRegex(
                    RecordError, 'slot-file-changed'):
                open_managed_store(authority, slots, expected_pointer=self.one, _entry=entry)
            full.assert_called_once()
            confirm.assert_not_called()
            closed.assert_called_once_with()

    def test_inventory_proof_different_selection_rereads_and_refuses(self):
        from colvia.updates.lease import open_managed_store

        with self.windows_proof_fixture() as (entry, full, confirm, closed):
            slots = entry.home.slots
            from colvia.managed_entry import authority_for_project

            authority = authority_for_project(entry, P)
            with patch.object(slots, 'selection', return_value=(b'changed', {'selected': self.two})) as select:
                with self.assertRaisesRegex(RecordError, 'runtime-entry-selection-changed'):
                    open_managed_store(authority, slots, expected_pointer=self.one, _entry=entry)
                self.assertEqual(2, select.call_count)
            full.assert_called_once()
            confirm.assert_not_called()
            closed.assert_called_once_with()

    def test_unqualified_execution_refuses_before_workspace_or_input_access(self):
        for arguments in (['prepare','run','--request','/unavailable/request'],['start','run','--receipt','unused','--statement','Run']):
            with self.readiness_boundary(self.entry):
                out=io.StringIO()
                with contextlib.redirect_stdout(out):code=main(['--json','execution',*arguments],entry=self.entry)
                self.assertEqual(2,code);self.assertIn('execution-qualified-runtime-required',out.getvalue())
    def test_managed_parser_refuses_abbreviations_and_port_injection(self):
        from colvia.cli import parser
        for args in (['execution','start','run','--rece','unused','--statement','Run'],
                     ['execution','start','run','--receipt','unused','--statement','Run','--factory','arbitrary.module']):
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):parser(managed=True).parse_args(args)
    def test_execution_readiness_never_opens_project_or_starts_process(self):
        import json,subprocess,socket,os
        from contextlib import ExitStack
        def snapshot():return {str(p.relative_to(self.home.root)):(p.read_bytes(),p.stat().st_mtime_ns) for p in self.home.root.rglob('*') if p.is_file()}
        before=snapshot()
        with ExitStack() as stack:
            for target in ('colvia.managed_entry.discover','colvia.managed_entry.Git','colvia.cli.read_locator','subprocess.Popen','socket.socket','os.posix_spawn','os.fork','os.execve'):
                stack.enter_context(patch(target,side_effect=AssertionError('readiness must not call '+target)))
            stack.enter_context(patch.object(self.entry,'workspace',side_effect=AssertionError('must not open records')))
            out=io.StringIO()
            with contextlib.redirect_stdout(out):code=main(['--root','/inaccessible-project','--json','execution','readiness'],entry=self.entry)
        self.assertEqual(0,code,out.getvalue());r=json.loads(out.getvalue());self.assertEqual('absent',r['state']);self.assertFalse(r['dispatch_available'])
        self.assertEqual(before,snapshot());self.assertEqual(frozenset(),self.entry.optional_features())

    def test_prepared_assets_keep_managed_execution_disabled_and_corruption_is_explicit(self):
        import hashlib,json
        from colvia.codec import decode_canonical
        from colvia.execution.assets import ASSETS,DESCRIPTOR
        from colvia.platforms.posix import snapshot,ObservationBudget
        target=self.slot('assets',3,extra=tuple(c for c in runtime_capabilities() if c!='foundation-v1'))
        slot=self.manager.root/'slots/assets';resources={}
        for role,(name,_) in ASSETS.items():
            path=slot/name;path.parent.mkdir(exist_ok=True);raw=(role+' fixture').encode();path.write_bytes(raw);path.chmod(0o600)
            resources[role]=dict(path=name,size=len(raw),sha256=hashlib.sha256(raw).hexdigest(),mode='100644')
        (slot/DESCRIPTOR).write_bytes(canonical_bytes(dict(version=1,os='macos',architecture='arm64',resources=resources)))
        manifest=decode_canonical((slot/'manifest.json').read_bytes());manifest['inventory']=[e for e in snapshot(slot,ObservationBudget(100,100000)).entries if e['path']!='manifest.json']
        raw=canonical_bytes(manifest);(slot/'manifest.json').write_bytes(raw);target['manifest_sha256']=hashlib.sha256(raw).hexdigest()
        old,_=self.manager.selection();self.manager.activate(target,expected_selection=old,read_requirements=runtime_capabilities())
        with patch('colvia.managed_entry.process_runtime',return_value=(str(slot/'python'),'3.14.7','3.54.0')):
            entry=ManagedEntry(self.home.root,pointer=target)
        with self.readiness_boundary(entry):
            out=io.StringIO()
            with contextlib.redirect_stdout(out):code=main(['--json','execution','readiness'],entry=entry)
            self.assertEqual(0,code,out.getvalue());self.assertEqual('prepared-dispatch-unavailable',json.loads(out.getvalue())['state'])
            self.assertEqual(frozenset(),entry.optional_features())
            (slot/ASSETS['worker'][0]).unlink()
            out=io.StringIO()
            with contextlib.redirect_stdout(out):code=main(['--json','execution','readiness'],entry=entry)
            self.assertEqual(2,code);self.assertEqual('document-assets-changed',json.loads(out.getvalue())['error'])

    def test_readiness_checks_current_selection_and_manifest(self):
        old,_=self.manager.selection();self.manager.activate(self.two,expected_selection=old,read_requirements=runtime_capabilities())
        with self.assertRaisesRegex(RecordError,'runtime-selection-changed'):self.entry.document_execution_readiness()

    def test_manifest_mismatch_and_deleted_cwd_are_read_only(self):
        import json
        with self.readiness_boundary(self.entry),patch('pathlib.Path.cwd',side_effect=FileNotFoundError('deleted cwd')):
            out=io.StringIO()
            with contextlib.redirect_stdout(out):code=main(['--json','execution','readiness'],entry=self.entry)
            self.assertEqual(0,code,out.getvalue())
        manifest=self.manager.root/'slots/one/manifest.json';manifest.write_bytes(manifest.read_bytes()+b' ')
        with self.assertRaisesRegex(RecordError,'slot-manifest-mismatch'):self.entry.document_execution_readiness()
    def test_unexpected_readiness_failure_does_not_claim_uncertain_write(self):
        import json
        with self.readiness_boundary(self.entry),patch.object(self.entry,'document_execution_readiness',side_effect=KeyError('inventory')):
            out=io.StringIO()
            with contextlib.redirect_stdout(out):code=main(['--json','execution','readiness'],entry=self.entry)
        value=json.loads(out.getvalue());self.assertEqual(2,code);self.assertEqual('document-assets-inspection-failed',value['error'])
        self.assertNotIn('operation',value);self.assertIn('실행이나 기록 변경은 하지 않았습니다',value['message'])

    def test_readiness_os_error_is_not_a_workspace_failure(self):
        import json
        for error,expected in ((OSError('scan failed'),'document-assets-inspection-failed'),(PermissionError('blocked'),'access-denied')):
            with self.subTest(expected=expected),self.readiness_boundary(self.entry),patch.object(self.entry,'document_execution_readiness',side_effect=error):
                out=io.StringIO()
                with contextlib.redirect_stdout(out):code=main(['--json','execution','readiness'],entry=self.entry)
                value=json.loads(out.getvalue());self.assertEqual(2,code);self.assertEqual(expected,value['error']);self.assertNotIn('operation',value)

    def test_mac_candidate_runtime_still_requires_exact_process_tuple(self):
        import hashlib
        from colvia.codec import decode_canonical
        caps=tuple(c for c in runtime_capabilities() if c!='foundation-v1')
        target=self.slot('mac-runtime',3,extra=caps);file=self.manager.root/'slots/mac-runtime/manifest.json'
        m=decode_canonical(file.read_bytes());m.update(python_version='3.14.10',sqlite_version='3.53.1')
        raw=canonical_bytes(m);file.write_bytes(raw);target['manifest_sha256']=hashlib.sha256(raw).hexdigest()
        before,_=self.manager.selection();self.manager.activate(target,expected_selection=before,read_requirements=runtime_capabilities())
        exact=(str(self.manager.root/'slots/mac-runtime/python'),'3.14.10','3.53.1')
        with patch('colvia.managed_entry.process_runtime',return_value=exact):ManagedEntry(self.home.root,pointer=target)
        for actual in ((exact[0],'3.14.7',exact[2]),(exact[0],exact[1],'3.53.2'),('/wrong/python',*exact[1:])):
            with patch('colvia.managed_entry.process_runtime',return_value=actual),self.assertRaisesRegex(RecordError,'dedicated-runtime-mismatch'):
                ManagedEntry(self.home.root,pointer=target)

    def test_guide_needs_no_project_authority_and_missing_payload_is_explicit(self):
        with patch.object(self.entry,'workspace',side_effect=AssertionError('guide must not open records')):
            with patch.object(self.entry,'guide',return_value='Bundled guidance'):
                output=io.StringIO()
                with contextlib.redirect_stdout(output):code=main(['guide'],entry=self.entry)
                self.assertEqual(0,code);self.assertIn('Bundled guidance',output.getvalue())
        with self.assertRaisesRegex(RecordError,'managed-guide-unavailable'):self.entry.guide()
    def test_invalid_topic_stays_out_of_output_and_old_slot_cannot_serve_a_loose_file(self):
        import json
        directory = self.manager.root/'slots/one/adapters/colvia-work'
        directory.mkdir(parents=True)
        (directory/'work.md').write_text('unlisted guide')
        with self.assertRaisesRegex(RecordError, 'managed-guide-unavailable'):
            self.entry.guide('work')
        from itertools import product
        from colvia.guide_topics import TOPIC_NAMES
        invalid = (['WORK'], [''], ['../private'], ['--private'], ['work', 'private'])
        for lang, bad, prefix in product(('ko', 'en'), invalid, ([], ['--json'])):
            with self.subTest(lang=lang, bad=bad, prefix=prefix), patch('colvia.ui_language.ui_preference', return_value=lang):
                output = io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    self.assertEqual(2, main(prefix + ['guide', *bad], entry=self.entry))
                self.assertNotIn('private', output.getvalue())
                message = output.getvalue()
                if prefix:
                    result = json.loads(message)
                    self.assertEqual('invalid-guide-topic', result['error'])
                    message = result['message']
                self.assertIn('recovery', message)
                self.assertIn(', '.join(TOPIC_NAMES), message)
                self.assertIn('guide 앞에 --json' if lang == 'ko' else '--json before guide', message)

    def test_project_launcher_manager_is_bound_without_opening_work_records(self):
        with patch.object(self.entry,'workspace',side_effect=AssertionError('must not open Work records')):
            output=io.StringIO()
            with contextlib.redirect_stdout(output):code=main(['--root',str(self.root),'--json','manage','status'],entry=self.entry)
            self.assertEqual(0,code);self.assertIn('ready',output.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as help_out,self.assertRaises(SystemExit) as help_exit:
                main(['manage','--help'],entry=self.entry)
            self.assertEqual(0,help_exit.exception.code);self.assertIn('notice-check',help_out.getvalue());self.assertNotIn('--management-root',help_out.getvalue())
            with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                main(['manage','--management-root',str(self.base/'foreign'),'status'],entry=self.entry)
    def test_session_update_check_uses_bound_manager_without_opening_work(self):
        import json
        from unittest.mock import Mock

        config={'version':1,'channel':'preview','target':'release.zip',
                'metadata_url':'https://example.invalid/metadata/','target_url':'https://example.invalid/targets/'}
        (self.home.root/'updates.json').write_bytes(canonical_bytes(config))
        fetcher=Mock()
        update=dict(state='current',installed=dict(release='0.6.4',sequence=12))
        with patch.object(self.entry,'workspace',side_effect=AssertionError('must not open Work records')), \
             patch.object(self.entry,'git',side_effect=AssertionError('must not require Git')), \
             patch('colvia.manager_entry.https_fetcher',return_value=fetcher) as fetch, \
             patch('colvia.manager_entry.Trust'), \
             patch('colvia.manager_entry.ReleaseUpdate.check',return_value=update) as check:
            output=io.StringIO()
            with contextlib.redirect_stdout(output):
                code=main(['--root',str(self.root),'--json','manage','update-check'],entry=self.entry)
        self.assertEqual(0,code)
        self.assertEqual(update,json.loads(output.getvalue()))
        fetch.assert_called_once_with(metadata_url=config['metadata_url'],target_url=config['target_url'],seconds=15)
        check.assert_called_once_with('release.zip')
        fetcher.close.assert_called_once_with()

    def test_project_notification_resolves_own_project_without_reading_locator_manually(self):
        with patch('colvia.notice_manager.send',return_value=dict(delivery='ready',notification='emitted',accepted=False)) as send:
            with contextlib.redirect_stdout(io.StringIO()):code=main(['--root',str(self.root),'delivery','notify','ready'],entry=self.entry)
            self.assertEqual(0,code);send.assert_called_once_with(self.entry,P,'ready')
    def test_real_process_cannot_claim_fixture_python(self):
        with self.assertRaisesRegex(RecordError,'dedicated-runtime-mismatch'):ManagedEntry(self.home.root,pointer=self.one)
    def test_cli_routes_without_authority_id_or_user_python(self):
        with patch.dict('os.environ',{'PATH':'/not-a-python-path','PYTHONHOME':'/not-a-python-home'}):
            output=io.StringIO()
            with contextlib.redirect_stdout(output):code=main(['--root',str(self.root),'--json','ordinary','list'],entry=self.entry)
            self.assertEqual(0,code,output.getvalue());self.assertNotIn(str(self.home.root),output.getvalue())
    def test_plan_and_accept_use_same_managed_store(self):
        authority,store,workspace=self.entry.workspace(self.root,readonly=False)
        try:
            work=WorkService(store,workspace);plan=work.plan(operation='p',work='report',title='보고서',goal='문의 비교',scope=['report.md'],checks=['원본 보존'])
            work.approve(operation='a',work='report',receipt=plan['receipt'],statement='진행');work.start(operation='s',work='report')
            (self.root/'report.md').write_bytes(b'report')
            review=work.submit(operation='r',work='report',summary='보고서',checks=[dict(name='원본 보존',status='passed',detail='원본 없음')])
            result=work.accept(operation='accept',work='report',receipt=review['receipt'],statement='마무리')
            self.assertEqual('completed',result['state'])
        finally:store.close()
    def test_managed_delivery_submits_with_resolved_authority(self):
        import json,time
        from colvia.delivery.service import DeliveryService
        authority,store,workspace=self.entry.workspace(self.root,readonly=False)
        try:
            work=WorkService(store,workspace)
            p=work.plan(operation='p',work='report',title='보고서',goal='집계',scope=['report.md'],checks=['원본 보존'])
            work.approve(operation='a',work='report',receipt=p['receipt'],statement='진행');work.start(operation='s',work='report')
            (self.root/'report.md').write_text('ready report')
            delivery=DeliveryService(work)
            prepared=delivery.prepare(operation='dp',delivery='ready',work='report',action='submit',deadline_ns=time.time_ns()+600*10**9,
                summary='검토할 보고서',checks=[dict(name='원본 보존',status='passed',detail='합성 원본 없음')])
            delivery.start(operation='ds',delivery='ready',receipt=prepared['receipt'],statement='제출까지 진행')
        finally:store.close()
        output=io.StringIO()
        with contextlib.redirect_stdout(output):code=main(['--root',str(self.root),'--json','delivery','run','ready'],entry=self.entry)
        self.assertEqual(0,code,output.getvalue());self.assertEqual('finished',json.loads(output.getvalue())['state'])
        _,store,workspace=self.entry.workspace(self.root,readonly=True)
        try:self.assertEqual('review',WorkService(store,workspace).view('report')['state'])
        finally:store.close()

    def test_managed_optional_execution_refuses_enabling_but_keeps_history_readable(self):
        import json
        from colvia.configuration import Configuration,enabled
        for action in ('preview','apply'):
            output=io.StringIO();tail=[] if action=='preview' else ['--receipt','unused','--statement','활성화']
            with contextlib.redirect_stdout(output):code=main(['--root',str(self.root),'--json','configuration',action,'--enable','official-execution',*tail],entry=self.entry)
            self.assertEqual(2,code);self.assertEqual('runtime-feature-unavailable',json.loads(output.getvalue())['error'])
        # A retained source API configuration remains readable and can be disabled.
        _,store,_=self.entry.workspace(self.root,readonly=False)
        try:
            config=Configuration(store);p=config.preview(['official-execution'])
            config.apply(operation='source-config',features=['official-execution'],receipt=p['receipt'],statement='합성 과거 설정')
        finally:store.close()
        output=io.StringIO()
        with contextlib.redirect_stdout(output):code=main(['--root',str(self.root),'--json','configuration','show'],entry=self.entry)
        self.assertEqual(0,code);self.assertEqual(['official-execution'],json.loads(output.getvalue())['enabled'])
        output=io.StringIO()
        with contextlib.redirect_stdout(output):code=main(['--root',str(self.root),'--json','configuration','preview'],entry=self.entry)
        self.assertEqual(0,code);receipt=json.loads(output.getvalue())['receipt']
        with contextlib.redirect_stdout(io.StringIO()):code=main(['--root',str(self.root),'configuration','apply','--receipt',receipt,'--statement','실행 비활성화'],entry=self.entry)
        self.assertEqual(0,code)

    def test_managed_worker_refusal_keeps_recovery_in_the_connected_project(self):
        import json
        output=io.StringIO()
        with contextlib.redirect_stdout(output):code=main(['--root',str(self.root),'--json','worker','--destination',W,'view','missing'],entry=self.entry)
        value=json.loads(output.getvalue())
        self.assertEqual(2,code);self.assertNotEqual('command-outcome-unknown',value['error'])
        self.assertEqual('Use the same connected project folder and managed launcher.',value['recovery_context'])
        self.assertNotIn('--authority',value['recovery_command'])

    def test_update_between_launch_and_open_refuses_old_python(self):
        before,_=self.manager.selection();self.manager.activate(self.two,expected_selection=before,read_requirements=runtime_capabilities())
        with self.assertRaisesRegex(RecordError,'runtime-selection-changed'):self.entry.workspace(self.root,readonly=True)
        with patch('colvia.managed_entry.process_runtime',return_value=self.runtime),self.assertRaisesRegex(RecordError,'entry-selection-changed'):
            ManagedEntry(self.home.root,pointer=self.one)
    def test_open_authority_rechecks_exact_launch_pointer(self):
        authority,store,_=self.entry.workspace(self.root,readonly=True);store.close()
        before,_=self.manager.selection();self.manager.activate(self.two,expected_selection=before,read_requirements=runtime_capabilities())
        with self.assertRaisesRegex(RecordError,'entry-selection-changed'):authority.store()
    def test_copied_locator_does_not_show_original_as_current(self):
        copied=self.base/'copy';shutil.copytree(self.root,copied)
        with self.assertRaisesRegex(RecordError,'project-location-changed'):self.entry.workspace(copied,readonly=True)
    def test_ignored_user_tool_environment_is_not_a_git_registration(self):
        (self.root/'.git').mkdir()
        with patch.dict('os.environ',{'GIT_EXEC_PATH':'/untrusted','PATH':'/untrusted'}),self.assertRaisesRegex(RecordError,'git-prerequisite-required'):
            self.entry.workspace(self.root,readonly=True)

if __name__=='__main__':unittest.main()

class ManagedGitEntryTests(unittest.TestCase):
    """Shared authority routing from ordinary/sibling/app-nested workspaces.

    Only process-runtime identity is mocked; Git and project files are real local
    synthetic fixtures. This does not re-run any desktop permission probe.
    """
    from test_foundation_git import GitFixture
    command=GitFixture.command
    slot=slot_fixture.SlotTests.slot
    def setUp(self):
        self.GitFixture.setUp(self)
        self.fixture_home=self.home
        self.management=ManagerHome.create(self.fixture_home/'manager',os_name='macos',architecture='arm64');self.manager=self.management.slots
        caps=tuple(c for c in runtime_capabilities() if c!='foundation-v1');self.one=self.slot('one',1,extra=caps);self.manager.initialize(self.one)
        (self.management.root/'tools.json').write_bytes(canonical_bytes(dict(version=1,git=dict(path=str(self.git.executable),sha256=self.git.sha256,version=self.git.version))))
        import hashlib
        (self.management.root/'bin').mkdir(mode=0o700);raw=b'synthetic entry not executed'
        path=self.management.root/'bin/colvia';path.write_bytes(raw);path.chmod(0o700)
        (self.management.root/'entry.json').write_bytes(canonical_bytes(dict(version=1,os='macos',architecture='arm64',sha256=hashlib.sha256(raw).hexdigest())))
        from colvia.project_setup import ProjectSetup
        setup=ProjectSetup(self.management,self.git);preview=setup.preview(self.root)
        setup.start(operation='connect',plan=preview['plan'],receipt=preview['receipt'],statement='적용')
        for _ in range(4):setup.resume('connect')
        self.project=preview['plan']['project']
        runtime=(str(self.manager.root/'slots/one/python'),'3.14.7','3.54.0')
        with patch('colvia.managed_entry.process_runtime',return_value=runtime):self.entry=ManagedEntry(self.management.root,pointer=self.one)
    def tearDown(self):self.GitFixture.tearDown(self)
    def test_sibling_and_nested_share_history_but_have_distinct_workspace_identity(self):
        roots=[self.root,self.fixture_home/'sibling',self.root/'.claude/worktrees/nested']
        roots[2].parent.mkdir(parents=True)
        self.command('worktree','add','-q','-b','sibling',str(roots[1]));self.command('worktree','add','-q','-b','nested',str(roots[2]))
        identities=[]
        for n,root in enumerate(roots):
            if n:
                with self.assertRaisesRegex(RecordError,'registration-required'):self.entry.workspace(root,readonly=True)
            authority,store,workspace=self.entry.workspace(root,readonly=False)
            try:
                identities.append(workspace.workspace);self.assertEqual(self.project,authority.project)
            finally:store.close()
        # Establish each authorized folder before the parent observes its nested
        # structural boundary. An unregistered nested checkout is never ignored.
        for n,root in enumerate(roots):
            authority,store,workspace=self.entry.workspace(root,readonly=False)
            try:
                service=WorkService(store,workspace)
                p=service.plan(operation='plan'+str(n),work='work'+str(n),title='합성 작업',goal='서로 다른 폴더의 결과',scope=['result.md'],checks=['확인'])
                self.assertEqual('planned',p['state'])
            finally:store.close()
        self.assertEqual(3,len(set(identities)))
        for root in roots:
            authority,store,workspace=self.entry.workspace(root,readonly=True)
            try:
                service=WorkService(store,workspace)
                for n in range(3):self.assertEqual('planned',service.view('work'+str(n))['state'])
            finally:store.close()

    def test_qualified_availability_still_requires_project_opt_in(self):
        import json
        from colvia.configuration import enabled
        with patch('colvia.execution.managed_factory.qualified_release',return_value={}),patch.object(self.entry,'document_execution_readiness',return_value={'assets_verified':True}):
            self.assertEqual(frozenset({'official-execution'}),self.entry.optional_features())
            _,store,_=self.entry.workspace(self.root,readonly=True)
            try:self.assertEqual(frozenset(),enabled(store))
            finally:store.close()
            output=io.StringIO()
            with contextlib.redirect_stdout(output):code=main(['--root',str(self.root),'--json','configuration','preview','--enable','official-execution'],entry=self.entry)
            self.assertEqual(0,code);receipt=json.loads(output.getvalue())['receipt']
            with contextlib.redirect_stdout(io.StringIO()):code=main(['--root',str(self.root),'--json','configuration','apply','--enable','official-execution','--receipt',receipt,'--statement','Enable exact optional feature'],entry=self.entry)
            self.assertEqual(0,code)
    def test_resolution_command_preview_is_readonly_and_apply_is_explicit(self):
        seen=[]
        def resolve(args,store,workspace,authority):
            seen.append((args.action,store.readonly));return dict(state='synthetic-resolution')
        with patch.object(self.entry,'document_resolution',side_effect=resolve):
            for tail in (['resolve-preview','run'],['resolve','run','--receipt','synthetic','--statement','Record unresolved']):
                with contextlib.redirect_stdout(io.StringIO()):code=main(['--root',str(self.root),'--json','execution',*tail],entry=self.entry)
                self.assertEqual(0,code)
        self.assertEqual([('resolve-preview',True),('resolve',False)],seen)

    def test_broken_optional_runtime_does_not_block_show_or_disable(self):
        import json
        from colvia.configuration import Configuration
        _,store,_=self.entry.workspace(self.root,readonly=False)
        try:
            config=Configuration(store);p=config.preview(['official-execution'])
            config.apply(operation='enable-fixture',features=['official-execution'],receipt=p['receipt'],statement='Synthetic enable')
        finally:store.close()
        with patch.object(self.entry,'optional_features',side_effect=OSError('broken runtime')) as unavailable:
            for action in ('show','preview'):
                out=io.StringIO()
                with contextlib.redirect_stdout(out):code=main(['--root',str(self.root),'--json','configuration',action],entry=self.entry)
                self.assertEqual(0,code)
                if action=='preview':receipt=json.loads(out.getvalue())['receipt']
            with contextlib.redirect_stdout(io.StringIO()):code=main(['--root',str(self.root),'--json','configuration','apply','--receipt',receipt,'--statement','Disable'],entry=self.entry)
            self.assertEqual(0,code);unavailable.assert_not_called()
            with contextlib.redirect_stdout(io.StringIO()):code=main(['--root',str(self.root),'--json','configuration','preview','--enable','official-execution'],entry=self.entry)
            self.assertNotEqual(0,code);unavailable.assert_called_once()

    def test_resolution_nonrecord_failure_is_not_input_error(self):
        import json
        for error in (ValueError('decode'),TypeError('runtime')):
            out=io.StringIO()
            with patch.object(self.entry,'document_resolution',side_effect=error),contextlib.redirect_stdout(out):
                code=main(['--root',str(self.root),'--json','execution','resolve','run','--receipt','x','--statement','Resolve'],entry=self.entry)
            self.assertNotEqual(0,code);self.assertEqual('execution-outcome-unknown',json.loads(out.getvalue())['error'])
