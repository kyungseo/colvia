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
        preview = script.index('$json = Invoke-ColviaInstalledRemoval')
        self.assertLess(script.index('[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)',
                                     script.index('function Invoke-ColviaLocalRemoval')),preview)
        self.assertLess(script.index('[Console]::Out.WriteLine($json)',preview),
                        script.index('[Console]::OutputEncoding = $previousOutputEncoding',preview))
        worker = script.index("$argsForWorker = @('-X','utf8','-I','-B',$manager")
        call = script.index('& $python @argsForWorker',worker)
        self.assertLess(script.index('[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)',worker),call)
        self.assertLess(script.index('$status = $LASTEXITCODE',call),
                        script.index('[Console]::OutputEncoding = $previousOutputEncoding',call))

    def test_installer_invocations_match_manager_parser(self):
        """Exercise the rendered argument vectors without starting an installation."""
        import argparse
        import contextlib
        import io
        import re
        import shlex
        from unittest.mock import patch
        from colvia.manager_entry import main

        class Parsed(Exception):
            pass

        parse = argparse.ArgumentParser.parse_args

        def stop_after_parse(parser, *args, **kwargs):
            parse(parser, *args, **kwargs)
            raise Parsed

        def check(arch, args):
            with self.subTest(arch=arch, action=args[0], flags=args[1:]), contextlib.redirect_stderr(io.StringIO()):
                with patch.object(argparse.ArgumentParser, 'parse_args', stop_after_parse):
                    with self.assertRaises(Parsed):
                        main(args)

        out, _ = self.archive()
        bundle = inspect_bundle(out)
        url = 'https://downloads.example.invalid/colvia/bundle.zip'
        mac = render(bundle, url)
        digest = 'a' * 64
        stage = ['--management-root', 'home', '--bootstrap-stage', 'runtime', '--bootstrap-manifest-sha256', digest]
        # Keep the macOS shell's actual command and option selection, without its filesystem steps.
        start = mac.index('command=bootstrap-install-or-update\nif')
        select = mac[start:mac.index('[ "$(/usr/bin/uname -s)"', start)]
        cases = ['', '--install-status', '--resume-reinstall']
        for actions, operands in (
                ('--uninstall-preview --purge-preview --repair-runtime --resume-install --resume-repair '
                 '--retry-install --quarantine-preview', 1),
                ('--uninstall --resume-uninstall --restore-uninstall --purge --resume-purge '
                 '--resume-legacy-update --replace-install --rollback-preview --resume-install', 2),
                ('--refresh-install --rollback-update', 3)):
            cases.extend(action + ' op' + (' ' + digest) * (operands - 1) for action in actions.split())
        cases += ['--purge-preview op --exclude-unavailable', '--purge op ' + digest + ' --exclude-unavailable']
        seen = set()
        for case in cases:
            result = subprocess.run(['/bin/sh', '-c', select + 'printf "%s\\n" "$command" "$@"',
                                     'selection', *case.split()], capture_output=True, text=True, timeout=5, check=True)
            command, *args = result.stdout.splitlines()
            seen.add(command)
            if command in ('bootstrap-install-or-update', 'bootstrap-resume-install',
                           'bootstrap-retry-install', 'bootstrap-mac-legacy-update'):
                args += ['--cleanup-preparation', digest, '1:1']
            if not case:
                args.append('--offer-agent-skills')
            check('macos', [command, *stage, *args])
        self.assertEqual(seen, set(re.findall(r'command=(bootstrap-[\w-]+)', mac)))

        for arch in ('arm64', 'x64'):
            script = render(replace(bundle, os_name='windows', architecture=arch, local_removal='fixture'), url)
            suffix = re.search(r'& \$python .*? @managerArgs ([^\n|]+)', script)[1]
            suffix = suffix.replace("(Join-Path $parent 'Colvia')", 'home')
            common = ['b' * 32 if word == '$resultToken' else word for word in shlex.split(suffix)]
            self.assertIn('--windows-result-token', common)
            forms = re.findall(r"\$managerArgs = @\('([^']+)'([^)]*)\)", script)
            self.assertEqual(len(forms), 19)
            self.assertEqual(len(forms), script.count('$managerArgs = @('))
            for command, rest in forms:
                args = [command] + [digest if part.strip().startswith('$') else part.strip().strip("'")
                                    for part in rest.split(',')[1:]]
                check(arch, args + common)
                if command in ('bootstrap-purge', 'bootstrap-purge-preview'):
                    check(arch, args + ['--exclude-unavailable'] + common)
                if command == 'bootstrap-resume-install':
                    check(arch, args + ['--renewal', 'value'] + common)

    def test_local_removal_requires_the_requested_result_before_cleanup(self):
        """Check the actual PowerShell result handling with a synthetic child and no disk cleanup."""
        import json
        import shutil
        from colvia.updates.windows_local_removal import WINDOWS_LOCAL_REMOVAL as source

        import sys
        shell = shutil.which('powershell.exe' if sys.platform == 'win32' else 'pwsh')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        functions = source[source.index('function Test-ColviaRemovalResult'):source.index('function Invoke-ColviaInstalledRemoval')]
        start = source.index('        $previousOutputEncoding', source.index('$argsForWorker ='))
        worker = source[start:source.index('        return $status', start)] + 'return $status'
        preview = source[source.index('        if ($PreviewOnly) {'):source.index('        if ($output.Length -gt 8192')]
        program = functions + r"""
$ErrorActionPreference='Stop'
function Close-ColviaRemovalHandles {}
function Clear-ColviaRemovalTree { $script:cleaned = $true }
function SimulateChild {
    $script:LASTEXITCODE = $script:childCode
    foreach ($line in $script:replyLines) { $line }
}
function Worker($Action) {
    $python = 'SimulateChild'
    $runtime = $pwd.Path
    $Operation = 'trial'
    $ready = @{stage='trial-stage'}
    $argsForWorker = @()
""" + worker + r"""
}
function Preview($Action,$output) {
    $Operation = 'trial'
    $PreviewOnly = $true
""" + preview + r"""
}
"""
        removed = dict(state='removed', operation='trial', records_preserved=True)
        purged = dict(state='account-removed', excluded=[])
        correct = json.dumps(removed)
        cases = [
            ('uninstall', [correct], 0, 0),
            ('uninstall-resume', [correct], 0, 0),
            ('purge', [json.dumps(purged)], 0, 0),
            ('purge-resume', [json.dumps(dict(purged, excluded=[dict(project='a')]))], 0, 0),
            ('purge', [correct], 0, 5),
            ('purge', ['{"state":"account-removed","excluded":false}'], 0, 5),
            ('uninstall', [correct], 1, 1),
            ('uninstall', [], 0, 5),
            ('uninstall', ['   '], 0, 5),
            ('uninstall', [correct[:-1]], 0, 5),
            ('uninstall', ['[' + correct + ']'], 0, 5),
            ('uninstall', [correct, correct], 0, 5),
            ('uninstall', ['text', correct], 0, 5),
        ]
        for extra in (dict(operation='Trial'), dict(operation=['trial']), dict(state=['removed']),
                      dict(state='purge-resume-required'), dict(state='unknown'), dict(records_preserved='true'),
                      dict(records_preserved=False), dict(error='failed')):
            cases.append(('uninstall', [json.dumps(dict(removed, **extra))], 0, 5))
        for index, (action, lines, child, status) in enumerate(cases):
            cleanup = '$true' if status == 0 else '$false'
            program += f"""
$script:cleaned=$false
$script:childCode={child}
$script:replyLines=@({','.join(repr(line) for line in lines)})
$rc=Worker '{action}'
if ($rc -isnot [int] -or $rc -ne {status} -or $script:cleaned -ne {cleanup}) {{throw 'case {index}'}}
"""
        receipt = 'b' * 64
        preview_cases = (
            ('uninstall-preview', dict(state='uninstall-preview', operation='trial', receipt=receipt), True),
            ('uninstall-preview', dict(state='uninstall-preview', operation='other', receipt=receipt), False),
            ('purge-preview', dict(state='purge-preview', operation='trial', receipt=receipt), True),
            ('purge-preview', dict(state='purge-preview', operation='trial', receipt=None), False),
            ('purge-preview', dict(state='purge-active-work', operation='trial', receipt=None), True),
            ('purge-preview', dict(state='purge-unavailable-folders', operation='trial', receipt=None), True),
            ('purge-preview', dict(state='records-retained-after-uninstall', operation='prior', receipt=None), True),
            ('purge-preview', dict(state='purge-resume-required', receipt=None), True),
            ('purge-preview', dict(state='purge-resume-required', receipt=receipt), False),
            ('purge-preview', dict(state='other', receipt=None), False),
            ('purge-preview', {}, False),
            ('purge-preview', '', False),
        )
        for index, (action, value, valid) in enumerate(preview_cases):
            raw = json.dumps(value) if value != '' else ''
            expected = '$true' if valid else '$false'
            program += f"""
$ok=$false
try {{ $ok=(Preview '{action}' '{raw}') -ceq '{raw}' }} catch {{ $ok=$false }}
if ($ok -ne {expected}) {{throw 'preview {index}'}}
"""
        program += "Write-Output 'complete'\n"
        proc = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', program],
                              text=True, capture_output=True, timeout=45, errors='replace')
        self.assertEqual(proc.returncode, 0, proc.stderr[-1600:])
        self.assertEqual(proc.stdout.splitlines()[-1], 'complete')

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

    def test_arm64_bootstrap_scopes_legacy_provider_setting_to_binding_import(self):
        import builtins
        import os
        import sys
        from unittest.mock import patch
        from colvia.updates.installation import _initialize_bootstrap_verifier

        name = 'CRYPTOGRAPHY_OPENSSL_NO_LEGACY'
        option = 'colvia-install-verifier'
        original_import = builtins.__import__
        for architecture, enabled, previous, missing in (
            ('arm64', True, None, False),
            ('arm64', True, '0', True),
            ('arm64', False, None, False),
            ('x64', True, None, False),
        ):
            with self.subTest(architecture=architecture, enabled=enabled, previous=previous, missing=missing):
                observed = []

                def import_binding(module, *args, **kwargs):
                    if module != 'cryptography.hazmat.bindings.openssl':
                        return original_import(module, *args, **kwargs)
                    observed.append(os.environ.get(name))
                    if missing:
                        raise ImportError('missing fixture binding')
                    return type('Bindings', (), {'binding': object()})

                with (patch.dict(sys._xoptions, {option: enabled}),
                      patch.dict(os.environ), patch('builtins.__import__', side_effect=import_binding)):
                    if previous is None:
                        os.environ.pop(name, None)
                    else:
                        os.environ[name] = previous
                    if missing:
                        with self.assertRaisesRegex(RecordError, 'update-verifier-unavailable'):
                            _initialize_bootstrap_verifier('windows', architecture)
                    else:
                        _initialize_bootstrap_verifier('windows', architecture)
                    self.assertEqual(os.environ.get(name), previous)
                    self.assertEqual(observed, ['1'] if architecture == 'arm64' and enabled else [])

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
        verifier_option = '-X colvia-install-verifier'
        utf8 = script.index(f'& $python -X utf8 -I -B {verifier_option} $manager')
        self.assertEqual(script.count(verifier_option), 1)
        x64 = render(replace(bundle, architecture='x64'), 'https://downloads.example.invalid/colvia/x64.zip')
        self.assertNotIn(verifier_option, x64)
        self.assertIn('& $python -X utf8 -I -B $manager', x64)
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
        created = script.index('New-ColviaStageDirectory $stage $acl -VerifyLocation')
        self.assertLess(initial, created)
        self.assertLess(created, script.index('[IO.File]::WriteAllText($ownerReceipt'))
        self.assertLess(created, script.index("Receive-ColviaBundle 'https://"))
        self.assertIn('Assert-ColviaStageLocation $native $Path -CreatedAt $born', script)
        self.assertIn('Assert-ColviaStageLocation $native $stage', script)
        self.assertIn('SetFileInformationByHandle($raw, 4, $info, 4)', script)
        self.assertIn("@('--json', 'notice-register', '--automatic')", script)
        self.assertLess(script.index('Update completion does not match'), script.index('Initialize-ColviaNotifications $homeItem.FullName'))
        self.assertIn('Initialize-ColviaNotifications (Join-Path $parent', script)
        start = script.index("if ($result.state -ceq 'enabled')")
        self.assertIn("Write-ColviaSetupMessage 'Colvia notification registration confirmed.", script[start:script.index('} catch', start)])
        helper = script[script.index('function Write-ColviaSetupMessage'):script.index('function Initialize-ColviaNotifications')]
        self.assertIn("$Host.Name -ceq 'ConsoleHost' -and [Environment]::UserInteractive", helper)
        for stream, redirected, method in (('Out', 'Output', 'WriteLine'), ('Error', 'Error', 'WriteErrorLine')):
            gate = helper.index('-not [Console]::Is' + redirected + 'Redirected')
            display = helper.index('$Host.UI.' + method + '($Message)')
            fallback = helper.index('[Console]::' + stream + '.WriteLine($Message)')
            self.assertLess(gate, display)
            self.assertLess(display, fallback)
            self.assertIn('return', helper[display:fallback])
        self.assertNotIn('OutputEncoding', helper)
        self.assertIn("Write-ColviaSetupMessage -ToError 'Colvia is installed.", script)
        self.assertIn("Write-ColviaSetupMessage -ToError 'Update complete.", script)
        self.assertIn("Write-ColviaSetupMessage -ToError ('설치 준비 파일", script)
        self.assertIn("'bootstrap-resume-repair','bootstrap-uninstall-restore'", script)
        self.assertLess(script.index('New-ColviaStageDirectory $probe $acl -VerifyLocation -ProbeOnly'),
                        script.index("Receive-ColviaBundle 'https://"))
        self.assertIn('if (Test-ColviaRemovalRequest)', script)
        self.assertLess(initial, script.index("Receive-ColviaBundle 'https://"))
        self.assertLess(script.index("throw 'The Colvia download failed verification."), recheck)
        self.assertLess(recheck, script.index('New-ColviaStageDirectory $runtime $acl'))
