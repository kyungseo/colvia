"""Exercise user-visible tool selection without starting provider processes."""
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.cli import parser as project_parser
from colvia.codec import RecordError, canonical_bytes
from colvia.connect_readiness import preview_connection_readiness
from colvia.group_worker_dispatch import route
from colvia.group_windows_runner import ARM64_GROUP_FEATURE, HARNESS, ManagedFileCheck, group_runner
from colvia.managed_scoped_git import managed_service
from colvia.manager_entry import parser as manager_parser, run
from colvia.platforms.windows_group_workers import open_workers
from colvia.protected_tools import ProtectedTools, setup_service
from colvia.release_protected_tools import (
    BUNDLED_MXC_LICENSE, BUNDLED_MXC_LICENSE_SHA256, BUNDLED_MXC_PATH,
    BUNDLED_NODE_LICENSE, BUNDLED_NODE_PATH, INVENTORY_PATH, SUPPLIES,
    installed_codex_packages, release_inventory, windows_mxc_image,
    windows_node_image, windows_node_license_sha256,
)
from colvia.scoped_git_records import PREFIX
from colvia.storage.files import PosixFiles
from colvia.work_start_preview import preview_work_start


class InstalledToolRouteTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def windows_entry(self, architecture, *, arm64_group=True):
        home = self.root / f'{architecture}-{int(arm64_group)}'
        slot = home / 'slots' / 'current'
        (slot / INVENTORY_PATH).parent.mkdir(parents=True)
        (slot / INVENTORY_PATH).write_bytes(canonical_bytes(release_inventory('windows', architecture)))
        inventory = [
            {'path': path, 'sha256': image.sha256, 'size': image.bytes}
            for path, image in ((BUNDLED_MXC_PATH, windows_mxc_image(architecture)),
                                (BUNDLED_NODE_PATH, windows_node_image(architecture)))
        ]
        inventory.extend((
            {'path': BUNDLED_MXC_LICENSE, 'sha256': BUNDLED_MXC_LICENSE_SHA256},
            {'path': BUNDLED_NODE_LICENSE, 'sha256': windows_node_license_sha256(architecture)},
            {'path': HARNESS, 'sha256': 'a' * 64},
        ))
        runner, digest = group_runner(architecture)
        if architecture == 'x64':
            inventory.append({'path': runner, 'sha256': digest})
        features = [ARM64_GROUP_FEATURE] if architecture == 'arm64' and arm64_group else []
        raw = canonical_bytes(dict(os='windows', architecture=architecture,
                                   python='runtime/python.exe', inventory=inventory, features=features))
        (slot / 'manifest.json').write_bytes(raw)
        handle = sha256(raw).hexdigest()
        lease = SimpleNamespace(hold=nullcontext, check=Mock(), verified=SimpleNamespace(
            slot=slot.name, python=slot / 'runtime/python.exe', manifest_sha256=handle))
        context = SimpleNamespace(os_name='windows', architecture=architecture, root=home,
                                  slots=SimpleNamespace(root=home), files=PosixFiles())
        return SimpleNamespace(home=context, lease=lease, pointer={'manifest_sha256': handle})

    def manage(self, entry, *argv):
        return run(manager_parser(bound=True).parse_args(argv), entry)

    def test_manager_prefers_current_official_windows_tools_and_never_offers_retained_cache(self):
        for architecture in ('x64', 'arm64'):
            entry = self.windows_entry(architecture)
            codex = dict(path=str(entry.home.root / 'current-codex/bin/codex.exe'),
                         version='0.175.0', sha256='b' * 64, rg_sha256='c' * 64, rg_size=1024)
            fixed_claude = SUPPLIES[('windows', architecture, 'claude-code', False)].packages[0]
            claude = replace(fixed_claude, version='2.1.345', url='')
            self.assertEqual([row.version for row in installed_codex_packages(architecture)], ['0.172.0'])
            self.assertEqual(fixed_claude.version, '2.1.333')
            with (
                self.subTest(architecture=architecture),
                patch('colvia.protected_tools.sys', SimpleNamespace(platform='win32')),
                patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                patch.object(ProtectedTools, 'current_verified_codex', return_value=codex),
                patch.object(ProtectedTools, '_known_codex_search', return_value=True),
                patch.object(ProtectedTools, '_find_live_claude',
                             return_value=(claude, entry.home.root / 'current-claude')),
                patch.object(ProtectedTools, '_home_ready', return_value=True),
                patch.object(ProtectedTools, '_ready', return_value=True) as cached,
                patch.object(ProtectedTools, '_install', side_effect=AssertionError('unexpected provisioning')),
                patch('colvia.platforms.windows_protected_tool_sources.open_image',
                      return_value=nullcontext()) as held,
                patch('colvia.platforms.windows_codex_mxc_check.probe_process_container'),
                patch('colvia.platforms.windows_scoped_git._host_env', return_value={}),
            ):
                for agent, pseudonym, name, expected in (
                    ('codex', False, 'codex', '0.175.0'), ('codex', True, 'codex', '0.175.0'),
                    ('claude-code', False, 'claude', '2.1.345'),
                ):
                    flags = ('--pseudonym',) if pseudonym else ()
                    shown = self.manage(entry, 'protected-tools-preview', agent, *flags)
                    self.assertEqual((shown['state'], shown['pseudonym']), ('ready', pseudonym), shown)
                    self.assertEqual(tuple(shown[key] for key in ('download_bytes', 'local_copy_bytes')),
                                     (0, 0))
                    sources = {row['name']: (row['source'], row['version']) for row in shown['tools']}
                    self.assertEqual(sources[name], ('installed', expected))
                    self.assertEqual([sources[tool][0] for tool in ('mxc', 'node')], ['bundled', 'bundled'])
                self.assertEqual([call.args[3] for call in held.call_args_list], [architecture] * 6)
                flags = ('claude-code', '--pseudonym')
                for version in (None, '0.7.0'):
                    entry.lease.verified.release = version
                    refused = self.manage(entry, 'protected-tools-preview', *flags)
                    self.assertEqual(refused['state'], 'source-verification-required')
                entry.lease.verified.release = '0.7.1'
                shown = self.manage(entry, 'protected-tools-preview', *flags)
                self.assertEqual((shown['state'], shown['download_bytes'], shown['local_copy_bytes']),
                                 ('ready', 0, 0))
                self.assertEqual(shown['login_command'], 'manage protected-tools-login claude-code --pseudonym')
                with (patch.object(ProtectedTools, 'current_verified_codex', return_value=None),
                      patch.object(ProtectedTools, '_find_live_claude', return_value=None),
                      patch.object(ProtectedTools, '_installed_source', return_value=None)):
                    for agent in ('codex', 'claude-code'):
                        self.assertEqual(self.manage(entry, 'protected-tools-preview', agent)['state'],
                                         'agent-choice-required')
                cached.assert_not_called()

    def test_windows_copy_login_uses_the_verified_release_and_dedicated_personal_profile(self):
        for architecture in ('x64', 'arm64'):
            entry = self.windows_entry(architecture)
            fixed = SUPPLIES[('windows', architecture, 'claude-code', False)].packages[0]
            installed = replace(fixed, version='2.1.353' if architecture == 'x64' else '2.1.345', url='')
            location = entry.home.root / 'current-claude'
            config = entry.home.root / 'claude-home'
            with (self.subTest(architecture=architecture),
                  patch('sys.stdin.isatty', return_value=True),
                  patch('sys.stdout.isatty', return_value=True),
                  patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                  patch.object(ProtectedTools, '_home_ready', return_value=True),
                  patch.object(ProtectedTools, '_find_live_claude', return_value=(installed, location)),
                  patch('colvia.platforms.windows_protected_tool_sources.open_image',
                        return_value=nullcontext()) as held,
                  patch('colvia.platforms.windows_scoped_git._agent_env', return_value={}),
                  patch('colvia.protected_tools.run', return_value=SimpleNamespace(returncode=0)) as run):
                flags = ('claude-code', '--pseudonym')
                for version in ('0.7.1', '0.7.2'):
                    with self.subTest(release=version):
                        entry.lease.verified.release = version
                        held.reset_mock()
                        run.reset_mock()
                        result = self.manage(entry, 'protected-tools-login', *flags)
                        self.assertEqual(result['state'], 'login-command-completed')
                        held.assert_called_once()
                        run.assert_called_once_with(
                            [str(location/'claude.exe'), 'auth', 'login', '--claudeai'],
                            cwd=config, env={'CLAUDE_CONFIG_DIR':str(config)}, timeout=300)
                held.reset_mock()
                run.reset_mock()
                for version in ('0.7.0', '0.7.3', None):
                    with self.subTest(release=version):
                        entry.lease.verified.release = version
                        with self.assertRaises(RecordError):
                            self.manage(entry, 'protected-tools-login', *flags)
                        held.assert_not_called()
                        run.assert_not_called()

    def test_changed_search_member_requires_one_preparation_before_reuse(self):
        from io import BytesIO
        from zipfile import ZipFile
        from colvia.platforms import windows_codex_search as search

        for arch in ('arm64','x64'):
            entry = self.windows_entry(arch)
            entry.home.root.chmod(0o700)
            entry.home.files.create(entry.home.root/'management.lock',b'')
            root = entry.home.root/'vendor'
            supply = ProtectedTools(entry,'codex',False)
            platform = search._WINDOWS_SOURCE_ARCH[arch]
            asset = 'ripgrep-16.0.0-'+platform+'-pc-windows-msvc'
            def origin(version, architecture, member):
                data = BytesIO()
                with ZipFile(data,'w') as archive:
                    archive.writestr(asset+'/rg.exe',content)
                raw = data.getvalue()
                item = dict(size=len(raw),digest=sha256(raw).hexdigest(),path=asset+'/rg.exe',
                            format='zip',hash='sha256',providers=[dict(url=search._RIPGREP_RELEASE+'16.0.0/'+asset+'.zip')])
                descriptor = b'#!/usr/bin/env dotslash\n'+canonical_bytes(
                    dict(name='rg',platforms={'windows-'+platform:item}))
                return verify(version,architecture,member,descriptor=lambda _:descriptor,
                              download_archive=lambda _: (raw,))
            verify = search.verify_search_origin
            def inventory(*args):
                return nullcontext((('bin/codex.exe',128,sha256(version.encode()).hexdigest()),
                                    (search.MEMBER,len(content),sha256(content).hexdigest())))
            with (self.subTest(arch=arch),
                  patch('colvia.protected_tools.sys',SimpleNamespace(platform='win32')),
                  patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                  patch('colvia.platforms.windows_protected_tool_sources.installed_codex_roots',
                        side_effect=lambda *_:[(root,version)]),
                  patch('colvia.platforms.windows_protected_tool_sources.observe_installed_codex',side_effect=inventory),
                  patch('colvia.platforms.windows_codex_native_inputs.hold_package_search_path',return_value=nullcontext()),
                  patch('colvia.platforms.windows_protected_tool_sources.open_image',return_value=nullcontext()),
                  patch('colvia.platforms.windows_codex_mxc_check.probe_process_container'),
                  patch('colvia.platforms.windows_scoped_git._host_env',return_value={}),
                  patch.object(search,'verify_search_origin',side_effect=origin) as fetched):
                version, content = '0.175.0', b'approved search'
                original = supply.preview()
                self.assertEqual(original['state'],'download-required',original)
                self.assertEqual(supply.prepare(original['receipt'])['state'],'ready')
                version, content = '0.176.0', b'updated search'
                with self.assertRaisesRegex(RecordError,'rg-verification-required'):
                    supply.current_verified_codex()
                with self.assertRaisesRegex(RecordError,'preflight-changed'):
                    supply.prepare(original['receipt'])
                self.assertEqual(fetched.call_count,1)
                updated = supply.preview()
                self.assertEqual(updated['rg_verification_download_max_bytes'],search.RG_ARCHIVE_LIMIT)
                self.assertEqual(supply.prepare(updated['receipt'])['state'],'ready')
                for version in ('0.176.0','0.177.0'):
                    for pseudonym in (True,False):
                        tool=ProtectedTools(entry,'codex',pseudonym)
                        self.assertEqual(tool.current_verified_codex()['rg_sha256'],sha256(content).hexdigest())
                        self.assertEqual(tool.preview()['state'],'ready')
                self.assertEqual(fetched.call_count,2)

    def test_windows_start_only_passes_installed_selection_for_automatic_plans(self):
        from colvia import managed_scoped_git as managed
        for arch in ('arm64','x64'):
            key = ('windows',arch,'codex')
            service = Mock()
            tools = {'agent':{'path':'recorded'}}
            entry = SimpleNamespace()
            for marker in ({'agent_selection':'installed'}, {}, {'fixed_agent':True}):
                payload = dict(marker, admission={'agent':'codex'}, tools=tools)
                service.get.return_value = object(), {'plan':SimpleNamespace(payload=payload)}
                runner = Mock()
                with (self.subTest(arch=arch, marker=marker),
                      patch.object(managed,'profile_key',return_value=key),
                      patch.object(managed,'_installed_tools',return_value=True),
                      patch.object(managed,'qualified_profile',return_value=('profile',{})),
                      patch.object(managed,'_codex_runner',return_value=runner)):
                    active = managed_service(entry,None,None,None,'start','copy',None,service=service)
                    if marker.get('fixed_agent'):
                        self.assertIsNone(active.select_start_tools)
                        continue
                    active.select_start_tools(tools,previous_session=None)
                    args = {'installed_selection':True} if marker else {}
                    runner.inspect_start_tools.assert_called_once_with(tools,previous_session=None,**args)

    def test_history_dispatch_does_not_qualify_or_provision_a_new_agent(self):
        for platform in (('windows', 'x64'), ('windows', 'arm64'), ('macos', 'arm64')):
            entry = SimpleNamespace(home=SimpleNamespace(os_name=platform[0], architecture=platform[1]))
            reference = object()
            store = SimpleNamespace(readonly=True, root=lambda: SimpleNamespace(ref=reference),
                                    head=lambda key: reference if key == PREFIX + 'previous' else None)
            request = project_parser(managed=True).parse_args(['work', 'preview', 'previous'])
            recorded = Mock()
            with (self.subTest(platform=platform),
                  patch('colvia.work_start_preview.profile_key', side_effect=AssertionError('new Work')),
                  patch('colvia.managed_scoped_git.qualified_profile', side_effect=AssertionError('new tools')),
                  patch.object(ProtectedTools, 'preview', side_effect=AssertionError('new provisioning'))):
                preview = preview_work_start(entry, object(), store, object(), request)
                self.assertEqual(preview['existing'], {'protected': 'scoped-git view'})
                self.assertFalse(preview['writes_records'])
                self.assertIs(managed_service(entry, None, store, None, 'view', 'previous', None,
                                              service=recorded), recorded)
            self.assertEqual(recorded.mock_calls, [])
            self.assertIsNone(recorded.tool_inspector)
            self.assertIs(recorded.requires_pseudonym_owner_review,False)

    def test_windows_readiness_checks_os_and_git_before_the_provider(self):
        for architecture in ('x64', 'arm64'):
            entry = self.windows_entry(architecture)
            for git_kind, os_error, reason in (
                ('plain', None, 'scoped-git-worktree-required'),
                ('git', 'scoped-git-windows-build-unqualified', 'scoped-git-windows-build-unqualified'),
            ):
                with (self.subTest(architecture=architecture, git_kind=git_kind),
                      patch('colvia.git_registration.registration_readiness', return_value={}),
                      patch('colvia.connect_readiness._profile_readiness') as provider,
                      patch('colvia.platforms.windows_architecture.require_windows_protection_build',
                            side_effect=RecordError(os_error) if os_error else None)):
                    result = preview_connection_readiness(
                        entry, {'plan': {'topology': {'kind': git_kind}}}, None)
                self.assertEqual([(row['agent'], row['pseudonym']) for row in result['profiles']],
                                 [('codex', False), ('codex', True), ('claude-code', False), ('claude-code', True)])
                for row in result['profiles']:
                    expected = reason if row['supported'] else 'scoped-git-release-unqualified'
                    self.assertEqual(expected, row['reason']['code'])
                provider.assert_not_called()

    def test_public_and_installed_guide_explain_the_same_default(self):
        root = Path(__file__).resolve().parents[1]
        for language, marker in (('ko','일반 Work를 먼저'),('en','first suggests ordinary Work')):
            with self.subTest(language=language):
                public = (root/'manual'/language/'README.md').read_text(encoding='utf-8')
                installed = (root/'distribution'/'foundation-guides'/(language+'.md')).read_text(encoding='utf-8')
                expected, = (line for line in public.splitlines() if marker in line)
                self.assertIn(expected,installed.splitlines())

    def test_mac_default_and_explicit_pseudonym_preparation_are_separate(self):
        entry = SimpleNamespace(home=SimpleNamespace(os_name='macos', architecture='arm64',
                                                    files=object(), root=self.root),
                                lease=SimpleNamespace(check=lambda: None, hold=nullcontext))
        store = SimpleNamespace(readonly=True, root=lambda: SimpleNamespace(ref='unchanged'),
                                head=lambda _: None)
        request = project_parser(managed=True).parse_args(['work', 'preview', 'example'])
        with (patch('colvia.work_start_preview.profile_key', return_value=('macos', 'arm64', None)),
              patch('colvia.work_start_preview.guard')):
            workspace = SimpleNamespace(root=self.root, git=None, verify=lambda: (None,SimpleNamespace(kind='plain'),()))
            preview = preview_work_start(entry, object(), store, workspace, request)
            workspace.git = object()
            with patch('colvia.work_start_preview.present',return_value=True):
                self.assertEqual(preview,preview_work_start(entry, object(), store, workspace, request))
                workspace.verify = Mock(side_effect=PermissionError())
                blocked = preview_work_start(entry, object(), store, workspace, request)
                self.assertEqual(blocked['state'],'ordinary-unavailable')
                self.assertNotIn('ordinary_command',blocked)
        self.assertEqual((preview['state'], preview['ordinary_command'], preview['writes_records']),
                         ('ordinary-proposed', 'ordinary plan', False))
        from colvia.platforms.darwin_pptx_in_place import InPlaceSetup

        self.assertIsInstance(setup_service(entry, 'claude-code', True), InPlaceSetup)
        self.assertEqual(self.manage(entry, 'protected-tools-login', 'claude-code', '--pseudonym')['state'],
                         'uses-existing-claude-login')
        entry.lease.verified = SimpleNamespace(release='0.7.1')
        with self.assertRaisesRegex(RecordError, '^scoped-git-release-unqualified$'):
            self.manage(entry, 'protected-tools-preview', 'codex', '--pseudonym')

    def test_windows_parallel_requires_the_matching_installed_runtime(self):
        for architecture in ('x64', 'arm64'):
            entry = self.windows_entry(architecture)
            with (
                self.subTest(architecture=architecture),
                patch('colvia.group_windows_runner.require_group_architecture',
                      return_value=architecture),
                patch('colvia.platforms.windows_group_workers.native_required',
                      return_value=architecture),
                patch('colvia.managed_scoped_git.current_platform', return_value=('windows', architecture)),
                patch('colvia.platforms.windows_architecture.native_windows_architecture',
                      return_value=architecture),
                patch.object(ProtectedTools, 'find_live_claude', return_value=Path('/official/claude.exe')),
                patch.object(ProtectedTools, 'hold_installed_codex',
                             return_value=nullcontext(({'path': '/official/codex.exe'}, (1024, 'b' * 64)))),
                patch('colvia.platforms.windows_group_workers._hold_claude_identity',
                      return_value=nullcontext(({'path': '/official/claude.exe'}, object()))),
            ):
                self.assertTrue(ManagedFileCheck(entry).available())
                for first, second in (('codex', 'codex'), ('claude', 'claude'), ('claude', 'codex')):
                    assignments = route(first, {'alpha': first, 'beta': second})
                    providers = set(assignments.values())
                    with open_workers(entry, providers) as workers:
                        self.assertEqual(workers.architecture, architecture)
                        self.assertEqual(set(workers.executables), providers)
                if architecture == 'arm64':
                    inactive = self.windows_entry(architecture, arm64_group=False)
                    with self.assertRaisesRegex(RecordError, 'group-windows-arm64-unavailable'):
                        with open_workers(inactive, {'codex'}):
                            self.fail('disabled architecture dispatched a worker')
            other = 'x64' if architecture == 'arm64' else 'arm64'
            with patch('colvia.group_windows_runner.require_group_architecture', return_value=other):
                self.assertFalse(ManagedFileCheck(entry).available())
