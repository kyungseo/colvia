"""Managed parser and immutable runtime-admission guards."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from colvia.cli import parser
from colvia.codec import RecordError, require
from colvia.scoped_git_records import WINDOWS_EXPANDED_AUDITED_PROFILES
from colvia import managed_scoped_git as admission


class ManagedScopedGitEntry(unittest.TestCase):
    def test_installed_parser_reuses_work_actions(self):
        parse = parser(managed=True)
        p = parse.parse_args(['scoped-git','plan','hello','--agent-kind','claude-code',
                              '--target','a.ts','--title','Change a','--mxc','/mxc','--agent','/claude',
                              '--checker','/node','--input','check.cjs','--arg','check.cjs'])
        self.assertEqual(p.agent_kind,'claude-code')
        self.assertFalse(hasattr(p,'synthetic_opt_in'))
        for action in ('start','submit','view'):
            p = parse.parse_args(['scoped-git',action,'hello'])
            self.assertEqual((p.group,p.action,p.work),('scoped-git',action,'hello'))

    def test_unqualified_plan_has_no_access_to_product_records(self):
        with patch.object(admission,'current_platform',return_value=('windows','x64')), \
             patch.dict(admission.QUALIFIED,{},clear=True), \
             patch.object(admission,'ScopedGitWork') as scoped:
            with self.assertRaisesRegex(RecordError,'scoped-git-release-unqualified'):
                admission.managed_service(Mock(),Mock(),Mock(),Mock(),'plan','test','claude-code')
            scoped.return_value.get.assert_not_called()

    def test_managed_windows_profile_matches_native_architecture(self):
        for arch, expected in WINDOWS_EXPANDED_AUDITED_PROFILES.items():
            for other, candidate in WINDOWS_EXPANDED_AUDITED_PROFILES.items():
                key = ('windows', arch, 'claude-code')
                with self.subTest(arch=arch, profile=other), patch.dict(admission.QUALIFIED, {key: (candidate, {})}):
                    if candidate == expected:
                        self.assertEqual(admission.qualified_profile(key), (expected, {}))
                    else:
                        with self.assertRaisesRegex(RecordError, 'scoped-git-release-unqualified'):
                            admission.qualified_profile(key)

    def test_approved_plan_cannot_switch_slot_or_tool_bytes(self):
        key=('windows','x64','claude-code')
        tool_hashes={'mxc':'a'*64,'agent':'b'*64,'checker':'c'*64}
        tools={role:{'sha256':value} for role,value in tool_hashes.items()}
        entry=SimpleNamespace(pointer={'manifest_sha256':'d'*64},lease=Mock())
        with patch.object(admission,'current_platform',return_value=key[:2]), \
             patch.dict(admission.QUALIFIED,{key:(WINDOWS_EXPANDED_AUDITED_PROFILES['x64'],tool_hashes)}), \
             patch.object(admission,'ScopedGitWork') as scoped:
            stored=admission.active_admission(entry,'claude-code',tools)
            scoped.return_value.get.return_value=(None,{'plan':SimpleNamespace(payload={
                'admission':stored,'tools':tools,
            })})
            def verify(plan):
                require(scoped.return_value.admit(plan.payload['tools'])==plan.payload['admission'],
                        'scoped-git-release-approval-changed')
            scoped.return_value.require_managed_admission.side_effect = verify
            self.assertIs(admission.managed_service(entry,Mock(),Mock(),Mock(),'start','test',None),
                          scoped.return_value)
            entry.pointer['manifest_sha256']='e'*64
            with self.assertRaisesRegex(RecordError,'scoped-git-release-approval-changed'):
                admission.managed_service(entry,Mock(),Mock(),Mock(),'start','test',None)
            tools['agent']['sha256']='f'*64
            with self.assertRaisesRegex(RecordError,'scoped-git-release-tools-changed'):
                admission.managed_service(entry,Mock(),Mock(),Mock(),'start','test',None)

    def test_retired_codex_blocks_mutations_but_leaves_existing_records_readable(self):
        from contextlib import contextmanager
        from pathlib import PureWindowsPath

        from colvia.scoped_git import ScopedGitWork

        for architecture, pseudonym in (('x64', False), ('arm64', False), ('arm64', True)):
            with self.subTest(architecture=architecture, pseudonym=pseudonym):
                path = str(PureWindowsPath('C:/Official/0.175.0/bin/codex.exe'))
                profile = 'colvia-scoped-windows'
                key = ('windows', architecture, 'codex')
                pins = {'agent': 'a'*64, 'mxc': 'b'*64, 'checker': 'c'*64}
                tools = {role: {'path': path if role == 'agent' else role, 'sha256': digest}
                         for role, digest in pins.items()}
                entry = SimpleNamespace(home=SimpleNamespace(os_name='windows', root='C:/Colvia'),
                                        pointer={'manifest_sha256': 'd'*64}, lease=Mock())
                frozen = {'agent': 'codex', 'os': 'windows', 'architecture': architecture,
                          'profile': profile, 'runtime_manifest_sha256': entry.pointer['manifest_sha256']}
                plan = SimpleNamespace(ref=SimpleNamespace(version=6 if pseudonym else 4), payload={
                    'admission': frozen, 'preimages': {'value.md' if pseudonym else 'value.ts': None},
                    'check_environment': admission._SEALED_CHECK, 'tools': tools, 'inputs': ['check.cjs'],
                })
                if pseudonym:
                    plan.payload['pseudonym_grant'] = 'c'*64
                service = Mock()
                service.require_managed_admission.side_effect = lambda record: ScopedGitWork.require_managed_admission(service, record)

                retired = False
                @contextmanager
                def hold(tool):
                    self.assertEqual(tool, tools['agent'])
                    if retired:
                        raise RecordError('scoped-git-codex-runtime-changed') from FileNotFoundError(path)
                    yield

                with (patch.object(admission, 'profile_key', return_value=key),
                      patch.object(admission, 'qualified_profile', return_value=(profile, pins)),
                      patch.object(admission, '_qualified_codex'),
                      patch('colvia.protected_tools.ProtectedTools') as factory):
                    pinned = factory.return_value
                    pinned.uses_installed_codex.return_value = True
                    pinned.hold_verified_codex.side_effect = hold
                    for action, state in (('submit', 'session'), ('accept', 'submission'), ('revise', 'submission')):
                        retired = False
                        head = SimpleNamespace(state=state, revision=1)
                        session = SimpleNamespace(payload={'session': {}})
                        service.get.return_value = (head, {'plan': plan, 'session': session, state: head})
                        options = (entry, None, None, None, action, 'synthetic', None)
                        self.assertIs(admission.managed_service(*options, service=service), service)
                        retired = True
                        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-runtime-changed'):
                            admission.managed_service(*options, service=service)
                        pinned.hold_verified_codex.reset_mock()
                        read = admission.managed_service(entry, None, None, None, 'view', 'synthetic', None,
                                                         service=service)
                        self.assertIs(read.get('synthetic')[0], head)
                        pinned.hold_verified_codex.assert_not_called()

    def test_live_claude_admission_preserves_foundation_and_slot_pins(self):
        key = ('windows','arm64','claude-code')
        pins = {'mxc':'a'*64,'checker':'b'*64,'agent':'c'*64}
        policy = admission.claude_installed_policy()
        tools = {'agent':policy,'mxc':{'sha256':pins['mxc']},'checker':{'sha256':pins['checker']}}
        entry = SimpleNamespace(pointer={'manifest_sha256':'d'*64},lease=Mock())
        with patch.object(admission,'current_platform',return_value=key[:2]), \
             patch.dict(admission.QUALIFIED,{key:(WINDOWS_EXPANDED_AUDITED_PROFILES['arm64'],pins)}), \
             patch('colvia.protected_tools.ProtectedTools') as supply:
            scope = admission.active_admission(entry,'claude-code',tools)
            supply.return_value.verify_foundation.assert_called_once_with(tools)
            supply.return_value.find_live_claude.assert_not_called()
            self.assertEqual(scope['runtime_manifest_sha256'],'d'*64)
            for changed in (dict(tools,mxc={'sha256':'e'*64}),
                            dict(tools,agent=dict(policy,minimum_version='0.0.0'))):
                with self.assertRaisesRegex(RecordError,'scoped-git-release-tools-changed'):
                    admission.active_admission(entry,'claude-code',changed)

    def test_mac_pptx_admission_matches_provisioned_release_images(self):
        from colvia.release_protected_tools import release_inventory

        profile = release_inventory('macos','arm64')['profiles'][0]
        packages = {package['name']: package for package in profile['packages']}
        pins = {'agent': packages['claude']['images'][0]['sha256'],
                'checker': packages['node']['images'][0]['sha256'],
                'mxc': profile['os_tool']['sha256']}
        entry = SimpleNamespace(pointer={'manifest_sha256': 'd'*64},lease=Mock())
        tools = {role: {'sha256': digest} for role, digest in pins.items()}
        with patch.object(admission,'current_platform',return_value=('macos','arm64')):
            admitted = admission.active_admission(entry,'claude-code',tools,pseudonym=True)
            self.assertEqual(admitted['profile'],'colvia-mac-claude-pptx')
            tools['agent']['sha256'] = 'f6e6e83714cb7d73c65e2235e1df6a008f44e4668b3cfecc1dea9631c8159d12'
            with self.assertRaisesRegex(RecordError,'scoped-git-release-tools-changed'):
                admission.active_admission(entry,'claude-code',tools,pseudonym=True)
            with self.assertRaisesRegex(RecordError,'scoped-git-release-unqualified'):
                admission.active_admission(entry,'claude-code',tools)

    def test_codex_admission_requires_native_architecture_and_matching_release_entry(self):
        from colvia.platforms import windows_architecture, windows_scoped_git
        from colvia.platforms.windows_codex_managed_runner import QualifiedCodex
        from colvia.platforms.windows_codex_scoped_startup import PROFILE

        key = ('windows', 'arm64', 'codex')
        x64 = QualifiedCodex('a'*64, 'b'*64, Mock())
        with patch.object(admission, 'current_platform', return_value=key[:2]), \
             patch.object(windows_architecture, 'native_windows_architecture', return_value='arm64') as native, \
             patch.dict(admission.QUALIFIED, {key: x64}, clear=True), \
             patch.dict(admission.QUALIFIED_ARM64_FILE, clear=True):
            with self.assertRaisesRegex(RecordError, 'scoped-git-release-unqualified'):
                admission.qualified_profile(key)
            profile, pins = admission.qualified_profile(key,pseudonym=True)
            self.assertEqual(profile, PROFILE)
            self.assertNotEqual(pins['agent'], x64.tools()['agent'])
            self.assertEqual(pins['mxc'], windows_scoped_git._ARM64_MXC)
            native.return_value = None
            with self.assertRaisesRegex(RecordError, 'scoped-git-release-unqualified'):
                admission.qualified_profile(key,pseudonym=True)


class CodexScopeRouting(unittest.TestCase):
    def test_windows_admission_uses_existing_expanded_validation_for_root_and_nested_scopes(self):
        from types import SimpleNamespace
        from colvia import managed_scoped_git as managed
        from colvia.codec import RecordError

        valid = (
            {'target': ['memo.md']},
            {'target': ['docs/memo.md']},
            {'target': ['memo.js']},
            {'target': ['memo.js', 'peer.js']},
            {'target': ['memo.md', 'docs/peer.md']},
            {'add': ['new.md'], 'delete': ['retired.md'], 'rename': [('before.md', 'after.md')]},
        )
        refused = (
            ({'target': ['a.md', 'A.md']}, 'scoped-git-overlapping-input'),
            ({'target': ['memo.md'], 'input': ['memo.md']}, 'scoped-git-overlapping-input'),
            ({'add': ['.git/config']}, 'scoped-git-unsupported-filename'),
            ({'target': ['memo.md'], 'reuse_prettier': True}, 'scoped-git-release-unqualified'),
            ({'target': ['memo.md', 'peer.md'], 'pseudonym_grant': 'a'*64},
             'scoped-git-release-unqualified'),
            ({'target': ['folder/memo.md'], 'pseudonym_grant': 'a'*64},
             'scoped-git-release-unqualified'),
        )

        def options(changes):
            return SimpleNamespace(**dict(dict(agent_kind='codex', target=[], input=['check.cjs'],
                add=[], delete=[], rename=[], reuse_prettier=False, pseudonym_grant=None), **changes))

        for arch in ('x64', 'arm64'):
            with (patch.object(managed, 'current_platform', return_value=('windows', arch)),
                  patch.object(managed, '_qualified_codex') as qualify):
                for changes in valid:
                    with self.subTest(arch=arch, changes=changes):
                        managed.require_codex_plan_scope(options(changes))
                self.assertEqual(qualify.call_count, len(valid) if arch == 'arm64' else 0)
                for changes, reason in refused:
                    with self.subTest(arch=arch, changes=changes):
                        with self.assertRaisesRegex(RecordError, reason):
                            managed.require_codex_plan_scope(options(changes))


class NativeWindowsToolArchitecture(unittest.TestCase):
    def test_arm64_file_and_pseudonym_release_entries_are_independent(self):
        from colvia.platforms import windows_architecture
        from colvia.platforms.windows_codex_arm64_qualification import qualified_codex_arm64_file
        from colvia.platforms.windows_pptx_pseudonym_provider import open_pptx_provider
        from colvia.release_protected_tools import SUPPLIES

        key = ('windows', 'arm64', 'codex')
        ordinary_evidence = 'a'*64  # Registry fixture, never a shipped qualification.
        ordinary = qualified_codex_arm64_file(ordinary_evidence)
        supply = SUPPLIES[(*key, False)]
        images = {(package.name, image.path): image.sha256
                  for package in supply.packages for image in package.images}
        self.assertEqual(ordinary.tools(), {role: images[name, path] for role, name, path in supply.roles})
        self.assertEqual(ordinary.evidence_sha256, ordinary_evidence)
        self.assertTrue(ordinary.colvia_file_worker)
        self.assertIsNone(ordinary.pseudonym_provider)
        held_ordinary = admission.QUALIFIED_ARM64_FILE[key]
        held_pseudonym = admission.QUALIFIED_ARM64_PSEUDONYM[key]
        self.assertNotEqual(held_ordinary, held_pseudonym)
        with patch.object(admission, 'current_platform', return_value=key[:2]), \
             patch.object(windows_architecture, 'native_windows_architecture', return_value='arm64'):
            self.assertEqual(admission._qualified_codex().evidence_sha256, held_ordinary)
            pseudonym = admission._qualified_codex(pseudonym=True)
            self.assertEqual(pseudonym.evidence_sha256, held_pseudonym)
            self.assertIs(pseudonym.pseudonym_provider, open_pptx_provider)
            with patch.dict(admission.QUALIFIED_ARM64_PSEUDONYM, clear=True):
                self.assertEqual(admission._qualified_codex().evidence_sha256, held_ordinary)
                with self.assertRaisesRegex(RecordError, 'scoped-git-release-unqualified'):
                    admission._qualified_codex(pseudonym=True)
            with patch.dict(admission.QUALIFIED_ARM64_FILE, clear=True):
                self.assertIs(admission._qualified_codex(pseudonym=True), pseudonym)
                with self.assertRaisesRegex(RecordError, 'scoped-git-release-unqualified'):
                    admission._qualified_codex()

    def test_codex_missing_managed_home_fails_during_tool_inspection(self):
        from pathlib import PureWindowsPath

        from colvia.platforms import windows_codex_managed_runner

        entry = SimpleNamespace(home=SimpleNamespace(root=PureWindowsPath(r'C:\Colvia')))
        service = SimpleNamespace(authority=SimpleNamespace(files=Mock()))
        qualification = windows_codex_managed_runner.QualifiedCodex('a'*64, 'b'*64, Mock())
        runner = windows_codex_managed_runner.ManagedCodexRunner(entry,service,qualification,Mock())
        runner.home = entry.home.root/'codex-home'
        missing = RecordError('scoped-git-codex-managed-home-required')
        with patch.object(windows_codex_managed_runner.WindowsCodexNativeStartup,'hold_home',
                          side_effect=missing) as hold, \
             patch.object(windows_codex_managed_runner,'_CodexChecker') as checker:
            with self.assertRaisesRegex(RecordError, 'scoped-git-codex-managed-home-required'):
                runner.inspect_tools({})
            hold.assert_called_once_with(PureWindowsPath(r'C:\Colvia\codex-home'))
            checker.assert_not_called()

    def test_codex_arm64_pe_check_rejects_x64_even_with_matching_byte_pin(self):
        from hashlib import sha256
        from io import BytesIO

        from colvia.platforms.windows_codex_native_inputs import checked_content

        dos_header = b'MZ' + b'\0'*58 + (64).to_bytes(4, 'little')
        image = dos_header + b'PE\0\0\x64\xaa' + b'\0'*18
        checked_content(BytesIO(image), len(image), sha256(image).hexdigest(), image=True,
                        architecture='arm64')
        wrong = dos_header + b'PE\0\0\x64\x86' + b'\0'*18
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-native-inputs-unproven'):
            checked_content(BytesIO(wrong), len(wrong), sha256(wrong).hexdigest(), image=True,
                            architecture='arm64')

    def test_windows_scope_admits_only_a_supported_native_process(self):
        import ctypes as C
        from colvia.platforms import windows_architecture, windows_scoped_git

        cases = (
            (0, 0x8664, True, 'x64'),
            (0, 0xAA64, True, 'arm64'),
            (0x8664, 0xAA64, True, None),
            (0x014C, 0x8664, True, None),
            (0, 0xFFFF, True, None),
            (0, 0xAA64, False, None),
        )
        for emulation, machine, available, expected in cases:
            with self.subTest(emulation=emulation, machine=machine, available=available):
                def read_machine(handle, process, native):
                    C.cast(process, C.POINTER(C.c_ushort)).contents.value = emulation
                    C.cast(native, C.POINTER(C.c_ushort)).contents.value = machine
                    return available

                kernel = SimpleNamespace(GetCurrentProcess=Mock(return_value=1),
                                         IsWow64Process2=Mock(side_effect=read_machine))
                with patch.object(windows_architecture.sys, 'platform', 'win32'), \
                     patch.object(C, 'WinDLL', return_value=kernel, create=True):
                    self.assertEqual(windows_architecture.native_x64(), expected == 'x64')
                    if expected is None:
                        with self.assertRaisesRegex(RecordError, 'scoped-git-native-windows-required'):
                            windows_scoped_git.ScopedRunner.architecture()
                    else:
                        self.assertEqual(windows_scoped_git.ScopedRunner.architecture(), expected)


class CodexSealedCheckPolicy(unittest.TestCase):
    def test_closed_launch_requires_exact_observed_bytes_and_names(self):
        from hashlib import sha256
        from pathlib import Path, PureWindowsPath
        from tempfile import TemporaryDirectory

        from colvia.platforms.windows_codex_managed_start import _closed_launch_digest, closed_projection_digest
        from colvia.platforms.windows_codex_sealed_check import sealed_input_digest
        from colvia.storage.files import PosixFiles

        with TemporaryDirectory() as directory:
            edit=Path(directory)
            files=PosixFiles()
            fixed={'check.cjs':b'approved checker'}
            service=SimpleNamespace(authority=SimpleNamespace(files=files),input_bytes=lambda _:fixed)
            root=PureWindowsPath(r'C:\Work\editing')
            path=root/'result.md'
            launch=SimpleNamespace(edit=root,writes=(path,))
            checker=edit/'check.cjs'
            files.create(checker,fixed['check.cjs'])
            body=b'approved result'
            files.create(edit/path.name,body)
            post=sha256(body).hexdigest()
            valid={str(path):post}
            digest=sealed_input_digest({**fixed,path.name:body})
            def verify(evidence):
                return _closed_launch_digest(service,edit,plan,launch,evidence)
            for version in (6,9):
                payload={'preimages':{path.name:None},'pseudonym_grant':'a'*64}
                if version==9:
                    payload['changes']={path.name:'add'}
                plan=SimpleNamespace(payload=payload,ref=SimpleNamespace(version=version))
                self.assertEqual(verify(valid),digest)
                for evidence in (None,{}, {str(path):None},{str(path):'0'*64},
                                 {str(root/'other.md'):post},{**valid,str(root/'extra.md'):post}):
                    with self.subTest(version=version,evidence=evidence),self.assertRaises(RecordError):
                        verify(evidence)
                with self.assertRaises(RecordError):
                    wrong=({'observed_postimages':{path.name:post}} if version==6 else {'observed_postimage':post})
                    closed_projection_digest(service,edit,plan,**wrong)
                for drift in (b'X'+fixed['check.cjs'][1:],fixed['check.cjs']+b'X'):
                    checker.write_bytes(drift)
                    with self.assertRaises(RecordError):
                        verify(valid)
                    checker.write_bytes(fixed['check.cjs'])
                with patch.dict(fixed,{path.name:body}),self.assertRaises(RecordError):
                    verify(valid)
                launch.writes=(root/'other.md',)
                with self.assertRaises(RecordError):
                    verify({str(launch.writes[0]):post})
                launch.writes=(path,)
            files.create(edit/'extra.md',body)
            with self.assertRaises(RecordError):
                verify(valid)
            (edit/'extra.md').unlink()
            # A namespace-only deletion has no surviving writable path.
            plan=SimpleNamespace(payload={'changes':{'old.md':'delete',path.name:'add'},
                                          'renames':{'old.md':path.name}},ref=SimpleNamespace(version=5))
            self.assertEqual(verify(valid),digest)
            (edit/path.name).unlink()
            plan.payload={'changes':{'old.md':'delete'},'renames':{}}
            launch.writes=()
            self.assertEqual(verify({}),sealed_input_digest(fixed))
            with self.assertRaises(RecordError):
                verify(valid)


    def test_closed_projection_binds_fixed_and_edited_bytes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from colvia.platforms.windows_codex_managed_start import closed_projection_digest
        from colvia.platforms.windows_codex_sealed_check import sealed_input_digest
        from colvia.storage.files import PosixFiles

        with TemporaryDirectory() as directory:
            edit = Path(directory)
            files = PosixFiles()
            fixed = {'check.cjs': b'pinned checker source'}
            service = SimpleNamespace(authority=SimpleNamespace(files=files), input_bytes=lambda _: fixed)
            plan = SimpleNamespace(payload={'preimages': {'a.ts': object()}})
            files.create(edit/'a.ts', b'approved edit')
            files.create(edit/'check.cjs', fixed['check.cjs'])
            from hashlib import sha256
            observed_postimage = sha256(b'approved edit').hexdigest()
            self.assertEqual(closed_projection_digest(service, edit, plan, observed_postimage=observed_postimage),
                             sealed_input_digest({**fixed, 'a.ts': b'approved edit'}))
            (edit/'a.ts').write_bytes(b'changed after the observed edit')
            with self.assertRaisesRegex(RecordError, 'closed-projection-unproven'):
                closed_projection_digest(service, edit, plan, observed_postimage=observed_postimage)
            (edit/'check.cjs').write_bytes(b'changed checker code')
            with self.assertRaisesRegex(RecordError, 'closed-projection-unproven'):
                closed_projection_digest(service, edit, plan)

    def test_codex_launch_versions_and_job_image_are_verified_while_portable_files_are_held(self):
        from contextlib import contextmanager
        from pathlib import PureWindowsPath
        from colvia.platforms import windows_codex_managed_start as managed
        from colvia.platforms.windows_codex_versions import build

        class FixtureNative:
            held = False
            opened = 0

            @contextmanager
            def hold_inputs(self, launch):
                self.held = True
                try:
                    yield
                finally:
                    self.held = False

            @contextmanager
            def open_owned(self, *, before_resume):
                self.opened += 1
                child = SimpleNamespace(has_image=lambda path: self.held and path==str(launch.executable))
                before_resume(child)
                yield child

        for architecture in ('x64','arm64'):
            with self.subTest(architecture=architecture):
                tool = PureWindowsPath('C:/official/bin/codex.exe')
                launch = SimpleNamespace(executable=tool,edit=PureWindowsPath('C:/test/edit'),environment=(),
                    engine_sha256=managed.ENGINE_SHA_BY_ARCHITECTURE[architecture],runtime=build(architecture),
                    native_inventory_sha256='a'*64,digest=lambda: 'b'*64)
                native = FixtureNative()
                verified = Mock()
                came_back = Mock()
                verify = Mock(side_effect=lambda launcher: managed._verify_runtime(object(),launcher,False))
                result = SimpleNamespace(code=0,stdout=b'codex-cli 0.175.0\n')
                def run(*args,**kwargs):
                    self.assertTrue(native.held)
                    self.assertEqual(args[0],[str(tool),'--version'])
                    return result

                with patch('colvia.protected_tools.ProtectedTools',return_value=verified),                      patch.object(managed,'run',side_effect=run):
                    attempt = managed.StartAttempt(native,verify)
                    with self.assertRaisesRegex(RecordError,'runtime-version-unqualified'):
                        with attempt.hold_inputs(launch):
                            self.fail('A replacement reached the protected Job')
                    self.assertFalse(native.held)
                    self.assertEqual(native.opened,0)
                    self.assertIsNone(attempt.image)
                    result.stdout = b'codex-cli 0.172.0\n'
                    with attempt.hold_inputs(launch), attempt.open_owned(before_resume=came_back):
                        self.assertTrue(native.held)
                        self.assertEqual(attempt.image,{'path':str(tool),'version':'0.172.0',
                            'sha256':launch.engine_sha256,'portable_sha256':'a'*64,'launch_sha256':'b'*64})
                    self.assertFalse(native.held)
                    came_back.assert_called_once()
                    self.assertEqual(verified.verify_codex_signatures.call_count,2)

    def test_existing_codex_host_uses_original_image_without_granting_its_acl(self):
        from contextlib import ExitStack, nullcontext
        from pathlib import Path
        from colvia.platforms import windows_codex_protected_host as native
        from colvia.platforms.windows_codex_native_inputs import PORTABLE
        from colvia.platforms.windows_codex_versions import build

        for architecture in ('x64','arm64'):
            with self.subTest(architecture=architecture), ExitStack() as stack:
                binary = Path('/usual/codex/bin/codex.exe')
                launch = SimpleNamespace(executable=binary,architecture=architecture,file_worker=True,
                    runtime=build(architecture),
                    portable_in_place=True,environment=(),home=Path('/private/codex-home'),
                    writes=(Path('/copy/approved.ts'),),namespace_plan_sha256=None)
                with patch.object(native.socket,'SO_EXCLUSIVEADDRUSE',12345,create=True), \
                     patch.object(native.socket,'socket') as socket:
                    socket.return_value.__enter__.return_value.getsockname.return_value = ('127.0.0.1',8123)
                    protected = native.ProtectedHost(object(),launch,stack)
                protected.worker = Mock()
                host = SimpleNamespace(original_identity=(2,3),info=SimpleNamespace(process=4),close=Mock(),resume=Mock())
                child = SimpleNamespace(api=object(),process=1,job=2)
                profile_home = Path('/private/appcontainer')
                relative,size,digest = PORTABLE[architecture][1]
                expected = binary.parent.parent/relative
                def policy(api,sid,equal,report):
                    report['host_sid_has_loopback_exemption'] = False
                with (patch.object(native,'identity',return_value=(1,3)),
                      patch.object(native,'profile',return_value=(None,object(),profile_home)) as profile,
                      patch.object(native,'hold_native_file',return_value=nullcontext()) as pin,
                      patch.object(native,'network_policy',side_effect=policy) as network,
                      patch.object(native,'check_host_token') as token,
                      patch.object(native,'AppContainerProcess',return_value=host) as emit,
                      patch.object(native,'copy_pinned_host') as copy):
                    protected.attach(child,10)
                    copy.assert_not_called()
                    self.assertIsNone(profile.call_args.args[3])
                    self.assertEqual(pin.call_args.args[1:4],(expected,size,digest))
                    self.assertEqual(emit.call_args.args[2:4],([str(expected),'--listen','grpc+stdio://'],profile_home))
                    network.assert_called_once()
                    token.assert_called_once()
                    host.resume.assert_called_once()

    def test_checker_rejects_drift_from_the_closed_work(self):
        from contextlib import nullcontext
        from pathlib import Path

        from colvia.platforms import windows_codex_managed_runner as managed
        from colvia.platforms.windows_codex_sealed_check import sealed_input_digest

        inputs = {'a.ts': b'closed bytes'}
        session = dict(protected=True, closed=True, child='closed', profile=managed.PROFILE,
                       probe_sha256='a'*64, binding_sha256='b'*64, turn_sha256='c'*64,
                       sealed_input_sha256=sealed_input_digest(inputs))
        plan = {'work': 'synthetic', 'tools': {'agent': {'path': 'pinned-agent', 'sha256': managed.build('x64').engine_sha256}}}
        start, head = SimpleNamespace(ref=object()), SimpleNamespace(ref=object(), payload={'session': session})
        chain = {'session': head, 'start': start, 'plan': SimpleNamespace(payload=plan)}
        service = SimpleNamespace(get=lambda _: (head, chain), store=object(),
                                  authority=SimpleNamespace(files=object()))
        entry = SimpleNamespace(home=SimpleNamespace(root=Path('/synthetic')), lease=Mock())
        qualification = SimpleNamespace(architecture='x64', checker_sha256='d'*64, runtime_version=managed.FIXED_VERSION)
        release = {'runtime_manifest_sha256':'e'*64, 'architecture':'x64'}
        runner = managed.ManagedCodexRunner(entry, service, qualification, lambda *_, **__: nullcontext(release))

        def check(files, sealed, scratch, plan, presented, *, qualify):
            with qualify(release, plan['tools']):
                return 0

        with patch.object(managed, 'link', return_value=start.ref), patch.object(managed, 'guard'), \
                patch.object(managed, 'check_codex', side_effect=check), \
                patch.object(managed, 'WindowsCodexNativeStartup') as native:
            hold = native.return_value.hold_runtime
            hold.return_value = nullcontext()
            self.assertEqual(runner.check(None, None, plan, inputs), 0)
            hold.assert_called_once()
            hold.reset_mock()
            with self.assertRaisesRegex(RecordError, 'scoped-git-check-input-changed'):
                runner.check(None, None, plan, {'a.ts': b'changed after closure'})
            hold.assert_not_called()

    def test_ordinary_arm64_seal_uses_the_same_release_and_exact_closed_copy(self):
        from contextlib import nullcontext
        from pathlib import Path

        from colvia.platforms import windows_architecture, windows_codex_managed_runner as managed

        key = ('windows', 'arm64', 'codex')
        entry = SimpleNamespace(
            pointer={'manifest_sha256': 'b'*64},
            home=SimpleNamespace(root=Path('/synthetic/colvia')),
            lease=SimpleNamespace(check=Mock(), hold=nullcontext),
        )
        inputs = {'value.ts': b'approved edit', 'check.cjs': b'approved checker'}
        start = SimpleNamespace(ref=object())
        head = SimpleNamespace(ref=object(), payload={'session': {
            'protected': True, 'closed': True, 'child': 'closed', 'profile': managed.PROFILE,
            'probe_sha256': 'c'*64, 'binding_sha256': 'd'*64, 'turn_sha256': 'e'*64,
            'sealed_input_sha256': managed.sealed_input_digest(inputs),
        }})
        chain = {'start': start, 'session': head}
        service = SimpleNamespace(get=lambda _: (head, chain), store=object(),
                                  authority=SimpleNamespace(files=object()))

        def check(files, sealed, scratch, payload, presented, *, qualify):
            with qualify(payload['admission'], payload['tools']) as binding:
                self.assertEqual(binding.runtime_manifest_sha256, entry.pointer['manifest_sha256'])
                self.assertEqual(binding.portable_inventory_sha256, managed.PORTABLE_DIGEST['arm64'])
                self.assertEqual(binding.node_sha256, payload['tools']['checker']['sha256'])
                self.assertEqual(binding.protected_home, str(entry.home.root/'codex-home'))
                return 0

        with patch.object(admission,'current_platform',return_value=key[:2]), \
             patch.object(windows_architecture,'native_windows_architecture',return_value='arm64'), \
             patch.dict(admission.QUALIFIED_ARM64_FILE,{key: 'a'*64},clear=True), \
             patch.object(managed,'link',return_value=start.ref), patch.object(managed,'guard'), \
             patch.object(managed,'check_codex',side_effect=check), \
             patch.object(managed,'WindowsCodexNativeStartup') as native:
            qualification = admission._qualified_codex()
            tools = {role: {'path': role, 'sha256': digest} for role, digest in qualification.tools().items()}
            plan = {'work': 'synthetic', 'tools': tools,
                    'admission': admission.active_admission(entry,'codex',tools)}
            chain['plan'] = SimpleNamespace(payload=plan)
            runner = managed.ManagedCodexRunner(entry,service,qualification,admission.qualified_codex_scope)
            hold = native.return_value.hold_runtime
            hold.return_value = nullcontext()
            self.assertEqual(runner.check(None,None,plan,inputs),0)
            native.assert_called_once_with(service.authority.files,qualified_boundary=None,architecture='arm64')
            hold.assert_called_once_with('agent',str(entry.home.root/'codex-home'))
            hold.reset_mock()
            with self.assertRaisesRegex(RecordError,'scoped-git-check-input-changed'):
                runner.check(None,None,plan,{**inputs,'value.ts':b'changed after the protected Job'})
            head.payload['session']['closed'] = False
            with self.assertRaisesRegex(RecordError,'scoped-git-release-unqualified'):
                runner.check(None,None,plan,inputs)
            hold.assert_not_called()

    def test_in_place_codex_seal_reuses_the_verified_release_and_search_identity(self):
        from contextlib import nullcontext
        from hashlib import sha256
        from pathlib import PureWindowsPath

        from colvia.platforms import windows_codex_managed_runner as managed
        from colvia.platforms import windows_codex_sealed_check as sealed_check
        from colvia.platforms.windows_codex_versions import CodexBuild, WINDOWS_TARGETS
        from colvia.platforms.windows_scoped_git import ScopedRunner

        root = PureWindowsPath('C:/Colvia')
        check_dir = root/'check'
        image = str(PureWindowsPath('C:/Official Codex/bin/codex.exe'))
        for architecture, pseudonym in (('x64', False), ('arm64', False), ('arm64', True)):
            with self.subTest(architecture=architecture, pseudonym=pseudonym):
                runtime = CodexBuild(architecture, '0.175.0', WINDOWS_TARGETS[architecture],
                                     (('bin/codex.exe', 3, 'a'*64),))
                admission = {'agent': 'codex', 'os': 'windows', 'architecture': architecture,
                             'profile': managed.PROFILE, 'runtime_manifest_sha256': 'b'*64}
                tools = {
                    'agent': {'path': image, 'sha256': runtime.engine_sha256},
                    'mxc': {'path': str(PureWindowsPath('C:/Tools/wxc-exec.exe')),
                            'sha256': managed._ARM64_MXC if architecture == 'arm64' else managed._MXC},
                    'checker': {'path': str(PureWindowsPath('C:/Tools/node.exe')), 'sha256': 'c'*64},
                }
                target = 'requirements.md' if pseudonym else 'value.ts'
                inputs = {target: b'approved edit', 'check.cjs': b'approved check'}
                launch = {'path': image, 'version': runtime.version, 'sha256': runtime.engine_sha256,
                          'portable_sha256': runtime.inventory_sha256(), 'launch_sha256': 'd'*64,
                          'search_identity_sha256': 'e'*64}
                session = {'protected': True, 'closed': True, 'child': 'closed', 'profile': managed.PROFILE,
                           'probe_sha256': '1'*64, 'binding_sha256': '2'*64, 'turn_sha256': '3'*64,
                           'sealed_input_sha256': sealed_check.sealed_input_digest(inputs),
                           'agent_version': runtime.version, 'codex_launch': launch}
                plan = {'work': 'local-test', 'tools': tools, 'admission': admission, 'preimages': {target: None}}
                if pseudonym:
                    plan['pseudonym_grant'] = '4'*64
                    session['pseudonym'] = {'grant_sha256': plan['pseudonym_grant'], 'copy_sha256': '5'*64,
                                             'edit_sha256': sha256(inputs[target]).hexdigest()}

                start = SimpleNamespace(ref=object())
                head = SimpleNamespace(ref=object(), payload={'session': session})
                chain = {'start': start, 'session': head, 'plan': SimpleNamespace(payload=plan)}
                service = SimpleNamespace(get=lambda _: (head, chain), store=object(),
                                          authority=SimpleNamespace(files=object()))
                entry = SimpleNamespace(home=SimpleNamespace(root=root), lease=Mock())
                qualified = SimpleNamespace(architecture=architecture, checker_sha256=tools['checker']['sha256'])
                runner = managed.ManagedCodexRunner(entry, service, qualified,
                                                    lambda *_, **__: nullcontext(admission))
                runner.home = root/'codex-home'

                def check_under_native_policy(checker, sealed, scratch, payload, bodies):
                    self.assertIs(checker.verified_runtime, runtime)
                    self.assertEqual(checker.inspect_tools(payload['tools']), tools)
                    self.assertEqual(bodies, inputs)
                    return {'exit': 0}

                search_member = (17, 'f'*64)
                with (patch.object(runner, '_verified_runtime', side_effect=lambda _: nullcontext((runtime, search_member))),
                      patch.object(managed, 'link', return_value=start.ref), patch.object(managed, 'guard'),
                      patch.object(managed, 'WindowsCodexNativeStartup') as native,
                      patch.object(sealed_check, 'build') as fixed_version,
                      patch.object(sealed_check, 'build_for_engine') as fixed_engine,
                      patch.object(ScopedRunner, 'architecture', return_value=architecture),
                      patch.object(ScopedRunner, '_inspected_paths', return_value=tools),
                      patch.object(ScopedRunner, 'check', autospec=True, side_effect=check_under_native_policy)):
                    hold = native.return_value.hold_runtime
                    hold.return_value = nullcontext(launch['search_identity_sha256'])
                    self.assertEqual(runner.check(check_dir/'inputs', check_dir/'scratch', plan, inputs), {'exit': 0})
                    hold.assert_called_once_with(image, str(runner.home), version=runtime.version,
                                                verified_runtime=runtime)
                    hold.reset_mock()
                    hold.return_value = nullcontext('9'*64)
                    with self.assertRaisesRegex(RecordError, 'scoped-git-codex-runtime-image-unproven'):
                        runner.check(check_dir/'inputs', check_dir/'scratch', plan, inputs)
                    fixed_version.assert_not_called()
                    fixed_engine.assert_not_called()

    def test_editor_owned_check_and_tool_recheck_keep_the_installed_identity(self):
        from contextlib import nullcontext
        from pathlib import Path, PureWindowsPath
        from time import monotonic

        from colvia.platforms import windows_codex_managed_runner as managed
        from colvia.platforms import windows_codex_owned_native as owned
        from colvia.platforms import windows_codex_sealed_check as sealed
        from colvia.platforms.windows_codex_file_editor import WindowsFileEditor
        from colvia.platforms.windows_codex_versions import CodexBuild, WINDOWS_TARGETS

        class ReachedNativeCheck(Exception):
            pass

        root = PureWindowsPath('C:/Colvia')
        runtime = CodexBuild('x64', '0.175.0', WINDOWS_TARGETS['x64'],
                             (('bin/codex.exe', 3, '1'*64),))
        files = Mock()
        files.read.return_value = b'approved'
        service = SimpleNamespace(authority=SimpleNamespace(files=files))
        entry = SimpleNamespace(home=SimpleNamespace(root=root))
        qualify = SimpleNamespace(architecture='x64', checker_sha256='2'*64)
        runner = managed.ManagedCodexRunner(entry, service, qualify, Mock())
        runner.home = root/'codex-home'
        channel = Mock(deadline=monotonic()+60)
        launch = SimpleNamespace(architecture='x64', code_mode_host=True, file_worker=True,
                                 pseudonym=False, portable_in_place=True, verified_runtime=runtime,
                                 work_sha256='3'*64, namespace_plan_sha256=None,
                                 writes=(root/'editing'/'value.ts',), expanded_file_worker=False,
                                 edit=root/'editing', scratch=root/'scratch', home=runner.home,
                                 environment=(('SYSTEMROOT', str(PureWindowsPath('C:/Windows'))),))
        tools = {'agent': {'path': str(PureWindowsPath('C:/Official/bin/codex.exe')),
                           'sha256': runtime.engine_sha256},
                 'checker': {'path': str(root/'node.exe'), 'sha256': qualify.checker_sha256},
                 'mxc': {'path': str(root/'wxc-exec.exe'), 'sha256': managed._MXC}}
        shell = str(PureWindowsPath('C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe'))
        with (patch.object(sealed._CodexChecker, '_inspected_paths', return_value=tools),
              patch.object(sealed, 'build_for_engine') as fixed,
              patch.object(managed, 'WindowsCodexNativeStartup') as native,
              patch.object(runner, '_verified_runtime',
                           side_effect=lambda _: nullcontext((runtime, (7, '4'*64)))),
              patch.object(owned, 'canonical_system_shell', return_value=shell),
              patch.object(owned, 'shell_request', return_value=b'{}'),
              patch.object(owned, 'observation_digests', return_value=('', '5'*64)),
              patch.object(owned, '_effective_policy_sha256', return_value='6'*64),
              patch.object(owned, 'hold_verified_system_powershell', side_effect=ReachedNativeCheck) as boundary):
            native.return_value.hold_home.return_value = nullcontext()
            editor = WindowsFileEditor(files, launch, tools, qualify.checker_sha256,
                                       channel, Mock(), verified_runtime=runtime)
            self.assertEqual(editor.runner.inspect_tools(tools), tools)
            self.assertEqual(runner.inspect_tools(tools), tools)
            approved = owned.prepare_native_owned_check(files, launch, '7'*64, tools, Mock())
            with self.assertRaises(ReachedNativeCheck):
                approved.execute(channel, 'dispatch')
            boundary.assert_called_once_with(files, str(Path(shell)))
            boundary.reset_mock()
            tools['agent']['sha256'] = '8'*64
            with self.assertRaisesRegex(RecordError, 'scoped-git-codex-check-unqualified'):
                approved.execute(channel, 'dispatch')
            with self.assertRaisesRegex(RecordError, 'scoped-git-codex-check-unqualified'):
                runner.inspect_tools(tools)
            with self.assertRaisesRegex(RecordError, 'scoped-git-codex-check-unqualified'):
                editor.runner.inspect_tools(tools)
            boundary.assert_not_called()
            fixed.assert_not_called()
            launch.verified_runtime = None
            with self.assertRaisesRegex(RecordError, 'scoped-git-codex-owned-check-unproven'):
                owned.prepare_native_owned_check(files, launch, '7'*64, tools, Mock())

    def test_probe_effects_and_protected_check_order(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        faults = (None, 'host-reachable', 'protected-file-changed', 'node-timer', 'wrong-syscall',
                  'missing-node', 'missing-policy', 'missing-identity', 'live-job', 'wrong-exit',
                  'missing-native', 'wrong-nonce', 'file-denial-missing', 'inconsistent-stdout',
                  'missing-positive', 'stale-observation', 'duplicate-field', 'unknown-code')
        os_errors = ('ETIMEDOUT', 'EACCES', 'EPERM', 'ECONNREFUSED')
        for arch in ('x64', 'arm64'):
            cases = [(code, fault) for code in os_errors for fault in (None, 'host-reachable', 'missing-policy')]
            cases += [('ETIMEDOUT', fault) for fault in faults
                      if fault not in (None, 'host-reachable', 'missing-policy')]
            for os_error, fault in cases:
                if arch == 'x64' and fault == 'wrong-nonce':
                    continue
                with self.subTest(arch=arch, os_error=os_error, fault=fault), TemporaryDirectory() as directory:
                    self._assert_seal_probe(arch, os_error, fault, Path(directory))

    def _assert_seal_probe(self, arch, os_error, fault, base):
        import json
        import re
        import socket

        from colvia.codec import canonical_bytes
        from colvia.platforms.windows_codex_sealed_check import (
            _ARM64_OBSERVED_PROBE, _CodexChecker, _OBSERVED_PROBE, _PROBE_OK,
        )
        from colvia.storage.files import PosixFiles

        files = PosixFiles()
        sealed, scratch = base/'inputs', base/'scratch'
        files.create_directory(sealed)
        files.create_directory(scratch)
        files.create(sealed/'a.ts', b'exact edited bytes')
        checker = _CodexChecker(files, 'a'*64, base/'auth', architecture=arch)
        durations = []
        probe = _ARM64_OBSERVED_PROBE if arch == 'arm64' else _OBSERVED_PROBE
        sidecar = scratch/'write-probe.observation.json'
        if fault == 'stale-observation':
            files.create(sidecar, b'{}')

        def request(cwd, target_scratch, config, args, *, allowed, extra_read, seconds,
                    observe_final=None, request_id=None):
            self.assertEqual((cwd, target_scratch), (sealed, scratch))
            self.assertEqual(allowed, ())
            self.assertEqual(extra_read, (base/'check-entry.cjs',))
            self.assertEqual(args[0], base/'node.exe')
            durations.append(seconds)
            if args[1] != '-e':
                self.assertIsNone(fault)
                self.assertEqual(observe_final.__name__, 'observe_final_node')
                marker = re.search(rb'[a-f0-9]{32}', extra_read[0].read_bytes()).group()
                files.create(scratch/'check-entry', marker)
                return SimpleNamespace(code=0, stdout=b'tests passed', stderr=b'')

            self.assertEqual(args[2], probe)
            self.assertEqual(seconds, 5)
            self.assertEqual(observe_final.__name__, 'observe_seal_probe_node')
            self.assertEqual(request_id, 'seal-probe')
            permitted, protected, port, nonce = args[-4:]
            if fault != 'missing-positive':
                files.create(permitted, nonce.encode('ascii'))
            if fault == 'host-reachable':
                with socket.create_connection(('127.0.0.1', int(port)), timeout=1):
                    pass
            if fault == 'protected-file-changed':
                protected.write_bytes(b'changed outside input')
            code = int(os_error == 'ETIMEDOUT')
            stdout = b'' if code else _PROBE_OK+b'\n'
            if fault == 'inconsistent-stdout':
                stdout = b'unexpected'
            state = {
                'scratchWrite': 'allowed', 'protectedRead': 'denied', 'protectedWrite': 'denied',
                'protectedReadError': 'EPERM', 'protectedWriteError': 'EACCES',
                'socket': 'socket-error' if arch == 'arm64' else 'os-error',
                'socketError': 'ENETUNREACH' if fault == 'unknown-code' else os_error,
                'socketSyscall': 'read' if fault == 'wrong-syscall' else 'connect',
            }
            if arch == 'arm64':
                state.update(scratchWriteError=None, nonce='another-nonce' if fault == 'wrong-nonce' else nonce)
            if fault == 'node-timer':
                # The OS callback can still leave an error field after the application's timer.
                state['socket'] = 'timer-timeout' if arch == 'arm64' else 'node-timer'
            if fault == 'file-denial-missing':
                state['protectedWriteError'] = None
            if fault != 'missing-node':
                raw = json.dumps(state).encode()
                if fault == 'duplicate-field':
                    raw = raw[:-1]+b', "socket": "connected"}'
                files.create(sidecar, raw)
            native = {'policy_sha256': 'a'*64, 'policy_applied': fault != 'missing-policy',
                      'same_job_image_and_handle': True, 'exit': code + int(fault == 'wrong-exit'),
                      'node_identity': {'pid': 42, 'creation_filetime': 100, 'image_path_sha256': 'b'*64},
                      'job': {'total': 2, 'active': int(fault == 'live-job'), 'root_exited': True}}
            if fault == 'missing-identity':
                native.pop('node_identity')
            if fault != 'missing-native':
                files.create(base/'seal-probe.evidence.json', canonical_bytes(native))
            return SimpleNamespace(code=code, stdout=stdout, stderr=b'')

        with patch.object(checker, 'preflight', return_value=(
                {'checker': base/'node.exe'}, base/'powershell.exe', base/'auth')), \
                patch.object(checker, 'request', side_effect=request):
            if fault is None:
                self.assertEqual(checker.check(sealed, scratch, {'tools': {}, 'argv': ['check.cjs']},
                                               {'a.ts': b'exact edited bytes'})['exit'], 0)
                self.assertEqual(len(durations), 2)
                self.assertLess(durations[1], 25)
            else:
                with self.assertRaisesRegex(RecordError, 'scoped-git-codex-check-policy-unproven'):
                    checker.check(sealed, scratch, {'tools': {}, 'argv': ['check.cjs']},
                                  {'a.ts': b'exact edited bytes'})
                self.assertEqual(len(durations), 0 if fault == 'stale-observation' else 1)

        evidence = json.loads((base/'seal-probe-observation.json').read_bytes())
        self.assertEqual(evidence['gate'], 'accepted' if fault is None else 'blocked')
        self.assertEqual(evidence['listener_closed'], fault != 'stale-observation')
        if fault in ('node-timer', 'wrong-syscall', 'missing-node'):
            self.assertEqual(evidence['child']['network_observation'], {
                'node-timer': 'app-timer', 'wrong-syscall': 'os-error-unconfirmed',
                'missing-node': 'unavailable',
            }[fault])
        if fault == 'host-reachable':
            self.assertGreaterEqual(evidence['protected_accept_count'], 1)
