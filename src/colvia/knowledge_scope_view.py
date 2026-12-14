"""Local search scope controls. All changes pass through a server-side preview."""
from html import escape
from .knowledge_protection import PROTECTION_UNAVAILABLE, protection_message
import re

from .knowledge_ui import encoding_help, record_label, source_group, text

LABELS = {"checked":"이번 조회에서 확인","registered":"개별 지정","paused":"검색 일시 중지됨",
          "unavailable":"이동 또는 접근 확인 필요"}
OPERATIONS = {"add":"검색에 포함","add-external":"외부 폴더 검색에 포함","remove-external":"외부 폴더 연결 해제","pause":"일시 중지","resume":"검색에 다시 포함","remove":"폴더 목록에서 빼기",
              "remove-file":"개별 문서 목록에서 빼기","exclude":"하위 폴더 제외","include":"제외 해제","later":"나중에"}


def notice_text(notice):
    # Keep saved registration notices and machine-readable results compatible.
    missed = re.fullmatch(r"미추출 ([0-9]+)건 · .+", notice)
    if missed:
        return (text(f"등록할 때 본문을 읽지 못한 문서 {missed[1]}개. "
                "PDF나 PowerPoint에서 필요한 문장을 Markdown에 옮기고 원본 제목·판·쪽 또는 슬라이드 번호를 적어 추가하세요.", f"Documents whose text could not be read when registered: {missed[1]}. "
                "Add the passages you need in a Markdown file with the original PDF or PowerPoint title, revision, and page or slide number."))
    excluded = re.fullmatch(r"등록 제외 ([0-9]+)건 · .+", notice)
    if excluded:
        if notice.endswith(" UTF-8 확인 필요"):
            return text(f"등록 제외 {excluded[1]}개. ", f"Skipped at registration: {excluded[1]}. ") + encoding_help()
        return text(notice, f"Skipped at registration: {excluded[1]}. Review the reasons in the registration preview.")
    skipped = re.fullmatch(r"폴더 ([0-9]+)건 제외 · .+", notice)
    if skipped:
        return text(notice, f"Skipped in folders: {skipped[1]}. Check file formats, permissions, and size.")
    oversized = re.fullmatch(r"한 파일의 본문 한도 초과 · 문서 ([0-9]+)개", notice)
    if oversized:
        count = oversized[1]
        return text(f"형식별 본문 한도를 넘는 문서 {count}개를 건너뛰었습니다. Markdown·텍스트는 16 MiB까지 검색하고 구간으로 엽니다. 더 큰 문서는 필요한 절을 원본 제목·위치와 함께 추가하세요.",
                    f"Skipped {count} documents over their format’s size limit. Markdown and text up to 16 MiB are searchable and open in sections. For larger files, add the relevant passages with the original title and location.")
    limit = re.fullmatch(r"폴더 문서 확인 한도 · (?:한 프로젝트에서|한 번에) 최대 ([0-9]+)건", notice)
    if limit:
        return text("폴더 목록을 한 번에 일부만 확인했습니다. 검색에서 남은 문서를 이어서 확인하거나 출처를 좁혀 보세요.",
                    "Only part of the folder list was checked at once. Continue the search or narrow the sources.")
    notices = {
        "승인한 폴더 일부가 이동했거나 접근할 수 없습니다.": "Some approved folders have moved or are inaccessible.",
        "개별 지정 문서 일부를 확인할 수 없습니다. 접근·교체·보호·조회 한도를 확인하세요.": "Some selected documents could not be checked. Check the file location, permissions, and search limits.",
    }
    return text(notice, notices.get(notice, notice))


