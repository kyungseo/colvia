"""Local search scope controls. All changes pass through a server-side preview."""
from html import escape

LABELS = {"checked":"이번 조회에서 확인","registered":"개별 지정","paused":"일시 중지",
          "unavailable":"이동 또는 접근 확인 필요"}
OPERATIONS = {"add":"검색에 포함","pause":"일시 중지","resume":"다시 검색","remove":"폴더 목록에서 빼기",
              "remove-file":"개별 문서 목록에서 빼기","exclude":"하위 폴더 제외","include":"제외 해제","later":"나중에"}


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
    result = ['<nav aria-label="검색 범위" class="scope-items"><strong>검색 범위</strong>']
    for entry in [dict(id="",label="전체",status=""),*rows]:
        value=entry["id"]
        params={**suffix, "scope":value} if value else suffix
        marker=' aria-current="true"' if value==selected else ""
        label=escape(entry["label"])
        if "count" in entry:
            label+=f' <small>{entry["count"]}{"+" if entry.get("partial") else ""}</small>'
        if entry["status"] in ("paused","unavailable"):
            label+=' <small>'+LABELS[entry["status"]]+'</small>'
        result.append(f'<a href="{link_to("/",params)}"{marker}>{label}</a>')
    if manage:
        result.append(f'<a class="manage" href="{scope_url(query)}">검색 범위 관리</a>')
    result.append("</nav>")
    return "".join(result)


