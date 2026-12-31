"""Collect an approved source privately on the device hosting Colvia."""
import base64
import json
import os
import re
from pathlib import Path, PureWindowsPath
import subprocess
import sys

from .pseudonym_limits import NAMES_COUNT
from .ui_language import ui_language, ui_text as _t
from .codec import RecordError, require
from .pseudonym_intake import INTAKE_ERROR
from .darwin_ui_brand import EDIT_MENU_PRELUDE, icon_prelude

_MAC = r'''
function text(ko,en) { return colviaLanguage === 'ko' ? ko : en; }
ObjC.import('AppKit');
// AppKit enum values are available in the SDK headers, not through JXA's bridge.
var activationAccessory = 1, widthSizable = 2;
var firstAlertButton = 1000, modalOK = 1;
var application = $.NSApplication.sharedApplication;
// Use a regular application for the ordinary-chat picker, including its
// native Go to Folder sheet and text editing responder chain.
application.setActivationPolicy(request.sourceOnly ? 0 : activationAccessory);
if (request.sourceOnly) application.finishLaunching;
colviaInstallEditMenu(application);

function ownerAlert(title, message, buttons, content, inputAction) {
    var alert = $.NSAlert.alloc.init;
    alert.icon = colviaAlertIcon();
    alert.messageText = title;
    alert.informativeText = message;
    alert.window.title = "Colvia";
    buttons.forEach(function(label) { alert.addButtonWithTitle(label); });
    if (buttons[0] === text("취소","Cancel")) alert.buttons.objectAtIndex(0).keyEquivalent = "\u001b";
    if (inputAction) alert.buttons.objectAtIndex(1).keyEquivalent = "\r";
    if (content) {
        alert.accessoryView = content;
        if (content.acceptsFirstResponder && content.isKindOfClass($.NSTextField))
            alert.window.initialFirstResponder = content;
    }
    return alert;
}

function modal(title, message, buttons, content, inputAction) {
    var alert=ownerAlert(title,message,buttons,content,inputAction);
    application.activateIgnoringOtherApps(true);
    return alert.runModal - firstAlertButton;
}

function panelWidth(ideal) {
    return Math.max(200,Math.min(ideal,$.NSScreen.mainScreen.visibleFrame.size.width-120));
}

function viewer(message) {
    var screen = $.NSScreen.mainScreen.visibleFrame.size;
    var size = $.NSMakeRect(0, 0, panelWidth(630), Math.min(screen.height * 0.45, 340));
    var scroll = $.NSScrollView.alloc.initWithFrame(size);
    var text = $.NSTextView.alloc.initWithFrame(size);
    text.string = message;
    text.font = $.NSFont.systemFontOfSize(14);
    text.textContainerInset = $.NSMakeSize(10,8);
    text.editable = false;
    text.verticallyResizable = true;
    text.maxSize = $.NSMakeSize(size.size.width, 1000000);
    text.textContainer.containerSize = $.NSMakeSize(size.size.width, 1000000);
    text.textContainer.widthTracksTextView = true;
    text.autoresizingMask = widthSizable;
    scroll.hasVerticalScroller = true;
    scroll.documentView = text;
    return scroll;
}

function run() {
    if (request.review) {
        var review = request.review;
        if (review.input !== undefined) {
            var input = $.NSTextField.alloc.initWithFrame($.NSMakeRect(0, 0, panelWidth(560), 28));
            input.stringValue = review.input;
            input.placeholderString = review.placeholder;
            input.accessibilityLabel = review.heading;
            var selected = modal(text("Colvia · 가림 확인","Colvia · Review masks"), review.heading, review.buttons, input, true);
            return JSON.stringify([selected, ObjC.unwrap(input.stringValue)]);
        }
        return JSON.stringify(modal(text("Colvia · 가림 확인","Colvia · Review masks"), review.heading, review.buttons, viewer(review.body)));
    }
    if (request.notice) {
        var lines = request.notice.split("\n");
        modal(lines.shift(), lines.join("\n").trim(), [text("확인","OK")]);
        return "null";
    }
    if (request.restore)
        return JSON.stringify(modal(text("Colvia · 검토판 원복","Colvia · Restore a review"), request.restore, [text("취소","Cancel"), text("로컬에 저장","Save locally")]) === 1);
    var scope = request.work + " · " + request.target;
    if (request.prior !== null)
        return JSON.stringify(modal(text("Colvia · 원본 승인","Colvia · Confirm the original"), scope + text("\n승인한 ", "\nApproved copy ") + request.prior
            + text(" 사본을 이 대상에 다시 사용할까요?"," · Reuse for this result?"), [text("취소","Cancel"), text("승인","Approve")]) === 1);
    var formats = ["pptx", "docx", "xlsx", "md", "txt", "csv"];
    if (request.pdf) formats.push("pdf");
    var picker = $.NSOpenPanel.openPanel;
    picker.title = text("Colvia · 원본 문서 선택","Colvia · Choose the original");
    picker.message = scope + (request.pickerHint ? "" : text("\n프로젝트 밖 원본을 선택하세요.","\nChoose an original outside the project.")) +
        text("\n원본은 이 기기에서만 읽습니다. HWP·HWPX는 Word(.docx)로 저장한 뒤 선택하세요.",
             "\nRead only on this device. Save HWP or HWPX files as Word (.docx) first.");
    picker.allowsMultipleSelection = false;
    picker.prompt = text("파일 선택","Choose file");
    if (request.initialDirectory) picker.directoryURL = $.NSURL.fileURLWithPath(request.initialDirectory);
    picker.allowedFileTypes = $(formats);
    application.activateIgnoringOtherApps(true);
    if (Number(picker.runModal) !== modalOK) return "null";
    var source = ObjC.unwrap(picker.URL.path);
    if (request.sourceOnly) return JSON.stringify([source,{},true]);
    var nameMap = Object.create(null);
    for (;;) {
        var field = $.NSSecureTextField.alloc.initWithFrame($.NSMakeRect(0, 0, panelWidth(365), 28));
        field.placeholderString = text("예: 기관 A=원래 이름","Example: Organization A=Real name");
        var answer = modal(text("Colvia · 대응표","Colvia · Names for the copy"), text("가명=원래 이름 형식으로 한 개씩 입력하세요.\n연락처만 가리려면 대응을 입력하지 않고 승인하세요.\n입력한 대응은 이 기기에만 남습니다.",
                 "Enter one name at a time as Pseudonym=Real name.\nTo mask only contact details, approve without entering names.\nThe names you enter stay on this device."), [text("취소","Cancel"), text("승인","Approve"), text("추가","Add"), text("승인 후 직접 찾기","Approve and find text")], field);
        if (answer !== 1 && answer !== 2 && answer !== 3) return "null";
        var input = ObjC.unwrap(field.stringValue);
        if (input) {
            var sep = input.indexOf("=");
            if (sep < 1 || sep === input.length - 1 || Object.keys(nameMap).length >= colviaNamesCount)
                return "null";
            var label = input.slice(0, sep);
            if (Object.prototype.hasOwnProperty.call(nameMap, label)) return "null";
            nameMap[label] = input.slice(sep + 1);
        }
        if (answer !== 2) return JSON.stringify([source, nameMap, answer === 3]);
    }
}
'''