def omission_text(reason, count):
    if reason.startswith("미추출 · "):
        return (text(f"본문을 읽지 못한 문서 {count}개. PDF나 PowerPoint의 필요한 문장을 Markdown으로 추가하세요. "
                "원본 제목·판·쪽 또는 슬라이드 번호를 함께 적어 두세요.", f"Documents whose text could not be read: {count}. Add the passages you need from the PDF or PowerPoint in Markdown. "
                "Include the original title, revision, and page or slide number."))
    messages = {
        "knowledge-document-invalid-text": encoding_help(),
        "knowledge-protected-path": text("보호된 자료는 검색 범위에 들어가지 않습니다.", "Protected material is excluded from search scope."),
        "knowledge-document-alias": text("다른 파일을 가리키는 링크는 검색하지 않습니다. 검색에 필요한 일반 문서 폴더를 선택하세요.", "Links to other files are skipped. Choose the folder that contains the documents you need."),
        "knowledge-document-unsafe": text("안전하게 열 수 없는 파일입니다. 파일 형식과 접근 권한을 확인하세요.", "The file could not be opened safely. Check its format and permissions."),
        "folder-entry-excluded": text("숨김 파일, 링크 또는 제외한 범위의 자료는 검색하지 않습니다.", "Hidden files, links, and excluded locations are skipped."),
        "knowledge-folder-format-not-selected": text("선택하지 않은 파일 형식입니다.", "This file format was not selected."),
        "folder-unavailable": text("폴더를 열 수 없습니다. 폴더 위치와 접근 권한을 확인한 뒤 다시 선택하세요.", "The folder cannot be opened. Check its location and permissions, then select it again."),
        "folder-scan-limit": text("폴더 전체를 확인하지 못했습니다. 필요한 하위 폴더를 선택해 다시 시도하세요.", "The whole folder could not be checked. Choose a subfolder and try again."),
    }
    if reason.startswith("knowledge-document-too-large"):
        return text(f"크기 제한을 넘은 문서 {count}개. 필요한 절을 별도 Markdown 문서로 추가하세요.", f"Documents beyond the size limit: {count}. Add the sections you need in a separate Markdown file.")
    if reason.startswith("knowledge-"):
        reason = messages.get(reason, text("자료를 열 수 없습니다. 파일 위치와 접근 권한을 확인하세요.", "The material cannot be opened. Check the location and access permissions."))
    else:
        reason = messages.get(reason, record_label(reason))
    return text(f"{reason} · {count}개", f"{reason} · {count} items")


def field(name,value):
    return f'<input type="hidden" name="{name}" value="{escape(value,quote=True)}">'


def operation(action, name, label, query=""):
    return ('<form method="post" action="/scope/preview">' + field("operation",action) + field("choice",name)
            + (field("q",query) if query else "") + '<button>' + label + '</button></form>')


def scope_strip(rows, selected, query, *, manage=False):
    from .knowledge_portal import link_to, scope_url
    if not rows and not manage:
        return ""
    suffix = {"q":query} if query else {}
    result = [text('<nav aria-label="검색 범위" class="scope-items"><strong>검색 범위</strong>', "<nav aria-label=\"Search scope\" class=\"scope-items\"><strong>Search scope</strong>")]
    for entry in [dict(id="",label=text("전체", "All"),status=""),*rows]:
        value=entry["id"]
        params={**suffix, "scope":value} if value else suffix
        marker=' aria-current="true"' if value==selected else ""
        label=escape(source_group(entry))
        if "count" in entry:
            label+=f' <small>{entry["count"]}{"+" if entry.get("partial") else ""}</small>'
        if entry["status"] in ("paused","unavailable"):
            label+=' <small>'+record_label(LABELS[entry["status"]])+'</small>'
        result.append(f'<a href="{link_to("/",params)}"{marker}>{label}</a>')
    if manage:
        result.append(text(f'<a class="manage" href="{scope_url(query)}">검색 범위 관리</a>', f'<a class="manage" href="{scope_url(query)}">Manage search scope</a>'))
    result.append("</nav>")
    return "".join(result)


def format_choices():
    return ('<fieldset><legend>'+text("폴더의 파일 형식", "Folder file formats")+'</legend><small>Markdown</small>'
            '<label><input type="checkbox" name="format" value="text"> '+text("텍스트 (.txt)", "Plain text (.txt)")+'</label>'
            '<label><input type="checkbox" name="format" value="json"> JSON (.json)</label></fieldset>')


