"""Inspect generated installers. Execute only the isolated message branches with fake data."""
import base64
import os
import re
import shutil
import subprocess
import sys
import unittest

from colvia.updates.bootstrap import BootstrapBundle, render, render_windows_preflight


def _bundle(architecture, local):
    return BootstrapBundle(100, '1' * 64, '2' * 64, 'windows', architecture,
                           'runtime/python.exe', 'manager.py', 200, 'synthetic' if local else None)


def _rendered():
    for arch in ('x64', 'arm64'):
        for local in (False, True):
            bundle = _bundle(arch, local)
            yield arch, local, render(bundle, 'https://example.invalid/package.zip')


class SetupMessages(unittest.TestCase):
    def test_definitions_precede_all_consumers_in_both_installers(self):
        for arch, local, source in _rendered():
            with self.subTest(architecture=arch, local_removal=local):
                self.assertTrue(source.startswith('\ufeff#requires -Version 5.1'))
                self.assertNotIn('Write-ColviaSetupMessage', render_windows_preflight(_bundle(arch, local)))
                for name, count in (('Write-ColviaSetupMessage', 5), ('Initialize-ColviaNotifications', 2),
                                    ('Write-ColviaPreparationWarning', 3)):
                    self.assertEqual(1, source.count('function ' + name))
                    definition = source.index('function ' + name)
                    self.assertEqual(count + 1, source.count(name))
                    self.assertGreater(source.index(name), definition)
                calls = re.findall(r'(?m)^[ \t]*Write-ColviaSetupMessage (.+)$', source)
                self.assertEqual(5, len(calls))
                self.assertEqual(1, sum('기존 앱 등록을 마무리' in call for call in calls))
                self.assertEqual([False, True, True, True, True], [call.startswith('-ToError ') for call in calls])
                self.assertTrue(all(re.search('[가-힣]', call) for call in calls))

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS ConsoleHost PTY check')
    def test_stdout_pipe_remains_clean_when_only_stderr_is_a_terminal(self):
        import pty
        shell = shutil.which('pwsh')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        source = next(_rendered())[2]
        helper = source[source.index('function Write-ColviaSetupMessage'):
                        source.index('function Initialize-ColviaNotifications')]
        program = helper + r"""
$ErrorActionPreference = 'Stop'
if (-not [Console]::IsOutputRedirected -or [Console]::IsErrorRedirected -or
    $Host.Name -cne 'ConsoleHost' -or -not [Environment]::UserInteractive) { throw 'Wrong host' }
Write-ColviaSetupMessage '설치 안내'
Write-ColviaSetupMessage -ToError '설치 경고'
"""
        master, slave = pty.openpty()
        try:
            result = subprocess.run(
                [shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', program],
                env=dict(os.environ, TERM='dumb', NO_COLOR='1', POWERSHELL_TELEMETRY_OPTOUT='1',
                         POWERSHELL_UPDATECHECK='Off'),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=slave, timeout=20)
            self.assertEqual(0, result.returncode)
            self.assertEqual(['설치 안내'], result.stdout.decode('utf-8').splitlines())
            os.set_blocking(master, False)
            self.assertEqual(['설치 경고'], os.read(master, 4096).decode('utf-8').splitlines())
        finally:
            os.close(slave)
            os.close(master)

    def test_rendered_messages_on_redirected_streams_and_original_exit_status(self):
        shell = shutil.which('powershell.exe' if sys.platform == 'win32' else 'pwsh')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        scripts = [source for _, _, source in _rendered()]
        source = scripts[-1]
        functions = source[source.index('function Write-ColviaSetupMessage'):
                           source.index('function Show-ColviaAgentSkills')]
        # Parse every full script without evaluating it. Run only these two
        # functions and their literal warning calls, with no bootstrap state.
        warnings = [line.strip() for line in source.splitlines() if line.strip().startswith(
            ('Write-ColviaSetupMessage -ToError (', "Write-ColviaSetupMessage -ToError 'Update complete."))]
        self.assertEqual(2, len(warnings))
        program = r"""
$ErrorActionPreference = 'Stop'
foreach ($line in [Console]::In.ReadToEnd().Trim().Split([char]10)) {
    $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line))
    $tokens = $errors = $null
    $null = [Management.Automation.Language.Parser]::ParseInput($text, [ref]$tokens, [ref]$errors)
    if ($errors.Count) { throw 'Installer parse error' }
}
""" + functions + r"""
function Invoke-SyntheticNotice {
    $global:LASTEXITCODE = $script:code
    $script:reply
}
$current = @('Invoke-SyntheticNotice') + @(1..9)
$before = [Console]::OutputEncoding.CodePage
$global:LASTEXITCODE = 42
$out = [IO.StringWriter]::new()
$err = [IO.StringWriter]::new()
$savedOut = [Console]::Out
$savedErr = [Console]::Error
try {
    [Console]::SetOut($out)
    [Console]::SetError($err)
    foreach ($case in @('enabled', 'skipped', 'malformed', 'failed')) {
        $script:code = if ($case -eq 'failed') { 1 } else { 0 }
        $script:reply = if ($case -eq 'malformed') { '{}' } else { '{"state":"' + $case + '","changed":false}' }
        $leak = @(Initialize-ColviaNotifications 'unused' ([string]) 'synthetic' $current)
        if ($leak.Count -or $global:LASTEXITCODE -ne 42) { throw 'Unexpected output or exit code' }
    }
    $available = 123456
    $stage = 'C:\Synthetic\한글 경로'
""" + '\n'.join(warnings) + r"""
    if ($before -ne [Console]::OutputEncoding.CodePage -or $global:LASTEXITCODE -ne 42) {
        throw 'Unexpected encoding or exit code change'
    }
} finally {
    [Console]::SetOut($savedOut)
    [Console]::SetError($savedErr)
}
foreach ($writer in @($out, $err)) {
    [Console]::Out.WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($writer.ToString())))
}
"""
        result = subprocess.run(
            [shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand',
             base64.b64encode(program.encode('utf-16le')).decode('ascii')],
            env=dict(os.environ, POWERSHELL_TELEMETRY_OPTOUT='1', POWERSHELL_UPDATECHECK='Off'),
            # ParseInput takes text. A PowerShell file reader consumes the UTF-8 BOM.
            input=b'\n'.join(base64.b64encode(s.removeprefix('\ufeff').encode('utf-8')) for s in scripts),
            capture_output=True, timeout=20)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(b'', result.stderr)
        out, err = (base64.b64decode(line, validate=True).decode('utf-8').splitlines()
                    for line in result.stdout.splitlines())
        self.assertEqual(['Colvia notification registration confirmed. / Colvia 알림 등록을 확인했습니다.'], out)
        self.assertEqual(6, len(err))
        self.assertEqual(err[:2], err[2:4])
        self.assertIn('Colvia 설치는 끝났습니다.', err[0])
        self.assertIn('notice-registration-status', err[1])
        self.assertIn('여유 123456바이트', err[4])
        self.assertTrue(err[4].endswith(r'C:\Synthetic\한글 경로'))
        self.assertIn('업데이트가 끝났습니다.', err[5])