WINDOWS_TEXT_CUE = r"""
function Set-ColviaPlaceholder($control, [string]$example) {
    try {
        if (-not ('ColviaTextCue' -as [type])) {
            Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

public static class ColviaTextCue {
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr SendMessage(IntPtr window, int message, IntPtr wParam, string text);

    [DllImport("imm32.dll"), DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern IntPtr ImmGetContext(IntPtr window);

    [DllImport("imm32.dll"), DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern bool ImmReleaseContext(IntPtr window, IntPtr context);

    [DllImport("imm32.dll", EntryPoint = "ImmGetCompositionStringW"),
        DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern int ImmGetCompositionLength(IntPtr context, int index, IntPtr buffer, int size);

    public static bool HasComposition(IntPtr window) {
        IntPtr context = ImmGetContext(window);
        if (context == IntPtr.Zero) return false;
        try {
            const int GCS_COMPSTR = 8;
            return ImmGetCompositionLength(context, GCS_COMPSTR, IntPtr.Zero, 0) > 0;
        } finally {
            ImmReleaseContext(window, context);
        }
    }
}
'@
        }
        return ([ColviaTextCue]::SendMessage($control.Handle, 0x1501, [IntPtr]1, $example) -ne [IntPtr]::Zero)
    } catch { return $false }
}
"""