def manage_page(state, preview=None, *, ticket="", error="", applied=False, query=""):
    from .knowledge_portal import brand, scope_url, search_url, shell

    scope = scope_url(query)
    back = search_url(query)
    q = field("q",query) if query else ""
    out=['<header><div>' + brand() + '<h1>검색 범위 관리</h1>'
         '<p class="lead">연결된 프로젝트 기록은 기본으로 검색합니다.</p></div>',
         f'<a class="button" href="{back}">검색으로 돌아가기</a></header>']
    if error:
        out.append('<p class="state-note" role="alert">범위를 다시 확인해 주세요. 선택이나 프로젝트 연결이 바뀌었을 수 있습니다.</p>')
    if applied:
        out.append('<p class="tag" role="status">검색 범위를 저장했습니다.</p>')
    out.append('<p class="secondary">로컬 검색은 AI 토큰을 쓰지 않습니다. ')
    if state["agent_docs"] or state["agent_work"]:
        out.append(f'채팅 발췌 허용 문서 {state["agent_docs"]}건 · Work {"허용" if state["agent_work"] else "미허용"}.')
    else:
        out.append('채팅 발췌 꺼짐.')
    out.append('</p>')
    if preview is not None:
        action=preview["operation"]
        out.append('<section class="scope-panel"><h2>변경 범위 확인</h2>')
        if action=="add":
            out.append('<p>선택한 폴더에 앞으로 추가되는 문서도 이 기기에서 검색됩니다. '
                       '채팅에 발췌를 보내려면 별도로 허용하세요.</p>')
            out.append(f'<p>포함할 자료 {len(preview["include"])}건 · 제외 {len(preview["omitted"])}건</p>')
            if preview["include"]:
                out.append('<details><summary>포함될 위치 미리보기</summary><ul>')
                out.extend('<li>'+escape(label)+'</li>' for label in preview["include"][:24])
                if len(preview["include"])>24:
                    out.append('<li>첫 24건을 표시했습니다.</li>')
                out.append('</ul></details>')
            if preview["omitted"]:
                from collections import Counter
                out.append('<details><summary>제외 이유</summary><ul>')
                for reason,count in Counter(preview["omitted"]).items():
                    out.append(f'<li>{escape(reason)} · {count}건</li>')
                out.append('</ul></details>')
        elif action in ("remove","remove-file"):
            out.append('<p>목록에서 빼도 원본 파일은 삭제되지 않습니다. 다른 출처에 지정된 자료는 그 출처에서 계속 검색될 수 있습니다.</p>')
            if preview["remaining"]:
                out.append('<p>남는 출처 · '+escape(", ".join(preview["remaining"]))+'</p>')
        elif action in ("pause","exclude"):
            out.append('<p>이 범위는 로컬 검색과 이후 채팅 발췌에서 제외됩니다. 하위 자료의 기존 발췌 허용도 해제됩니다.</p>')
        if action!="remove-file":
            out.append('<p>'+escape(" · ".join(preview["choices"]))+'</p>')
        out.append('<div class="scope-actions"><form method="post" action="/scope/commit">'
                   +field("ticket",ticket)+q+'<button class="primary">'+OPERATIONS[action]+'</button></form>'
                   f'<a href="{scope}">취소</a></div></section>')
        return shell("".join(out))
    if state["first"] and any(item["suggested"] for item in state["choices"]):
        out.append('<section class="scope-panel"><h2>이 프로젝트에서 어떤 문서를 함께 검색할까요?</h2>'
                   '<p>후보의 이름을 먼저 확인하세요. 선택한 범위는 확인한 뒤에만 검색에 포함됩니다.</p>')
        out.append(operation("later","추천 나중에 보기","나중에",query))
        out.append('</section>')
    out.append(f'<section class="scope-panel"><h2>현재 출처</h2><p><a href="{scope}">지금 다시 확인</a></p><ul class="scope-list">')
    for row in state["sources"]:
        name=escape(row["label"])
        suffix='+' if row.get("partial") else ''
        status=LABELS.get(row["status"],"현재 프로젝트 기록")
        out.append(f'<li><strong>{name}</strong> <small>{row["count"]}{suffix}건 · {status}</small>')
        if row["id"].startswith("folder-"):
            selected="resume" if row["status"]=="paused" else "pause"
            out.append('<div class="scope-actions">'+operation(selected,row["label"],OPERATIONS[selected],query)
                       +operation("remove",row["label"],"목록에서 빼기",query)+'</div>')
        out.append('</li>')
    out.append('</ul>')
    for notice in state["notices"]:
        out.append('<p class="secondary">'+escape(notice)+'</p>')
    if state["direct"]:
        out.append('<details><summary>개별 지정 문서</summary><ul class="scope-list">')
        for row in state["direct"]:
            out.append('<li>'+escape(row["label"])+operation("remove-file",row["id"],"목록에서 빼기",query)+'</li>')
        out.append('</ul></details>')
    out.append('</section><section class="scope-panel"><h2>검색에 포함할 자료</h2>')
    out.append('<form method="post" action="/scope/preview">'+field("operation","add")+q)
    for row in state["choices"][:64]:
        picked=' checked' if row["path"] in state["preferred"] else ""
        suffix=" · 추천" if row["suggested"] else ""
        out.append('<label class="scope-option"><input type="checkbox" name="choice" value="'
                   +escape(row["path"],quote=True)+'"'+picked+'><span>'+escape(row["path"]+suffix)+'</span></label>')
    out.append('<label>이 프로젝트의 다른 하위 폴더 <input name="choice" maxlength="240" '
               'placeholder="예: docs/decisions"></label><button class="primary">선택 범위 미리보기</button></form></section>')
    out.append('<section id="scope-exclusions" class="scope-panel"><h2>하위 폴더 제외</h2>'
               '<p>선택한 상위 폴더에 포함돼 있어도 이 하위 폴더는 검색에서 제외합니다.</p>')
    if state["subfolders"]:
        out.append('<form method="post" action="/scope/preview">'+field("operation","exclude")+q
                   +'<label>하위 폴더 <select name="choice">')
        for name in state["subfolders"]:
            label=escape(name,quote=True)
            out.append(f'<option value="{label}">{label}</option>')
        out.append('</select></label> <button>제외 미리보기</button></form>')
    out.append('<details><summary>다른 하위 폴더 지정</summary><form method="post" action="/scope/preview">'
               +field("operation","exclude")+q+'<label>프로젝트 기준 하위 폴더 '
               '<input name="choice" required maxlength="240" placeholder="예: docs/internal"></label> '
               '<button>제외 미리보기</button></form></details>')
    for name in state["exclusions"]:
        out.append('<p>'+escape(name)+'</p>'+operation("include",name,"제외 해제",query))
    out.append("</section>")
    return shell("".join(out))
