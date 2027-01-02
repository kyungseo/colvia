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
        self.manifest['release']='0.7.2'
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
        def run(release='0.7.0', *args):
            return subprocess.run(['/bin/sh','-s','--',*args],input=script,text=True,capture_output=True,
                                  env=dict(os.environ,HOME=str(home),COLVIA_TEST_RELEASE=release),timeout=10)
        if subprocess.check_output(['/usr/bin/uname','-m'],text=True).strip()!='arm64':
            self.skipTest('Apple Silicon shell required')
        self.assertEqual(91,run().returncode)
        advance = ('--update-after-recovery', '0.7.3')
        self.assertEqual(2, run('0.7.0', *advance).returncode)
        install.mkdir(mode=0o700)
        self.assertEqual(2,run().returncode)
        # A recorded resume goes straight to verification of the pinned stage.
        self.assertEqual(91, run('0.7.3', *advance, 'update-'+'a'*32, 'b'*64).returncode)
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
        for version in ('0.6.4', '0.7.0', '0.7.1', '0.7.2', '0.7.3'):
            self.assertEqual(91 if version in ('0.7.0', '0.7.1') else 2,
                             run(version, *advance).returncode, version)
        removed = install/'uninstall.json'
        removed.write_text('{}')
        removed.chmod(0o600)
        self.assertEqual(2, run('0.7.0', *advance).returncode)
        removed.unlink()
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

    def test_mac_update_after_recovery_binds_version_operation_and_pinned_stage(self):
        self.manifest['release'] = '0.7.2'
        out, _ = self.archive()
        bundle = inspect_bundle(out)
        url = 'https://downloads.example.invalid/colvia/bundle.zip'
        script = render(bundle, url)
        op, receipt = 'update-' + 'a'*32, 'b'*64
        mode = '--update-after-recovery'

        def select(*args, source=script):
            # Execute only argument selection and the archive-source decision.
            prefix = source[:source.index('[ "$(/usr/bin/uname -s)"')]
            decision = source[source.index("resume_archive=''"):source.index('if [ -n "$resume_archive" ]')]
            cleanup = source[source.index('case "$command" in\n  bootstrap-purge*'):source.index('exec "$stage/runtime/')]
            code = (prefix + 'stage_identity=1:1\nparent=/unused\n' + decision + cleanup +
                    'printf "%s\\n" "$command" "$resume_archive" "$@"')
            return subprocess.run(['/bin/sh', '-s', '--', *args], input=code, text=True, capture_output=True, timeout=5)

        for version in ('0.7.3', '0.10.0', '1.0.0', '999999999.0.1'):
            for tail in ((), (op, receipt)):
                result = select(mode, version, *tail)
                self.assertEqual(0, result.returncode, result.stderr)
                expected = ['bootstrap-update-after-recovery', '', '--release', version]
                if tail:
                    expected += ['--operation', op, '--receipt', receipt]
                self.assertEqual(expected + ['--cleanup-preparation', bundle.sha256, '1:1'], result.stdout.splitlines())
        for version in ('0.7.2', '0.6.9', '0.07.3', '0.7.03', '1.2.', '1.2', '1.2.3.4', '1000000000.0.1', '1.2.3\n'):
            self.assertEqual(2, select(mode, version).returncode, version)
        for tail in ((op,), (op[1:],receipt), (op.upper(),receipt), (op,receipt.upper()), (op,receipt+'\n'),
                     ('--install-status',), ('--resume-install', op), (op,receipt,'--resume-reinstall')):
            self.assertEqual(2, select(mode, '0.7.3', *tail).returncode, tail)
        self.assertEqual(2, select('--resume-install', 'op', mode).returncode)
        self.manifest['release'] = '0.7.3'
        other = render(inspect_bundle(self.archive()[0]), url)
        self.assertEqual(2, select(mode, '0.7.4', source=other).returncode)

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
        installed = script.index('function Invoke-ColviaInstalledRemoval')
        failed = script.index('if ($process.ExitCode -ne 0)', installed)
        validated = script.index('Test-ColviaRemovalResult $output', failed)
        self.assertIn('local-removal-preview-failed (exit code {0})', script[failed:validated])
        self.assertIn('Removal has not started.', script[branch:])
        self.assertIn('제거를 시작하지 않았습니다.', script[branch:])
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

        self.manifest['release'] = '0.7.2'
        out, _ = self.archive()
        bundle = inspect_bundle(out)
        url = 'https://downloads.example.invalid/colvia/bundle.zip'
        mac = render(bundle, url)
        digest = 'a' * 64
        stage = ['--management-root', 'home', '--bootstrap-stage', 'runtime', '--bootstrap-manifest-sha256', digest]
        # Keep the macOS shell's actual command and option selection, without its filesystem steps.
        start = mac.index('command=bootstrap-install-or-update\nif')
        select = mac[start:mac.index('[ "$(/usr/bin/uname -s)"', start)]
        operation = 'update-' + 'a' * 32
        cases = ['', '--install-status', '--resume-reinstall', '--update-after-recovery 0.7.3',
                 f'--update-after-recovery 0.7.3 {operation} {digest}']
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
                           'bootstrap-retry-install', 'bootstrap-mac-legacy-update', 'bootstrap-update-after-recovery'):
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
            self.assertEqual(len(forms), 20)
            self.assertEqual(len(forms), script.count('$managerArgs = @('))
            for command, rest in forms:
                args = [command] + [digest if part.strip().startswith('$') else part.strip().strip("'")
                                    for part in rest.split(',')[1:]]
                if command == 'bootstrap-update-after-recovery':
                    args[-1] = '0.7.3'
                    check(arch, args + ['--operation', operation, '--receipt', digest] + common)
                check(arch, args + common)
                if command in ('bootstrap-purge', 'bootstrap-purge-preview'):
                    check(arch, args + ['--exclude-unavailable'] + common)
                if command == 'bootstrap-resume-install':
                    check(arch, args + ['--renewal', 'value'] + common)

    def test_windows_update_after_recovery_requires_selection_and_matching_status(self):
        """Run the generated argument, home and result branches with synthetic commands."""
        import base64, json, shutil, sys
        shell = shutil.which('powershell.exe' if sys.platform == 'win32' else 'pwsh')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        self.manifest.update(os='windows', release='0.7.2')
        bundle = replace(inspect_bundle(self.archive()[0]), local_removal='synthetic')
        url = 'https://downloads.example.invalid/colvia/bundle.zip'
        script = render(bundle, url)
        def args_only(source):
            return source[source.index('param('):source.index('function Receive-ColviaBundle')]
        existing = script[script.index("if ($managerArgs[0] -ceq 'bootstrap-install-or-update'"):
                          script.index('} elseif ($null -ne $homeItem -and -not $removedHome)')] + '}\n}\n'
        result = script[script.index('$resultToken = [Guid]'):script.index('} catch {\n    if (-not $cleanup')]
        notice = script[script.index('if ($confirmed -and $managerArgs[0] -cin'):script.index('if ($confirmed -and ($freshInstall')]
        self.assertNotIn('Receive-ColviaBundle', existing + result)
        self.assertNotIn('release.zip', existing + result)
        self.assertLess(script.index('Test-ColviaPreparationZip $archiveLease'), script.index('$resultToken = [Guid]'))
        # No filesystem preparation, network, cleanup or real manager invocations.
        trial = (args_only(script) + "if (-not $afterRecovery) { return 'Wrong mode' }\n" +
                 script[script.index('function Read-ColviaUpdateProof'):script.index('function Write-ColviaSetupMessage')] +
                 "$parent=$pwd.Path; $python='Invoke-Stage'; $manager='test'; $runtime='pinned'; $native=[string]\n" +
                 existing + result + notice + "if (-not $completed) { throw 'Incomplete' }\n")
        program = r"""
$ErrorActionPreference='Stop'
$code = [Console]::In.ReadToEnd() | ConvertFrom-Json
foreach ($source in $code.full) {
    $tokens=$errors=$null
    $null=[Management.Automation.Language.Parser]::ParseInput($source, [ref]$tokens, [ref]$errors)
    if ($errors.Count) { throw 'Installer parse error' }
}
$trial = [scriptblock]::Create($code.trial)
$other = [scriptblock]::Create($code.other)
$op='update-'+'a'*32; $digest='b'*64; $manifest='c'*64
function Get-ColviaExistingHome {
    if ($fault -ne 'absent') { [pscustomobject]@{FullName=$pwd.Path} }
}
function Assert-ColviaPrivateEntry {}
function Get-Item { if ($fault -eq 'removed') { 'uninstall.json' } }
function Get-ColviaInstalledCommand {
    if (-not $script:sent -and $resume) { throw 'Premature inspection' }
    @('Invoke-Installed',1,2,3,4,5,6,$op,8,$manifest)
}
function Invoke-Installed {
    $global:LASTEXITCODE=0
    if ($args[9] -cne '--json') { throw 'Unexpected installed invocation' }
    if ($args[10] -ceq 'status') {
        $script:prior++
        if ($fault -eq 'prior') { return '{"release":"0.7.2"}' }
        return '{"release":"0.7.1"}'
    }
    if ($args[10] -cne 'update-status' -or $args[11] -cne $op) { throw 'Wrong status request' }
    $proof=@{operation=$op; receipt=$digest; state='updated'; selected=$true
             target=@{slot=$op; manifest_sha256=$manifest}}
    switch ($fault) {
        'exit' { $global:LASTEXITCODE=1 }
        'state' { $proof.state='current' }
        'receipt' { $proof.receipt='d'*64 }
        'id' { $proof.operation='other' }
        'selected' { $proof.selected=$false }
        'string' { $proof.selected='true' }
        'slot' { $proof.target.slot='other' }
        'manifest' { $proof.target.manifest_sha256='e'*64 }
        'array' { $proof.operation=@($op) }
    }
    $proof | ConvertTo-Json -Compress
}
function Invoke-Stage {
    $script:sent = $args[5..($args.Count-9)] -join ' '
    $global:LASTEXITCODE=0
    $line='colvia-bootstrap-result:'+$args[-1]
    if ($fault -eq 'old') { return $line }
    if ($fault -eq 'token') { $line+='x' }
    if ($fault -eq 'child') { $global:LASTEXITCODE=1 }
    $line+=':'+$op+':'+$digest
    if ($fault -eq 'duplicate') { $line }
    if ($fault -ne 'missing') { $line }
}
function Initialize-ColviaNotifications {
    if ($args[3][7] -cne $op -or $args[3][9] -cne $manifest) { throw 'Unverified notification manager' }
    $script:noticed++
}
function Check($parameters, $fault='', $target=$trial) {
    $script:sent=''; $script:noticed=0; $script:prior=0
    $resume=$parameters.ContainsKey('ResumeUpdate')
    $ok=$false
    try { $output=@(& $target @parameters); $ok=$true } catch { if (-not $fault) { throw } }
    if (-not $fault) {
        $expected='bootstrap-update-after-recovery --release 0.7.3'
        if ($resume) { $expected+=' --operation '+$op+' --receipt '+$digest }
        if ($output.Count -or $script:prior -ne [int](-not $resume) -or $script:sent -cne $expected -or
            $script:noticed -ne 1) { throw 'Missing update verification' }
    } elseif ($ok -or $script:noticed -or ($fault -eq 'invalid' -and ($script:sent -or $script:prior)) -or
              ($fault -in @('absent','removed','prior') -and $script:sent)) {
        throw ('Accepted invalid result: '+$fault+' '+($parameters | ConvertTo-Json -Compress))
    }
}
$first=@{UpdateAfterRecovery='0.7.3'}
$again=$first+@{ResumeUpdate=$op; Receipt=$digest}
Check $first
Check $again
Check $first invalid $other
foreach ($version in @('', '0.7.2', '0.7.03', '0.7', '1.2.3.4', '1000000000.1.2', ('0.7.3' + [char]10))) {
    Check @{UpdateAfterRecovery=$version} invalid
}
foreach ($extra in @(@{Receipt=$digest},@{ResumeUpdate=$op},@{InstallStatus=$true},@{ResumeInstall='a'},
                     @{OnlineRemovalRecovery=$true},@{PurgePreview='op'},@{Renewal='a'},
                     @{ResumeUpdate=$op.ToUpperInvariant(); Receipt=$digest},@{ResumeUpdate=$op; Receipt=$digest+'f'},
                     @{ResumeUpdate=$op; Receipt=$digest.ToUpperInvariant()},@{ResumeUpdate=$op+[char]10; Receipt=$digest})) {
    Check ($first+$extra) invalid
}
Check @{ResumeUpdate=$op; Receipt=$digest} invalid
Check ($first+@{ResumeUpdate=$op; Receipt='d'*64}) mismatch
Check ($first+@{ResumeUpdate='update-'+'c'*32; Receipt=$digest}) mismatch
foreach ($fault in @('absent','removed','prior','child','exit','state','receipt','id','selected','string','slot',
                     'manifest','array','old','token','duplicate','missing')) { Check $first $fault }
'complete'
"""
        full = [render(replace(bundle, architecture=arch), url).removeprefix('\ufeff') for arch in ('arm64', 'x64')]
        other = args_only(render(replace(bundle, recovery_bridge=False), url))
        result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-EncodedCommand',
                                 base64.b64encode(program.encode('utf-16le')).decode('ascii')],
                                input=json.dumps(dict(trial=trial, other=other, full=full)), text=True,
                                capture_output=True, timeout=30, errors='replace')
        self.assertEqual(0, result.returncode, result.stderr[-1600:])
        self.assertEqual(['complete'], result.stdout.splitlines())

    def test_windows_installed_update_checks_registration_before_delegating(self):
        """Exercise the emitted branch without calling the registry or an installed manager."""
        import base64, json, shutil, sys
        shell = shutil.which('powershell.exe' if sys.platform == 'win32' else 'pwsh')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        self.manifest.update(os='windows', release='0.7.2')
        source = render(inspect_bundle(self.archive()[0]), 'https://downloads.example.invalid/colvia/bundle.zip')
        start = source.index('} elseif ($null -ne $homeItem -and -not $removedHome) {')
        branch = source[source.index('\n', start):source.index('$status = $LASTEXITCODE', start)]
        # Only the verified manager would be invoked here. Replace all I/O with probes.
        helper = source[source.index('function Assert-ColviaRegistrationFolder'):source.index('function Read-ColviaUpdateProof')]
        declaration = source[source.index('function New-ColviaPreflightNative'):source.index('function Assert-ColviaNativeArchitecture')]
        program = r"""
$ErrorActionPreference='Stop'
class RegistryProbe {
    static [int]$Status
    static [int]$Opened
    static [int]$Closed
    static [int]$CloseStatus
    static [bool]$NullHandle
    static [int] RegOpenKeyExW([IntPtr]$root, [string]$name, [uint32]$options, [uint32]$access, [ref]$key) {
        if ($root.ToInt64() -ne -2147483647 -or $name -cne 'Software\Microsoft\Windows\CurrentVersion\Uninstall\Colvia.Colvia' -or
            $options -ne 0 -or $access -ne 0x20119) { throw 'Wrong registry view, access or key' }
        [RegistryProbe]::Opened++
        if ([RegistryProbe]::Status -eq 0 -and -not [RegistryProbe]::NullHandle) { $key.Value=[IntPtr]37 }
        return [RegistryProbe]::Status
    }
    static [int] RegCloseKey([IntPtr]$key) {
        if ($key.ToInt64() -ne 37) { throw 'Wrong handle' }
        [RegistryProbe]::Closed++
        return [RegistryProbe]::CloseStatus
    }
}
$data=[Console]::In.ReadToEnd() | ConvertFrom-Json
# Check the emitted native signatures without loading or invoking a Windows DLL.
$type=& ([scriptblock]::Create($data.declaration+'New-ColviaPreflightNative'))
$open=$type.GetMethod('RegOpenKeyExW'); $close=$type.GetMethod('RegCloseKey')
if ($open.ReturnType -ne [int] -or $close.ReturnType -ne [int] -or
    ($open.GetParameters().ParameterType -join ',') -cne 'System.IntPtr,System.String,System.UInt32,System.UInt32,System.IntPtr&' -or
    ($close.GetParameters().ParameterType -join ',') -cne 'System.IntPtr') { throw 'Wrong registry signatures' }
$trial=[scriptblock]::Create($data.trial)
$native=[RegistryProbe]
$installed=@('Probe-Update')+@(1..9)
$homeItem=@{FullName=$pwd.Path}
function Get-Item {
    if ($args[1] -cne (Join-Path $homeItem.FullName 'winget') -or $args[-1] -cne 'Stop') { throw 'Wrong folder' }
    if ($folder -eq 'missing') { throw 'Missing folder' }
    return $folder
}
function Assert-ColviaPrivateEntry {
    if ($args[0] -ne 'private' -or $args[1] -ne $true) { throw 'Unverified folder' }
}
function Get-ColviaStageItem { $script:prepared++ }
function Probe-Update { $script:updated++ }
function Check([int]$status, $folder, [int]$allowed, [int]$closeStatus=0) {
    [RegistryProbe]::Status=$status; [RegistryProbe]::CloseStatus=$closeStatus
    [RegistryProbe]::Opened=0; [RegistryProbe]::Closed=0
    $script:prepared=0; $script:updated=0
    $ok=0
    try { $null=& $trial; $ok=1 } catch { if ($allowed) { throw } }
    if ($ok -ne $allowed -or $script:updated -ne $allowed -or $script:prepared -ne $allowed -or
        [RegistryProbe]::Opened -ne 1 -or [RegistryProbe]::Closed -ne [int]($status -eq 0 -and -not [RegistryProbe]::NullHandle)) {
        throw "status=$status folder=$folder delegated=$script:updated stage=$script:prepared"
    }
}
Check 0 missing 0
Check 0 unknown 0
Check 0 private 1
Check 0 private 0 5
Check 2 missing 1
Check 5 missing 0
Check 87 private 0
[RegistryProbe]::NullHandle=$true
Check 0 private 0
'complete'
"""
        result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-EncodedCommand',
                                 base64.b64encode(program.encode('utf-16le')).decode('ascii')],
                                input=json.dumps(dict(declaration=declaration, trial=helper + branch)),
                                text=True, capture_output=True, timeout=30, errors='replace')
        self.assertEqual(0, result.returncode, result.stderr[-1600:])
        self.assertEqual(['complete'], result.stdout.splitlines())

    def test_windows_bridge_registration_follows_verified_update_status_only(self):
        import base64, json, shutil, sys
        shell = shutil.which('powershell.exe' if sys.platform == 'win32' else 'pwsh')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        self.manifest.update(os='windows', release='0.7.2')
        bundle = inspect_bundle(self.archive()[0])

        def registration(bundle):
            source = render(bundle, 'https://downloads.example.invalid/colvia/bundle.zip')
            start = source.index('        try {\n            $current = @(Get-ColviaInstalledCommand',
                                 source.index('exit $status', source.index('& $installedPython @installedArgs')))
            end = source.index('        # An installed manager can finish', start)
            self.assertLess(source.index('$confirmationArgs', start), source.index('update-finish-registration'))
            return (source[source.index('function Read-ColviaUpdateProof'):source.index('function Write-ColviaSetupMessage')] +
                    source[start:end])

        program = r"""
$ErrorActionPreference='Stop'
$data = [Console]::In.ReadToEnd() | ConvertFrom-Json
$trial = [scriptblock]::Create($data.bridge)
$other = [scriptblock]::Create($data.other)
$operation='update-'+'a'*32; $digest='b'*64
$homeItem=@{FullName=$pwd.Path}; $native=[string]
function Get-ColviaExistingHome { $homeItem }
function Get-ColviaInstalledCommand { @('Installed',1,2,3,4,5,6,$operation,8,$selected) }
function Write-ColviaSetupMessage { $script:log+='warn ' }
function Initialize-ColviaNotifications { $script:log+='notify' }
function Installed {
    $global:LASTEXITCODE=0
    if ($args[9] -cne '--json' -or $args[11] -cne $operation) { throw 'Wrong command' }
    if ($args[10] -ceq 'update-status') {
        $script:log+='status '
        $record=@{operation=$operation; state='updated'; receipt=$digest; selected=$true
                  target=@{slot=$operation; manifest_sha256=$selected}}
        switch ($case) {
            'receipt' { $record.receipt='invalid' }
            'newline' { $record.receipt=$digest+[char]10 }
            'array' { $record.receipt=@($digest) }
            'id-array' { $record.operation=@($operation) }
            'id-newline' { $record.operation+=[char]10 }
            'state-array' { $record.state=@('updated') }
            'state-newline' { $record.state+=[char]10 }
            'target-array' { $record.target=@($record.target) }
            'slot-array' { $record.target.slot=@($operation) }
            'slot-newline' { $record.target.slot+=[char]10 }
            'manifest-array' { $record.target.manifest_sha256=@($selected) }
            'manifest-newline' { $record.target.manifest_sha256+=[char]10 }
            'current' { $record.state='current' }
            'manifest' { $record.target.manifest_sha256='c'*64 }
            'unselected' { $record.selected=$false }
            'failed' { $global:LASTEXITCODE=1 }
        }
        $json=$record | ConvertTo-Json -Compress -Depth 5
        if ($case -eq 'outer-array') { return ('['+$json+']') }
        return $json
    }
    if ($args[10] -cne 'update-finish-registration' -or $args[12] -cne '--receipt' -or
        $args[13] -cne $digest -or $args.Count -ne 14) { throw 'Wrong finish request' }
    $script:log+='finish '
    if ($case -eq 'error') { $global:LASTEXITCODE=1 }
    if ($case -eq 'skipped') { return '{"state":"skipped"}' }
    if ($case -eq 'unknown') { return '{"state":"unknown"}' }
    if ($case -eq 'finish-array') { return '[{"state":"finished"}]' }
    if ($case -eq 'finish-newline') { return '{"state":"skipped\n"}' }
    '{"state":"finished"}'
}
function Check($case, $expected, $target=$trial) {
    $script:log=''
    $selected = if ($case -eq 'different') { 'd'*64 } else { $data.manifest }
    $installed=@(0..8)+@('e'*64)
    if ($case -eq 'same') { $installed[9]=$selected }
    $err=[IO.StringWriter]::new()
    $saved=[Console]::Error
    try {
        [Console]::SetError($err)
        try { & $target } catch { $script:log+='refused' }
    } finally { [Console]::SetError($saved) }
    if ($script:log -cne $expected) { throw ($case+': '+$script:log) }
    if ($expected.Contains('warn') -ne $err.ToString().Contains('update-finish-registration '+$operation+' --receipt '+$digest)) {
        throw 'Wrong recovery command'
    }
}
foreach ($case in @('finished','skipped')) { Check $case 'status finish notify' }
foreach ($case in @('error','unknown','finish-array','finish-newline')) { Check $case 'status finish warn notify' }
foreach ($case in @('current','same','different')) { Check $case 'status notify' }
Check 'older' 'status notify' $other
foreach ($case in @('failed','receipt','manifest','unselected','newline','array','outer-array','target-array',
                    'id-array','id-newline','state-array','state-newline','slot-array','slot-newline',
                    'manifest-array','manifest-newline')) { Check $case 'status refused' }
'complete'
"""
        sample = dict(bridge=registration(bundle), other=registration(replace(bundle, recovery_bridge=False)),
                      manifest=bundle.manifest_sha256)
        result = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-EncodedCommand',
                                 base64.b64encode(program.encode('utf-16le')).decode('ascii')],
                                input=json.dumps(sample), text=True, capture_output=True, timeout=30, errors='replace')
        self.assertEqual(0, result.returncode, result.stderr[-1600:])
        self.assertEqual(['complete'], result.stdout.splitlines())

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
        preview = source[source.index('        if ($process.ExitCode -ne 0) {'):source.index('        if ($output.Length -gt 8192')]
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
function Preview($Action,$output,[int]$ExitCode = 0,[bool]$PreviewOnly = $true) {
    $Operation = 'trial'
    $process = [pscustomobject]@{ ExitCode = $ExitCode }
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
        program += r"""
function CheckChildFailure($Action, $Json, [int]$ExitCode, [bool]$PreviewOnly, $Expected) {
    $diagnostic = [IO.StringWriter]::new()
    $previous = [Console]::Error
    $failure = $reply = $null
    try {
        [Console]::SetError($diagnostic)
        try { $reply = Preview $Action $Json $ExitCode $PreviewOnly }
        catch { $failure = $_.Exception.Message }
    } finally { [Console]::SetError($previous) }
    if ($null -ne $reply -or $failure -cne $Expected -or $diagnostic.ToString().Trim() -cne $Json) {
        throw 'Installed removal failure was not preserved'
    }
}
$blocked = '{"error":"lifecycle-busy","operation":"trial"}'
$valid = '{"state":"purge-preview","operation":"trial","receipt":"' + ('a' * 64) + '"}'
CheckChildFailure 'purge-preview' $blocked 2 $true 'local-removal-preview-failed (exit code 2)'
CheckChildFailure 'purge-preview' $valid 3 $true 'local-removal-preview-failed (exit code 3)'
CheckChildFailure 'uninstall-preview' '' 17 $true 'local-removal-preview-failed (exit code 17)'
CheckChildFailure 'purge' $blocked 2 $false 'local-removal-prepare-failed'
Write-Output 'complete'
"""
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
        utf8 = script.index('& $python -X utf8 -I -B $manager')
        self.assertNotIn('colvia-install-verifier', script)
        self.assertNotIn('CRYPTOGRAPHY_OPENSSL_NO_LEGACY', script)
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
