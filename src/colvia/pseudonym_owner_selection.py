"""Collect an approved source privately on the device hosting Colvia."""
import base64
import json
from pathlib import Path
import subprocess
import sys

from .codec import RecordError, require
from .pseudonym_intake import INTAKE_ERROR

_MAC = r'''
ObjC.import('AppKit');
// AppKit enum values are available in the SDK headers, not through JXA's bridge.
var activationAccessory = 1, widthSizable = 2;
var firstAlertButton = 1000, modalOK = 1;
var application = $.NSApplication.sharedApplication;
application.setActivationPolicy(activationAccessory);

function modal(title, message, buttons, content, inputAction) {
    var alert = $.NSAlert.alloc.init;
    alert.messageText = title;
    alert.informativeText = message;
    alert.window.title = "Colvia";
    buttons.forEach(function(label) { alert.addButtonWithTitle(label); });
    if (buttons[0] === "취소") alert.buttons.objectAtIndex(0).keyEquivalent = "\u001b";
    if (inputAction) alert.buttons.objectAtIndex(1).keyEquivalent = "\r";
    if (content) {
        alert.accessoryView = content;
        if (content.acceptsFirstResponder && content.isKindOfClass($.NSTextField))
            alert.window.initialFirstResponder = content;
    }
    application.activateIgnoringOtherApps(true);
    return alert.runModal - firstAlertButton;
}

function viewer(message) {
    var screen = $.NSScreen.mainScreen.visibleFrame.size;
    var size = $.NSMakeRect(0, 0, Math.min(screen.width - 100, 630), Math.min(screen.height * 0.45, 340));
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
            var input = $.NSTextField.alloc.initWithFrame($.NSMakeRect(0, 0, 560, 25));
            input.stringValue = review.input;
            input.placeholderString = review.placeholder;
            var selected = modal("Colvia · 가림 확인", review.heading, review.buttons, input, true);
            return JSON.stringify([selected, ObjC.unwrap(input.stringValue)]);
        }
        return JSON.stringify(modal("Colvia · 가림 확인", review.heading, review.buttons, viewer(review.body)));
    }
    if (request.notice) {
        var lines = request.notice.split("\n");
        modal(lines.shift(), lines.join("\n").trim(), ["확인"]);
        return "null";
    }
    if (request.restore)
        return JSON.stringify(modal("Colvia · 검토판 원복", request.restore, ["취소", "로컬에 저장"]) === 1);
    var scope = request.work + " · " + request.target;
    if (request.prior !== null)
        return JSON.stringify(modal("Colvia · 원본 승인", scope + "\n승인한 " + request.prior
            + " 사본을 이 대상에 다시 사용할까요?", ["취소", "승인"]) === 1);
    var formats = ["pptx", "docx", "xlsx", "md", "txt", "csv"];
    if (request.pdf) formats.push("pdf");
    var picker = $.NSOpenPanel.openPanel;
    picker.title = "Colvia · 원본 문서 선택";
    picker.message = scope + "\n프로젝트 밖 원본을 선택하세요. 원본은 이 기기에서만 읽습니다.\n취소하면 이 요청에서 사본을 만들거나 보내지 않습니다.";
    picker.prompt = "파일 선택";
    picker.allowedFileTypes = $(formats);
    application.activateIgnoringOtherApps(true);
    if (Number(picker.runModal) !== modalOK) return "null";
    var source = ObjC.unwrap(picker.URL.path);
    if (request.sourceOnly) return JSON.stringify([source,{},true]);
    var nameMap = Object.create(null);
    for (;;) {
        var field = $.NSSecureTextField.alloc.initWithFrame($.NSMakeRect(0, 0, 365, 25));
        field.placeholderString = "예: 기관 A=원래 이름";
        var answer = modal("Colvia · 대응표", "가명=원래 이름 형식으로 한 개씩 입력하세요.\n" +
            "연락처만 가리려면 대응을 입력하지 않고 승인하세요.\n" +
            "입력한 대응은 이 기기에만 남습니다.", ["취소", "승인", "추가", "승인 후 직접 찾기"], field);
        if (answer !== 1 && answer !== 2 && answer !== 3) return "null";
        var input = ObjC.unwrap(field.stringValue);
        if (input) {
            var sep = input.indexOf("=");
            if (sep < 1 || sep === input.length - 1 || Object.keys(nameMap).length >= 64)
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
if ($null -ne $request.notice) {
    $null = [System.Windows.Forms.MessageBox]::Show($request.notice, 'Colvia · 가명 사본')
    'null'
    exit
}
""" + WINDOWS_TEXT_CUE + r"""
function Show-ColviaReview($review, [string]$title) {
    Add-Type -AssemblyName System.Drawing
    $form = [System.Windows.Forms.Form]::new()
    try {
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
    } finally { $form.Dispose() }
}
if ($null -ne $request.review) {
    ConvertTo-Json -InputObject (Show-ColviaReview $request.review 'Colvia · 가림 확인') -Compress
    exit
}

if ($null -ne $request.restore) {
    $choice = [System.Windows.Forms.MessageBox]::Show($request.restore, 'Colvia · 검토판 원복',
      [System.Windows.Forms.MessageBoxButtons]::OKCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
      [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
    if ($choice -eq [System.Windows.Forms.DialogResult]::OK) { 'true' } else { 'null' }
    exit
}
$details = $request.work + ' · ' + $request.target
if ($null -ne $request.prior) {
    $message = '승인한 ' + $request.prior + ' 사본을 다음 대상에 다시 사용할까요?' + [Environment]::NewLine + $details
    $choice = [System.Windows.Forms.MessageBox]::Show($message, 'Colvia',
      [System.Windows.Forms.MessageBoxButtons]::OKCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
      [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
    if ($choice -eq [System.Windows.Forms.DialogResult]::OK) { 'true' } else { 'null' }
    exit
}
$chooser = [System.Windows.Forms.OpenFileDialog]::new()
try {
    $chooser.Title = '어떤 문서로 작업할까요? · 원본은 내 기기에서만 읽습니다.'
    $chooser.Filter = '지원 문서|*.pptx;*.docx;*.xlsx;*.md;*.txt;*.csv'
    if ($request.pdf) { $chooser.Filter += ';*.pdf' }
    if ($chooser.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { 'null'; exit }
    $file = $chooser.FileName
} finally { $chooser.Dispose() }
if ($request.sourceOnly -eq $true) { ConvertTo-Json -InputObject @($file,@{},$true) -Compress; exit }
function Send-Choice {
    $answer = [System.Windows.Forms.MessageBox]::Show(
      '자동 탐지가 놓친 문구를 직접 찾을까요? 필요하면 가림 화면에서 위치를 선택할 수 있습니다.', 'Colvia · 원본 승인',
      [System.Windows.Forms.MessageBoxButtons]::YesNoCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
      [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
    if ($answer -eq [System.Windows.Forms.DialogResult]::Cancel) { 'null' }
    else { ConvertTo-Json -InputObject @($file,$names,($answer -eq [System.Windows.Forms.DialogResult]::Yes)) -Compress }
}
$names = [ordered]@{}
$nameChoice = [System.Windows.Forms.MessageBox]::Show(
  '이름도 가명으로 바꿀까요? 아니요는 연락처 후보만 가립니다.', 'Colvia · 대응표',
  [System.Windows.Forms.MessageBoxButtons]::YesNoCancel, [System.Windows.Forms.MessageBoxIcon]::Question,
  [System.Windows.Forms.MessageBoxDefaultButton]::Button3)
if ($nameChoice -eq [System.Windows.Forms.DialogResult]::No) {
    Send-Choice; exit
}
if ($nameChoice -ne [System.Windows.Forms.DialogResult]::Yes) { 'null'; exit }
while ($names.Count -lt 64) {
    $mappingInput = @{
        heading = '가명=원래 이름 형식으로 한 개씩 지정하세요. 입력한 내용은 이 기기에만 남습니다.'
        input = ''
        placeholder = '예: 기관 A=원래 이름'
        buttons = @('취소', '계속')
    }
    $answer = Show-ColviaReview $mappingInput ('Colvia · 대응표 · ' + $details)
    if ($answer[0] -ne 1 -or -not $answer[1]) { 'null'; exit }
    $inputValue = $answer[1]
    $split = $inputValue.IndexOf('=')
    if ($split -lt 1 -or $split -eq $inputValue.Length - 1) { 'null'; exit }
    $label = $inputValue.Substring(0,$split)
    if ($names.Contains($label)) { 'null'; exit }
    $names[$label] = $inputValue.Substring($split+1)
    $choice = [System.Windows.Forms.MessageBox]::Show(
      '지금까지 지정한 대응표와 이 문서를 승인할까요? 아니요를 누르면 대응을 더 추가합니다.', 'Colvia',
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
    if sys.platform == 'darwin':
        return (['/usr/bin/osascript', '-l', 'JavaScript', '-'],
                ('var request = ' + request + ';\n' + _MAC).encode(),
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
    prelude = "$request = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())\n"
    command = base64.b64encode((prelude + _WINDOWS).encode('utf-16-le')).decode('ascii')
    return ([str(executable), '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', command],
            request.encode('ascii'),None)


def _local_decision(value):
    request = json.dumps(value,ensure_ascii=True)
    try:
        argv, payload, environment = _command(request)
        result = subprocess.run(argv,input=payload,capture_output=True,check=False,env=environment)
        require(result.returncode == 0 and len(result.stdout) <= 16384, INTAKE_ERROR)
        return json.loads(result.stdout)
    except (OSError, ValueError):
        raise RecordError(INTAKE_ERROR) from None


def choose_source(work, target, prior, *, source_only=False):
    # The CLI consumes the source path and labels on the owner's device.
    from .platforms.pdf_owner_text import available

    return _local_decision({'work':work,'target':target,'prior':prior,'pdf':available(),'sourceOnly':source_only})


def confirm_restore(work, revision, submission, target, destination, partial):
    from .pseudonym_review_session import screen
    from .pseudonym_review_window import local_window

    body=f'{target} · {revision}판\n\n이 기기에 저장할 위치\n{destination}'
    hint='선택한 판의 바꾼 이름을 되돌려 아래 위치에 저장합니다. 원본과 검토판은 그대로입니다.'
    if partial:
        hint+=' 〔가림〕 표시는 그대로 남습니다.'
    with local_window() as ask:
        details=False
        while True:
            shown=body + (f'\n\n자세히 보기\n작업 {work}\n확인값 {submission}' if details else '')
            choice=ask(screen('실제 이름을 복원한 문서를 저장할까요?',hint,shown,
                              actions=(('details','자세히 보기' if not details else '상세 접기'),
                                       ('save','이 문서만 저장')),
                              status=('local','이 기기에만 저장')))
            if choice['action']!='details':
                return choice['action']=='save'
            details=not details

_MASK_KINDS = {
    'email':'이메일', 'phone':'전화번호', 'person':'이름', 'vendor':'업체',
    'bank':'계좌', 'business':'사업자 정보', 'account':'계좌', 'quote':'견적 번호',
    'label-collision':'원본에도 있던 가명 표기',
}
_PAGE_GROUPS = 12
_PAGE_POSITIONS = 24
_VALUE_PREVIEW = 100
_CANCEL = '취소'


def confirm_masks(driver, *, decide=_local_decision):
    """Confirm all automatic groups and only the selected manual spans."""
    from .platforms.pptx_pseudonym_driver import ReviewLimit
    from .platforms.windows_pseudonym_work import COPY_LIMIT
    from .presentation import pseudonym_limit_outcome_lines

    entries = tuple(driver.groups().items())
    if entries and not _review_automatic(entries,decide):
        return None
    selected = set(getattr(driver,'review_positions',()))
    while True:
        try:
            preview = driver.preview(selected)
        except ReviewLimit as limit:
            if limit.reason != 'copy':
                raise
            # Additional masking may shorten the copy enough to fit.
            preview = None
            heading = f'가명 사본이 전송 한도 {COPY_LIMIT // 1024} KiB를 넘었습니다.'
            action_hint = ('추가로 가릴 내용이 있다면 직접 찾아 미리보기를 다시 확인하세요. '
                           '그 외에는 취소한 뒤 원본을 구간으로 나눠 새 Work에서 선택하세요.')
            body = '\n'.join((f'가림을 반영한 사본은 {limit.copy_bytes:,}바이트입니다.',
                              *pseudonym_limit_outcome_lines(action_hint)))
            buttons = [_CANCEL,'직접 찾기']
        else:
            heading = f'전달할 가명 사본 전체 · 수동 선택 {len(selected):,}곳'
            if selected and getattr(driver,'review_positions',()):
                heading += '\n이전에 선택한 가림 위치를 반영했습니다. 승인 전 미리보기를 확인하세요.'
            body = preview
            buttons = [_CANCEL,'이 사본 승인','직접 찾기']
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
            rows.append(f'{number}. {_MASK_KINDS.get(kind,kind)} · {preview} · {len(hits):,}곳')
        heading = (f'가림 후보 {first+1:,}–{last:,} / {total:,}개 · 전체 적용 {count:,}곳\n'
                   f'확인한 후보 {first:,}개 · 위치를 보거나 이 목록을 확인하세요.')
        buttons = [_CANCEL,'미리보기로' if last == total else '확인하고 다음','적용 위치 보기']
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
        body = '\n\n'.join(f'위치 {index:,} · 후보 {number:,} · {hit.location} · {hit.passage}'
                           for index,(number,hit) in enumerate(rows[start:end],start+1))
        buttons = [_CANCEL,'후보 목록'] + (['다음 위치'] if end < len(rows) else [])
        heading = f'이 목록의 적용 위치 {start+1:,}–{end:,} / {len(rows):,}곳'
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
    from ._copydesk.text_render import indices

    button,phrase = _review_input(decide,'가릴 문구를 한 줄로 정확히 입력하세요.',[_CANCEL,'찾기'],
                                  placeholder='예: internal.example')
    if button != 1 or not phrase.strip() or len(phrase.splitlines()) != 1 or any(ch in phrase for ch in '\r\n'):
        return
    hits = driver.find(phrase)
    if not hits:
        decide({'notice':'이 문구와 정확히 일치하는 위치가 없습니다.'})
        return
    for first in range(0,len(hits),_PAGE_POSITIONS):
        last = min(len(hits),first+_PAGE_POSITIONS)
        page = hits[first:last]
        positions = {number:(hit.start,hit.end) for number,hit in enumerate(page,first+1)}
        error = ''
        while True:
            page_selected = [str(number) for number,span in positions.items() if span in selected]
            body = '\n\n'.join(f'{number:,}. {"●" if positions[number] in selected else "○"} · {hit.location} · {hit.passage}'
                              for number,hit in enumerate(page,first+1))
            buttons = ['미리보기','위치 선택'] + (['다음 위치'] if last < len(hits) else [])
            action = decide({'review':{'heading':f'찾은 위치 {first+1:,}–{last:,} / {len(hits):,}곳' + error,
                                       'body':body,'buttons':buttons}})
            if action == 2 and last < len(hits):
                break
            if action != 1:
                return
            answer,spec = _review_input(decide,'가릴 위치의 번호를 입력하세요. 비워 두면 이 화면의 선택을 해제합니다.',
                                       [_CANCEL,'선택 반영'],placeholder=f'예: {first+1}',value=','.join(page_selected))
            if answer != 1:
                continue
            try:
                requested = indices(spec.replace('–','-'),len(hits))
                require(requested <= positions.keys(), 'scoped-git-pseudonym-selection-invalid')
            except ValueError:
                error = ' · 현재 화면의 번호만 사용할 수 있습니다.'
                continue
            error = ''
            selected.difference_update(positions.values())
            selected.update(positions[number] for number in requested)


def explain_mask_limit(groups, occurrences, reason, *, pages=None):
    from .presentation import pseudonym_limit_message
    from .pseudonym_review_session import screen
    from .pseudonym_review_window import local_window

    detail = []
    if groups is not None:
        detail.append(f'후보 {groups:,}개와 적용 위치 {occurrences:,}곳을 탐지했습니다.')
    else:
        if pages is not None:
            done, total = pages
            detail.append(f'전체 {total:,}쪽 중 {done:,}쪽까지 검사했습니다.')
        detail.append('가림 후보를 검토하기 전에 중단했습니다.')
    with local_window() as ask:
        ask(screen('가명 사본을 준비하지 못했어요', '이 기기에서 원본과 처리 범위를 확인하세요.',
                   pseudonym_limit_message(reason,detail=' '.join(detail)),
                   actions=(('close','닫기'),),status=('caution','사본을 보내지 않았어요')))
