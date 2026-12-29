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
    from .knowledge_portal import english_count, link_to, scope_url
    if not rows and not manage:
        return ""
    suffix = {"q":query} if query else {}
    result = [text('<nav aria-label="검색 범위" class="scope-items"><strong>검색 범위</strong>', "<nav aria-label=\"Search scope\" class=\"scope-items\"><strong>Search scope</strong>")]
    for entry in [dict(id="",label=text("전체", "All"),status=""),*rows]:
        value=entry["id"]
        params={**suffix, "scope":value} if value else suffix
        marker=' aria-current="true"' if value==selected else ""
        label=escape(source_group(entry))
        if "count" in entry and entry["status"] not in ("paused","unavailable"):
            n = entry["count"]
            if selected and value!=selected:
                size = text("미조회", "Not searched")
            elif entry.get("partial") and not n:
                size = text("집계 미완료", "Count incomplete")
            else:
                if value=="work":
                    size = text(f"{n}건",f"{n} listed")
                elif value=="files":
                    size = text(f"등록 {n}개",f"{n} registered")
                else:
                    size = text(f"문서 {n}개",english_count(n,"document"))
                if entry.get("partial"):
                    size = text(size+" 이상","at least "+size)
            label += f' <small>· {size}</small>'
        if entry["status"] in ("paused","unavailable"):
            label+=' <small>'+record_label(LABELS[entry["status"]])+'</small>'
        result.append(f'<a href="{link_to("/",params)}"{marker}>{label}</a>')
    if manage:
        result.append(text(f'<a class="manage" href="{scope_url(query)}">검색 범위 관리</a>', f'<a class="manage" href="{scope_url(query)}">Manage search scope</a>'))
    result.append("</nav>")
    if manage:
        result.append('<p class="secondary">'+text(
            "검색과 읽기는 이 기기에서만 이루어집니다. 에이전트가 직접 발췌하려면 따로 허용해야 합니다.",
            "Search and reading stay on this device. Agents need separate permission to retrieve excerpts.")+'</p>')
    return "".join(result)


def format_choices(selected=(), *, invalid=""):
    fields = [("text",text("텍스트 (.txt)", "Plain text (.txt)")),("json","JSON (.json)")]
    return ('<fieldset class="scope-file-formats"><legend>'+text("폴더의 파일 형식", "Folder file formats")+'</legend>'
            +'<small>'+text("Markdown 기본 포함","Markdown is included")+'</small>'
            + "".join('<label><input type="checkbox" name="format" value="'+key+'"'
                      + (' checked' if key in selected else '') + (invalid if index==0 else '')
                      + '> '+label+'</label>' for index,(key,label) in enumerate(fields)) + '</fieldset>')


def path_control(label, name, draft, *, placeholder="", maxlength=240, invalid=""):
    return (f'<label for="{name}">{label}</label> <input id="{name}" type="text" name="path" maxlength="{maxlength}" '
            f'value="{escape(draft,quote=True)}" placeholder="{placeholder}"{invalid}>')


