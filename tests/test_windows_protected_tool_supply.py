from contextlib import contextmanager, nullcontext
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from colvia.codec import RecordError, canonical_bytes
from colvia.managed_scoped_git import managed_plan_tools, qualified_profile
from colvia.platforms.windows_scoped_git import ScopedRunner
from colvia.platforms.windows_scoped_git_audit import _trace_calls
from colvia.protected_tools import ProtectedTools
from colvia.release_protected_tools import (
    BUNDLED_MXC_LICENSE, BUNDLED_MXC_LICENSE_SHA256, BUNDLED_MXC_PATH,
    BUNDLED_NODE_LICENSE, BUNDLED_NODE_PATH, WINDOWS_CLAUDE_SIGNER, windows_node_license_sha256,
    Image, Package, SUPPLIES, ToolSupply,
)
from colvia.storage.files import PosixFiles


class WindowsProtectedSupplyTests(unittest.TestCase):
    def test_new_release_needs_one_explicit_qualification_for_windows_copies(self):
        from colvia import release_protected_tools as supply
        from colvia.managed_scoped_git import _require_copy_release
        from colvia.scoped_git_records import WINDOWS_CLAUDE_COPY_PROFILES

        for arch in ('arm64', 'x64'):
            key = ('windows', arch, 'claude-code')
            entry = SimpleNamespace(home=SimpleNamespace(os_name='windows', architecture=arch),
                                    lease=SimpleNamespace(verified=SimpleNamespace(release='0.7.2')))
            profile = WINDOWS_CLAUDE_COPY_PROFILES[arch]
            self.assertIsNotNone(supply.supply_for((*key, True), entry=entry))
            _require_copy_release(entry, key, profile)
            entry.lease.verified.release = '0.7.3'
            self.assertIsNone(supply.supply_for((*key, True), entry=entry))
            with self.assertRaises(RecordError):
                _require_copy_release(entry, key, profile)
            with patch.object(supply, 'WINDOWS_COPY_RELEASES', ('0.7.1','0.7.2','0.7.3')):
                self.assertIsNotNone(supply.supply_for((*key, True), entry=entry))
                _require_copy_release(entry, key, profile)

    def test_both_x64_agents_use_the_qualified_standalone_node_at_prepare_and_seal(self):
        from colvia.platforms.windows_codex_x64_qualification import qualified_codex_x64

        supply = SUPPLIES[('windows','x64','codex',False)]
        node = next(package for package in supply.packages if package.name=='node')
        checker, = node.images
        self.assertEqual((node.format,node.version,node.archive_signer),('raw','24.22.3',None))
        self.assertEqual(node.url,'https://nodejs.org/dist/v24.22.3/win-x64/node.exe')
        self.assertEqual((node.bytes,node.sha256),(checker.bytes,checker.sha256))
        self.assertEqual(qualified_codex_x64().checker_sha256,checker.sha256)
        claude = SUPPLIES[('windows','x64','claude-code',False)]
        self.assertEqual(next(package for package in claude.packages if package.name=='node'),node)
        _, pins = qualified_profile(('windows','x64','claude-code'))
        self.assertEqual(pins['checker'],checker.sha256)

    def test_bundled_mxc_requires_signed_slot_record_and_keeps_existing_signer_check(self):
        package = next(row for row in SUPPLIES[('windows','arm64','codex',False)].packages if row.name=='mxc')
        image, = package.images
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = PosixFiles()
            slot = root/'slots'/'selected'
            slot.mkdir(mode=0o700,parents=True)
            binary = slot/BUNDLED_MXC_PATH
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b'x'*32_768)
            records = [{'path':BUNDLED_MXC_PATH,'sha256':image.sha256,'size':image.bytes},
                       {'path':BUNDLED_MXC_LICENSE,'sha256':BUNDLED_MXC_LICENSE_SHA256}]
            raw = canonical_bytes({'inventory':records})
            files.create(slot/'manifest.json',raw)
            entry = SimpleNamespace(home=SimpleNamespace(root=root,slots=SimpleNamespace(root=root),
                                    os_name='windows',architecture='arm64',files=files),
                                    lease=SimpleNamespace(verified=SimpleNamespace(slot=slot.name)),
                                    pointer={'manifest_sha256':sha256(raw).hexdigest()})
            fetch = Mock()
            verify = Mock()
            tools = ProtectedTools(entry,'codex',False,fetch=fetch,verify=verify)
            tools.supply = ToolSupply((package,),(('mxc','mxc','wxc-exec.exe'),))

            @contextmanager
            def observe(_files,path,pin,arch,signature):
                self.assertEqual((path,pin,arch),(binary,image,'arm64'))
                signature(path,pin.signer)
                yield None

            with patch.object(tools,'_release_catalog'), \
                 patch('colvia.platforms.windows_protected_tool_sources.open_image',side_effect=observe):
                shown = tools.preview()
                self.assertEqual(shown['state'],'home-setup-required')
                self.assertEqual((shown['download_bytes'],shown['local_copy_bytes'],shown['required_bytes']),(0,0,0))
                self.assertEqual(shown['tools'][0]['source'],'bundled')
                verify.assert_called_once_with(binary,image.signer)
                entry.pointer['manifest_sha256'] = 'e'*64
                refused = tools.preview()
                self.assertEqual(refused['state'],'verification-required')
                self.assertNotIn('receipt',refused)
            fetch.assert_not_called()

    def test_first_prepare_copies_verified_packages_downloads_only_missing_and_resumes(self):
        payloads = {'node': b'local verified checker', 'companion': b'official companion'}
        packages = tuple(Package(
            name, 'v1', 'https://nodejs.org/'+name, len(raw), sha256(raw).hexdigest(), 'raw',
            (Image('',name+'.exe',len(raw),sha256(raw).hexdigest(),name+'-signer'),),
        ) for name,raw in payloads.items())
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = PosixFiles()
            files.create(root/'management.lock',b'')
            usual = root/'usual'
            files.create_directory(usual)
            node = usual/'node.exe'
            files.create(node,payloads['node'])
            installed = {'node': usual}
            entry = SimpleNamespace(home=SimpleNamespace(root=root,os_name='windows',
                                    architecture='x64',files=files),
                                    lease=SimpleNamespace(check=Mock(),hold=nullcontext),
                                    pointer={'manifest_sha256':'e'*64})
            fetch = Mock(side_effect=[RecordError('protected-tool-download-interrupted'),[payloads['companion']]])
            verify = Mock()
            tools = ProtectedTools(entry,'claude-code',False,fetch=fetch,verify=verify)
            tools.supply = ToolSupply(packages,(('checker','node','node.exe'),('agent','companion','companion.exe')))

            @contextmanager
            def locked_fixture(files, path, image, architecture, policy):
                self.assertEqual((path,image.sha256,architecture),(node,packages[0].sha256,'x64'))
                policy(path,image.signer)
                with path.open('rb') as stream:
                    yield stream

            with patch.object(tools,'_release_catalog'), \
                 patch.object(tools,'_installed_source',side_effect=lambda package: installed.get(package.name)), \
                 patch('colvia.platforms.windows_protected_tool_sources.open_image',side_effect=locked_fixture):
                cold = tools.preview()
                self.assertEqual(cold['state'],'download-required')
                self.assertEqual(cold['download_bytes'],len(payloads['companion']))
                self.assertEqual(cold['local_copy_bytes'],len(payloads['node']))
                self.assertEqual(cold['tools'][0]['source'],'installed')
                self.assertNotIn(str(usual),str(cold))
                installed.clear()
                with self.assertRaisesRegex(RecordError,'protected-tool-local-source-changed'):
                    tools.prepare(cold['receipt'])
                fetch.assert_not_called()
                self.assertFalse(tools.root.exists())
                installed['node'] = usual
                with self.assertRaisesRegex(RecordError,'protected-tool-download-interrupted'):
                    tools.prepare(cold['receipt'])
                self.assertTrue(tools._ready(packages[0]))
                self.assertFalse(tools._ready(packages[1]))
                installed.clear()
                result = tools.prepare(cold['receipt'])
                self.assertEqual(result['state'],'ready')
                self.assertEqual(result['download_bytes'],0)
                self.assertEqual([call.args[0] for call in fetch.call_args_list],[packages[1],packages[1]])
                self.assertEqual(node.read_bytes(),payloads['node'])
                selection = tools.select({'checker':packages[0].sha256,'agent':packages[1].sha256})
                self.assertNotEqual(selection['checker'],str(node))
                self.assertTrue(all(Path(path).is_relative_to(tools.root) for path in selection.values()))
                self.assertIn((node,packages[0].images[0].signer),[call.args for call in verify.call_args_list])

    def test_existing_codex_uses_signed_installation_and_reports_incomplete_package(self):
        from colvia.platforms import windows_protected_tool_sources as sources
        from colvia.protected_tools import tool_setup_message

        for architecture in ('x64','arm64'):
            with self.subTest(architecture=architecture), TemporaryDirectory() as temporary:
                root = Path(temporary)
                files = PosixFiles()
                files.create(root/'management.lock',b'')
                slot = root/'slots'/'selected'
                native = slot/'native'/'protected-tools'
                usual = root/'usual'
                slot.mkdir(mode=0o700,parents=True)
                slot_manifest = canonical_bytes({'inventory':[]})
                files.create(slot/'manifest.json',slot_manifest)
                manifest_digest = sha256(slot_manifest).hexdigest()
                entry = SimpleNamespace(home=SimpleNamespace(root=root,os_name='windows',architecture=architecture,
                                        files=files,slots=SimpleNamespace(root=root)),
                                        lease=SimpleNamespace(verified=SimpleNamespace(
                                            slot=slot.name,manifest_sha256=manifest_digest),
                                            hold=nullcontext,check=Mock()),
                                        pointer={'manifest_sha256':manifest_digest})
                fetch = Mock()
                service = ProtectedTools(entry,'codex',False,fetch=fetch,verify=Mock())
                package, mxc, node = service.supply.packages
                agent = usual/'bin'/'codex.exe'
                no_copy_paths = {'agent':str(agent),'mxc':str(native/'wxc-exec.exe'),
                                 'checker':str(native/'node.exe')}
                hashes = {'agent':package.images[0].sha256,'mxc':mxc.images[0].sha256,'checker':node.images[0].sha256}
                seen = []
                held = set()
                package_available = True

                @contextmanager
                def open_member(_files,path,member,arch,verify):
                    self.assertEqual(arch,architecture)
                    self.assertEqual(path,usual/member.path)
                    if not package_available and member.path == 'bin/codex-exec-server.exe':
                        raise FileNotFoundError(path)
                    seen.append(member.path)
                    if member.signer:
                        verify(path,member.signer)
                    held.add(member.path)
                    try:
                        yield None
                    finally:
                        held.remove(member.path)

                def find(_files, source, arch, verify):
                    self.assertEqual(source,package)
                    try:
                        for member in source.images:
                            with open_member(files,usual/member.path,member,arch,verify):
                                pass
                    except FileNotFoundError:
                        return None
                    return usual

                with (patch.object(service,'_release_catalog'),
                      patch.object(service,'_bundled_source',return_value=native),
                      patch.object(sources,'find_package',side_effect=find),
                      patch.object(sources,'open_image',side_effect=open_member),
                      patch.object(sources,'_candidate_roots',return_value=(usual,)),
                      patch.object(service,'_install') as install):
                    shown = service.preview()
                    self.assertEqual(shown['state'],'home-setup-required')
                    self.assertEqual(service.prepare(shown['receipt'])['state'],'ready')
                    self.assertEqual(service.select(hashes),no_copy_paths)
                    self.assertEqual((shown['download_bytes'],shown['local_copy_bytes'],shown['required_bytes']),(0,0,0))
                    self.assertIn('복사할 크기 · 0바이트',tool_setup_message(shown))
                    self.assertFalse(service.root.exists())
                    self.assertTrue((root/'codex-home'/'config.toml').exists())
                    bound = {key:{'path':value,'sha256':hashes[key]} for key,value in no_copy_paths.items()}
                    service.verify_selected(bound)
                    members = {image.path for image in package.images}
                    self.assertEqual(set(seen),members)
                    self.assertEqual(held,set())
                    self.assertEqual(service.select(hashes,codex_engines=(hashes['agent'],)),no_copy_paths)
                    wrong = bound | {'agent':bound['agent'] | {'path':str(slot/'codex.exe')}}
                    with self.assertRaisesRegex(RecordError,'scoped-git-codex-runtime-changed'):
                        service.verify_selected(wrong)
                    with self.assertRaisesRegex(RecordError,'protected-tool-agent-choice-required'):
                        service.select(hashes,codex_engines=('0'*64,))
                    (usual/'bin').mkdir(parents=True)
                    (usual/'codex-path').write_bytes(b'unexpected helper path')
                    observer = SimpleNamespace(opened=lambda path: nullcontext((0, {'directory':path.is_dir()})))
                    with (patch('colvia.platforms.windows_observation.Observer',return_value=observer),
                          self.assertRaisesRegex(RecordError,'protected-tool-codex-search-path-unverified')):
                        service.select(hashes,codex_engines=(hashes['agent'],))
                    (usual/'codex-path').unlink()
                    package_available = False
                    incomplete = service.preview()
                    self.assertEqual(incomplete['state'],'agent-choice-required')
                    self.assertIn('bin/codex-exec-server.exe',incomplete['required_members'])
                    self.assertNotIn('--fixed-agent',tool_setup_message(incomplete))
                    self.assertIn('공식 설치',tool_setup_message(incomplete))
                    with self.assertRaisesRegex(RecordError,'scoped-git-codex-runtime-changed'):
                        service.verify_selected(bound)
                    with self.assertRaisesRegex(RecordError,'protected-tool-agent-choice-required'):
                        service.select(hashes,codex_engines=(hashes['agent'],))
                    install.assert_not_called()
                fetch.assert_not_called()

    def test_windows_new_work_never_prepares_or_selects_cached_agents(self):
        from colvia.cli import parser as project_parser
        from colvia.manager_entry import parser as manager_parser
        from contextlib import redirect_stderr
        from io import StringIO

        entry = SimpleNamespace(
            home=SimpleNamespace(root=Path('/management'),os_name='windows',architecture='x64',
                                 files=SimpleNamespace(exclusion=lambda _:nullcontext())),
            lease=SimpleNamespace(hold=nullcontext),pointer={'manifest_sha256':'e'*64},
        )
        for agent in ('codex','claude-code'):
            with self.subTest(agent=agent):
                tools = ProtectedTools(entry,agent,False,fetch=Mock())
                with patch.object(tools,'_release_catalog'), \
                     patch.object(tools,'_ready',return_value=True), \
                     patch.object(tools,'_find_live_claude',return_value=None), \
                     patch.object(tools,'_installed_source',return_value=None):
                    shown = tools.preview()
                    self.assertEqual(shown['state'],'agent-choice-required')
                    self.assertNotIn('receipt',shown)
                    with self.assertRaisesRegex(RecordError,'protected-tool-agent-choice-required'):
                        tools.prepare('old-preparation-receipt')
                    with self.assertRaisesRegex(RecordError,'protected-tool-agent-choice-required'):
                        tools.select({})
                    tools.fetch.assert_not_called()

        for parser, command in (
            (project_parser(managed=True), ['work','preview','example']),
            (manager_parser(bound=True), ['protected-tools-preview','codex']),
        ):
            with self.assertRaises(SystemExit) as exit_help, patch('sys.stdout',new_callable=StringIO) as output:
                parser.parse_args(command+['--help'])
            self.assertEqual(exit_help.exception.code,0)
            self.assertNotIn('--fixed-agent',output.getvalue())
            with self.assertRaises(SystemExit) as exit_flag, redirect_stderr(StringIO()):
                parser.parse_args(command+['--fixed-agent'])
            self.assertEqual(exit_flag.exception.code,2)

    def test_windows_explicit_plan_input_requires_existing_official_agent(self):
        entry = object()
        args = SimpleNamespace(agent_kind='claude-code',agent='/management/protected-tools/claude.exe',
                               checker='/signed-slot/node.exe',mxc='/signed-slot/wxc-exec.exe')
        with patch('colvia.managed_scoped_git.current_platform',return_value=('windows','x64')), \
             patch('colvia.platforms.windows_architecture.native_windows_architecture',return_value='x64'), \
             patch('colvia.protected_tools.ProtectedTools') as tools:
            service = tools.return_value
            service.is_live_claude.return_value = False
            with self.assertRaisesRegex(RecordError,'protected-tool-agent-choice-required'):
                managed_plan_tools(entry,args)
            service.is_live_claude.return_value = True
            self.assertEqual(managed_plan_tools(entry,args)['agent'],args.agent)
            args.agent_kind = 'codex'
            service.select.side_effect = RecordError('protected-tool-agent-choice-required')
            with self.assertRaisesRegex(RecordError,'protected-tool-agent-choice-required'):
                managed_plan_tools(entry,args)

    def test_installed_claude_checks_signed_version_and_machine_without_invoking_the_agent(self):
        from colvia.platforms import windows_protected_tool_sources as sources

        path = Path('/official/claude.exe')
        raw = b'MZ'+b'\0'*58+(64).to_bytes(4,'little')+b'PE\0\0\x64\x86'+b'\0'*18
        observer = SimpleNamespace(opened=Mock(return_value=nullcontext((0,{
            'directory':False,'links':1,'size':len(raw),
        }))),api=SimpleNamespace(check_final_path=Mock()))
        files = SimpleNamespace(_stream_handle=lambda handle: BytesIO(raw))
        signer = Mock(return_value='2.1.340.0')
        with patch.object(sources,'Observer',return_value=observer):
            selected = sources.inspect_claude(files,path,'x64',signer)
            self.assertEqual((selected.version,selected.sha256),('2.1.340',sha256(raw).hexdigest()))
            signer.assert_called_once_with(path,WINDOWS_CLAUDE_SIGNER)
            for unqualified in ('2.1.332.0','2.1.340-dev',None):
                signer.return_value = unqualified
                with self.assertRaises(RecordError):
                    sources.inspect_claude(files,path,'x64',signer)
            signer.reset_mock()
            with self.assertRaises(RecordError):
                sources.inspect_claude(files,path,'arm64',signer)
            signer.assert_not_called()
            signer.side_effect = RecordError('protected-tool-verification-failed')
            with self.assertRaisesRegex(RecordError,'protected-tool-verification-failed'):
                sources.inspect_claude(files,path,'x64',signer)

    def test_installed_claude_and_bundled_foundation_have_zero_copy_cost(self):
        from colvia.platforms import windows_protected_tool_sources as sources

        for arch in ('x64','arm64'):
            with self.subTest(arch=arch), TemporaryDirectory() as tmp:
                root = Path(tmp)
                files = PosixFiles()
                files.create(root/'management.lock',b'')
                usual = root/'existing'
                usual.mkdir()
                executable = usual/'claude.exe'
                slot = root/'slots'/'active'
                (slot/BUNDLED_MXC_PATH).parent.mkdir(parents=True)
                entry = SimpleNamespace(home=SimpleNamespace(root=root,os_name='windows',
                                        architecture=arch,files=files,slots=SimpleNamespace(root=root)),
                                        lease=SimpleNamespace(verified=SimpleNamespace(slot=slot.name),
                                                              check=Mock(),hold=nullcontext),pointer={})
                service = ProtectedTools(entry,'claude-code',False,fetch=Mock(),verify=Mock())
                _,pins = qualified_profile(('windows',arch,'claude-code'))
                first = Package('claude','2.1.340','',12,'a'*64,'raw',
                                (Image('','claude.exe',12,'a'*64,WINDOWS_CLAUDE_SIGNER),))
                updated = Package('claude','2.1.341','',13,'b'*64,'raw',
                                  (Image('','claude.exe',13,'b'*64,WINDOWS_CLAUDE_SIGNER),))
                images = {bundle:package.images[0] for package in service.supply.packages
                          for bundle in ({'mxc':BUNDLED_MXC_PATH,'node':BUNDLED_NODE_PATH}.get(package.name),)
                          if bundle is not None}
                rows = [{'path':path,'sha256':image.sha256,'size':image.bytes} for path,image in images.items()]
                rows += [{'path':BUNDLED_MXC_LICENSE,'sha256':BUNDLED_MXC_LICENSE_SHA256},
                         {'path':BUNDLED_NODE_LICENSE,'sha256':windows_node_license_sha256(arch)}]
                raw = canonical_bytes({'inventory':rows})
                files.create(slot/'manifest.json',raw)
                entry.pointer['manifest_sha256'] = sha256(raw).hexdigest()

                current = first
                def installed(_files, _, target_arch, verify):
                    self.assertEqual(target_arch,arch)
                    return current,usual

                @contextmanager
                def held(_files,path,image,target_arch,verify):
                    self.assertTrue(path.is_relative_to(slot))
                    self.assertEqual((image,target_arch),(images[path.relative_to(slot).as_posix()],arch))
                    verify(path,image.signer)
                    yield None

                with (patch.object(service,'_release_catalog'), patch.object(sources,'find_claude',side_effect=installed),
                      patch.object(sources,'_candidate_roots',return_value=(usual,)),
                      patch.object(sources,'inspect_claude',side_effect=lambda *args:current) as inspect,
                      patch.object(sources,'open_image',side_effect=held),
                      patch.object(service,'_install') as copy):
                    preview = service.preview()
                    self.assertEqual(preview['state'],'home-setup-required')
                    from colvia.protected_tools import tool_setup_message

                    for shown in (preview,dict(preview,state='ready')):
                        output = tool_setup_message(shown)
                        for label in ('내려받을 크기','복사할 크기','필요한 공간'):
                            self.assertIn(label+' · 0바이트',output)
                    self.assertEqual((preview['download_bytes'],preview['local_copy_bytes'],preview['required_bytes']),(0,0,0))
                    self.assertEqual({row['source'] for row in preview['tools']},{'bundled','installed'})
                    current = updated
                    prepared = service.prepare(preview['receipt'])
                    self.assertEqual(prepared['state'],'ready')
                    self.assertFalse(service.root.exists())
                    self.assertTrue(service._login_home().is_dir())
                    self.assertTrue(service.is_live_claude(executable))
                    self.assertFalse(service.is_live_claude(root/'arbitrary'/'claude.exe'))
                    self.assertEqual(service.find_live_claude(),executable)
                    paths = service.select(pins)
                    self.assertEqual(paths,{'agent':str(executable),'mxc':str(slot/BUNDLED_MXC_PATH),
                                            'checker':str(slot/BUNDLED_NODE_PATH)})
                    self.assertEqual(service.claude_config(executable,live=True),root/'claude-home')
                    current_pins = dict(pins,agent=updated.sha256)
                    tools = {role:{'path':path,'sha256':current_pins[role]} for role,path in paths.items()}
                    service.verify_selected(tools)
                    self.assertEqual(service.live_claude_version(tools['agent']),'2.1.341 (Claude Code)')
                    current = first
                    with self.assertRaisesRegex(RecordError,'protected-tool-verification-failed'):
                        service.live_claude_version(tools['agent'])
                    calls = inspect.call_count
                    service.verify_foundation(tools)
                    self.assertEqual(inspect.call_count,calls)
                    tools['checker']['sha256'] = 'b'*64
                    with self.assertRaisesRegex(RecordError,'protected-tool-release-pins-changed'):
                        service.verify_foundation(tools)
                    copy.assert_not_called()
                    service.fetch.assert_not_called()

    def test_previous_dynamic_snapshot_can_still_be_verified_from_its_old_plan(self):
        package = Package('claude','2.1.340','',12,'a'*64,'raw',
                          (Image('','claude.exe',12,'a'*64,WINDOWS_CLAUDE_SIGNER),))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = PosixFiles()
            entry = SimpleNamespace(home=SimpleNamespace(root=root,os_name='windows',
                                    architecture='x64',files=files),lease=Mock(),
                                    pointer={'manifest_sha256':'e'*64})
            service = ProtectedTools(entry,'claude-code',False)
            packages = {row.name:row for row in service.supply.packages}
            packages['claude'] = package
            tools = {role:{'path':str(service._folder(packages[name])/path),
                           'sha256':next(image.sha256 for image in packages[name].images if image.path==path)}
                     for role,name,path in service.supply.roles}
            agent = Path(tools['agent']['path'])
            with (patch.object(service,'_release_catalog'), patch.object(service,'_home_ready',return_value=True),
                  patch.object(service,'_ready',return_value=True), patch.object(files,'private_directory'),
                  patch.object(service,'_slot',return_value=root/'signed-slot'),
                  patch.object(service,'_verified_image') as verify,
                  patch('colvia.platforms.windows_protected_tool_sources.inspect_claude',return_value=package)):
                service.verify_selected(tools)
                verify.assert_any_call(agent,package.images[0])
                self.assertEqual(service.claude_version(agent),'2.1.340 (Claude Code)')
                self.assertFalse(service.is_live_claude(agent))
                tools['agent']['sha256'] = 'f'*64
                with self.assertRaisesRegex(RecordError,'protected-tool-release-pins-changed'):
                    service.verify_selected(tools)

    def test_installed_package_requires_each_pinned_image_native_and_signed(self):
        from colvia.platforms import windows_protected_tool_sources as sources

        def pe(machine):
            return b'MZ'+b'\0'*58+(64).to_bytes(4,'little')+b'PE\x00\x00'+machine+b'\0'*18

        binaries = {'bin/codex.exe':pe(b'\x64\x86'), 'bin/companion.exe':pe(b'\x64\x86')}
        images = tuple(Image(name,name,len(raw),sha256(raw).hexdigest(),name) for name,raw in binaries.items())
        package = Package('codex','test','https://github.com',1,'d'*64,'tar.gz',images)
        folders = [Path('/wrong'),Path('/missing'),Path('/trusted')]
        wrong,mismatch,trusted = folders
        paths = {root/name:raw for root in (wrong,trusted) for name,raw in binaries.items()}
        paths[mismatch/'bin/codex.exe'] = binaries['bin/codex.exe']
        paths[wrong/'bin/companion.exe'] = pe(b'\x64\xaa')
        locked = set()

        @contextmanager
        def opened(path, *, read):
            self.assertTrue(read)
            try:
                data = paths[path]
            except KeyError:
                raise FileNotFoundError(path) from None
            locked.add(path)
            try:
                yield path,{'directory':False,'links':1,'size':len(data)}
            finally:
                locked.remove(path)

        def verify(path, _signer):
            self.assertIn(path,locked)
            if path == rejected:
                raise RecordError('protected-tool-verification-failed')

        files = SimpleNamespace(_stream_handle=lambda path: BytesIO(paths[path]))
        observer = SimpleNamespace(opened=opened,api=SimpleNamespace(check_final_path=Mock()))
        rejected = trusted/'bin/companion.exe'
        with patch.object(sources,'sys',SimpleNamespace(platform='win32')), \
             patch.object(sources,'_candidate_roots',return_value=folders), \
             patch.object(sources,'Observer',return_value=observer):
            self.assertIsNone(sources.find_package(files,package,'x64',verify))
            rejected = None
            self.assertEqual(sources.find_package(files,package,'x64',verify),trusted)
        self.assertFalse(locked)

    def test_codex_reuse_finds_versioned_install_without_following_path_aliases(self):
        from pathlib import PureWindowsPath
        from colvia.platforms import windows_protected_tool_sources as sources

        package = SUPPLIES[('windows','x64','codex',False)].packages[0]
        profile = PureWindowsPath(r'C:\Users\Probe')
        appdata = profile/'AppData'/'Local'
        env = {'USERPROFILE':str(profile),'LOCALAPPDATA':str(appdata),
               'PATH':r'.;\\server\share;C:\Pinned\bin'}
        with patch.object(sources,'Path',PureWindowsPath), \
             patch.object(sources,'os',SimpleNamespace(environ=env,pathsep=';')):
            roots = set(sources._candidate_roots(package,'x64'))
        self.assertIn(appdata/'Programs/OpenAI/Codex/0.172.0',roots)
        self.assertIn(profile/'.codex/packages/standalone/releases/0.172.0-x86_64-pc-windows-msvc',roots)
        self.assertIn(PureWindowsPath(r'C:\Pinned'),roots)
        self.assertNotIn(PureWindowsPath(r'\\server\share'),roots)
        self.assertNotIn(PureWindowsPath('.'),roots)

    def test_codex_discovery_includes_a_quoted_korean_path_after_entry_48(self):
        from pathlib import PureWindowsPath
        from colvia.platforms import windows_protected_tool_sources as sources

        package = SUPPLIES[('windows', 'x64', 'codex', False)].packages[0]
        root = PureWindowsPath(r'C:\한글 설치 경로\Codex')
        entries = [str(PureWindowsPath('C:/') / f'Tool {i}' / 'bin') for i in range(53)]
        entries += [f'"{root / "bin"}"', r'\\server\share', '.']
        env = {'PATH': ';'.join(entries)}
        with (
            patch.object(sources, 'Path', PureWindowsPath),
            patch.object(sources, 'os', SimpleNamespace(environ=env, pathsep=';')),
        ):
            roots = set(sources._candidate_roots(package, 'x64'))
        self.assertIn(root, roots)
        self.assertNotIn(PureWindowsPath(r'\\server\share'), roots)
        self.assertNotIn(PureWindowsPath('.'), roots)

    def test_current_junction_retargets_without_changing_the_pinned_release_path(self):
        from pathlib import PureWindowsPath
        from colvia.platforms import windows_protected_tool_sources as sources

        for arch,target in (('x64','x86_64'),('arm64','aarch64')):
            with self.subTest(arch=arch):
                root = PureWindowsPath(r'C:\Users\Probe\.codex\packages\standalone')
                leaf = '0.172.0-'+target+'-pc-windows-msvc'
                approved = root/'releases'/leaf
                later = approved.with_name('0.175.0-'+target+'-pc-windows-msvc')
                external = PureWindowsPath(r'C:\Untrusted')/leaf
                gate = Mock(return_value=nullcontext())
                files = SimpleNamespace(api=SimpleNamespace(ancestors=gate))
                junction = Mock(return_value=SimpleNamespace(st_reparse_tag=0xa0000003))
                readlink = Mock(return_value=str(approved))
                system = SimpleNamespace(lstat=junction,readlink=readlink)
                with patch.object(sources,'Path',PureWindowsPath), patch.object(sources,'os',system):
                    bound = sources._codex_current(files,root,leaf)
                    self.assertEqual(bound,approved)
                    self.assertNotIn('current',bound.parts)
                    readlink.return_value = str(later)
                    self.assertIsNone(sources._codex_current(files,root,leaf))
                    self.assertEqual(bound,approved)
                    self.assertEqual(sources._codex_current(files,root,later.name),later)
                    readlink.return_value = str(external)
                    self.assertIsNone(sources._codex_current(files,root,leaf))
                    junction.return_value.st_reparse_tag = 0xa000000c
                    self.assertIsNone(sources._codex_current(files,root,leaf))
                    self.assertTrue(all(call.args==(str(root/'current'),) for call in gate.call_args_list))

    def test_current_codex_version_uses_minimum_architecture_and_standard_layout(self):
        from colvia.platforms.windows_codex_versions import installed_release_version

        target = '-x86_64-pc-windows-msvc'
        self.assertEqual(installed_release_version('0.175.0'+target,'x64'),'0.175.0')
        self.assertEqual(installed_release_version('1.12.0'+target,'x64'),'1.12.0')
        for bad in ('0.171.99','0.175.0-preview','000.175.0','0.175.0.1'):
            self.assertIsNone(installed_release_version(bad+target,'x64'))
        self.assertIsNone(installed_release_version('0.175.0'+target,'arm64'))

    def test_default_codex_recognizes_both_install_layouts_without_pinned_versions(self):
        from pathlib import PureWindowsPath
        from colvia.platforms import windows_protected_tool_sources as sources

        for architecture, target in (('x64', 'x86_64'), ('arm64', 'aarch64')):
            with self.subTest(architecture=architecture):
                standalone = PureWindowsPath(r'C:\Users\Probe\.codex\packages\standalone')
                current = standalone / 'releases' / f'0.167.1-{target}-pc-windows-msvc'
                programs = PureWindowsPath(r'C:\Users\Probe\AppData\Local\Programs\OpenAI\Codex')
                supported = programs / '0.172.0'
                files = SimpleNamespace(api=SimpleNamespace(ancestors=Mock(return_value=nullcontext())))
                with (
                    patch.object(sources, '_codex_standalone_roots', return_value=(standalone,)),
                    patch.object(sources, '_codex_current', return_value=current) as read_current,
                    patch.object(sources, '_codex_programs_root', return_value=programs),
                    patch.object(PureWindowsPath, 'iterdir', create=True, return_value=iter((
                        programs / '0.171.0', supported, programs / '1.0.0-preview', programs / '9.0.0',
                    ))),
                    patch.object(PureWindowsPath, 'is_dir', new=lambda path: path != programs / '9.0.0',
                                 create=True),
                ):
                    self.assertEqual(sources.installed_codex_roots(files, architecture), [(supported, '0.172.0')])
                    read_current.assert_called_once_with(files, standalone)
                    self.assertEqual(sources.installed_codex_version(supported, architecture), '0.172.0')
                    future = standalone / 'releases' / f'2.5.0-{target}-pc-windows-msvc'
                    self.assertEqual(sources.installed_codex_version(future, architecture), '2.5.0')
                    self.assertIsNone(sources.installed_codex_version(supported.parent.parent / '0.172.0',
                                                                     architecture))

    def test_current_official_codex_observes_images_under_handles_without_authorizing_rg(self):
        from colvia.platforms import windows_protected_tool_sources as sources

        version = '0.175.0'
        root = Path('/releases')/(version+'-x86_64-pc-windows-msvc')
        metadata = (
            b'{"layoutVersion":1,"version":"0.175.0","target":"x86_64-pc-windows-msvc",'
            b'"variant":"codex","entrypoint":"bin/codex.exe","execServer":"bin/codex-exec-server.exe",'
            b'"resourcesDir":"codex-resources","pathDir":"codex-path"}'
        )
        image = b'MZ' + bytes(58) + bytes((64,0,0,0,80,69,0,0,100,134)) + bytes(18)
        signed = {root / name for name in (*sources._CODEX_EXECUTABLES,sources._CODEX_VOICE)}
        contents = dict.fromkeys(signed | {root / sources._CODEX_SEARCH}, image)
        descriptor = root / 'codex-package.json'
        contents[descriptor] = metadata
        held = set()
        checked = set()

        @contextmanager
        def opened(path, *, read):
            self.assertTrue(read)
            if path not in contents:
                raise FileNotFoundError(path)
            held.add(path)
            try:
                yield path, {'directory':False,'links':1,'size':len(contents[path])}
            finally:
                held.remove(path)

        def verify(path):
            self.assertIn(path,held)
            checked.add(path)

        files = SimpleNamespace(_stream_handle=lambda path: BytesIO(contents[path]))
        observer = SimpleNamespace(opened=opened,api=SimpleNamespace(check_final_path=Mock()))
        with (
            patch.object(sources, 'Observer', return_value=observer),
            patch.object(sources, '_codex_standalone_roots', return_value=(root.parent.parent,)),
            patch.object(sources.os.path, 'lexists', return_value=True),
        ):
            with sources.observe_installed_codex(files,root,version,'x64',verify) as inventory:
                self.assertEqual(held,set(contents))
                self.assertEqual(checked,signed)
                self.assertEqual(len(inventory),len(contents))
            self.assertFalse(held)
            contents[descriptor] = metadata.replace(b'"layoutVersion":1',b'"layoutVersion":true')
            with self.assertRaisesRegex(RecordError,'protected-tool-codex-standalone-unverified'):
                with sources.observe_installed_codex(files,root,version,'x64',verify):
                    self.fail('Invalid descriptor was accepted')
        self.assertFalse(held)

    def test_unsigned_package_search_companion_never_starts_or_downloads(self):
        from colvia.protected_tools import tool_setup_message

        files = SimpleNamespace(exists=lambda _:True)
        entry = SimpleNamespace(home=SimpleNamespace(root=Path('/management'),os_name='windows',
                                architecture='x64',files=files),pointer={'manifest_sha256':'a'*64})
        service = ProtectedTools(entry,'codex',False,fetch=Mock())
        root = Path('/official-codex')
        @contextmanager
        def directory(path):
            self.assertEqual(path,root/'codex-path')
            yield (object(),{'directory':True})

        observer = SimpleNamespace(opened=directory,names=Mock(return_value=['rg.exe']))
        with patch.object(service,'_release_catalog'),patch.object(service,'_installed_source',return_value=root), \
             patch('colvia.platforms.windows_observation.Observer',return_value=observer):
            shown = service.preview()
            self.assertEqual(shown['state'],'verification-required')
            self.assertEqual(shown['error'],'protected-tool-codex-search-path-unverified')
            self.assertNotIn('receipt',shown)
            self.assertNotIn('--fixed-agent',tool_setup_message(shown))
            self.assertIn('공식 설치',tool_setup_message(shown))
            with self.assertRaisesRegex(RecordError,'protected-tool-codex-search-path-unverified'):
                service.select({})
        service.fetch.assert_not_called()

    def test_latest_selection_requires_an_explicit_verified_build_and_signed_catalog_row(self):
        from dataclasses import replace
        from colvia import release_protected_tools as release
        from colvia.platforms import windows_codex_versions as versions

        for arch in ('x64','arm64'):
            with self.subTest(arch=arch):
                with self.assertRaisesRegex(RecordError,'scoped-git-codex-version-unqualified'):
                    versions.build(arch,'0.175.0')
                baseline = versions.build(arch)
                original, = release.installed_codex_packages(arch)
                # A test release is deliberately different from either official runtime.
                image = replace(original.images[0],sha256='1'*64)
                hypothetical = replace(original,version='0.174.9',images=(image,*original.images[1:]))
                newer = replace(baseline,version=hypothetical.version,core=tuple(
                    (item.path,item.bytes,item.sha256) for item in hypothetical.images))
                with patch.dict(versions.QUALIFIED_BUILDS,{(arch,newer.version):newer}):
                    self.assertEqual(release.installed_codex_packages(arch),(original,))
                    with patch.dict(release._ADDITIONAL_INSTALLED_CODEX_PACKAGES,{arch:{newer.version:hypothetical}}):
                        self.assertEqual(release.installed_codex_packages(arch),(hypothetical,original))
                        entry = SimpleNamespace(home=SimpleNamespace(root=Path('/management'),os_name='windows',
                                                architecture=arch,files=object()))
                        service = ProtectedTools(entry,'codex',False,fetch=Mock())
                        seen = []
                        def found(package):
                            seen.append(package.version)
                            return Path('/existing')/package.version
                        with patch.object(service,'_installed_source',side_effect=found), \
                             patch.object(service,'_check_codex_search_path'):
                            _,picked = service._choices()
                            self.assertEqual(picked.name,newer.version)
                            seen.clear()
                            _,picked = service._choices(codex_engines=[baseline.engine_sha256])
                            self.assertEqual(picked.name,baseline.version)
                            self.assertEqual(seen,[baseline.version])

    def test_windows_claude_default_qualification_and_selector_have_the_same_pins(self):
        for architecture in ('x64', 'arm64'):
            with self.subTest(architecture=architecture):
                key = ('windows', architecture, 'claude-code')
                _, pins = qualified_profile(key)
                packages = {item.name: item for item in SUPPLIES[(*key, False)].packages}
                self.assertEqual(pins, {
                    role: next(image.sha256 for image in packages[package].images if image.path == filename)
                    for role, package, filename in SUPPLIES[(*key, False)].roles
                })
                self.assertTrue(all(image.signer for package in packages.values() for image in package.images))
                with (patch.dict('colvia.release_protected_tools.WINDOWS_CLAUDE_COPY_EVIDENCE', clear=True),
                      patch('colvia.managed_scoped_git.current_platform', return_value=key[:2]),
                      patch('colvia.platforms.windows_architecture.native_windows_architecture',
                            return_value=architecture),
                      self.assertRaisesRegex(RecordError, 'scoped-git-release-unqualified')):
                    qualified_profile(key, pseudonym=True)
                args = SimpleNamespace(agent_kind='claude-code', agent=None, checker=None, mxc=None)
                entry = object()
                with patch('colvia.managed_scoped_git.current_platform', return_value=key[:2]), \
                     patch('colvia.protected_tools.ProtectedTools') as tools:
                    self.assertIs(managed_plan_tools(entry, args), tools.return_value.select.return_value)
                    tools.assert_called_once_with(entry, 'claude-code', False)
                    tools.return_value.select.assert_called_once_with(pins)

    def test_arm64_codex_ordinary_route_selects_the_registered_supply(self):
        key = ('windows', 'arm64', 'codex')
        self.assertIs(SUPPLIES[(*key, False)], SUPPLIES[(*key, True)])
        args = SimpleNamespace(agent_kind='codex', agent=None, checker=None, mxc=None)
        with patch('colvia.managed_scoped_git.current_platform', return_value=key[:2]), \
             patch('colvia.platforms.windows_architecture.native_windows_architecture', return_value='arm64'), \
             patch('colvia.protected_tools.ProtectedTools') as tools:
            entry = object()
            self.assertIs(managed_plan_tools(entry, args), tools.return_value.select.return_value)
            tools.assert_called_once_with(entry, 'codex', False)

    def test_msix_is_authenticated_before_extraction_and_never_replaces_existing_cache(self):
        import os

        if os.name != 'posix':
            self.skipTest('Uses local portable storage')
        content = b'local synthetic checker'
        archive = BytesIO()
        member = 'app/resources/cua_node/bin/node.exe'
        with ZipFile(archive, 'w') as zipped:
            zipped.writestr(member, content)
        raw = archive.getvalue()
        package = Package('node', 'test-version', 'https://persistent.oaistatic.com/fixture.msix',
                          len(raw), sha256(raw).hexdigest(), 'msix',
                          (Image(member, 'node.exe', len(content), sha256(content).hexdigest(), 'checker-pin'),),
                          archive_signer='archive-pin')
        with TemporaryDirectory() as tmp:
            files = PosixFiles()
            root = Path(tmp)
            entry = SimpleNamespace(home=SimpleNamespace(root=root, os_name='windows',
                                    architecture='x64', files=files), lease=SimpleNamespace(check=Mock()))
            observed = []
            blocked = {'archive-pin', 'checker-pin'}

            def verify(path, signature):
                observed.append((path.name, signature))
                if signature == 'archive-pin':
                    self.assertFalse((path.parent / 'node.exe').exists())
                if signature in blocked:
                    raise RecordError('protected-tool-verification-failed')

            tools = ProtectedTools(entry, 'codex', False, fetch=lambda _: [raw], verify=verify)
            files.create_directory(tools.root)
            previous = tools.root / 'previous'
            files.create_directory(previous)
            files.create(previous / 'node.exe', b'previous verified checker')

            def check_blocked(expected):
                observed.clear()
                with self.assertRaisesRegex(RecordError, 'protected-tool-verification-failed'):
                    tools._install(package)
                self.assertEqual(observed, expected)
                self.assertEqual(tuple(tools.root.iterdir()), (previous,))
                self.assertEqual(files.read(previous / 'node.exe'), b'previous verified checker')
                entry.lease.check.assert_not_called()

            check_blocked([('download.msix', 'archive-pin')])
            blocked.remove('archive-pin')
            signatures = [('download.msix', 'archive-pin'), ('node.exe', 'checker-pin')]
            check_blocked(signatures)
            observed.clear()
            blocked.clear()
            tools._install(package)
            self.assertEqual(observed, signatures)
            self.assertTrue(tools._ready(package))
            self.assertEqual(files.read(tools._folder(package) / 'node.exe'), content)
            self.assertFalse((tools._folder(package) / 'download.msix').exists())
            entry.lease.check.assert_called_once_with()
            tools._verified_image(tools._folder(package) / 'node.exe', package.images[0])
            self.assertEqual(observed[-1], signatures[-1])

    def test_windows_claude_uses_exact_dedicated_home_and_keeps_both_login_roots_denied(self):
        runner = ScopedRunner(object(), managed_entry=object())
        root = Path('fixture')
        regular = root / 'user' / '.claude'
        dedicated = root / 'colvia' / 'claude-home'
        provisioned = Mock()
        executable = root / 'colvia' / 'protected-tools' / 'claude.exe'
        provisioned.claude_config.return_value = dedicated
        host_env = {'USERPROFILE': str(regular.parent), 'SYSTEMROOT': 'windows'}
        with patch.object(runner, '_provisioned_tools', return_value=provisioned), \
             patch('colvia.platforms.windows_scoped_git._agent_env', side_effect=lambda: dict(host_env)), \
             patch('colvia.platforms.windows_scoped_git._host_env', return_value=host_env):
            env, auth_root = runner._claude_runtime(executable)
            provisioned.claude_config.assert_called_once_with(executable)
            self.assertEqual(Path(env['CLAUDE_CONFIG_DIR']), auth_root)
            config = {'tools': {'checker': {'path': 'node.exe'}}, 'shell': 'pwsh.exe',
                      'auth_root': str(auth_root), 'other_login_roots': runner._additional_login_roots(auth_root)}
            policy = json.loads(runner.request_policy('editing', 'scratch', config, ['node.exe'],
                                                      allowed=['approved.txt'], seconds=15))
            self.assertEqual(policy['filesystem']['deniedPaths'], [str(dedicated), str(regular)])
            self.assertEqual(policy['filesystem']['readwritePaths'], ['scratch', 'approved.txt'])
            self.assertNotIn('CLAUDE_CONFIG_DIR', host_env)
            provisioned.claude_config.return_value = None
            former_env, former_auth_root = runner._claude_runtime(executable)
            self.assertEqual(former_auth_root, regular)
            self.assertNotIn('CLAUDE_CONFIG_DIR', former_env)

    def test_windows_claude_info_rows_do_not_grant_or_interrupt_path_and_shell_receipts(self):
        session = 'approved'
        information = [{'sessionId': session, 'type': 'system', 'subtype': 'notification'},
                       {'sessionId': session, 'type': 'rate_limit_event', 'utilization': .05}]
        content = [{'type': 'tool_use', 'name': 'Write', 'id': 'edit', 'input': {'file_path': 'approved.txt'}},
                   {'type': 'tool_use', 'name': 'PowerShell', 'id': 'shell', 'input': {'command': 'approved'}}]
        assistant = {'type': 'assistant', 'sessionId': session, 'message': {'content': content}}

        def audit(*rows):
            raw = ''.join(json.dumps(row) + '\n' for row in rows).encode()
            return list(_trace_calls(raw.splitlines(), session, {'Write': {'approved.txt'}}))

        self.assertEqual(audit(*information, assistant, *information), [('shell', 'approved')])
        with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
            audit(*information, {'type': 'result', 'subtype': 'unknown'})
        with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
            audit(*information, {**assistant, 'sessionId': 'other'})
        content[0]['input']['file_path'] = 'other.txt'
        with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
            audit(*information, assistant)
