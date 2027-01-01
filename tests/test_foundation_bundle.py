import hashlib,importlib.util,json,os,subprocess,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from colvia.guide_topics import GUIDE_FILES, TOPIC_NAMES
from colvia.codec import RecordError,decode_canonical
from colvia.updates.bootstrap import inspect_bundle
from colvia.updates.package import stage_archive
from colvia.updates.slots import RuntimeSlots

spec=importlib.util.spec_from_file_location('foundation_bundle',Path(__file__).parents[1]/'distribution/foundation_bundle.py')
bundle=importlib.util.module_from_spec(spec);spec.loader.exec_module(bundle)

class BundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='bundle-');self.root=Path(self.tmp.name)
        self.runtime=self.root/'runtime';self.runtime.mkdir();(self.runtime/'python').write_bytes(b'fixture not interpreter');(self.runtime/'python').chmod(0o700)
        self.verifier=self.root/'verifier';self.verifier.mkdir();(self.verifier/'fixture_dependency.py').write_text('# fixture only\n')
        self.native=self.root/'native';self.native.write_bytes(b'fixture not executable format');self.native.chmod(0o700)
        self.anchor=self.root/'anchor';self.anchor.write_bytes(b'fixed fixture root; never verify as signed')
        self.guide=self.root/'guide';self.guide.write_text('# Start\n');self.notice=self.root/'notice';self.notice.write_text('Synthetic fixture notice\n')
        self.kw=dict(source=Path(__file__).parents[1],runtime=self.runtime,verifier=self.verifier,native_entry=self.native,anchor=self.anchor,
            configuration=dict(channel='preview',metadata_url='https://example.invalid/metadata/',target_url='https://example.invalid/targets/',target='release.zip'),
            guides={'manual/en/README.md':self.guide,'manual/ko/README.md':self.guide},licenses={'LICENSE':self.notice,'THIRD_PARTY_NOTICES.md':self.notice},
            output=self.root/'bundle.zip',release='synthetic',sequence=1,os_name='macos',architecture='arm64',python_entry='python',python_version='3.14.7',sqlite_version='3.54.0')
        from colvia import release_protected_tools as supply
        node = self.root/'synthetic-node'
        node.write_bytes(b'Synthetic Mac checker fixture')
        node.chmod(0o755)
        license_file = self.root/'synthetic-node-license'
        license_file.write_bytes(b'Synthetic Mac checker license')
        license_file.chmod(0o644)
        self.enterContext(patch.multiple(supply,
            MAC_PPTX_INSTALLED_NODE=hashlib.sha256(node.read_bytes()).hexdigest(),
            MAC_PPTX_NODE_BYTES=node.stat().st_size,
            MAC_PPTX_NODE_LICENSE_SHA256=hashlib.sha256(license_file.read_bytes()).hexdigest()))
        original_assemble = bundle.assemble

        def assemble_fixture(**kwargs):
            if kwargs['os_name'] == 'macos':
                kwargs.setdefault('macos_protected_node', node)
                kwargs.setdefault('macos_protected_node_license', license_file)
            return original_assemble(**kwargs)

        self.enterContext(patch.object(bundle, 'assemble', assemble_fixture))

    def test_new_release_must_have_a_recorded_review_policy(self):
        with self.assertRaisesRegex(RecordError, 'scoped-git-recorded-review-unproven'):
            bundle.assemble(**dict(self.kw, release='0.7.999'))
        self.assertFalse(self.kw['output'].exists())

    def test_windows_release_cannot_silently_drop_copy_support(self):
        from colvia import release_protected_tools as supply

        for arch in ('x64', 'arm64'):
            args = dict(self.kw, os_name='windows', architecture=arch, release='0.7.1',
                        native_entry=self.windows_launcher(arch), windows_notice_entry=self.windows_receiver(arch))
            for field, empty in (('WINDOWS_COPY_RELEASES', ()), ('WINDOWS_CLAUDE_COPY_EVIDENCE', {})):
                args['output'] = self.root / f'{arch}-{field}.zip'
                with self.subTest(arch=arch, missing=field), patch.object(supply, field, empty):
                    with self.assertRaisesRegex(RecordError, 'scoped-git-release-unqualified'):
                        bundle.assemble(**args)
                    self.assertFalse(args['output'].exists())

    def test_071_ships_matching_guides_copy_tools_and_platform_highlights(self):
        from colvia.updates.completion import HIGHLIGHTS_PATH, package_highlights

        source = self.kw['source']
        guides = bundle.guide_sources(source)
        paths = dict(guides)
        for language in ('ko','en'):
            base = f'manual/{language}/'
            self.assertEqual(guides[base + 'support.md'], source/base/'support.md')
            self.assertIn('](support.md)', guides[base + 'README.md'].read_text(encoding='utf-8'))
        for filename in GUIDE_FILES.values():
            paths['adapters/colvia-work/'+filename] = source/'adapters/foundation-work'/filename
        for name in ('connect_readiness.py', 'credentials.py', 'presentation.py', 'failure_guidance.py',
                     'support_diagnostics.py', 'support_report.py', 'manager_entry.py',
                     'knowledge_match.py', 'knowledge_continue.py', 'work.py', 'cli.py',
                     'pseudonym_review_restore.py', 'pseudonym_review_window.py',
                     'pseudonym_chat.py', 'pseudonym_chat_store.py', 'pseudonym_chat_window.py',
                     'pseudonym_prose.py', 'pseudonym_table.py', 'pseudonym_rules.py',
                     'pseudonym_copy_editor.py', 'pseudonym_name_lookup.py', 'pseudonym_export.py', 'pseudonym_reply.py',
                     'pseudonym_detection.py', 'pseudonym_document.py', 'pseudonym_approved_copy.py',
                     'platforms/windows_copy_review.py', 'platforms/darwin_copy_review.py',
                     '_copydesk/engine/copy_docx_structure.py', 'knowledge_protection.py',
                     'knowledge_decisions.py', 'knowledge_continue_view.py', 'knowledge_portal.py',
                     'platforms/claude_copy_tools.py',
                     'platforms/pptx_pseudonym_driver.py', '_copydesk/review_masks.py', 'recorded_review.py',
                     'managed_scoped_git.py', 'release_protected_tools.py', 'protected_tools.py',
                     'platforms/windows_claude_copy.py', 'platforms/windows_claude_copy_mxc.py',
                     'platforms/windows_claude_copy_mxc_policy.py', 'platforms/windows_claude_copy_mxc_wire.py',
                     'platforms/windows_claude_copy_sdk.py', 'platforms/darwin_claude_pptx.py'):
            paths['lib/colvia/'+name] = source/'src/colvia'/name
        for system, arch in (('macos','arm64'), ('windows','arm64'), ('windows','x64')):
            with self.subTest(system=system, arch=arch):
                args = dict(self.kw, release='0.7.1', os_name=system, architecture=arch, guides=guides,
                            output=self.root/f'{system}-{arch}.zip')
                if system == 'windows':
                    args.update(native_entry=self.windows_launcher(arch),
                                windows_notice_entry=self.windows_receiver(arch))
                bundle.assemble(**args)
                with zipfile.ZipFile(args['output']) as archive:
                    manifest = decode_canonical(archive.read('manifest.json'))
                    members = {row['path']:row for row in manifest['inventory']}
                    self.assertEqual(decode_canonical(archive.read(HIGHLIGHTS_PATH)),
                                     package_highlights('0.7.1', system, arch))
                    for destination, original in paths.items():
                        if system == 'windows' and destination == 'lib/colvia/platforms/darwin_claude_pptx.py':
                            self.assertNotIn(destination, members)
                            self.assertNotIn(destination, archive.namelist())
                            continue
                        raw = archive.read(destination)
                        self.assertEqual(hashlib.sha256(raw).hexdigest(), members[destination]['sha256'], destination)
                        self.assertEqual(raw, original.read_bytes(), destination)

    def test_macos_bundle_rejects_missing_node_and_wrong_modes(self):
        for kwargs, error in (
            (dict(macos_protected_node=None), 'bundle-macos-node-required'),
            (dict(macos_protected_node_license=None), 'bundle-macos-node-license-required'),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(RecordError, error):
                bundle.assemble(**self.kw, **kwargs)
            self.assertFalse(self.kw['output'].exists())
        node = self.root/'synthetic-node'
        node.chmod(0o644)
        with self.assertRaisesRegex(RecordError, 'bundle-macos-node-identity'):
            bundle.assemble(**self.kw)
        node.chmod(0o755)
        (self.root/'synthetic-node-license').chmod(0o755)
        with self.assertRaisesRegex(RecordError, 'bundle-macos-node-license-identity'):
            bundle.assemble(**self.kw)

    def tearDown(self):self.tmp.cleanup()
    def windows_receiver(self, architecture, *, subsystem=2, resource=False):
        import struct
        header = bytearray(320)
        header[:2] = b'MZ'
        struct.pack_into('<I', header, 60, 96)
        header[96:100] = b'PE\x00\x00'
        for offset,value in ((100,{'arm64':0xaa64, 'x64':0x8664}[architecture]), (116,112), (120,0x20b), (188,subsystem)):
            struct.pack_into('<H',header,offset,value)
        struct.pack_into('<H', header, 102, 1)
        header[232:237] = b'.rsrc' if resource else b'.text'
        struct.pack_into('<I', header, 248, 16)
        gui = self.root/('launcher.exe' if resource else 'receiver.exe')
        gui.write_bytes(header)
        gui.chmod(0o700)
        return gui

    def windows_launcher(self, architecture):
        return self.windows_receiver(architecture, subsystem=3, resource=True)

    def test_windows_bundle_rejects_unbranded_console_entry(self):
        launcher = self.windows_receiver('x64', subsystem=3)
        native = self.root/'unbranded.exe'
        launcher.rename(native)
        config = dict(self.kw, os_name='windows', architecture='x64', native_entry=native,
                      windows_notice_entry=self.windows_receiver('x64'))
        with self.assertRaisesRegex(RecordError,'bundle-launcher-icons-required'):
            bundle.assemble(**config)
        self.assertFalse(config['output'].exists())

    def test_windows_bundle_refuses_missing_receiver_before_writing_zip(self):
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                self.kw.update(os_name='windows',architecture=architecture)
                with self.assertRaisesRegex(RecordError,'bundle-windows-notice-entry-required'):
                    bundle.assemble(**self.kw)
                self.assertFalse(self.kw['output'].exists())

    def test_windows_bundle_pins_manifest_root_and_nested_directories(self):
        from pathlib import PurePosixPath
        from colvia.updates.windows_payload import PINNED_INVENTORY_LIMIT

        self.assertEqual(PINNED_INVENTORY_LIMIT, 2048)
        config = dict(self.kw, os_name='windows', architecture='x64',
                      native_entry=self.windows_launcher('x64'), windows_notice_entry=self.windows_receiver('x64'))
        bundle.assemble(**config)
        with zipfile.ZipFile(config['output']) as archive:
            names = archive.namelist()
        base_count = len(names) + len({parent for name in names for parent in PurePosixPath(name).parents})
        extra = self.verifier / 'extra'
        extra.mkdir()
        for i in range(PINNED_INVENTORY_LIMIT - base_count - 1):
            (extra / f'{i}.txt').touch()
        config['output'] = self.root / 'at-budget.zip'
        bundle.assemble(**config)

        nested = extra / 'new-directory'
        nested.mkdir()
        (nested / 'overflow.txt').touch()
        for architecture in ('arm64', 'x64'):
            with self.subTest(architecture=architecture):
                config.update(architecture=architecture, native_entry=self.windows_launcher(architecture),
                              windows_notice_entry=self.windows_receiver(architecture),
                              output=self.root / f'over-budget-{architecture}.zip')
                with self.assertRaisesRegex(RecordError, 'bundle-windows-pinned-inventory-limit'):
                    bundle.assemble(**config)
                self.assertFalse(config['output'].exists())

    def test_windows_bundle_rejects_console_or_wrong_architecture_receiver(self):
        self.kw.update(os_name='windows',windows_notice_entry=self.windows_receiver('arm64',subsystem=3))
        with self.assertRaisesRegex(RecordError,'bundle-notice-gui-required'):
            bundle.assemble(**self.kw)
        self.kw.update(architecture='x64',windows_notice_entry=self.windows_receiver('arm64'))
        with self.assertRaisesRegex(RecordError,'bundle-notice-architecture'):
            bundle.assemble(**self.kw)

    def test_protected_node_has_exact_architecture_manifest_and_notice(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from colvia import release_protected_tools as supply

        notice = self.root/'node-LICENSE.txt'
        notice.write_bytes(b'Fixture notice')
        digest = lambda body: hashlib.sha256(body).hexdigest()
        licenses = dict(self.kw['licenses'])
        licenses[supply.BUNDLED_NODE_LICENSE] = notice
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                node = self.root/('node-'+architecture+'.exe')
                raw = self.windows_receiver(architecture,subsystem=3).read_bytes()
                node.write_bytes(raw)
                config = dict(self.kw,os_name='windows',architecture=architecture,
                              native_entry=self.windows_launcher(architecture), windows_notice_entry=self.windows_receiver(architecture),
                              windows_protected_node=node,licenses=licenses,
                              output=self.root/('node-'+architecture+'.zip'))
                with (patch.object(supply,'windows_node_image',
                                   return_value=SimpleNamespace(sha256=digest(raw),bytes=len(raw))),
                      patch.object(supply,'windows_node_license_sha256',return_value=digest(notice.read_bytes()))):
                    bundle.assemble(**config)
                    with zipfile.ZipFile(config['output']) as release:
                        members = {row['path']:row for row in json.loads(release.read('manifest.json'))['inventory']}
                        self.assertEqual((digest(raw),len(raw),'100755'),
                                         tuple(members[supply.BUNDLED_NODE_PATH][k] for k in ('sha256','size','mode')))
                        self.assertEqual(release.read(supply.BUNDLED_NODE_PATH),raw)
                        self.assertEqual(release.read(supply.BUNDLED_NODE_LICENSE),notice.read_bytes())
                        self.assertIn(supply.BUNDLED_NODE_LICENSE.encode(),release.read('THIRD_PARTY_NOTICES.md'))
                    bad_architecture = 'x64' if architecture=='arm64' else 'arm64'
                    wrong = self.root/'wrong-node.exe'
                    wrong.write_bytes(self.windows_receiver(bad_architecture,subsystem=3).read_bytes())
                    config['windows_notice_entry'] = self.windows_receiver(architecture)
                    config['output'] = self.root/('wrong-node-'+architecture+'.zip')
                    with self.assertRaisesRegex(RecordError,'bundle-protected-node-architecture'):
                        bundle.assemble(**dict(config,windows_protected_node=wrong))
                    with self.assertRaisesRegex(RecordError,'bundle-protected-node-license-required'):
                        bundle.assemble(**dict(config,licenses=self.kw['licenses']))
                    self.assertFalse(config['output'].exists())

    def test_packaged_wrappers_resolve_bundled_code_in_isolated_python(self):
        result=bundle.assemble(**self.kw);self.assertFalse(result['runtime_execution_verified'])
        with zipfile.ZipFile(self.kw['output']) as z:
            self.assertEqual((self.kw['source']/'adapters/foundation-work/SKILL.md').read_bytes(),
                             z.read('adapters/colvia-work/SKILL.md'))
            for name in ('product.py','manager.py'):self.assertIn(b"parent/'lib'",z.read(name))
        target=dict(length=result['length'],sha256=result['sha256'],custom={'colvia':dict(version=1,channel='preview',os='macos',architecture='arm64',release='synthetic',sequence=1,manifest_sha256=result['manifest_sha256'])})
        slots=RuntimeSlots.create(self.root/'slots',os_name='macos',architecture='arm64')
        staged=stage_archive(self.kw['output'],root=slots.root,slot='candidate',target=target,channel='preview',os_name='macos',architecture='arm64')
        self.assertEqual((self.kw['source']/'adapters/foundation-work/SKILL.md').read_bytes(),
                         (Path(staged.product).parent/'adapters/colvia-work/SKILL.md').read_bytes())
        # Host Python only checks packaged import/help. It is deliberately not
        # run as the fake pinned Python and cannot open a managed authority.
        env=dict(os.environ,PYTHONPATH='/invalid',PYTHONHOME='/invalid')
        p=subprocess.run([sys.executable,'-I','-B',staged.manager,'--help'],env=env,capture_output=True,text=True,timeout=10)
        self.assertEqual(0,p.returncode,p.stderr);self.assertIn('connect-preview',p.stdout)
    def stage_checked(self,result,slots=None):
        target=dict(length=result['length'],sha256=result['sha256'],custom={'colvia':dict(version=1,channel='preview',os=self.kw['os_name'],architecture=self.kw['architecture'],release='synthetic',sequence=1,manifest_sha256=result['manifest_sha256'])})
        if slots is None:
            slots=RuntimeSlots.create(self.root/('slots-'+self.kw['architecture']),os_name=self.kw['os_name'],architecture=self.kw['architecture'])
        return stage_archive(self.kw['output'],root=slots.root,slot='candidate',target=target,channel='preview',os_name=self.kw['os_name'],architecture=self.kw['architecture'])
    def test_windows_generated_manifest_passes_slot_validation(self):
        for architecture in ('arm64','x64'):
            self.kw.update(os_name='windows',architecture=architecture,output=self.root/(architecture+'.zip'))
            gui = self.windows_receiver(architecture)
            native = self.windows_launcher(architecture)
            self.kw['native_entry'] = native
            result=bundle.assemble(**self.kw,windows_notice_entry=gui)
            with zipfile.ZipFile(self.kw['output']) as archive:
                self.assertEqual(gui.read_bytes(),archive.read('native/colvia-notice.exe'))
                self.assertEqual(native.read_bytes(),archive.read('native/colvia.exe'))
            staged=self.stage_checked(result)
            for filename in GUIDE_FILES.values():
                self.assertEqual((self.kw['source']/'adapters/foundation-work'/filename).read_bytes(),
                                 (Path(staged.product).parent/'adapters/colvia-work'/filename).read_bytes())
    def test_pptx_provider_and_notices_ship_together_on_supported_platforms(self):
        source = self.kw['source']
        members, _ = bundle.pptx_release_members(source, 'windows', 'arm64')
        if not members:
            self.skipTest('PPTX release inputs are absent from this source tree')
        options = {'arm64':('windows', 'arm64'), 'x64':('windows', 'x64'), 'mac':('macos', 'arm64')}
        for label, (system, architecture) in options.items():
            with self.subTest(platform=label):
                config = dict(self.kw, os_name=system, architecture=architecture,
                              output=self.root/(label+'-pptx.zip'))
                if system == 'windows':
                    config['windows_notice_entry'] = self.windows_receiver(architecture)
                    config['native_entry'] = self.windows_launcher(architecture)
                bundle.assemble(**config)
                with zipfile.ZipFile(config['output']) as archive:
                    present = set(archive.namelist())
                    notice = archive.read('THIRD_PARTY_NOTICES.md')
                    providers = bundle._PPTX_WINDOWS if system == 'windows' else bundle._PPTX_MAC
                    denied = bundle._PPTX_MAC if system == 'windows' else bundle._PPTX_WINDOWS
                    self.assertTrue({'lib/colvia/'+name for name in (*bundle._PPTX_COMMON, *providers)} <= present)
                    self.assertFalse({'lib/colvia/'+name for name in denied} & present)
                    self.assertTrue({'lib/colvia/_copydesk/'+name for name in bundle._PPTX_SOURCE} <= present)
                    self.assertIn(b'licenses/copydesk/THIRD-PARTY.md', notice)
                    for name, digest in bundle._PPTX_NOTICES.items():
                        source_path = source/'distribution/third-party/copydesk'/name
                        shipped = archive.read(bundle._PPTX_NOTICE_PREFIX+name)
                        self.assertEqual(source_path.read_bytes(), shipped)
                        self.assertEqual(digest, hashlib.sha256(shipped).hexdigest())

    def test_windows_arm64_pptx_module_without_notices_is_rejected(self):
        origin = self.root/'incomplete'
        vendor = origin/'src/colvia'/bundle._PPTX_VENDOR
        vendor.mkdir(parents=True)
        for name in bundle._PPTX_SOURCE:
            member = vendor/name
            member.parent.mkdir(parents=True, exist_ok=True)
            member.touch()
        for name in (*bundle._PPTX_COMMON, *bundle._PPTX_WINDOWS):
            member = origin/'src/colvia'/name
            member.parent.mkdir(parents=True, exist_ok=True)
            member.touch()
        with self.assertRaisesRegex(RecordError,'bundle-pptx-notice-missing'):
            bundle.pptx_release_members(origin, 'windows', 'arm64')

    def test_pdf_wheels_require_supported_platform_and_approved_archive_bytes(self):
        from distribution.foundation_pdf import _COMMON, pdf_dependency_members

        with self.assertRaisesRegex(RecordError,'bundle-pdf-platform'):
            pdf_dependency_members(self.root,'macos','x64')
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                wheel_root = self.root/architecture
                wheel_root.mkdir()
                with self.assertRaisesRegex(RecordError,'bundle-pdf-wheel-missing'):
                    pdf_dependency_members(wheel_root,'windows',architecture)
                filename, _ = _COMMON[0]
                (wheel_root/filename).write_bytes(b'synthetic damaged wheel')
                with self.assertRaisesRegex(RecordError,'bundle-pdf-wheel-identity'):
                    pdf_dependency_members(wheel_root,'windows',architecture)

    def test_receiver_inventory_is_packaged_without_registration(self):
        from colvia.updates.notice_app import PARTS,PREFIX
        app=self.root/'ColviaWork.app';app.mkdir()
        for part in PARTS:
            path=app/part;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'inert receiver fixture')
            if part.endswith('/ColviaWork'):path.chmod(0o700)
        result=bundle.assemble(**self.kw,notice_app=app)
        with zipfile.ZipFile(self.kw['output']) as z:
            self.assertTrue({PREFIX+p for p in PARTS}<=set(z.namelist()))
            self.assertFalse(any('/ColviaWork.app/' in name for name in z.namelist()))
            self.assertIn('native-notices',decode_canonical(z.read('manifest.json'))['features'])
        self.stage_checked(result)
        self.assertFalse(result['runtime_execution_verified'])

    def test_verified_guide_from_staged_bundle(self):
        import contextlib, io, json
        from unittest.mock import patch
        from colvia.cli import main
        from colvia.managed_entry import ManagedEntry
        from colvia.management import ManagerHome

        result = bundle.assemble(**self.kw)
        home = ManagerHome.create(self.root/'home', os_name='macos', architecture='arm64')
        slot = self.stage_checked(result, home.slots)
        pointer = dict(slot=slot.slot, manifest_sha256=result['manifest_sha256'])
        home.slots.initialize(pointer)
        with patch('colvia.managed_entry.process_runtime', return_value=(slot.python, '3.14.7', '3.54.0')), \
             patch('colvia.managed_entry.current_platform', return_value=('macos', 'arm64')):
            entry = ManagedEntry(home.root, pointer=pointer)
        with patch.object(entry, 'workspace', side_effect=AssertionError('guide opened records')):
            for topic, filename in GUIDE_FILES.items():
                args = ['guide'] + ([topic] if topic else [])
                expected = (self.kw['source']/'adapters/foundation-work'/filename).read_bytes().decode('utf-8')
                for structured in (False, True):
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        self.assertEqual(0, main((['--json'] if structured else []) + args, entry=entry))
                    if structured:
                        self.assertEqual({'guide': expected}, json.loads(output.getvalue()))
                    else:
                        self.assertEqual(expected + '\n', output.getvalue())
            self.assertIn('read `guide management` before submitting', entry.guide('work'))
            work_guide = entry.guide('work')
            for phrase in ('first_project_priority', 'Wait to run `priority-set`',
                           'even after clearing all priorities', 'A `revision` row',
                           'among the records checked', 'A high rank grants no permission to start'):
                self.assertIn(phrase, work_guide)
            short = entry.guide()
            # Check the actual installed guides, including the ordinary one-line path.
            for topic, phrases in (
                (None, ('even for one line', 'accepted results from pending edits', '깃에 반영',
                        'explicit human acceptance', 'permitted states and IDs', 'separate authority')),
                ('management', ('outside the Colvia markers', 'AGENTS.md', 'CLAUDE.md')),
                ('plan', ('how the result will be checked', 'when the project files will change')),
                ('revision', ('checks rerun from earlier results',)),
                ('work', ('ordinary or protected submission', 'exact revision', 'material gaps',
                          'was not compared', 'partial or unknown outcomes',
                          'accept it or request changes', 'only allowed masking'))):
                with self.subTest(topic=topic):
                    guide = short if topic is None else work_guide if topic == "work" else entry.guide(topic)
                    for phrase in phrases:
                        self.assertIn(phrase, guide)
            for wording in ('커밋하자', '커밋해 줘', 'commit this', 'guide git',
                            'git-integration prepare', 'Never fall back to `git commit`'):
                self.assertIn(wording, short)
            git = entry.guide('git')
            for phrase in ('project status --accepted', 'unchecked_assets', 'diff_sha256',
                           'Never substitute `git commit`', 'resubmit', 'correct only the message'):
                self.assertIn(phrase, git)
            self.assertLess(git.index('git-integration prepare'), git.index('new explicit approval'))
            self.assertLess(git.index('new explicit approval'), git.index('git-integration apply'))
            self.assertIn('initial baseline', git)
            self.assertIn('A partial or failed lookup cannot establish that no Work exists.', short)
            self.assertIn('`--pseudonym` and the chosen agent before the picker', short)
            plan = entry.guide('plan')
            for phrase in ('pseudonym review','pseudonym recent','pseudonym reopen COPY_ID','Never paste or transmit',
                           'no Work isolation','does not authorize Work'):
                self.assertIn(phrase, plan)
            check = plan.index('work preview WORK --kind protected --agent-kind AGENT --pseudonym --target PATH')
            gate = plan.index('Only `state` = `pseudonym-owner-selection-required`')
            self.assertLess(check, gate)
            self.assertLess(gate, plan.index('scoped-git request-copy WORK'))
            self.assertLess(gate, plan.index('scoped-git request-copy NEW_WORK'))
            self.assertIn('Stop for Mac Codex or an unsupported Windows configuration', plan)
            self.assertIn('without reopening the picker', plan)
            self.assertLessEqual(len(short.encode()), 5000)
            self.assertLessEqual(len(short.splitlines()), 75)
            for topic in TOPIC_NAMES:
                self.assertIn('guide ' + topic, short)
            document = Path(slot.product).parent/'adapters/colvia-work/work.md'
            raw = document.read_bytes()
            document.write_bytes(b'X' + raw[1:])
            with self.assertRaisesRegex(RecordError, 'managed-guide-changed'):
                entry.guide('work')
            document.unlink()
            with self.assertRaisesRegex(RecordError, 'managed-guide-unavailable'):
                entry.guide('work')

    def test_local_removal_contains_only_its_platform_wrapper(self):
        from colvia.guide_topics import LOCAL_REMOVAL_SCRIPTS

        for platform, architecture in (('macos', 'arm64'), ('windows', 'arm64'), ('windows', 'x64')):
            with self.subTest(platform=platform, architecture=architecture):
                config = dict(self.kw, os_name=platform, architecture=architecture,
                              output=self.root/f'{platform}-{architecture}-removal.zip')
                if platform == 'windows':
                    config.update(native_entry=self.windows_launcher(architecture),
                                  windows_notice_entry=self.windows_receiver(architecture))
                bundle.assemble(**config)
                expected = LOCAL_REMOVAL_SCRIPTS[platform]
                with zipfile.ZipFile(config['output']) as archive:
                    names = {name for name in archive.namelist()
                             if name.startswith('adapters/colvia-work/local-removal.')}
                    member = 'adapters/colvia-work/' + expected
                    self.assertEqual({member}, names)
                    contents = archive.read(member)
                    if platform == 'macos':
                        original = config['source']/'distribution/macos-local-removal.pl'
                        self.assertEqual(original.read_bytes(), contents)
                    else:
                        self.assertEqual(bundle.windows_removal_guide(architecture), contents)
                        self.assertIn(f"-Architecture '{architecture}'".encode(), contents)

    def test_installed_local_removal_wrapper_is_returned_from_verified_bytes(self):
        import contextlib
        import io
        from unittest.mock import patch

        from colvia.cli import main
        from colvia.management import ManagerHome
        from colvia.managed_entry import ManagedEntry

        result = bundle.assemble(**self.kw)
        home = ManagerHome.create(self.root/'home', os_name='macos', architecture='arm64')
        slot = self.stage_checked(result, home.slots)
        pointer = dict(slot=slot.slot, manifest_sha256=result['manifest_sha256'])
        home.slots.initialize(pointer)
        with patch('colvia.managed_entry.process_runtime', return_value=(slot.python, '3.14.7', '3.54.0')), \
             patch('colvia.managed_entry.current_platform', return_value=('macos', 'arm64')):
            entry = ManagedEntry(home.root, pointer=pointer)
        original = self.kw['source']/'distribution/macos-local-removal.pl'
        output = io.StringIO()
        with patch.object(entry, 'workspace', side_effect=AssertionError('wrapper opened project records')), \
             contextlib.redirect_stdout(output):
            self.assertEqual(0, main(['--json', 'guide', 'local-removal'], entry=entry))
        self.assertEqual({'guide': original.read_text()}, json.loads(output.getvalue()))
        installed = Path(slot.product).parent/'adapters/colvia-work/local-removal.pl'
        expected = installed.read_bytes()
        installed.write_bytes(bytes([expected[0] ^ 1]) + expected[1:])
        with self.assertRaisesRegex(RecordError, 'managed-guide-changed'):
            entry.guide('local-removal')

    def test_foundation_guides_resolve_inside_the_prepared_archive(self):
        import posixpath,re
        from urllib.parse import unquote,urlsplit
        allowed_install_links = {
            'https://colvia.github.io/downloads/',
            'https://colvia.github.io/downloads/#en',
            'https://colvia.github.io/downloads/#ko',
            'https://colvia.github.io/downloads/preview/macos-arm64/install.sh',
            'https://colvia.github.io/downloads/preview/windows-x64/install.ps1',
            'https://colvia.github.io/downloads/preview/windows-arm64/install.ps1',
            'https://code.claude.com/docs/en/setup#install-a-specific-version',
            'https://learn.chatgpt.com/docs/codex/cli',
            'https://support.apple.com/en-us/guide/mac-help/mh40583/mac',
            'https://support.apple.com/ko-kr/guide/mac-help/mh40583/mac',
            'https://github.com/kyungseo/colvia/issues',
            'https://github.com/kyungseo/colvia/issues/new/choose',
            'https://github.com/kyungseo/colvia/security/advisories/new',
        }
        self.kw['guides']=bundle.guide_sources(self.kw['source'])
        guides={**self.kw['guides'],
                **{'adapters/colvia-work/'+name:self.kw['source']/'adapters/foundation-work'/name
                   for name in GUIDE_FILES.values()}}
        result=bundle.assemble(**self.kw)
        with zipfile.ZipFile(self.kw['output']) as archive:
            names=set(archive.namelist())
            inventory={entry['path']:entry for entry in decode_canonical(archive.read('manifest.json'))['inventory']}
            for name,source in guides.items():
                raw=archive.read(name)
                self.assertEqual(source.read_bytes(),raw,name)
                self.assertEqual(hashlib.sha256(raw).hexdigest(),inventory[name]['sha256'],name)
                if not name.endswith('.md'):
                    continue
                unexpected_controls = {byte for byte in raw if (byte < 32 and byte not in (9, 10, 13)) or byte == 127}
                self.assertFalse(unexpected_controls, (name, unexpected_controls))
                # Only inspect prose links, not examples inside fenced blocks.
                body=re.sub(r'^```[^\n]*\n.*?^```[^\n]*$', '', raw.decode('utf-8'), flags=re.M|re.S)
                self.assertNotIn('docs/README.md',raw.decode('utf-8'))
                references = re.findall(
                    r'!?\[[^\]]*\]\(([^)]+)\)|href="([^"]+)"|<img\b[^>]*\bsrc="([^"]+)"', body
                )
                for link in references:
                    link=next(value for value in link if value)
                    url=urlsplit(link)
                    if url.scheme or url.netloc:
                        self.assertIn(link, allowed_install_links, (name, link))
                        continue
                    self.assertFalse(url.path.startswith('/'), (name, link))
                    target=posixpath.normpath(posixpath.join(posixpath.dirname(name),unquote(url.path))) if url.path else name
                    with self.subTest(guide=name, reference=link):
                        self.assertIn(target, names)
                        self.assertIn(target, inventory)
                    if url.fragment and target in names:
                        target_body=archive.read(target).decode('utf-8')
                        target_body=re.sub(r'^```[^\n]*\n.*?^```[^\n]*$', '', target_body, flags=re.M|re.S)
                        explicit=set(re.findall(r'<a\s+(?:id|name)="([^"]+)"',target_body))
                        # Linked headings here use unique plain English or Korean text.
                        headings=re.findall(r'^#{1,6}\s+([^\n]+)$',target_body,re.M)
                        slugs={re.sub(r'[^\w -]','',heading.strip().lower()).replace(' ','-') for heading in headings}
                        self.assertIn(unquote(url.fragment),explicit|slugs,(name,link))
            entry=archive.read('README.md').decode('utf-8')
            self.assertIn('(manual/en/README.md)',entry)
            self.assertIn('(manual/ko/README.md)',entry)
        self.assertFalse(result['runtime_execution_verified'])

    def test_document_assets_match_lib_members_and_do_not_enable_dispatch(self):
        from distribution.document_worker import build,MEMBERS
        from colvia.execution.assets import inspect_assets
        from colvia.storage.files import PosixFiles
        result=bundle.assemble(**self.kw,document_assets=True)
        staged=self.stage_checked(result);slot=Path(staged.python).parent.parent
        with zipfile.ZipFile(self.kw['output']) as z:
            manifest=decode_canonical(z.read('manifest.json'));inventory={e['path']:e for e in manifest['inventory']}
            worker=self.root/'worker.pyz';build(self.kw['source']/'src',worker)
            self.assertEqual(worker.read_bytes(),z.read('execution/document-worker.pyz'))
            with zipfile.ZipFile(worker) as w:
                for name in MEMBERS:self.assertEqual(hashlib.sha256(w.read(name)).hexdigest(),inventory['lib/'+name]['sha256'])
            self.assertIn(b'execution/marked-LICENSE.md',z.read('THIRD_PARTY_NOTICES.md'))
            self.assertEqual('100644',inventory['execution/marked.umd.js']['mode'])
            status=inspect_assets(slot,manifest,PosixFiles(),platform=('macos','arm64'))
            self.assertFalse(status['dispatch_available']);self.assertEqual('prepared-dispatch-unavailable',status['state'])
        self.kw['output']=self.root/'without-assets.zip';bundle.assemble(**self.kw)
        with zipfile.ZipFile(self.kw['output']) as z:
            base=decode_canonical(z.read('manifest.json'))
            self.assertEqual(set(base),set(manifest))
            for key in ('features','read_capabilities','write_capabilities'):self.assertEqual(base[key],manifest[key])
            self.assertFalse(any(n.startswith('execution/') for n in z.namelist()))

    def test_reserved_namespace_cannot_be_injected_and_windows_refuses_assets(self):
        for name in ('execution/assets.json','Execution/assets.json','execution'):
            self.kw['guides'][name]=self.guide
            with self.assertRaisesRegex(RecordError,'bundle-execution-namespace'):bundle.assemble(**self.kw)
            del self.kw['guides'][name];self.assertFalse(self.kw['output'].exists())
        self.kw['licenses']['execution/worker.pyz']=self.notice
        with self.assertRaisesRegex(RecordError,'bundle-execution-namespace'):bundle.assemble(**self.kw)
        del self.kw['licenses']['execution/worker.pyz']
        for architecture in ('arm64','x64'):
            self.kw.update(os_name='windows',architecture=architecture)
            with self.assertRaisesRegex(RecordError,'bundle-document-platform'):bundle.assemble(**self.kw,document_assets=True)
        self.assertFalse(self.kw['output'].exists())

    def test_worker_static_dependencies_must_be_in_archive(self):
        from distribution.document_worker import archive_bytes,MEMBERS,source_bytes
        files={name:source_bytes(self.kw['source']/'src'/name) for name in MEMBERS}
        files['colvia/platforms/darwin_document_worker.py']+=b'\nfrom colvia.unbundled import unsafe\n'
        with self.assertRaisesRegex(ValueError,'dependency missing'):archive_bytes(files)

    def test_package_alias_dependencies_and_relative_import_errors(self):
        from distribution.document_worker import archive_bytes,MEMBERS,source_bytes
        original={name:source_bytes(self.kw['source']/'src'/name) for name in MEMBERS}
        member='colvia/platforms/darwin_document_worker.py'
        for line in (b'from colvia import missing',b'from colvia.platforms import missing',b'from ....missing import x'):
            files=dict(original);files[member]+=b'\n'+line+b'\n'
            with self.subTest(line=line),self.assertRaisesRegex(ValueError,'dependency missing'):archive_bytes(files)
        files=dict(original);files['colvia/platforms/__init__.py']+=b'\nconstant = 1\n'
        files[member]+=b'\nfrom . import constant\nfrom colvia import codec\n'
        self.assertTrue(archive_bytes(files))

    def test_symlink_runtime_is_refused_before_output(self):
        (self.runtime/'alias').symlink_to('python')
        with self.assertRaisesRegex(RecordError,'input-symlink'):bundle.assemble(**self.kw)
        self.assertFalse(self.kw['output'].exists())
    def test_verifier_cannot_replace_core_module(self):
        (self.verifier/'colvia').mkdir();(self.verifier/'colvia/codec.py').write_text('untrusted')
        with self.assertRaisesRegex(RecordError,'path-collision'):bundle.assemble(**self.kw)
    def test_required_guides_and_notices_cannot_be_omitted(self):
        self.kw['guides']={}
        with self.assertRaisesRegex(RecordError,'guides-required'):bundle.assemble(**self.kw)
    def test_output_is_reproducible_for_identical_inputs(self):
        first=bundle.assemble(**self.kw);self.kw['output']=self.root/'second.zip';second=bundle.assemble(**self.kw)
        self.assertEqual(first,second)

    def test_mac_candidate_patch_passes_builder_and_slot_together(self):
        self.kw.update(python_version='3.14.10',sqlite_version='3.53.1')
        result=bundle.assemble(**self.kw);self.stage_checked(result)
        self.assertFalse(result['runtime_execution_verified'])

    def test_candidate_patch_refused_on_windows_and_unknown_patch(self):
        for os_name,arch,version in (('windows','arm64','3.14.10'),('windows','x64','3.14.10'),('macos','arm64','3.14.11')):
            self.kw.update(os_name=os_name,architecture=arch,python_version=version)
            with self.assertRaisesRegex(RecordError,'bundle-python-version'):bundle.assemble(**self.kw)
            self.assertFalse(self.kw['output'].exists())

class WindowsRemovalScriptTests(unittest.TestCase):
    def test_local_removal_guide_json_round_trips_through_an_ascii_console(self):
        import contextlib
        import io
        from types import SimpleNamespace

        from colvia.cli import main

        guide = bundle.windows_removal_guide('x64').decode('utf-8')
        self.assertIn('시작 메뉴', guide)
        entry = SimpleNamespace(guide=lambda _: guide)
        with io.TextIOWrapper(io.BytesIO(), encoding='ascii', write_through=True) as output:
            with contextlib.redirect_stdout(output):
                self.assertEqual(0, main(['--json', 'guide', 'local-removal'], entry=entry))
            raw = output.buffer.getvalue()
        self.assertIn(b'\\u', raw)
        self.assertEqual({'guide': guide}, json.loads(raw))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(0, main(['--json', 'guide', 'maintenance'], entry=entry))
        self.assertIn('시작 메뉴', output.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(0, main(['guide', 'local-removal'], entry=entry))
        self.assertEqual(guide + '\n', output.getvalue())
        for error, code in ((RecordError('managed-guide-changed'), 'managed-guide-changed'),
                            (RuntimeError('synthetic failure'), 'command-outcome-unknown')):
            with (self.subTest(code=code),
                  io.TextIOWrapper(io.BytesIO(), encoding='ascii', write_through=True) as output,
                  contextlib.redirect_stdout(output),
                  patch.object(entry, 'guide', side_effect=error),
                  patch('colvia.cli.failure', return_value='안내를 확인하세요.')):
                self.assertEqual(2, main(['--json', 'guide', 'local-removal'], entry=entry))
                reply = json.loads(output.buffer.getvalue())
            self.assertEqual(code, reply['error'])
            self.assertTrue(any('가' <= char <= '힣' for char in reply['message']))

    def test_generated_removal_functions_and_dispatch(self):
        """Execute only pure functions and argument construction, never a removal operation."""
        import shutil

        shell = shutil.which('powershell.exe' if sys.platform == 'win32' else 'pwsh')
        if not shell:
            self.skipTest('PowerShell unavailable')
        for arch in ('arm64', 'x64'):
            with self.subTest(arch=arch):
                raw = bundle.windows_removal_guide(arch)
                command = r"""
$ErrorActionPreference = 'Stop'
$source = [Console]::In.ReadToEnd()
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseInput($source,[ref]$null,[ref]$errors)
if ($errors.Count) { throw $errors[0] }
foreach ($name in 'Format-ColviaRemovalCanonicalJson','Format-ColviaRemovalJsonString') {
    $functionAst = $ast.Find({ param($n)
        $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $name
    }, $true)
    . ([ScriptBlock]::Create($functionAst.Extent.Text))
}
$assignment = $ast.Find({ param($n)
    $n -is [Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$managerArgs'
}, $true)
$Operation = 'operation1'
foreach ($Action in 'uninstall','uninstall-resume','purge','purge-resume') {
    $parts = & ([ScriptBlock]::Create($assignment.Right.Extent.Text))
    if ($parts.Count -ne 3 -or ($parts -join '|') -cne "bootstrap-$Action|--operation|operation1") {
        throw 'operation argument boundaries lost'
    }
}
foreach ($volume in '9223372036854775808','18446744073709551615') {
    $obj = ConvertFrom-Json ('{"id":[' + $volume + ']}')
    if ((Format-ColviaRemovalCanonicalJson $obj.id[0]) -cne $volume) { throw 'integer changed' }
    if ((Format-ColviaRemovalCanonicalJson ([decimal]$volume)) -cne $volume) { throw 'decimal changed' }
}
foreach ($bad in '-1','1.5','5.0','18446744073709551616') {
    $number = [decimal]::Parse($bad,[Globalization.CultureInfo]::InvariantCulture)
    try { $null = Format-ColviaRemovalCanonicalJson $number; throw 'invalid decimal accepted' }
    catch { if ($_.Exception.Message -cne 'local-removal-invalid-record') { throw } }
}
foreach ($flags in 0,8,9) {
    $ace = [pscustomobject]@{ AceFlags = [Security.AccessControl.AceFlags]$flags }
    $expr = $ast.Find({ param($n)
        $n -is [Management.Automation.Language.BinaryExpressionAst] -and
        $n.Operator -eq 'Band' -and $n.Left.Extent.Text.Contains('AceFlags')
    }, $true)
    $mask = & ([ScriptBlock]::Create($expr.Extent.Text))
    if ([int]$mask -ne ($flags -band 8)) { throw 'incorrect ACE mask' }
}
$clash = $ast.Find({ param($n)
    $n -is [Management.Automation.Language.AssignmentStatementAst] -and
    $n.Left.Extent.Text -in '$HOME','$Host','$PID','$PSHOME'
}, $true)
if ($clash) { throw 'read-only assignment' }
'OK'
"""
                result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', command],
                                        input=raw, capture_output=True, timeout=45)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), b'OK')

if __name__=='__main__':unittest.main()


class WorkerAssignmentBindingTests(unittest.TestCase):
    def test_subscript_target_is_not_a_package_export(self):
        from distribution.document_worker import archive_bytes,MEMBERS
        source=Path(__file__).resolve().parents[1]/'src'
        members={name:(source/name).read_bytes() for name in MEMBERS}
        members['colvia/__init__.py']=b"registry[name] = 1\n"
        members['colvia/codec.py']+=b"\nfrom colvia import name\n"
        with self.assertRaisesRegex(ValueError,'dependency'):archive_bytes(members)