def manage_page(state, preview=None, *, ticket="", error="", applied=False, query=""):
    from .knowledge_portal import brand, scope_url, search_url, shell

    scope = scope_url(query)
    back = search_url(query)
    q = field("q",query) if query else ""
    out=['<header><div>' + brand() + text('<h1>검색 범위 관리</h1>'
         '<p class="lead">연결된 프로젝트 기록은 기본으로 검색합니다.</p></div>', "<h1>Manage search scope</h1><p class=\"lead\">Connected project records are searchable by default.</p></div>"),
         text(f'<a class="button" href="{back}">검색으로 돌아가기</a></header>', f'<a class="button" href="{back}">Back to search</a></header>')]
    if error:
        messages = {
            PROTECTION_UNAVAILABLE: protection_message(text),
            "knowledge-preview-capacity": text("열린 범위 미리보기가 많습니다. 기존 미리보기 화면에서 취소한 뒤 다시 시도하세요.",
                                               "Several large scope previews are open. Cancel a preview before trying again."),
            "knowledge-catalog-limit": text("검색 범위 설정을 저장할 공간이 부족합니다. 쓸모없는 출처나 겹치는 등록을 정리한 뒤 다시 시도하세요. 기존 제외는 계속 적용됩니다.",
                                            "The saved search scope is full. Remove unused or overlapping sources and try again. Existing exclusions still apply."),
            "knowledge-scope-form-size": text("한 번에 보낼 수 있는 폴더 분량을 넘었습니다. 몇 번으로 나눠 등록하면 이전 등록에 추가됩니다.",
                                             "This folder selection is too large for one request. Add it in several submissions to keep your earlier registrations."),
        }
        message = messages.get(error, text("범위를 다시 확인해 주세요. 선택이나 프로젝트 연결이 바뀌었을 수 있습니다.",
                                           "Review the scope again. The selection or the project connection may have changed."))
        out.append(f'<p class="state-note" role="alert">{message}</p>')
    if applied:
        out.append(text('<p class="tag" role="status">검색 범위를 저장했습니다.</p>', "<p class=\"tag\" role=\"status\">Search scope saved.</p>"))
    out.append(text('<p class="secondary">로컬 검색은 AI 토큰을 쓰지 않습니다. ', "<p class=\"secondary\">Local search uses no AI tokens. "))
    if state["agent_docs"] or state["agent_work"]:
        out.append(text(f'채팅 발췌 허용 문서 {state["agent_docs"]}건 · Work {"허용" if state["agent_work"] else "미허용"}.',
                        f'Documents allowed for chat excerpts: {state["agent_docs"]} · Work {"allowed" if state["agent_work"] else "off"}.'))
    else:
        out.append(text('채팅 발췌 꺼짐.', "Chat excerpts are off."))
    out.append('</p>')
    if preview is not None:
        action=preview["operation"]
        out.append(text('<section class="scope-panel"><h2>변경 범위 확인</h2>', "<section class=\"scope-panel\"><h2>Review scope changes</h2>"))
        if action in ("add","add-external"):
            out.append(text('<p>선택한 폴더에 앞으로 추가되는 문서도 이 기기에서 검색됩니다. '
                       '채팅에 발췌를 보내려면 별도로 허용하세요.</p>', "<p>Files added later to these folders will also be searchable on this device. Allow chat excerpts separately if you want to share them.</p>"))
            checked, excluded = len(preview["include"]), len(preview["omitted"])
            if preview.get("folder_preview_partial"):
                start = preview.get("folder_preview_from",0)+1
                out.append(text(f'<p>폴더 목록 {start}번째부터 확인</p>', f'<p>Checking the folder list from item {start}</p>'))
            if preview.get("folder_preview_partial"):
                from .knowledge_ui import folder_preview_guidance
                out.append('<p class="state-note" role="status">'+folder_preview_guidance()+'</p>')
                out.append(text(f'<p>미리 확인한 자료 {checked}건 · 제외 {excluded}건</p>',
                                f'<p>Checked in this preview {checked} · Excluded: {excluded}</p>'))
            else:
                out.append(text(f'<p>포함할 자료 {checked}건 · 제외 {excluded}건</p>',
                                f'<p>Included: {checked} · Excluded: {excluded}</p>'))
            if preview["include"]:
                out.append(text('<details><summary>포함될 위치 미리보기</summary><ul>', "<details><summary>Preview included locations</summary><ul>"))
                out.extend('<li>'+escape(label)+'</li>' for label in preview["include"])
                out.append('</ul></details>')
            if preview["omitted"]:
                from collections import Counter
                out.append(text('<details open><summary>검색에서 빠진 이유와 해결 방법</summary><ul>', "<details open><summary>Why items were skipped and what to do</summary><ul>"))
                for reason,count in Counter(preview["omitted"]).items():
                    out.append('<li>'+escape(omission_text(reason,count))+'</li>')
                out.append('</ul></details>')
        elif action in ("remove","remove-file","remove-external"):
            out.append(text('<p>목록에서 빼도 원본 파일은 삭제되지 않습니다. 다른 출처에 지정된 자료는 그 출처에서 계속 검색될 수 있습니다.</p>', "<p>The files stay on your device. Documents included through another source can still appear in search.</p>"))
            if preview["remaining"]:
                out.append(text('<p>남는 출처 · ', "<p>Still searchable via · ")+escape(", ".join(record_label(name) for name in preview["remaining"]))+'</p>')
        elif action in ("pause","exclude"):
            out.append(text('<p>이 범위는 로컬 검색과 이후 채팅 발췌에서 제외됩니다. 하위 자료의 기존 발췌 허용도 해제됩니다.</p>', "<p>This scope will be excluded from local search and future chat excerpts. Existing excerpt approvals within it will be revoked.</p>"))
        if action not in ("remove-file","remove-external"):
            out.append('<p>'+escape(" · ".join(preview["choices"]))+'</p>')
        if preview.get("previous_pages") or preview.get("folder_preview_next") is not None:
            out.append('<form class="scope-actions" method="post" action="/scope/preview-page">'+field("ticket",ticket)+q)
            if preview.get("previous_pages"):
                out.append(text('<button name="direction" value="previous">앞 자료 보기</button>',
                                '<button name="direction" value="previous">Previous preview page</button>'))
            if preview.get("folder_preview_next") is not None:
                out.append(text('<button name="direction" value="next">다음 자료 보기</button>',
                                '<button name="direction" value="next">Next preview page</button>'))
            out.append('</form>')
        out.append('<div class="scope-actions"><form method="post" action="/scope/commit">'
                   +field("ticket",ticket)+q+'<button class="primary">'+record_label(OPERATIONS[action])+'</button></form>'
                   +'<form method="post" action="/scope/cancel">'+field("ticket",ticket)+q
                   +text('<button>취소</button>', '<button>Cancel</button>')+'</form></div></section>')
        return shell("".join(out), ticket=ticket, query=query)
    if state["first"] and any(item["suggested"] for item in state["choices"]):
        out.append(text('<section class="scope-panel"><h2>이 프로젝트에서 어떤 문서를 함께 검색할까요?</h2>'
                   '<p>후보의 이름을 먼저 확인하세요. 선택한 범위는 확인한 뒤에만 검색에 포함됩니다.</p>', "<section class=\"scope-panel\"><h2>Which documents should be searchable in this project?</h2><p>Review the suggested names. The selected scope is added when you confirm.</p>"))
        out.append(operation("later","추천 나중에 보기",text("나중에", "Later"),query))
        out.append('</section>')
    out.append(text(f'<section class="scope-panel"><h2>현재 출처</h2><p><a href="{scope}">지금 다시 확인</a></p><ul class="scope-list">', f'<section class="scope-panel"><h2>Current sources</h2><p><a href="{scope}">Check now</a></p><ul class="scope-list">'))
    for row in state["sources"]:
        name=escape(source_group(row))
        suffix='+' if row.get("partial") else ''
        status=record_label(LABELS[row["status"]]) if row["status"] in LABELS else text("현재 프로젝트 기록", "Current project records")
        out.append(f'<li><strong>{name}</strong> <small>{row["count"]}{suffix}{text("건", "")} · {status}</small>')
        if row.get("external"):
            out.append('<small> · '+text("프로젝트 외부 · 로컬 검색", "Outside project · local search")+'</small>')
            out.append('<details><summary>'+text("폴더 위치", "Folder location")+'</summary><p>'
                       +escape(row["location"])+'</p></details>')
            out.append(operation("remove-external",row["id"],record_label(OPERATIONS["remove-external"]),query))
        elif row["id"].startswith("folder-"):
            selected="resume" if row["status"]=="paused" else "pause"
            out.append('<div class="scope-actions">'+operation(selected,row["label"],record_label(OPERATIONS[selected]),query)
                       +operation("remove",row["label"],text("목록에서 빼기", "Remove from list"),query)+'</div>')
        if row.get("formats"):
            out.append('<small>'+escape(", ".join(row["formats"]))+'</small>')
        out.append('</li>')
    out.append('</ul>')
    for notice in state["notices"]:
        out.append('<p class="secondary">'+escape(notice_text(notice))+'</p>')
    if state["direct"]:
        out.append(text('<details><summary>개별 지정 문서</summary><ul class="scope-list">', "<details><summary>Individually selected documents</summary><ul class=\"scope-list\">"))
        for row in state["direct"]:
            out.append('<li>'+escape(row["label"])+operation("remove-file",row["id"],text("목록에서 빼기", "Remove from list"),query)+'</li>')
        out.append('</ul></details>')
    out.append(text('</section><section class="scope-panel"><h2>검색에 포함할 자료</h2>', "</section><section class=\"scope-panel\"><h2>Choose what to include</h2>"))
    out.append('<form method="post" action="/scope/preview">'+field("operation","add")+q)
    for row in state["choices"][:64]:
        picked=' checked' if row["path"] in state["preferred"] else ""
        suffix=text(" · 추천", " · Suggested") if row["suggested"] else ""
        out.append('<label class="scope-option"><input type="checkbox" name="choice" value="'
                   +escape(row["path"],quote=True)+'"'+picked+'><span>'+escape(row["path"]+suffix)+'</span></label>')
    if len(state["choices"])>64:
        out.append(text('<p>목록에 보이지 않는 폴더는 아래에 경로를 입력해 추가하세요.</p>',
                        '<p>To add a folder missing from this list, enter its path below.</p>'))
    out.append(text('<label>이 프로젝트의 다른 하위 폴더 <input name="choice" maxlength="240" '
                    'placeholder="예: artifacts/reports"></label>', '<label>Another subfolder in this project '
                    '<input name="choice" maxlength="240" placeholder="Example: artifacts/reports"></label>'))
    out.append(format_choices()+'<button class="primary">'+text("선택 범위 미리보기","Preview selection")+'</button></form></section>')
    out.append('<section class="scope-panel"><h2>'+text("프로젝트 외부 폴더 추가","Add a folder outside this project")+'</h2><p>'
               +text("파일 관리자에서 필요한 폴더의 전체 경로를 복사해 붙여넣으세요. 이 프로젝트의 로컬 검색에만 포함됩니다.",
                     "Copy the full path of the folder you need from your file manager. This adds it to local search for this project.")+'</p>'
               +'<form method="post" action="/scope/preview">'+field("operation","add-external")+q+'<label>'
               +text("폴더의 전체 경로", "Full folder path")+' <input name="choice" maxlength="1024" required></label>'
               +format_choices()+'<button>'+text("외부 폴더 미리보기", "Preview external folder")+'</button></form></section>')
    out.append(text('<section id="scope-exclusions" class="scope-panel"><h2>하위 폴더 제외</h2>'
               '<p>선택한 상위 폴더에 포함돼 있어도 이 하위 폴더는 검색에서 제외합니다.</p>', "<section id=\"scope-exclusions\" class=\"scope-panel\"><h2>Subfolder exclusions</h2><p>This subfolder is skipped even if its parent is included in search.</p>"))
    if state["subfolders"]:
        out.append('<form method="post" action="/scope/preview">'+field("operation","exclude")+q
                   +text('<label>하위 폴더 <select name="choice">', "<label>Subfolder <select name=\"choice\">"))
        for name in state["subfolders"]:
            label=escape(name,quote=True)
            out.append(f'<option value="{label}">{label}</option>')
        out.append(text('</select></label> <button>제외 미리보기</button></form>', "</select></label> <button>Preview exclusion</button></form>"))
    out.append(text('<details><summary>다른 하위 폴더 지정</summary><form method="post" action="/scope/preview">', "<details><summary>Choose another subfolder</summary><form method=\"post\" action=\"/scope/preview\">")
               +field("operation","exclude")+q+text('<label>프로젝트 기준 하위 폴더 '
               '<input name="choice" required maxlength="240" placeholder="예: docs/internal"></label> '
               '<button>제외 미리보기</button></form></details>', "<label>Subfolder relative to the project <input name=\"choice\" required maxlength=\"240\" placeholder=\"Example: docs/internal\"></label> <button>Preview exclusion</button></form></details>"))
    for name in state["exclusions"]:
        out.append('<p>'+escape(name)+'</p>'+operation("include",name,text("제외 해제", "Undo exclusion"),query))
    out.append("</section>")
    return shell("".join(out))
