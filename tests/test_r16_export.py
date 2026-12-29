"""In-memory export names and native review legends without opening a file picker."""

from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from colvia import pseudonym_chat
from colvia.platforms.darwin_copy_review import MAC
from colvia.platforms.windows_copy_review import _WINDOWS_SOURCE
from colvia.pseudonym_chat_store import Approved
from test_native_copy_review_continuation import mac_functions, windows_function


CODE = 'fe0ab1234567'
KEY = '1' * 64
TEXT = '# Synthetic heading\n\nRead only.'


class MemoryCopyStore:
    def __init__(self, path):
        self.copy = Approved(KEY, path.parent, path, CODE, TEXT, {})

    def select(self, path):
        return TEXT.encode()

    def approve(self, path, source, document):
        self.copy = Approved(KEY, path.parent, path, document.code, document.text, document.mapping)
        return self.copy

    def load(self, commitment, *, local=False):
        if commitment != self.copy.commitment or not local:
            raise AssertionError('Unexpected approval read')
        return self.copy

    def recent(self):
        return [(0, self.copy.commitment)]


class ReviewExportTests(unittest.TestCase):
    def test_markdown_save_name_in_fresh_and_reopened_bilingual_chat(self):
        for language in ('ko', 'en'):
            for opening in ('fresh', 'commitment', 'recent'):
                with self.subTest(language=language, opening=opening):
                    path = Path.cwd() / 'synthetic-private-basename.MD'
                    store = MemoryCopyStore(path)
                    settings = {
                        'fresh': {'select': lambda *args, **kwargs: (str(path),)},
                        'commitment': {'commitment': KEY},
                        'recent': {'recent': True},
                    }[opening]
                    self.check_session(store, language, settings, '.md')

    def test_other_approved_sources_keep_text_save_names(self):
        for suffix in ('.txt', '.docx', '.xlsx', '.pptx', '.csv', '.pdf'):
            with self.subTest(suffix=suffix):
                store = MemoryCopyStore(Path.cwd() / ('synthetic-original' + suffix))
                self.check_session(store, 'en', {'commitment': KEY}, '.txt')

    def check_session(self, store, language, settings, extension):
        steps = [('approved', 'reviewSave'), ('confirmSave', 'back'), ('approved', 'cancel')]
        if settings.get('recent'):
            steps.insert(0, ('recent', 'openCopy'))
        pending = iter(steps)

        def send(page):
            mode, action = next(pending)
            self.assertEqual(page['mode'], mode)
            self.assertEqual(page['text'], TEXT)
            if mode in ('approved', 'confirmSave'):
                self.assertEqual(page['saveName'], f'colvia-copy-{store.copy.code[:6]}{extension}')
            self.assertIn(action, dict(page['actions']))
            return dict(action=action, start=0, end=0, all=False, text='')

        with patch('colvia.ui_language.ui_language', return_value=language), \
                patch.object(pseudonym_chat, 'ui_language', return_value=language), \
                patch.object(pseudonym_chat, 'review', return_value=True), \
                patch.object(pseudonym_chat.exports, 'save') as save:
            self.assertEqual(pseudonym_chat.session(store, send, **settings)['status'], 'approved')
            save.assert_not_called()
        self.assertIsNone(next(pending, None))

    def test_mac_picker_receives_a_generated_name_and_preferred_extension(self):
        start = MAC.index('function pickFile(')
        stop = MAC.index('ObjC.registerSubclass', start)
        self.run_js(MAC[start:stop], r"""
const picker={runModal:0};
const $=Object.assign(value=>value,{NSSavePanel:{savePanel:picker}});
for (const [language,title] of [['ko','새 파일로 저장'],['en','Save as a new file']]) {
    global.text=(ko,en)=>language==='ko' ? ko : en;
    for (const extension of ['md','txt']) {
        const name='colvia-copy-fe0ab1.'+extension;
        assert.equal(pickFile({mode:'confirmSave',saveName:name},{},true),null);
        assert.equal(picker.nameFieldStringValue,name);
        assert.equal(picker.allowedFileTypes[0],extension);
        assert.equal(picker.title,title);
    }
    pickFile({mode:'restored'},{},true);
    assert.equal(picker.nameFieldStringValue,'colvia-reply.md');
    assert.deepEqual(picker.allowedFileTypes,['txt','md']);
    assert.throws(()=>pickFile({mode:'confirmSave',saveName:'private/original.md'},{},true),/filename/);
    assert.equal(picker.nameFieldStringValue,'colvia-reply.md');
}
""")

    def test_windows_default_extension_and_safe_frame_allowlist(self):
        picker = windows_function('PickSave')
        self.assertIn(r"if ($picker.FileName -cmatch '\Acolvia-copy-[0-9a-f]{6}\.md\z') { $picker.DefaultExt='md' }", picker)
        self.assertIn(r'copy-[0-9a-f]{6}\.(?:txt|md)|reply-[0-9a-f]{6}\.md', windows_function('CheckFrame'))

    def test_windows_checks_generated_save_names_in_chat_and_keeps_reply_rule(self):
        shell = shutil.which('pwsh') or shutil.which('powershell')
        if not shell:
            self.skipTest('PowerShell is unavailable')
        source = "\n".join(map(windows_function, ('Boundary', 'ValidRange', 'CheckFrame'))) + r"""
$ErrorActionPreference='Stop'
$frame=@{mode='confirmSave'; text='# Synthetic'; hint='Review'; title='Save';
 actions=@(@('cancel','Back'),@('save','Save')); marks=@(); focus=@(0,0)}
foreach ($name in 'colvia-copy-fe0ab1.txt','colvia-copy-fe0ab1.md','colvia-reply-fe0ab1.md') {
 $frame.saveName=$name
 CheckFrame $frame
}
foreach ($name in 'source.md','folder/colvia-copy-fe0ab1.md','colvia-copy-fe0ab1.pdf','colvia-reply-fe0ab1.txt') {
 $frame.saveName=$name
 $rejected=$false
 try { CheckFrame $frame } catch { $rejected=$_.Exception.Message -ceq 'filename' }
 if (!$rejected) {throw 'An unsupported output name was accepted'}
}
'checked'
"""
        result = subprocess.run(
            [shell, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', source],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'checked')

    def test_review_legends_follow_each_palette_and_keep_room_to_wrap(self):
        legend = mac_functions('reviewColorLegend', 'makeHint')
        self.assertIn('노랑 금액·업무 정보', legend)
        self.assertIn('purple: skipped', legend)
        self.assertIn('legendHeight=labelHeight(reviewLegend,w-44)', MAC)
        self.assertIn('conflict:$.NSColor.systemBlueColor', MAC)
        windows_legend = windows_function('ReviewColorLegend')
        self.assertIn('노랑 금액·업무 정보', windows_legend)
        self.assertIn('purple: skipped', windows_legend)
        self.assertIn('Underlines mark masks. Bold text marks other review highlights.', windows_legend)
        self.assertIn('excepted = [Drawing.Color]::FromArgb(227,199,255)', _WINDOWS_SOURCE)
        self.assertIn('conflict = [Drawing.Color]::FromArgb(178,215,255)', _WINDOWS_SOURCE)
        self.assertIn('business:$.NSColor.systemYellowColor', MAC)
        self.assertIn('business = [Drawing.Color]::FromArgb(255,232,145)', _WINDOWS_SOURCE)
        self.assertIn("'business'", windows_function('SelectMarker'))
        for description in (legend, windows_legend):
            self.assertIn('yellow: amounts and business details', description)
            self.assertNotIn('amount or comparison', description)
        arrangement = windows_function('Arrange {')
        self.assertIn('@($heading,$hint,$reviewLegend)', arrangement)
        self.assertIn('$label.GetPreferredSize([Drawing.Size]::new($w,0)).Height', arrangement)

    def run_js(self, source, probes):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node is unavailable')
        result = subprocess.run(
            [node], input="const assert=require('node:assert/strict');\n" + source + probes,
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