def manage_page(state, preview=None, *, project_name="", ticket="", error="", applied=False, cancelled=False, query="", draft=None):
    from .knowledge_portal import brand, scope_url, search_url, shell

    scope = scope_url(query)
    back = search_url(query)
    q = field("q",query) if query else ""
    draft = draft or {}
    operation_name = draft.get("operation")
    format_error = error=="knowledge-folder-format"
    field_focus = ""
    if operation_name:
        field_focus = ' aria-invalid="true" aria-describedby="scope-problem" autofocus' if error else ' autofocus'

    operations = {name: draft if operation_name==name else {} for name in ("add","add-external","exclude")}
    feedback = ""
    project = '<p>'+escape(project_name)+'</p>' if project_name else ""
    out=['<header><div>' + brand() + project + text('<h1>검색 범위 관리</h1>'
         '<p class="lead">연결된 프로젝트 기록은 기본으로 검색합니다.</p></div>', "<h1>Manage search scope</h1><p class=\"lead\">Connected project records are searchable by default.</p></div>"),
         text(f'<a class="button" href="{back}">검색으로 돌아가기</a></header>', f'<a class="button" href="{back}">Back to search</a></header>')]
    if error:
        messages = {
            PROTECTION_UNAVAILABLE: protection_message(text),
            "knowledge-selection-limit-exclude": text("제외할 하위 폴더의 경로를 입력하거나 목록에서 고르세요.",
                                                      "Enter a subfolder path to exclude, or choose it from the list."),
            "knowledge-selection-limit-add-external": text("검색할 외부 폴더의 전체 경로를 입력하세요.",
                                                           "Enter the full path to the external folder you want to search."),
            "knowledge-selection-limit": text("검색에 포함할 폴더를 고르거나 하위 폴더 경로를 입력하세요.",
                                              "Choose a folder or enter a subfolder path to include in search."),
            "knowledge-scope-relative-path": text("프로젝트를 기준으로 한 하위 폴더 경로를 입력하세요. 예를 들어 docs/reports처럼 적으세요.",
                                                  "Enter a subfolder path relative to the project. For example, enter docs/reports."),
            "knowledge-scope-external-absolute": text("외부 폴더의 전체 경로를 입력하세요. 파일 관리자에서 폴더 경로를 복사할 수 있습니다.",
                                                       "Enter the full path to the external folder. You can copy it from your file manager."),
            "windows-local-path-required": text("이 컴퓨터의 로컬 드라이브에 있는 폴더의 전체 경로를 입력하세요. 네트워크 경로는 사용할 수 없습니다.",
                                                "Enter the full path to a folder on this computer’s local drive. Network paths cannot be used."),
            "windows-path-noncanonical": text("파일 관리자에서 폴더 경로를 다시 복사해 붙여넣으세요.",
                                              "Copy the folder path from File Explorer and paste it again."),
            "windows-path-alias": text("파일 관리자에서 실제 문서 폴더를 찾아 경로를 다시 복사하세요.",
                                        "In File Explorer, find the actual documents folder and copy its path again."),
            "knowledge-scope-permission-denied": text("검색 범위를 바꾸는 데 필요한 접근 권한이 없습니다. 폴더와 프로젝트의 권한을 확인한 뒤 새 미리보기를 여세요.",
                                                       "The search scope could not be changed because access was denied. Check the folder and project permissions, then open a new preview."),
            "knowledge-selection-folder-unavailable": text("폴더를 열 수 없습니다. 이름과 위치, 읽기 권한을 확인하고 다시 미리보기 하세요.",
                                                            "This folder cannot be opened. Check its name, location, and read permissions, then preview again."),
            "knowledge-selection-folder-outside-project": text("이 위치는 외부 검색 범위로 사용할 수 없습니다. 프로젝트 안의 폴더는 위에서 고르고, 외부에서는 필요한 일반 문서 폴더만 지정하세요.",
                                                                "This location cannot be added as an external source. Choose project folders above, or choose a specific local document folder outside the project."),
            "knowledge-protected-path": text("보호된 위치는 검색에 포함할 수 없습니다. 필요한 일반 문서가 있는 별도 폴더를 고르세요.",
                                              "Protected locations cannot be included in search. Choose a separate folder with the documents you need."),
            "knowledge-document-alias": text("다른 위치를 가리키는 경로는 검색에 포함할 수 없습니다. 실제 문서가 있는 일반 폴더를 고르세요.",
                                               "A path that points elsewhere cannot be included in search. Choose the folder that contains the documents."),
            "knowledge-selection-stale": text("미리보기 뒤 범위나 자료가 바뀌었습니다. 현재 범위를 다시 확인하고 새 미리보기를 여세요.",
                                                "The scope or files changed after preview. Choose the current sources and create a new preview."),
            "knowledge-folder-format": text("파일 형식을 다시 선택하세요. Markdown은 기본이며 텍스트와 JSON을 추가할 수 있습니다.",
                                              "Choose file formats again. Markdown is included. You can also select plain text and JSON."),
            "knowledge-scope-unknown-source": (text("검색에 포함한 폴더의 하위 폴더만 제외할 수 있습니다. 현재 출처 아래에 있는 폴더를 선택하세요.",
                                                     "Choose a subfolder beneath a folder currently included in search.")
                                               if operation_name=="exclude" else
                                               text("이 출처가 현재 검색 범위에 없습니다. 아래 출처 목록에서 다시 선택하세요.",
                                                    "This source is no longer in the search scope. Choose from the current sources below.")),

            "knowledge-preview-capacity": text("열린 범위 미리보기가 많습니다. 기존 미리보기 화면에서 취소한 뒤 다시 시도하세요.",
                                               "Several large scope previews are open. Cancel a preview before trying again."),
            "knowledge-catalog-limit": text("검색 범위 설정을 저장할 공간이 부족합니다. 쓸모없는 출처나 겹치는 등록을 정리한 뒤 다시 시도하세요. 기존 제외는 계속 적용됩니다.",
                                            "The saved search scope is full. Remove unused or overlapping sources and try again. Existing exclusions still apply."),
            "knowledge-scope-form-size": text("한 번에 보낼 수 있는 폴더 분량을 넘었습니다. 몇 번으로 나눠 등록하면 이전 등록에 추가됩니다.",
                                             "This folder selection is too large for one request. Add it in several submissions to keep your earlier registrations."),
        }
        key = error
        if error=="knowledge-selection-limit" and operation_name in ("exclude","add-external"):
            key += "-"+operation_name
        message = messages.get(key, text("범위를 다시 확인해 주세요. 선택이나 프로젝트 연결이 바뀌었을 수 있습니다.",
                                           "Review the scope again. The selection or the project connection may have changed."))
        focus = "" if operation_name else ' tabindex="-1" autofocus'
        feedback = f'<p id="scope-problem" class="state-note" role="alert"{focus}>{message}</p>'
        if not operation_name:
            out.append(feedback)
    if cancelled:
        focus = "" if operation_name else ' tabindex="-1" autofocus'
        feedback = (f'<p id="scope-cancelled" class="state-note" role="status"{focus}>'
                    +text("미리보기를 닫았습니다. 검색 범위는 그대로입니다.",
                          "Preview closed. The search scope is unchanged.")+'</p>')
        if not operation_name:
            out.append(feedback)
    if applied and applied!="exclude":
        out.append(text('<p class="tag" role="status" tabindex="-1" autofocus>검색 범위를 저장했습니다.</p>',
                        '<p class="tag" role="status" tabindex="-1" autofocus>Search scope saved.</p>'))
    out.append(text('<p class="secondary">로컬 검색은 AI 토큰을 쓰지 않습니다. ', "<p class=\"secondary\">Local search uses no AI tokens. "))
    if state["agent_docs"] or state["agent_work"]:
        out.append(text(f'채팅 발췌 허용 문서 {state["agent_docs"]}건 · Work {"허용" if state["agent_work"] else "미허용"}.',
                        f'Documents allowed for chat excerpts: {state["agent_docs"]} · Work {"allowed" if state["agent_work"] else "off"}.'))
    else:
        out.append(text("에이전트의 발췌는 꺼져 있습니다. 직접 고른 구절은 원문과 권한을 확인한 뒤 복사할 수 있습니다.",
                        "Agent excerpts are off. You can still select and copy passages after source and permission checks."))
    out.append('</p>')
    if preview is not None:
        action=preview["operation"]
        out.append('<section class="scope-panel"><h2 tabindex="-1" autofocus>'
                   +text("변경 범위 확인","Review scope changes")+'</h2>')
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
    # Keep suggestions and their preview action together on the first visit.
    first = state["first"] and any(item["suggested"] for item in state["choices"])
    listing = []
    listing.append(text(f'<section class="scope-panel"><h2>현재 출처</h2><p><a href="{scope}">지금 다시 확인</a></p><ul class="scope-list">', f'<section class="scope-panel"><h2>Current sources</h2><p><a href="{scope}">Check now</a></p><ul class="scope-list">'))
    for row in state["sources"]:
        name=escape(source_group(row))
        amount = text(f"{row['count']}건",str(row["count"]))
        if row.get("partial"):
            amount = amount+text(" 이상"," or more") if row["count"] else text("집계 미완료","Count incomplete")
        status=record_label(LABELS[row["status"]]) if row["status"] in LABELS else text("현재 프로젝트 기록", "Current project records")
        listing.append(f'<li><strong>{name}</strong> <small>{amount} · {status}</small>')
        if row.get("external"):
            listing.append('<small> · '+text("프로젝트 외부 · 로컬 검색", "Outside project · local search")+'</small>')
            listing.append('<details><summary>'+text("폴더 위치", "Folder location")+'</summary><p>'
                       +escape(row["location"])+'</p></details>')
            listing.append(operation("remove-external",row["id"],record_label(OPERATIONS["remove-external"]),query))
        elif row["id"].startswith("folder-"):
            selected="resume" if row["status"]=="paused" else "pause"
            listing.append('<div class="scope-actions">'+operation(selected,row["label"],record_label(OPERATIONS[selected]),query)
                       +operation("remove",row["label"],text("목록에서 빼기", "Remove from list"),query)+'</div>')
        if row.get("formats"):
            listing.append('<small>'+escape(", ".join(row["formats"]))+'</small>')
        listing.append('</li>')
    listing.append('</ul>')
    for notice in state["notices"]:
        listing.append('<p class="secondary">'+escape(notice_text(notice))+'</p>')
    if state["direct"]:
        listing.append(text('<details><summary>개별 지정 문서</summary><ul class="scope-list">', "<details><summary>Individually selected documents</summary><ul class=\"scope-list\">"))
        for row in state["direct"]:
            listing.append('<li>'+escape(row["label"])+operation("remove-file",row["id"],text("목록에서 빼기", "Remove from list"),query)+'</li>')
        listing.append('</ul></details>')
    listing.append("</section>")
    if not first:
        out.extend(listing)
    out.append('<section class="scope-panel">')
    if first:
        out.append(text("<h2>이 프로젝트에서 어떤 문서를 함께 검색할까요?</h2>"
                        "<p>후보의 이름을 먼저 확인하세요. 선택한 범위를 미리 보고 확인한 뒤에만 검색에 포함됩니다.</p>",
                        "<h2>Which documents should be searchable in this project?</h2>"
                        "<p>Check the suggested names. Preview and confirm your selection to add it to search.</p>"))
    else:
        out.append(text("<h2>검색에 포함할 자료</h2>", "<h2>Choose what to include</h2>"))
    add = operations["add"]
    out.append('<form method="post" action="/scope/preview">'+field("operation","add")+q)
    selected = add.get("choices",state["preferred"])
    focus_path = bool(add and not format_error and (add.get("typed") or not any(
        row["path"] in selected for row in state["choices"][:64])))
    if add and not focus_path and not format_error:
        out.append(feedback)
    focus_choices = bool(add and not focus_path and not format_error)
    for row in state["choices"][:64]:
        picked=' checked' if row["path"] in selected else ""
        focus = field_focus if focus_choices and picked else ""
        if focus:
            focus_choices = False
        suffix=text(" · 추천", " · Suggested") if row["suggested"] else ""
        out.append('<label class="scope-option"><input type="checkbox" name="choice" value="'
                   +escape(row["path"],quote=True)+'"'+picked+focus+'><span>'+escape(row["path"]+suffix)+'</span></label>')
    if len(state["choices"])>64:
        out.append(text('<p>목록에 보이지 않는 폴더는 아래에 경로를 입력해 추가하세요.</p>',
                        '<p>To add a folder missing from this list, enter its path below.</p>'))
    if focus_path:
        out.append(feedback)
    out.append(path_control(text("이 프로젝트의 다른 하위 폴더","Another subfolder in this project"),
                            "scope-project-path",add.get("path",""),
                            placeholder=text("예: artifacts/reports","Example: artifacts/reports"),
                            invalid=field_focus if focus_path else ""))
    if add and format_error:
        out.append(feedback)
    out.append(format_choices(add.get("formats",()),invalid=field_focus if add and format_error else "")
               +'<button class="primary">'+text("선택 범위 미리보기","Preview selection")+'</button></form>')
    if first:
        out.append(operation("later","추천 나중에 보기",text("나중에", "Later"),query))
    out.append("</section>")
    if first:
        out.extend(listing)
    external = operations["add-external"]
    out.append('<section class="scope-panel"><h2>'+text("프로젝트 외부 폴더 추가","Add a folder outside this project")+'</h2><p>'
               +text("파일 관리자에서 필요한 폴더의 전체 경로를 복사해 붙여넣으세요. 이 프로젝트의 로컬 검색에만 포함됩니다.",
                     "Copy the full path of the folder you need from your file manager. This adds it to local search for this project.")+'</p>'
               +'<form method="post" action="/scope/preview">'+field("operation","add-external")+q
               +(feedback if external and not format_error else "")+path_control(text("폴더의 전체 경로", "Full folder path"),"scope-external-path",
                             external.get("path",""),maxlength=1024,invalid=field_focus if external and not format_error else "")
               +(feedback if external and format_error else "")
               +format_choices(external.get("formats",()),invalid=field_focus if external and format_error else "")
               +'<button>'+text("외부 폴더 미리보기", "Preview external folder")+'</button></form></section>')
    out.append(text('<section id="scope-exclusions" class="scope-panel"><h2>하위 폴더 제외</h2>'
               '<p>선택한 상위 폴더에 포함돼 있어도 이 하위 폴더는 검색에서 제외합니다.</p>', "<section id=\"scope-exclusions\" class=\"scope-panel\"><h2>Subfolder exclusions</h2><p>This subfolder is skipped even if its parent is included in search.</p>"))
    if applied=="exclude":
        out.append('<p id="scope-exclusion-saved" class="tag" role="status" tabindex="-1" autofocus>'
                   +text("하위 폴더를 검색 범위에서 제외했습니다. 아래에서 제외를 해제할 수 있습니다.",
                         "The subfolder is excluded from search. You can undo the exclusion below.")+'</p>')
    exclusion = operations["exclude"]
    typed = bool(exclusion and (exclusion.get("typed") or not any(
        choice in state["subfolders"] for choice in exclusion["choices"])))
    if state["subfolders"]:
        if exclusion and not typed:
            out.append(feedback)
        invalid = field_focus if exclusion and not typed else ""
        out.append('<form method="post" action="/scope/preview">'+field("operation","exclude")+q
                   +f'<label>{text("하위 폴더","Subfolder")} <select name="choice"{invalid}>')
        for name in state["subfolders"]:
            label=escape(name,quote=True)
            selected = ' selected' if name in exclusion.get("choices",()) else ""
            out.append(f'<option value="{label}"{selected}>{label}</option>')
        out.append(text('</select></label> <button>제외 미리보기</button></form>', "</select></label> <button>Preview exclusion</button></form>"))
    out.append(('<details open>' if typed else '<details>')
               +text('<summary>다른 하위 폴더 지정</summary>', '<summary>Choose another subfolder</summary>')
               +'<form method="post" action="/scope/preview">'+field("operation","exclude")+q
               +(feedback if typed else "")+path_control(text("프로젝트 기준 하위 폴더","Subfolder relative to the project"),
                             "scope-exclusion-path",exclusion.get("path",""),
                             placeholder=text("예: docs/internal","Example: docs/internal"),
                             invalid=field_focus if typed else "")
               +' <button>'+text("제외 미리보기", "Preview exclusion")+'</button></form></details>')
    for name in state["exclusions"]:
        out.append('<p>'+escape(name)+'</p>'+operation("include",name,text("제외 해제", "Undo exclusion"),query))
    out.append("</section>")
    return shell("".join(out))
