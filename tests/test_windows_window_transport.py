"""Exercise the Windows review loader and one private stream without opening a window."""

import base64
from contextlib import contextmanager
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

from colvia import pseudonym_chat_window as chat
from colvia import pseudonym_review_window as protected
from colvia import windows_window_transport as transport
from colvia.codec import RecordError
from colvia.pseudonym_review_session import screen


_PROBE = r"""
$state='before'
$step=0
function Observe($data) {
    $script:state='after'
    $hash=[Security.Cryptography.SHA256]::Create()
    try {$digest=[BitConverter]::ToString($hash.ComputeHash($utf8.GetBytes($data.text))).Replace('-','')}
    finally {$hash.Dispose()}
    $answer=@{mode=$data.mode; call=$script:step; language=$lang; digest=$digest; state=$state}
    [Console]::WriteLine((ConvertTo-Json -InputObject $answer -Compress))
}
$eventHandler={param($frame) $script:step++; Observe $frame}
while ($true) {
    $line=if ($script:step % 2) {$reader.ReadLine()} else {$reader.ReadLineAsync().GetAwaiter().GetResult()}
    if ($null -eq $line) {break}
    & $eventHandler (ConvertFrom-Json -InputObject $line)
}
"""
_PS = os.environ.get('COLVIA_TEST_POWERSHELL') or shutil.which(
    'powershell.exe' if sys.platform == 'win32' else 'pwsh')


def args(path):
    mode = ['-STA'] if sys.platform == 'win32' else []
    return [path, '-NoProfile', '-NonInteractive', *mode, '-EncodedCommand', 'unused']


def lines(*frames):
    return b''.join(json.dumps(frame, ensure_ascii=True).encode('ascii') + b'\n' for frame in frames)


def digest(value):
    return hashlib.sha256(value).hexdigest().upper()


_MOUSE_FIXTURE = r"""
Add-Type -TypeDefinition @'
using System;
namespace ReviewInputFixture {
    public struct Message { public int Msg; public IntPtr HWnd; }
    public interface IMessageFilter { bool PreFilterMessage(ref Message message); }
    public class Size { public int Width = 4; public int Height = 4; }
    public class Form {}
    public class Control {
        public static Form Owner = new Form();
        public static Control FromHandle(IntPtr handle) { return handle.ToInt64() > 0 ? new Button() : null; }
        public Form FindForm() { return Owner; }
    }
    public class Button : Control {}
    public static class SystemInformation {
        public static int Time, X, Y, DoubleClickTime = 500;
        public static Size DoubleClickSize = new Size();
        public static int GetMessageTime() { return Time; }
        public static int GetMessagePos() { return (X & 65535) | (Y << 16); }
    }
    public static class Application {
        public static void AddMessageFilter(IMessageFilter filter) {}
    }
}
'@
"""
_MOUSE_CHECK = r"""
$state=@{last=$null;press=$null;release=$null;swallow=$false}
$filter=StartReviewMouseFilter ([ReviewInputFixture.Control]::Owner) $state
function TestMessage($kind,$handle,$time,$x=300,$y=-20) {
    [ReviewInputFixture.SystemInformation]::Time=$time
    [ReviewInputFixture.SystemInformation]::X=$x
    [ReviewInputFixture.SystemInformation]::Y=$y
    $message=[ReviewInputFixture.Message]::new()
    $message.Msg=$kind; $message.HWnd=[IntPtr]$handle
    return $filter.PreFilterMessage([ref]$message)
}
function Accept($handle) { ReviewMouseActivated $state ([IntPtr]$handle) }
if ((TestMessage 0x201 11 1000) -or (TestMessage 0x202 11 1040)) {throw 'First click dropped'}
Accept 11
if ($state.last.time -ne 1000 -or $state.last.y -ne -20) {throw 'Lost queued timestamp or screen point'}
# Layout/renderer can hold the next physical input beyond the system interval.
Start-Sleep -Milliseconds 550
if (!(TestMessage 0x201 22 1100) -or !(TestMessage 0x202 22 1130)) {throw 'New HWND took a repeated click'}
if (!(TestMessage 0x203 11 1200) -or !(TestMessage 0x202 11 1230)) {throw 'Reused HWND took a double click'}
if ((TestMessage 0x201 22 1250 310) -or (TestMessage 0x202 22 1260 310)) {throw 'Dropped an independent point'}
Accept 22
if ($state.last.x -ne 310) {throw 'Independent click did not register'}
if (TestMessage 0x100 22 1300 310) {throw 'Keyboard input filtered'}
Accept 22
if ($state.last.time -ne 1250) {throw 'Keyboard activation overwrote the mouse timestamp'}
if ((TestMessage 0x201 22 1900 310) -or (TestMessage 0x202 22 1930 310)) {throw 'Later click dropped'}
Accept 22
if ((TestMessage 0x201 22 2147483640) -or (TestMessage 0x202 22 2147483641)) {throw 'Future mouse interval dropped'}
Accept 22
if (!(TestMessage 0x201 33 -2147483630) -or !(TestMessage 0x202 33 -2147483629)) {throw 'Timestamp rollover missed'}
if (TestMessage 0x201 0 -2147483628) {throw 'Input to a non-button was discarded'}
[Console]::WriteLine('OK')
"""


