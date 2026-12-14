import hashlib,subprocess,unittest,zipfile
from dataclasses import replace
from colvia.codec import RecordError
from colvia.updates.bootstrap import inspect_bundle,render,render_windows_preflight
from test_foundation_package import PackageTests

class BootstrapTests(unittest.TestCase):
    setUp=PackageTests.setUp
    tearDown=PackageTests.tearDown
    archive=PackageTests.archive
    def test_mac_script_is_syntax_valid_and_uses_pinned_runtime_only(self):
        out,_=self.archive();bundle=inspect_bundle(out);script=render(bundle,'https://downloads.example.invalid/colvia/bundle.zip')
        p=subprocess.run(['/bin/sh','-n'],input=script,text=True,capture_output=True,timeout=5)
        self.assertEqual(0,p.returncode,p.stderr);self.assertIn(bundle.sha256,script)
        self.assertIn(' -I -B ',script);self.assertNotIn('python3 ',script);self.assertNotIn('curl |',script)
        branch = script.split('  bootstrap-purge*|bootstrap-uninstall*)',1)[1].split(';;',1)[0]
        self.assertLess(branch.index('|| exit $?'),branch.index('clean_macos('))
        self.assertIn(bundle.sha256,branch)
        self.assertIn('stage_identity',branch)
        self.assertNotIn('exec ',branch)
        self.assertIn('exit 4',branch)
    def test_mac_existing_home_uses_only_verified_installed_entry(self):
        import json,os,sys
        from pathlib import Path
        if sys.platform!='darwin':self.skipTest('Darwin shell and filesystem tools required')
        out,_=self.archive()
        script=render(inspect_bundle(out),'https://downloads.example.invalid/colvia/bundle.zip')
        # Abort on first-install branch entry, before any preparation or network.
        stage='stage="$parent/Colvia-bootstrap-'
        self.assertEqual(1,script.count(stage))
        script=script.replace(stage,'[ "$command" != bootstrap-mac-legacy-update ] || exit 92\nexit 91\n'+stage,1)
        base=out.parent
        home=base/'home';home.mkdir()
        parent=home/'Library'/'Application Support';parent.mkdir(parents=True)
        install=parent/'Colvia'; marker=home/'called'
        def run(release='0.7.0'):
            return subprocess.run(['/bin/sh','-s'],input=script,text=True,capture_output=True,
                                  env=dict(os.environ,HOME=str(home),COLVIA_TEST_RELEASE=release),timeout=10)
        if subprocess.check_output(['/usr/bin/uname','-m'],text=True).strip()!='arm64':
            self.skipTest('Apple Silicon shell required')
        self.assertEqual(91,run().returncode)
        install.mkdir(mode=0o700)
        self.assertEqual(2,run().returncode)
        bin_dir=install/'bin';bin_dir.mkdir(mode=0o700)
        launcher=bin_dir/'colvia-manage'
        launcher.write_bytes(b'#!/bin/sh\nif [ "$1" = --json ] && [ "$2" = status ]; then\n'
                             b'  printf \'{"release":"%s"}\\n\' "$COLVIA_TEST_RELEASE"; exit 0\nfi\n'
                             b'printf "%s\\n" "$@" > "$HOME/called"\nexit 19\n')
        launcher.chmod(0o700)
        record=install/'entry.json'
        identity=dict(version=1,os='macos',architecture='arm64',sha256=hashlib.sha256(launcher.read_bytes()).hexdigest())
        record.write_text(json.dumps(identity))
        record.chmod(0o600)
        result=run()
        self.assertEqual(19,result.returncode,result.stderr)
        self.assertEqual('update\n',marker.read_text())
        marker.unlink()
        self.assertEqual(92,run('0.6.4').returncode)
        self.assertFalse(marker.exists())
        raw=launcher.read_bytes()
        launcher.write_bytes(raw+b'\n# changed\n')
        result=run()
        self.assertEqual(2,result.returncode,result.stderr)
        self.assertIn('explicit Colvia installation recovery',result.stderr)
        self.assertFalse(marker.exists())
        launcher.write_bytes(raw)
        os.link(launcher,bin_dir/'second-name')
        self.assertEqual(2,run().returncode)
        self.assertFalse(marker.exists())
        (bin_dir/'second-name').unlink()
        launcher.unlink();launcher.symlink_to(base/'nonexistent')
        self.assertEqual(2,run().returncode)
        self.assertFalse(marker.exists())
        self.assertEqual({'Colvia'}, {p.name for p in parent.iterdir()})

    def test_legacy_mac_cleanup_requires_the_existing_preparation_binding(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest.mock import patch
        from colvia import manager_entry

        with patch('colvia.updates.installation.mac_legacy_update') as bridge, redirect_stderr(StringIO()) as stderr:
            with self.assertRaises(SystemExit) as observed:
                manager_entry.main(['bootstrap-mac-legacy-update', '--management-root', str(self.base/'Colvia'),
                    '--bootstrap-stage', str(self.base/'foreign-copy/runtime'), '--bootstrap-manifest-sha256', 'a'*64,
                    '--cleanup-preparation', 'b'*64, '1:1'])
        self.assertEqual(2, observed.exception.code)
        bridge.assert_not_called()
        self.assertIn('invalid preparation cleanup binding', stderr.getvalue())

    def test_mac_resume_rejects_bad_arguments_before_preparation(self):
        out,_=self.archive();script=render(inspect_bundle(out),'https://downloads.example.invalid/colvia/bundle.zip')
        for args in (['--resume-install'],['--resume-install','bad;operation'],['--unexpected','first'],['--resume-install','a'*161],['--resume-repair','bad;operation']):
            result=subprocess.run(['/bin/sh','-s','--',*args],input=script,text=True,capture_output=True,timeout=5)
            self.assertEqual(2,result.returncode);self.assertNotIn('Preparing Colvia',result.stdout)
        self.assertIn('set -- --operation "$operation"',script);self.assertIn('"$command"',script)

    def test_mac_removal_dispatch_is_local_and_propagates_refusal(self):
        out, _ = self.archive()
        bundle = replace(inspect_bundle(out), local_removal='print join(",", @ARGV); exit 19;' + chr(10))
        script = render(bundle, 'https://downloads.example.invalid/colvia/bundle.zip')
        for args in (['--uninstall-preview','smoke'], ['--purge','smoke','a'*64]):
            result = subprocess.run(['/bin/sh','-s','--',*args],input=script,capture_output=True,
                                    text=True,timeout=5)
            self.assertEqual(19,result.returncode,result.stderr)
            self.assertEqual(','.join(args),result.stdout)
            self.assertNotIn('Preparing Colvia',result.stdout)
        result = subprocess.run(['/bin/sh','-s','--','--online-removal-recovery','--install-status'],
                                input=script,capture_output=True,text=True,timeout=5)
        self.assertEqual(2,result.returncode)
        self.assertIn('explicit online removal recovery',result.stderr)

    def test_windows_removal_dispatch_runs_before_online_preparation(self):
        self.manifest['os']='windows'
        self.manifest['architecture']='arm64'
        out, _ = self.archive()
        bundle = replace(inspect_bundle(out), local_removal='fixture only')
        script = render(bundle, 'https://downloads.example.invalid/colvia/arm64.zip')
        branch = script.index('if ($localRequest -and -not $OnlineRemovalRecovery)')
        self.assertLess(script.index('$parent = Get-ColviaInstallParent $native'),branch)
        self.assertLess(branch,script.index("$stage = Join-Path $parent ('Colvia-preparation-'"))
        self.assertIn("-Architecture 'arm64'",script)
        self.assertIn('preview-local-removal',script)
        self.assertIn('$LocalRemovalProofSha256',script)
        self.assertIn('exit $result',script[branch:])

    def test_unverified_bundle_cannot_generate_installer(self):
        out,_=self.archive(mutate=lambda name,raw:b'altered' if name=='product.py' else raw)
        with self.assertRaisesRegex(RecordError,'bootstrap-content-mismatch'):inspect_bundle(out)
    def test_non_https_and_shell_spelling_are_refused(self):
        out,_=self.archive();bundle=inspect_bundle(out)
        for url in ('http://example.invalid/a','https://user@example.invalid/a','https://example.invalid/a?token=x',"https://example.invalid/a'bad"):
            with self.subTest(url=url),self.assertRaises(RecordError):render(bundle,url)
    def test_windows_native_architecture_is_bound_before_path_and_space_probes(self):
        self.manifest['os']='windows';self.manifest['architecture']='x64'
        out,_=self.archive();bundle=inspect_bundle(out)
        for arch,machine in (('x64','0x8664'),('arm64','0xAA64')):
            with self.subTest(arch=arch):
                probe=render_windows_preflight(replace(bundle,architecture=arch))
                guard=probe.index(f'Assert-ColviaNativeArchitecture $native {machine}')
                self.assertLess(guard,probe.index('$parent = Get-ColviaInstallParent $native'))
                self.assertIn('IsWow64Process2',probe)
                self.assertNotIn('RuntimeInformation',probe)

    def test_windows_template_preserves_failure_and_passes_management_identity(self):
        self.manifest['os']='windows';self.manifest['architecture']='arm64';out,_=self.archive();bundle=inspect_bundle(out)
        script=render(bundle,'https://downloads.example.invalid/colvia/arm64.zip')
        self.assertIn("Assert-ColviaNativeArchitecture $native 0xAA64",script);self.assertIn('$request.AllowAutoRedirect = $false',script)
        self.assertIn(bundle.manifest_sha256,script);self.assertIn('bootstrap-install-or-update',script)
        self.assertNotIn('Remove-Item',script)
        self.assertIn("[string]$RetryInstall = ''",script);self.assertIn('@managerArgs',script);self.assertIn("@('bootstrap-repair-runtime', '--operation', $RepairRuntime)",script)
        self.assertIn("@('bootstrap-resume-install', '--operation', $ResumeInstall)",script)
        self.assertIn("@('bootstrap-resume-repair', '--operation', $ResumeRepair)",script)
        with zipfile.ZipFile(out) as archive:
            expanded = sum(item.file_size for item in archive.infolist())
        allowance = 16 * 1024**2
        self.assertEqual(expanded, bundle.expanded_length)
        preflight=render_windows_preflight(bundle)
        self.assertIn(preflight.rsplit('Assert-ColviaFreeSpace',1)[0],script)
        lookup=script.index('$homeItem = Get-ColviaExistingHome')
        launch=script.index('& $installedPython @installedArgs')
        self.assertLess(script.index('$parent = Get-ColviaInstallParent'),lookup)
        self.assertLess(lookup,launch)
        failure=script.index('exit $status',launch)
        confirmation=script.index("@('--json', 'update-status', $operation)",failure)
        self.assertLess(confirmation,script.index('exit 0',confirmation))
        self.assertLess(failure,script.index("Receive-ColviaBundle 'https://"))
        self.assertIn("$proof.target.manifest_sha256 -cne $current[9]",script)
        self.assertIn("$confirmed = $status -eq 0 -and $reported",script)
        self.assertIn("$completed = $confirmed -and $managerArgs[0] -cne 'bootstrap-install-status'",script)
        self.assertIn("--windows-result-token $resultToken",script)
        utf8 = script.index("& $python -X utf8 -I -B $manager")
        self.assertLess(script.index("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)"), utf8)
        self.assertLess(utf8, script.index("[Console]::OutputEncoding = $previousOutputEncoding"))
        self.assertLess(script.index("[Console]::OutputEncoding = $previousOutputEncoding"),
                        script.index("$confirmed = $status -eq 0 -and $reported"))
        self.assertIn("[string]$_ -ceq $resultLine",script)
        self.assertLess(guard := script.index('Assert-ColviaPreparationStage', script.index('$cleanup = $false')),
                        script.index("Receive-ColviaBundle 'https://"))
        self.assertLess(script.index('$lease.WaitOne(0)'), guard)
        self.assertIn('Clear-ColviaPreparation $completed',script)
        self.assertIn('Preparation ZIP was replaced.',script)
        self.assertIn('Unknown preparation member.',script)
        self.assertIn('[IO.FileShare]::Read',script)
        self.assertIn("[Diagnostics.ProcessStartInfo]::new($launcher.FullName, '--inspect-only')",script)
        initial = script.index(f"Assert-ColviaFreeSpace $native $parent {out.stat().st_size + expanded + allowance} 'download-and-expand'")
        recheck = script.index(f"Assert-ColviaFreeSpace $native $stage {expanded + allowance} 'expand'")
        self.assertLess(initial, script.index('New-ColviaStageDirectory $stage $acl'))
        self.assertLess(initial, script.index("Receive-ColviaBundle 'https://"))
        self.assertLess(script.index("throw 'The Colvia download failed verification."), recheck)
        self.assertLess(recheck, script.index('New-ColviaStageDirectory $runtime $acl'))