_WINDOWS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Windows.Forms
function Owner-Text($ko,$en) { if ($colviaLanguage -eq 'ko') { $ko } else { $en } }
if ($null -ne $request.notice) {
    $null = [System.Windows.Forms.MessageBox]::Show($request.notice, (Owner-Text 'Colvia · 가명 사본' 'Colvia · Pseudonym copy'))
    'null'
    exit
}
""" + WINDOWS_TEXT_CUE + r"""
function Show-ColviaReview($review, [string]$title) {
    Add-Type -AssemblyName System.Drawing
    $form = [System.Windows.Forms.Form]::new()
    $icon = $null
    try {
        if ($env:COLVIA_FORM_ICON) {
            try { $icon = [Drawing.Icon]::new($env:COLVIA_FORM_ICON); $form.Icon = $icon } catch {}
        }
        $form.Text = $title
        $form.StartPosition = 'CenterScreen'
        $form.ClientSize = [Drawing.Size]::new(730,440)
        $form.MinimumSize = [Drawing.Size]::new(610,360)
        $form.AutoScaleMode = 'Dpi'
        $heading = [System.Windows.Forms.Label]::new()
        $heading.Text = $review.heading
        $heading.Dock = 'Top'
        $heading.Height = 60
        $body = [System.Windows.Forms.TextBox]::new()
        $hasInput = $null -ne $review.input
        if ($hasInput) {
            $body.Dock = 'Top'
            $body.Text = $review.input
            if (-not (Set-ColviaPlaceholder $body $review.placeholder)) {
                $heading.Text += [Environment]::NewLine + $review.placeholder
            }
        } else {
            $body.Multiline = $true
            $body.ReadOnly = $true
            $body.ScrollBars = 'Vertical'
            $body.Dock = 'Fill'
            $body.Text = $review.body -replace "(?<!`r)`n", [Environment]::NewLine
        }
        $buttons = [System.Windows.Forms.FlowLayoutPanel]::new()
        $buttons.Dock = 'Bottom'
        $buttons.FlowDirection = 'RightToLeft'
        $buttons.Height = 48
        $results = @('Cancel', 'OK', 'Yes')
        for ($index = 0; $index -lt $review.buttons.Count; $index++) {
            $button = [System.Windows.Forms.Button]::new()
            $button.Text = $review.buttons[$index]
            $button.AutoSize = $true
            $button.DialogResult = $results[$index]
            if ($index -eq 0) {
                $form.CancelButton = $button
                if (-not $hasInput) { $form.AcceptButton = $button }
            }
            if ($hasInput -and $index -eq 1) { $form.AcceptButton = $button }
            $buttons.Controls.Add($button)
        }
        $form.Controls.Add($body)
        $form.Controls.Add($buttons)
        $form.Controls.Add($heading)
        $result = $form.ShowDialog()
        $answer = [Array]::IndexOf($results, $result.ToString())
        if ($hasInput) { return ,@($answer,$body.Text) }
        return $answer
    } finally { $form.Dispose(); if ($icon) { $icon.Dispose() } }
}
if ($null -ne $request.review) {
    ConvertTo-Json -InputObject (Show-ColviaReview $request.review (Owner-Text 'Colvia · 가림 확인' 'Colvia · Review masks')) -Compress
    exit
}