class WindowTransportTests(TestCase):
    def test_command_carries_only_the_exact_static_program_metadata(self):
        src = "$lang='ko'\n# 한글\n" + _PROBE
        command = transport.windows_window_transport(args('C:\\' + 240 * 'x' + '\\powershell.exe'), src, 'bad-window')
        raw = src.encode('utf-8')
        self.assertEqual(command.preamble, base64.b64encode(raw) + b'\n')
        self.assertIn(digest(raw), command[-1])
        self.assertIn(f'[char[]]::new({len(command.preamble) - 1})', command[-1])
        self.assertIn(f'$raw.Length -ne {len(raw)}', command[-1])
        self.assertNotIn(src, command[-1])
        self.assertNotIn('ExecutionPolicy', command)
        self.assertLess(len(subprocess.list2cmdline(command).encode('utf-16-le')) // 2 + 1, 2048)
        for bad in ([], ['ignored'], ['ignored', '-Command', 'x']):
            with self.subTest(bad=bad), self.assertRaisesRegex(RecordError, 'bad-window'):
                transport.windows_window_transport(bad, src, 'bad-window')

    def test_both_clients_write_one_program_then_only_json_frames(self):
        source = "$lang='en'\n" + _PROBE
        command = transport.windows_window_transport(args('powershell'), source, 'bad-window')
        body = "한글 😀 '$(exit 93)'\nordinary"
        frame = screen('Synthetic preview', '', body, actions=(('next', 'Next'),))
        copy_frame = {'mode': 'review', 'actions': [('options', 'Options')], 'text': body}
        review_reply = {'action': 'next', 'values': [], 'selected': []}
        copy_reply = {'action': 'options', 'start': 0, 'end': 0, 'all': False, 'text': ''}
        for module, launcher, start, request, response in (
                (protected, '_launch', protected.local_window, frame, review_reply),
                (chat, 'launch', lambda: chat._client('en'), copy_frame, copy_reply)):
            with self.subTest(module=module.__name__):
                class Child:
                    stdin = io.BytesIO()
                    stdout = io.BytesIO(lines(response, response))

                    def wait(self, timeout):
                        return 0

                @contextmanager
                def run(command_arg, **kwargs):
                    self.assertIs(command_arg, command)
                    yield Child()

                with patch.object(module, launcher, return_value=(command, {})), \
                        patch.object(module.subprocess, 'Popen', run), start() as ask:
                    self.assertEqual(Child.stdin.getvalue(), command.preamble)
                    send = request if module is chat else protected._review_frame(request)
                    self.assertEqual(ask(request), response)
                    self.assertEqual(ask(request), response)
                    first, *documents = Child.stdin.getvalue().splitlines()
                    self.assertEqual(first + b'\n', command.preamble)
                    self.assertEqual([json.loads(x) for x in documents], json.loads(
                        json.dumps([send, send], ensure_ascii=True)))

    def test_plain_launch_arguments_have_no_program_write(self):
        stdin = io.BytesIO()
        transport.write_window_program(['osascript', '-e', 'program'], stdin)
        self.assertEqual(stdin.getvalue(), b'')

    def command(self, source=_PROBE, lang='en'):
        if not _PS:
            self.skipTest('PowerShell unavailable')
        return transport.windows_window_transport(args(_PS), f"$lang='{lang}'\n" + source, 'bad-window')

    def test_live_reader_retains_buffered_and_fragmented_non_executable_json(self):
        ordinary = "한글 😀 $([Console]::WriteLine('unexpected')); exit 93\nnext line"
        large = ('large 한글 😀\n' * 180_000) + ordinary
        cases = (({'mode': 'first', 'text': ordinary}, {'mode': 'large', 'text': large}),
                 ({'mode': 'source-like', 'text': _PROBE}, {'mode': 'unicode', 'text': ordinary}))
        for language, frames in zip(('ko', 'en'), cases, strict=True):
            with self.subTest(language=language):
                command = self.command(lang=language)
                wire = lines(*frames)
                self.assertGreater(len(wire), 2 * 1024 * 1024 if language == 'ko' else 100)
                with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE) as child:
                    # End the startup fragment while the reader can already buffer JSON.
                    for fragment in (command.preamble[:13], command.preamble[13:-3],
                                     command.preamble[-3:] + wire[:17], wire[17:]):
                        child.stdin.write(fragment)
                        child.stdin.flush()
                    output, errors = child.communicate(timeout=30)
                self.assertEqual((child.returncode, errors), (0, b''))
                self.assertEqual([json.loads(line) for line in output.splitlines()], [
                    {'mode': f['mode'], 'call': i, 'language': language,
                     'digest': digest(f['text'].encode('utf-8')), 'state': 'after'}
                    for i, f in enumerate(frames, 1)
                ])

    def test_live_loader_refuses_malformed_startup_and_unterminated_code(self):
        command = self.command("[Console]::WriteLine('executed')\n")
        line = command.preamble[:-1]
        raw = base64.b64decode(line, validate=True)
        altered = base64.b64encode(raw.replace(b'executed', b'replaced'))
        self.assertEqual(len(altered), len(line))
        malformed = (
            b'', line, line[:-1] + b'\n', line + b'A\n', line + b'\r\n',
            b'\xef\xbb\xbf' + line + b'\n', b'!' + line[1:] + b'\n', altered + b'\n',
            line[:-1] + b' ' + b'\n', lines({'text': "[Console]::WriteLine('not code')"}),
        )
        for index, wire in enumerate(malformed):
            with self.subTest(index=index):
                run = subprocess.run(command, input=wire, capture_output=True, timeout=15)
                self.assertEqual((run.returncode, run.stdout, run.stderr), (1, b'', b''))

    def test_live_loader_refuses_same_bytes_with_noncanonical_padding(self):
        source = "[Console]::WriteLine('executed')"
        source += ' ' * ((1 - len(("$lang='en'\n" + source).encode('utf-8'))) % 3)
        command = self.command(source)
        line = command.preamble[:-1]
        self.assertTrue(line.endswith(b'=='))
        alphabet = b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
        noncanonical = line[:-3] + bytes([alphabet[alphabet.index(line[-3]) + 1]]) + b'==\n'
        self.assertNotEqual(noncanonical, command.preamble)
        self.assertEqual(base64.b64decode(noncanonical[:-1], validate=True), base64.b64decode(line, validate=True))
        completed = subprocess.run(command, input=noncanonical, capture_output=True, timeout=15)
        self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (1, b'', b''))

    def test_live_loader_rejects_invalid_utf8_even_when_its_digest_matches(self):
        if not _PS:
            self.skipTest('PowerShell unavailable')
        command = transport.windows_window_transport(args(_PS), 'a', 'bad-window')
        argv = list(command)
        argv[-1] = argv[-1].replace(digest(b'a'), digest(b'\xff'))
        completed = subprocess.run(argv, input=b'/w==\n', capture_output=True, timeout=15)
        self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (1, b'', b''))

    def test_live_loader_exits_on_short_line_without_waiting_for_another_frame_or_eof(self):
        command = self.command("[Console]::WriteLine('executed')")
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as child:
            try:
                child.stdin.write(b'AAA\n')
                child.stdin.flush()
                self.assertEqual(child.wait(timeout=10), 1)
                self.assertEqual((child.stdout.read(), child.stderr.read()), (b'', b''))
            finally:
                if child.poll() is None:
                    child.kill()

    def test_queued_double_click_is_dropped_across_button_replacement(self):
        fixture = protected._WINDOWS_MOUSE.replace('Windows.Forms.', 'ReviewInputFixture.')
        fixture = fixture.replace('$native=$filter.GetType()', '$native=[ReviewInputFixture.SystemInformation]')
        command = self.command(_MOUSE_FIXTURE + fixture + _MOUSE_CHECK)
        completed = subprocess.run(command, input=command.preamble, capture_output=True, timeout=15)
        self.assertEqual((completed.returncode, completed.stdout.strip(), completed.stderr), (0, b'OK', b''))

    def test_live_loader_accepts_clean_eof_after_startup_without_a_document(self):
        command = self.command()
        completed = subprocess.run(command, input=command.preamble, capture_output=True, timeout=15)
        self.assertEqual((completed.returncode, completed.stdout, completed.stderr), (0, b'', b''))