if ($null -ne $request.restore) {
    $choice = [System.Windows.Forms.MessageBox]::Show($request.restore, (Owner-Text 'Colvia · 검토판 원복' 'Colvia · Restore a review'),
      [System.Windows.Forms.MessageBoxButtons]::OKCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
      [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
    if ($choice -eq [System.Windows.Forms.DialogResult]::OK) { 'true' } else { 'null' }
    exit
}
$details = $request.work + ' · ' + $request.target
if ($null -ne $request.prior) {
    $message = (Owner-Text '승인한 ' 'Approved copy ') + $request.prior + (Owner-Text ' 사본을 다음 대상에 다시 사용할까요?' ' · Reuse for this result?') + [Environment]::NewLine + $details
    $choice = [System.Windows.Forms.MessageBox]::Show($message, 'Colvia',
      [System.Windows.Forms.MessageBoxButtons]::OKCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
      [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
    if ($choice -eq [System.Windows.Forms.DialogResult]::OK) { 'true' } else { 'null' }
    exit
}
$chooser = [System.Windows.Forms.OpenFileDialog]::new()
try {
    $hint = if ($request.pickerHint) { $request.target } else {
        Owner-Text '프로젝트 밖의 원본을 선택하세요.' 'Choose a file outside the project.'
    }
    $chooser.Title = "Colvia · $hint" + (Owner-Text ' · HWP·HWPX는 Word(.docx)로 저장하세요.' ' · Save HWP or HWPX as Word (.docx) first.')
    $chooser.Filter = (Owner-Text '지원 문서|*.pptx;*.docx;*.xlsx;*.md;*.txt;*.csv' 'Supported documents|*.pptx;*.docx;*.xlsx;*.md;*.txt;*.csv')
    if ($request.pdf) { $chooser.Filter += ';*.pdf' }
    if ($request.initialDirectory) { $chooser.InitialDirectory = $request.initialDirectory }
    if ($chooser.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { 'null'; exit }
    $file = $chooser.FileName
} finally { $chooser.Dispose() }
if ($request.sourceOnly -eq $true) { ConvertTo-Json -InputObject @($file,@{},$true) -Compress; exit }
function Send-Choice {
    $answer = [System.Windows.Forms.MessageBox]::Show(
      (Owner-Text '자동 탐지가 놓친 문구를 직접 찾을까요? 필요하면 가림 화면에서 위치를 선택할 수 있습니다.' 'Find text the automatic scan missed? You can select locations in the mask review.'), (Owner-Text 'Colvia · 원본 승인' 'Colvia · Confirm the original'),
      [System.Windows.Forms.MessageBoxButtons]::YesNoCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
      [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
    if ($answer -eq [System.Windows.Forms.DialogResult]::Cancel) { 'null' }
    else { ConvertTo-Json -InputObject @($file,$names,($answer -eq [System.Windows.Forms.DialogResult]::Yes)) -Compress }
}
$names = [ordered]@{}
$nameChoice = [System.Windows.Forms.MessageBox]::Show(
  (Owner-Text '이름도 가명으로 바꿀까요? 아니요는 연락처 후보만 가립니다.' 'Change names too? Choose No to mask only the contact candidates.'), (Owner-Text 'Colvia · 대응표' 'Colvia · Names for the copy'),
  [System.Windows.Forms.MessageBoxButtons]::YesNoCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
  [System.Windows.Forms.MessageBoxDefaultButton]::Button3)
if ($nameChoice -eq [System.Windows.Forms.DialogResult]::No) {
    Send-Choice; exit
}
if ($nameChoice -ne [System.Windows.Forms.DialogResult]::Yes) { 'null'; exit }
while ($names.Count -lt __COLVIA_NAMES_COUNT__) {
    $mappingInput = @{
        heading = (Owner-Text '가명=원래 이름 형식으로 한 개씩 지정하세요. 입력한 내용은 이 기기에만 남습니다.' 'Enter a name as Pseudonym=Real name. The names you enter stay on this device.')
        input = ''
        placeholder = (Owner-Text '예: 기관 A=원래 이름' 'Example: Organization A=Real name')
        buttons = @((Owner-Text '취소' 'Cancel'), (Owner-Text '계속' 'Continue'))
    }
    $answer = Show-ColviaReview $mappingInput ((Owner-Text 'Colvia · 대응표 · ' 'Colvia · Names for the copy · ') + $details)
    if ($answer[0] -ne 1 -or -not $answer[1]) { 'null'; exit }
    $inputValue = $answer[1]
    $split = $inputValue.IndexOf('=')
    if ($split -lt 1 -or $split -eq $inputValue.Length - 1) { 'null'; exit }
    $label = $inputValue.Substring(0,$split)
    if ($names.Contains($label)) { 'null'; exit }
    $names[$label] = $inputValue.Substring($split+1)
    $choice = [System.Windows.Forms.MessageBox]::Show(
      (Owner-Text '지금까지 지정한 대응표와 이 문서를 승인할까요? 아니요를 누르면 대응을 더 추가합니다.' 'Approve these names and the selected document? Choose No to add more names.'), 'Colvia',
      [System.Windows.Forms.MessageBoxButtons]::YesNoCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
      [System.Windows.Forms.MessageBoxDefaultButton]::Button3)
    if ($choice -eq [System.Windows.Forms.DialogResult]::Yes) {
        Send-Choice; exit
    }
    if ($choice -eq [System.Windows.Forms.DialogResult]::Cancel) { 'null'; exit }
}
'null'
"""


def _command(request):
    language = ui_language()
    if sys.platform == 'darwin':
        return (['/usr/bin/osascript', '-l', 'JavaScript', '-'],
                (icon_prelude() + EDIT_MENU_PRELUDE + 'var colviaLanguage = ' + json.dumps(language) + ';\nvar colviaNamesCount = ' + str(NAMES_COUNT) + ';\nvar request = ' + request + ';\n' + _MAC).encode(),
                {'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'})
    require(sys.platform == 'win32', INTAKE_ERROR)
    from ctypes import WinDLL, create_unicode_buffer
    from ctypes.wintypes import UINT, LPWSTR

    system = create_unicode_buffer(260)
    get_directory = WinDLL('kernel32',use_last_error=True).GetSystemDirectoryW
    get_directory.argtypes, get_directory.restype = (LPWSTR, UINT), UINT
    require(0 < get_directory(system, len(system)) < len(system), INTAKE_ERROR)
    executable = Path(system.value) / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    require(executable.is_absolute() and executable.is_file(), INTAKE_ERROR)
    prelude = "$colviaLanguage = '" + language + "'\n$request = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())\n"
    command = base64.b64encode((prelude + _WINDOWS.replace('__COLVIA_NAMES_COUNT__',str(NAMES_COUNT))).encode('utf-16-le')).decode('ascii')
    from .platforms.windows_brand import window_icon

    environment = dict(os.environ, COLVIA_FORM_ICON=window_icon())
    return ([str(executable), '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', command],
            request.encode('ascii'), environment)


def _local_decision(value):
    request = json.dumps(value,ensure_ascii=True)
    try:
        argv, payload, environment = _command(request)
        result = subprocess.run(argv,input=payload,capture_output=True,check=False,env=environment)
        require(result.returncode == 0 and len(result.stdout) <= 16384, INTAKE_ERROR)
        return json.loads(result.stdout)
    except (OSError, ValueError):
        raise RecordError(INTAKE_ERROR) from None


def _picker_start_directory(value):
    error = 'scoped-git-pseudonym-picker-directory-unavailable'
    try:
        if sys.platform == 'win32':
            from .storage.windows import API, local_path

            folder = local_path(value)
            api = API()
            require(api.GetDriveTypeW(PureWindowsPath(folder).anchor) == 3, error)
            with api.ancestors(folder), api.opened(folder) as handle:
                require(api.state(handle, folder)['directory'], error)
            return folder
        from .platforms.darwin_location import filesystem
        from .platforms.posix import open_directory

        folder = Path(value)
        handle = open_directory(folder)
        try:
            require(filesystem(handle).flags & 0x1000, error)
        finally:
            os.close(handle)
        return str(folder)
    except (OSError, RecordError, ValueError):
        raise RecordError(error) from None


def choose_work_source(project, work, target, prior, *, initial_directory=None):
    """Offer another choice for a project original without reading its bytes.

    This is an early location hint only. Intake still verifies both roots,
    the file identity and the binding before creating any approval.
    """
    retry = False
    while True:
        choice = choose_source(work, project_source_hint() if retry else target, prior, source_only=True,
                               initial_directory=None if retry else initial_directory, picker_hint=retry)
        if prior is not None or not isinstance(choice, (tuple, list)) or not choice or type(choice[0]) is not str:
            return choice
        path = Path(choice[0])
        if not path.is_absolute() or '..' in path.parts or not path.is_relative_to(project):
            return choice
        retry = True


def project_source_hint():
    return _t('프로젝트 안의 원본은 AI가 읽을 수 있습니다. 프로젝트 밖에서 다시 선택하세요.',
              'Project files may be visible to agents. Choose a file outside this project.')


def choose_source(work, target, prior, *, source_only=False, initial_directory=None, picker_hint=False):
    # The CLI consumes the source path and labels on the owner's device.
    from .platforms.pdf_owner_text import available

    if initial_directory is not None:
        initial_directory = _picker_start_directory(initial_directory)
    return _local_decision({'work':work,'target':target,'prior':prior,'pdf':available(),
                            'sourceOnly':source_only,'initialDirectory':initial_directory,'pickerHint':picker_hint})


def confirm_restore(work, revision, submission, target, destination, partial):
    from .pseudonym_review_session import screen
    from .pseudonym_review_window import local_window

    body=_t(
        '{0} · {1}판\n\n저장 위치\n{2}',
        '{0} · Revision {1}\n\nSave location\n{2}').format(target, revision, destination)
    hint=_t(
        '선택한 판의 바꾼 이름을 되돌려 아래 위치에 저장합니다. 원본과 검토판은 그대로입니다.',
        'Restore names in the selected revision and save it to the location below. The original and review stay as they are.')
    if partial:
        hint+=_t(' 가린 내용은 저장한 문서에서도 가려진 채로 남습니다.', ' Masked text stays hidden in the saved document.')
    with local_window() as ask:
        details=False
        while True:
            shown=body + (_t(
                '\n\n이미 저장했다면 위 위치를 확인하고 취소한 뒤 기기에서 파일을 직접 여세요.\n\n자세히 보기\n작업 {0}\n확인값 {1}',
                '\n\nIf you already saved this file, note the location above, cancel, and open the file on this device.\n\nDetails\nWork {0}\nVerification value {1}').format(work, submission) if details else '')
            choice=ask(screen(_t('실제 이름을 복원한 문서를 저장할까요?', 'Save a copy with the original names?'),hint,shown,
                              actions=(('details',_t('자세히 보기', 'Show details') if not details else _t('상세 접기', 'Hide details')),
                                       ('save',_t('이 문서만 저장', 'Save only this document'))),
                              status=('local',_t('이 기기에만 저장', 'Save on this device only'))))
            if choice['action']!='details':
                return choice['action']=='save'
            details=not details


def review_restore_names(target, revision, text, matches, *, blocked):
    """Show review locations locally, before the separate save confirmation."""
    from bisect import bisect_right
    from collections import Counter

    from .pseudonym_review_session import screen
    from .pseudonym_review_window import local_window

    line_starts = [0, *(match.end() for match in re.finditer(r'\r\n|[\r\n\u2028\u2029]',text))]
    title = (_t('되돌릴 이름을 확인할 수 없어요', 'Some names could not be resolved') if blocked else
             _t('되돌릴 이름과 위치를 확인하세요', 'Check the names and their locations'))
    hint = (_t('아래 위치를 확인하고 검토판을 수정하세요. 이번 원복본은 저장하지 않습니다.',
               'Check these locations and revise the review. This restore will not be saved.') if blocked else
            _t('아래 표기를 전부 등록한 이름으로 되돌릴지 확인하세요. 일반 표현이면 취소하고 검토판을 수정하세요.',
               'Confirm that each expression refers to a registered name. If any are ordinary terms, cancel and revise the review.'))
    page_size = 12
    with local_window() as ask:
        if not blocked and len(matches) > page_size:
            counts = Counter(hit.label for hit in matches)
            summary = _t('{0} · {1}판 · {2:,}개 표기, {3:,}곳',
                         '{0} · Revision {1} · {2:,} names, {3:,} locations').format(
                             target,revision,len(counts),len(matches))
            rows = [_t('{0} · {1:,}곳','{0} · {1:,} locations').format(label,count)
                    for label,count in counts.items()]
            reply = ask(screen(title,hint,summary+'\n\n'+'\n'.join(rows),
                               actions=(('details',_t('적용 위치 보기','Show locations')),
                                        ('accept',_t('이 이름으로 되돌리기','Restore these names'))),
                               require_end=True))
            if reply['action'] != 'details':
                return reply['action'] == 'accept'
        for first in range(0,len(matches),page_size):
            end = min(first+page_size,len(matches))
            rows = [_t('{0} · {1}판 · 위치 {2:,}–{3:,}/{4:,}',
                       '{0} · Revision {1} · Locations {2:,}–{3:,} of {4:,}').format(
                           target,revision,first+1,end,len(matches))]
            for hit in matches[first:end]:
                line = bisect_right(line_starts,hit.start)
                column = hit.start - line_starts[line-1] + 1
                value = text[hit.start:min(hit.end,hit.start+160)]
                value = value.replace('\r\n','↵').translate(str.maketrans({
                    '\n':'↵', '\r':'↵', '\u2028':'↵', '\u2029':'↵', '\t':'⇥', '\u00a0':'⍽', '\u202f':'⍽',
                }))
                if hit.end-hit.start > 160:
                    value += '…'
                rows.append(_t('{0:,}줄 {1:,}열 · {2}','Line {0:,}, column {1:,} · {2}').format(line,column,value))
            if end == len(matches):
                actions = (() if blocked else
                           (('accept',_t('이 이름으로 되돌리기', 'Restore these names')),))
                action = 'accept'
            else:
                actions = (('next',_t('다음 위치', 'Next locations')),)
                action = 'next'
            answer = ask(screen(title,hint,'\n\n'.join(rows),actions=actions,
                                require_end=True))
            if answer['action'] != action:
                return False
    return not blocked


_MASK_KINDS = {
    'email':('이메일', 'Email'), 'phone':('전화번호', 'Phone number'), 'person':('이름', 'Name'), 'vendor':('업체', 'Company'),
    'bank':('계좌', 'Bank account'), 'business':('사업자 정보', 'Business identifier'), 'account':('계좌', 'Bank account'), 'quote':('견적 번호', 'Quote number'),
    'secret':('비밀번호·토큰·키', 'Password, token or key'),
    'label-collision':('원본에도 있던 가명 표기', 'Pseudonym also present in the original'),
}


def mask_kind(kind):
    labels = _MASK_KINDS.get(kind)
    return _t(*labels) if labels is not None else kind


_PAGE_GROUPS = 12
_PAGE_POSITIONS = 24
_VALUE_PREVIEW = 100


def confirm_masks(driver, *, decide=_local_decision):
    """Confirm all automatic groups and only the selected manual spans."""
    from .platforms.pptx_pseudonym_driver import ReviewLimit
    from .platforms.windows_pseudonym_work import COPY_LIMIT
    from .presentation import pseudonym_limit_outcome_lines

    entries = tuple(driver.groups().items())
    if entries and not _review_automatic(entries,decide):
        return None
    selected = set(getattr(driver,'review_positions',()))
    suggestions = getattr(driver, 'suggestions', ())
    if suggestions:
        _select_positions(suggestions, selected, decide, _t(
            '비밀번호, 토큰이나 민감한 번호일 수 있어요. 가릴 위치를 고르세요.',
            'Check for passwords, tokens or sensitive numbers. Choose which locations to mask.'))
    while True:
        try:
            preview = driver.preview(selected)
        except ReviewLimit as limit:
            if limit.reason != 'copy':
                raise
            # Additional masking may shorten the copy enough to fit.
            preview = None
            heading = _t(
                '가명 사본이 전송 한도 {0} KiB를 넘었습니다.',
                'The copy exceeds the {0} KiB delivery limit.').format(COPY_LIMIT // 1024)
            action_hint = (_t(
                '추가로 가릴 내용이 있다면 직접 찾아 미리보기를 다시 확인하세요. 그 외에는 취소한 뒤 원본을 구간으로 나눠 새 Work에서 선택하세요.',
                'If more text needs masking, find it and review the preview again. Otherwise cancel, split the original and choose a section in a new Work.'))
            body = '\n'.join((_t('가림을 반영한 사본은 {0:,}바이트입니다.', 'The masked copy is {0:,} bytes.').format(limit.copy_bytes),
                              *pseudonym_limit_outcome_lines(action_hint)))
            buttons = [_t('취소', 'Cancel'),_t('직접 찾기', 'Find text')]
        else:
            heading = _t('전달할 가명 사본 전체 · 수동 선택 {0:,}곳', 'Copy to send · Manual masks: {0:,}').format(len(selected))
            if selected and getattr(driver,'review_positions',()):
                heading += _t(
                    '\n이전에 선택한 가림 위치를 반영했습니다. 승인 전 미리보기를 확인하세요.',
                    '\nEarlier mask choices are applied. Review the preview before approving.')
            body = preview
            buttons = [_t('취소', 'Cancel'),_t('이 사본 승인', 'Approve this copy'),_t('직접 찾기', 'Find text')]
        action = decide({'review':{'heading':heading,'body':body,'buttons':buttons}})
        if action == 1 and preview is not None:
            return tuple(sorted(selected)),preview
        if action != len(buttons)-1:
            return None
        _manual_search(driver,selected,decide)


def _review_automatic(entries, decide):
    total = len(entries)
    count = sum(len(hits) for _,hits in entries)
    for first in range(0,total,_PAGE_GROUPS):
        page = entries[first:first+_PAGE_GROUPS]
        last = first + len(page)
        rows = []
        for number, ((kind,value), hits) in enumerate(page,first+1):
            preview = value if len(value) <= _VALUE_PREVIEW else value[:_VALUE_PREVIEW] + '…'
            rows.append(_t(
                '{0}. {1} · {2} · {3:,}곳',
                '{0}. {1} · {2} · {3:,} locations').format(number, mask_kind(kind), preview, len(hits)))
        heading = (_t(
            '가림 후보 {0:,}–{1:,} / {2:,}개 · 전체 적용 {3:,}곳\n확인한 후보 {4:,}개 · 위치를 보거나 이 목록을 확인하세요.',
            'Mask candidates {0:,}–{1:,} of {2:,} · {3:,} total locations\nReviewed: {4:,} · Show locations or confirm this list.').format(first + 1, last, total, count, first))
        buttons = [_t('취소', 'Cancel'),_t('미리보기로', 'Back to preview') if last == total else _t('확인하고 다음', 'Confirm and continue'),_t(
            '적용 위치 보기',
            'Show locations')]
        while True:
            action = decide({'review':{'heading':heading,'body':'\n\n'.join(rows),'buttons':buttons}})
            if action == 1:
                break
            if action != 2 or not _review_positions(page,first,decide):
                return False
    return True


def _review_positions(page, first, decide):
    rows = [(number,hit) for number, (_,hits) in enumerate(page,first+1) for hit in hits]
    start = 0
    while True:
        end = min(len(rows),start+_PAGE_POSITIONS)
        body = '\n\n'.join(_t(
            '위치 {0:,} · 후보 {1:,} · {2} · {3}',
            'Location {0:,} · Candidate {1:,} · {2} · {3}').format(index, number, display_review_location(hit.location), hit.passage)
                           for index,(number,hit) in enumerate(rows[start:end],start+1))
        buttons = [_t('취소', 'Cancel'),_t('후보 목록', 'Candidate list')] + ([_t('다음 위치', 'Next locations')] if end < len(rows) else [])
        heading = _t(
            '이 목록의 적용 위치 {0:,}–{1:,} / {2:,}곳',
            'Locations {0:,}–{1:,} of {2:,} in this list').format(start + 1, end, len(rows))
        answer = decide({'review':{'heading':heading,'body':body,'buttons':buttons}})
        if answer == 1:
            return True
        if answer != 2 or end == len(rows):
            return False
        start = end


def _review_input(decide, heading, buttons, *, placeholder, value=''):
    reply = decide({'review':{'heading':heading,'buttons':buttons,'input':value,'placeholder':placeholder}})
    if (type(reply) is list and len(reply) == 2 and type(reply[0]) is int and type(reply[1]) is str):
        return reply[0],reply[1]
    return 0,''


def _manual_search(driver, selected, decide):
    button,phrase = _review_input(decide,_t('가릴 문구를 한 줄로 정확히 입력하세요.', 'Enter the exact text to mask on one line.'),[_t('취소', 'Cancel'),_t(
        '찾기',
        'Find')],
                                  placeholder=_t('예: internal.example', 'Example: internal.example'))
    if button != 1 or not phrase.strip() or len(phrase.splitlines()) != 1 or any(ch in phrase for ch in '\r\n'):
        return
    hits = driver.find(phrase)
    if not hits:
        decide({'notice':_t('이 문구와 정확히 일치하는 위치가 없습니다.', 'No exact match for this text.')})
        return
    _select_positions(hits, selected, decide)


def _select_positions(hits, selected, decide, heading=''):
    from ._copydesk.text_render import indices

    for first in range(0,len(hits),_PAGE_POSITIONS):
        last = min(len(hits),first+_PAGE_POSITIONS)
        page = hits[first:last]
        positions = {number:(hit.start,hit.end) for number,hit in enumerate(page,first+1)}
        error = ''
        while True:
            page_selected = [str(number) for number,span in positions.items() if span in selected]
            body = '\n\n'.join(f'{number:,}. {"●" if positions[number] in selected else "○"} · {display_review_location(hit.location)} · {hit.passage}'
                              for number,hit in enumerate(page,first+1))
            buttons = [_t('미리보기', 'Preview'),_t('위치 선택', 'Select locations')] + ([_t('다음 위치', 'Next locations')] if last < len(hits) else [])
            action = decide({'review':{'heading':(heading+'\n' if heading else '')+_t(
                '찾은 위치 {0:,}–{1:,} / {2:,}곳',
                'Matches {0:,}–{1:,} of {2:,}').format(first + 1, last, len(hits)) + error,
                                       'body':body,'buttons':buttons}})
            if action == 2 and last < len(hits):
                break
            if action != 1:
                return
            answer,spec = _review_input(decide,_t(
                '가릴 위치의 번호를 입력하세요. 비워 두면 이 화면의 선택을 해제합니다.',
                'Enter the numbers of the locations to mask. Leave blank to clear the choices on this page.'),
                                       [_t('취소', 'Cancel'),_t('선택 반영', 'Apply selection')],placeholder=_t(
                                           '예: {0}',
                                           'Example: {0}').format(first + 1),value=','.join(page_selected))
            if answer != 1:
                continue
            try:
                requested = indices(spec.replace('–','-'),len(hits))
                require(requested <= positions.keys(), 'scoped-git-pseudonym-selection-invalid')
            except ValueError:
                error = _t(' · 현재 화면의 번호만 사용할 수 있습니다.', ' · Use only numbers from this page.')
                continue
            error = ''
            selected.difference_update(positions.values())
            selected.update(positions[number] for number in requested)


def display_review_location(location):
    """Localize Copydesk's generated location label for the window."""
    match = re.fullmatch(
        r'사본 ([0-9]+)(줄|행)(?: ([0-9]+)열)?|Copy (line|row) ([0-9]+)(?:, column ([0-9]+))?',
        location)
    if not match:
        return location
    ko_number, ko_unit, ko_column, en_unit, en_number, en_column = match.groups()
    number, column = ko_number or en_number, ko_column or en_column
    row = ko_unit == '행' or en_unit == 'row'
    label = (_t('사본 {0}번째 행', 'Copy row {0}') if row else _t('사본 {0}번째 줄', 'Copy line {0}')).format(number)
    return label + _t(' {0}번째 열', ', column {0}').format(column) if column else label


def explain_source_path_refusal(message):
    from .pseudonym_review_session import screen
    from .pseudonym_review_window import local_window

    frame = screen(
        _t('선택한 원본을 읽을 수 없어요', 'Could not read the selected original'),
        '', message, cancel_label=_t('닫기', 'Close'))
    with local_window() as ask:
        ask(frame)


def explain_mask_limit(groups, occurrences, reason, *, pages=None):
    from .presentation import pseudonym_limit_message
    from .pseudonym_review_session import screen
    from .pseudonym_review_window import local_window

    detail = []
    if groups is not None:
        detail.append(_t(
            '후보 {0:,}개와 적용 위치 {1:,}곳을 탐지했습니다.',
            'Found {0:,} candidates at {1:,} locations.').format(groups, occurrences))
    else:
        if pages is not None:
            done, total = pages
            detail.append(_t('전체 {0:,}쪽 중 {1:,}쪽까지 검사했습니다.', 'Checked {1:,} of {0:,} pages.').format(total, done))
        detail.append(_t('가림 후보를 검토하기 전에 중단했습니다.', 'Processing stopped before the mask review.'))
    with local_window() as ask:
        ask(screen(_t('가명 사본을 준비하지 못했어요', 'Could not prepare the copy'), '',
                   pseudonym_limit_message(reason,detail=' '.join(detail)),
                   cancel_label=_t('닫기', 'Close')))
