"""Read-only evidence for the local decision panel."""
from difflib import SequenceMatcher
from html import escape
from time import monotonic
import re

from .knowledge_match import SENTENCE_END
from .knowledge_relations import LINK, REPLACES, declared_markdown, display_work_references
from .knowledge_ui import document_work_status, record_label, text

HEADING = re.compile(r"^#{1,6}\s+(?:\d+[.)]\s+)?(.+)$")
PREVIOUS = re.compile(r"(?:이전\s*(?:제안|결정)|당시\s*(?:제안|후보)|previous (?:proposal|decision)|earlier proposal)", re.I)
REASON = re.compile(r"(?:변경 (?:이유|근거)|결정 (?:이유|근거)|(?:분리|통합|변경|결정).{0,16}근거|reason for|decision and reason|why (?:we |the ))", re.I)
CURRENT = re.compile(r"(?:현행 결정|현재 결정|current decision|effective decision)", re.I)
EXECUTION = re.compile(r"(?:이관 (?:결과|검증)|출처와 이관|구현 결과|실행 결과|execution results|migration results)", re.I)
CANDIDATE = re.compile(r"(?:\bv?\d+(?:\.\d+){1,2}\s*(?:후보|candidate\b))", re.I)
DECIDED = re.compile(r"(?:결정했다|결정했습니다|키로 (?:했다|했습니다)|was decided|we decided)", re.I)
OVERRIDES = re.compile(r"(?:에 우선한다|에 우선합니다|supersedes|takes precedence over)", re.I)
RATIONALE = re.compile(r"(?:중복된다고|변경 (?:이유|근거)\s*[:：]|reason for (?:the )?change\s*:|(?:이전|기존).{0,35}(?:과|와) 중복)", re.I)
TEXT_SIZE = 128 * 1024
LINE_COUNT = 800
MAX_CHANGES = 4
VISIBLE_LINES = 3
NOTE = 240
EXPLICIT_REASON = re.compile(
    r"^(?:(?:변경|결정|바꾼|바뀐) (?:이유|근거)|why (?:we|it) changed|decision and reason|reason for (?:the )?change)$",re.I)
CAUSE = re.compile(r"때문|이유|으므로|중복|어렵|쉬워|because|therefore|so that|duplicat",re.I)
EARLY_SPLIT = re.compile(r"(?:분리 쪽 근거가 더 강|^.+별도 제품으로의 분리를 제안)",re.I)
NEXT_CONDITION = re.compile(r"(?:검증(?:한)? 뒤|검증을 마친 뒤|after verification).{0,110}(?:README|반영)",re.I)


EXACT_CURRENT = re.compile(r"(?:현행\s*결정|현재\s*결정|current decision|effective decision)\s*[:：]?",re.I)
UNRESOLVED = re.compile(
    r"미정|미확정|미승인|결정\s*없|철회|취소(?!\s*(?:건|결제|거래))|무효|보류|검토\s*(?:중|예정)|"
    r"(?:승인|결정|계획)(?:이|을|은|는)?\s*취소|"
    r"(?:승인|확정|결정|채택|적용)(?:이|을|은|는)?\s*(?:전|대기|되지\s*않|하지\s*않)|"
    r"아직|만약|조건부|번복|(?:승인|확정|검토)(?:되면|하면|된\s*뒤|한\s*뒤|될\s*때)|"
    r"바꾸자는\s*제안|제안(?:이다|입니다|을\s*검토)|"
    r"\b(?:no (?:current |effective )?decision|undecided|unapproved|not yet|pending|"
    r"no longer|not in effect|not\s+(?:been\s+)?(?:approved|accepted|decided|adopted|confirmed|effective|final)|"
    r"withdrawn|rescinded|revoked|cancell?ed(?!\s+(?:orders?|payments?|transactions?)\b)|rejected|under (?:review|discussion|consideration)|"
    r"tentative|draft|proposed|conditional|proposal|if|subject to|awaiting)\b",re.I)
STATUS_ONLY = re.compile(r"^(?:[-*]\s*)?(?:상태\s*[:：]|판정\s*[:：]|status\s*:|decision status\s*:)",re.I)
OPERATIVE = re.compile(
    r"^(?:[-*]\s*|\d+[.)]\s+)?(?:use|keep|set|enable|disable|adopt|limit|allow|require|start|publish|deploy|"
    r"retain|store|remove|reject|reduce|choose|ship|run|replace|migrate|switch|continue)\b|"
    r"\b(?:must|is set to|has been approved|is approved|was approved|was adopted)\b|"
    r"(?:유지|사용|적용|설정|변경|제한|허용|금지|배포|전환|확정|승인|채택|시작|저장|제거|선택|수행|진행|고정|중단|열|둔)"
    r"(?:한|했|합|하|한\s*상태|어)\s*(?:다|니다|습니다)[.!。]?(?:\s|$)", re.I)


NUMERIC_RULE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:회|건|일|분|초|개)\s*(?:으)?로\s*(?:한다|정한다)[.!。]?(?:\s|$)")


def decided_action(line):
    return OPERATIVE.search(line) or DECIDED.search(line) or NUMERIC_RULE.search(line)


def line_roles(line, section, *, status=""):
    if DECIDED.search(line) and OVERRIDES.search(line):
        return "related" if UNRESOLVED.search(line) or UNRESOLVED.search(section) or status else "current"
    if CURRENT.search(section):
        if (not EXACT_CURRENT.fullmatch(section) or status or UNRESOLVED.search(line)
                or CANDIDATE.search(line) or not decided_action(line)):
            return "related"
        return "current"
    if CANDIDATE.search(line) and re.search(r"후보로|candidate for|candidate release", line, re.I):
        return "proposal"
    if RATIONALE.search(line) or EXPLICIT_REASON.fullmatch(section) or (REASON.search(section) and CAUSE.search(line)):
        return "reason"
    if PREVIOUS.search(section) or EARLY_SPLIT.search(line):
        return "proposal"
    if NEXT_CONDITION.search(line):
        return "plan"
    if EXECUTION.search(section) or re.search(r"(?:파일별 해시가 일치|결과를 편집·봉인하고)",line):
        return "execution"
    if DECIDED.search(line) or STATUS_ONLY.search(line):
        return "related"
    return None


def relevant_decision(line,query):
    # A neighboring sentence can mention the query without making the
    # actual decided action responsive to it.
    for sentence in SENTENCE_END.split(line):
        if not decided_action(sentence):
            continue
        score = query.score(sentence)
        if score[0]>=2 or score[1]>=2:
            return True
    return False


def replacement_reference_only(line):
    reference = LINK.search(line)
    return bool(reference and REPLACES.fullmatch(line[:reference.start()]) and not line[reference.end():].strip())


def section_status(lines, *, deadline):
    """An explicit unresolved status also governs a separate action in that section."""
    affected = set()
    heading = 0
    current = False
    for number,line in enumerate(lines,1):
        if number % 64 == 0 and monotonic() >= deadline:
            return None
        if mark := HEADING.match(line):
            heading = number
            current = bool(CURRENT.search(mark[1]))
        elif current and UNRESOLVED.search(line) and not replacement_reference_only(line):
            first = line.strip()
            if STATUS_ONLY.search(first) or not OPERATIVE.search(first):
                affected.add(heading)
    return affected


def document_claims(content, query, *, choose=3, active_lines=None, deadline=float("inf"), limits=None):
    """Return quoted lines. Labels alone are never interpreted as a Work decision."""
    title = ""
    section = ""
    candidates = {}
    heading_number = 0
    lines = declared_markdown(content).splitlines() if active_lines is None else active_lines
    affected = section_status(lines,deadline=deadline)
    if affected is None:
        if limits is not None:
            limits.add("budget")
        return []
    plausible = 0
    for number,line in enumerate(lines,1):
        if number % 64 == 0 and monotonic() >= deadline:
            if limits is not None:
                limits.add("budget")
            break
        if heading := HEADING.match(line):
            section = heading[1].strip(" #")
            heading_number = number
            if number == 1:
                title = section
            continue
        plain = line.strip()
        if not plain or plain.startswith(("<", "|")):
            continue
        role = line_roles(plain, section, status=heading_number in affected)
        if role is None:
            continue
        score = query.score(plain)
        if role == "current" and not relevant_decision(plain,query):
            role = "related"
        if role == "related" and not score[0] and not (query.score(section)[0] or query.score(title)[0]):
            continue
        if not score[0] and role not in ("related","proposal") and not EXPLICIT_REASON.fullmatch(section):
            if role not in ("execution","plan") or not query.score(title)[0]:
                continue
        specific = RATIONALE.search(plain) if role=="reason" else CANDIDATE.search(plain) if role=="proposal" else None
        primary = bool(specific) or (role=="execution" and "파일별 해시가 일치" in plain)
        if role == "related" and UNRESOLVED.search(plain):
            primary = True
        plausible += 1
        rank = (primary,score, -number)
        if role not in candidates or rank > candidates[role][0]:
            start = len(line)-len(line.lstrip())
            if specific and specific.start() >= NOTE//2:
                focus = start + specific.start()
                start = max((m.end() for m in SENTENCE_END.finditer(line[:focus])),default=start)
            candidates[role] = (rank, {"role":role,"line":number,"heading":section[:150],
                                       "start":start,"end":min(start+NOTE,len(line)),
                                       "title":title[:150]})
    entries = [entry for _,entry in sorted(candidates.values(),key=lambda row:row[0],reverse=True)[:choose]]
    if limits is not None:
        clipped = any(
            row["end"] < len(lines[row["line"]-1].rstrip())
            or row["start"] > len(lines[row["line"]-1])-len(lines[row["line"]-1].lstrip())
            for row in entries
        )
        if clipped or plausible > len(entries):
            limits.add("passages")
    return entries


def changed_passages(accepted,current):
    """Small line comparison without materializing an unbounded diff."""
    if max(len(accepted.encode("utf-8")),len(current.encode("utf-8"))) > TEXT_SIZE:
        return None
    before,after = accepted.splitlines(),current.splitlines()
    if max(len(before),len(after)) > LINE_COUNT:
        return None
    matcher = SequenceMatcher(a=before,b=after)
    changes = []
    partial = False
    for kind, a, b, c, d in matcher.get_opcodes():
        if kind == "equal":
            continue
        if len(changes) == MAX_CHANGES:
            partial = True
            break
        if b-a > VISIBLE_LINES or d-c > VISIBLE_LINES:
            partial = True
        rows = [before[a:min(b,a+VISIBLE_LINES)],after[c:min(d,c+VISIBLE_LINES)]]
        if any(len(line)>NOTE for side in rows for line in side):
            partial = True
        changes.append({"accepted_line":a+1,"current_line":c+1,
                        "accepted":[line[:NOTE] for line in rows[0]],"current":[line[:NOTE] for line in rows[1]]})
    return {"changes":changes,"partial":partial}


def question_evidence(sections, link):
    labels = {
        "separation":text("분리 근거","Reasons for separation"),
        "integration":text("통합을 검토한 근거","Reasons for integration"),
        "candidate":text("당시 출시 후보와 배경","Earlier release candidate"),
        "release":text("출시 범위 결정 기록","Recorded release-scope decision"),
    }
    parts = ['<section aria-labelledby="question-evidence-title"><h3 id="question-evidence-title">'
             +text("질문의 주요 근거","Evidence for this question")+'</h3><p class="secondary">'
             +text("검색된 문서의 구절입니다. 기록에 없는 변경 이유나 Work 수락 여부는 확인되지 않았습니다.",
                   "These passages come from the search results. Check the records for any missing reasons or Work acceptance.")+'</p>'
             '<ol class="decision-stages question-stages">']
    for stage,entries in sections.items():
        parts.append('<li><h4>'+labels[stage]+'</h4>')
        if not entries:
            missing = (text("질문에 적힌 판의 출시 결정 근거를 찾지 못했습니다.",
                            "No release decision was found for the version requested.") if stage=="release"
                       else text("검색한 문서에서 근거를 확인하지 못했습니다.",
                                 "No supporting passage was found in the searched documents."))
            parts.append('<p class="secondary">'+missing+'</p>')
        for entry in entries:
            source = entry["source"]
            line = text(f'{source["line"]}행',f'line {source["line"]}')
            version = entry.get("release_version")
            marker = ('<small>'+text("출처에 적힌 출시판", "Release version in source")+' '+escape(version)+'</small>'
                      if version else "")
            parts.append('<p><a href="'+link(source["id"],line=True)+'">'+escape(entry["title"]+' · '+line)+'</a></p>'
                         +marker+'<p>'+escape(display_work_references(source["excerpt"]))+'</p>')
        parts.append('</li>')
    return ''.join(parts)+'</ol></section>'


def expandable_list(rows, render, *, visible_rows):
    if not rows:
        return ""
    def listing(items):
        return "<ul>"+"".join(render(item) for item in items)+"</ul>"
    shown = listing(rows[:visible_rows]) if visible_rows else ""
    remaining = rows[visible_rows:]
    if remaining:
        number = len(remaining)
        label = text(f"나머지 {number}개 보기", f"Show {number} more")
        shown += "<details><summary>"+label+"</summary>"+listing(remaining)+"</details>"
    return shown


def decision_panel(value, link, *, work_link=None, results_anchor="#knowledge-results"):
    if not value:
        return ""
    role_labels = {
        "current":text("문서에 명시된 현행 결정", "Current decisions stated in the documents"),
        "reason":text("기록된 변경 이유", "Recorded reasons for the change"),
        "proposal":text("이전 제안·후보", "Earlier proposals and candidates"),
        "plan":text("문서에 적힌 후속 조건", "Follow-up conditions stated in the documents"),
        "execution":text("실행·검증 기록", "Execution and verification records"),
        "related":text("관련 기록", "Related records"),
    }
    grouped = {role:[entry for entry in value["claims"] if entry["role"]==role] for role in role_labels}

    def claim(entry):
        source = entry["source"]
        label = entry["title"] or source.get("heading") or text("문서","Document")
        line = text(f'{source["line"]}행',f'line {source["line"]}')
        version = ('<small>'+text("문서 버전", "Document version")+' '+escape(entry["version"])+'</small>'
                   if entry.get("version") else "")
        return ('<li><a href="'+link(source["id"],line=True)+'">'+escape(label+' · '+line)+'</a>'+version
                +'<p>'+escape(display_work_references(source["excerpt"]))+'</p></li>')

    def group(role):
        return ('<div class="decision-role decision-'+role+'"><h3>'+role_labels[role]+'</h3>'
                +expandable_list(grouped[role],claim,visible_rows=2 if role=="current" else 1)+'</div>')

    result = ['<section class="decision-panel" aria-labelledby="decision-heading">'
              '<h2 id="decision-heading">'+text("결정 근거와 Work 기록","Decision evidence and Work records")+'</h2>']
    if value.get("partial"):
        result.append('<p class="state-note">'+text(
            '검색 결과의 일부 구절을 요약했어요. 다른 근거는 ',
            'This summary covers selected passages from the search results. For other evidence, ')
            + '<a href="'+results_anchor+'">'+text('아래 검색 결과에서 원문을 열어 확인하세요.',
                                                 'open the sources in the search results below.')+'</a></p>')
    focused = value.get("question_evidence")
    if focused:
        result.append(question_evidence(focused,link))
    if any(grouped[role] for role in ("current","reason","proposal")):
        result.append('<div class="decision-document"><p class="secondary">'+text(
            "문서에 적힌 내용입니다. 실제 수락 여부는 Work 기록에서 확인하세요.",
            "These are statements from documents. Check the Work records for actual acceptance.")+'</p>')
        if len(grouped["current"]) > 1:
            result.append('<p class="state-note">'+text(
                "현행 결정으로 적힌 기록이 여러 개예요. 어느 결정이 적용되는지 원문과 Work 기록을 대조하세요.",
                "Several sources state a current decision. Compare the sources and Work records to see which applies.")+'</p>')
        result.extend(group(role) for role in ("current","reason","proposal") if grouped[role])
        result.append('</div>')
    for edge in value["replacements"]:
        label = text("서로 맞지 않는 대체 기록 · 적용 확인 필요", "Conflicting replacement records · check applicability") if edge["conflict"] else text("문서에 기록된 변경","Change stated in the document")
        result.append('<p class="decision-relation"><strong>'+label+'</strong><br>'
                      +text("바뀐 기록 · ", "New record · ")
                      + '<a href="'+link(edge["from"]["id"],line=True)+'">'+escape(edge["origin"])+'</a><br>'
                      +text('대체된 이전 기록 · ', 'Replaced record · ')
                      + '<a href="'+link(edge["target"])+'">'+escape(edge["destination"])+'</a></p>')
    if value["work"]:
        heading = (text("Work 수락판과 다음 행동","Work acceptance and next steps")
                   if any(row["state"]=="verified" for row in value["work"])
                   else text("Work 적용 여부 확인","Check Work applicability"))
        result.append('<section class="decision-works"><h3>'+heading+'</h3>')
        for row in sorted(value["work"],key=lambda item:item["state"]!="verified"):
            if row["state"] == "conflict":
                heading = text("수락 참조 불일치 · 적용 확인 필요","Acceptance reference mismatch · check applicability")
            elif row["state"] == "verified":
                heading = text("수락 확인", "Acceptance verified")
            else:
                heading = text("적용 확인 필요", "Check applicability")
            result.append('<article><span class="tag">'+heading+'</span><h4>'+escape(row["title"])+'</h4>')
            if row["state"] == "conflict":
                result.append(text('<details><summary>Work 연결 상세</summary><small>',
                                   '<details><summary>Work link details</summary><small>')
                              +escape(row["id"])+'</small></details>')
            if declaration := row.get("declaration"):
                version = text(f' · 문서에 적힌 {row["revision"]}판',f' · revision {row["revision"]} cited in the document') if "revision" in row else ""
                result.append('<p><a href="'+link(declaration["id"],line=True)+'">'+text("문서의 적용 기록","Work reference in the document")
                              +'</a>'+version+'</p>')
            if accepted := row.get("accepted"):
                version = accepted["revision"]
                title = text(f'수락한 {version}판',f'Accepted revision {version}')
                evidence = '<a href="'+link(row["source"])+'">'+title+'</a>' if row.get("source") else title
                result.append('<p>'+evidence+'</p>')
            if row["state"] == "conflict":
                result.append('<p class="state-note">'+escape(document_work_status(row))+text(
                    " 원본 프로젝트의 수락 참조와 확인할 파일을 대조하세요.",
                    " Compare the original project’s acceptance reference and the file it covers.")+'</p>')
            elif row["state"] == "verified":
                if statement := row.get("decision"):
                    result.append('<p>'+escape(statement)+'</p>')
                if following := row.get("following"):
                    result.append('<p><strong>'+text("기록된 다음 Work","Next Work in the records")+'</strong></p>')

                    def next_item(item):
                        status = {"recorded":text("기록된 후속 선택","Follow-up recorded"),
                                  "accepted":text("선행 수락 확인","Prerequisite accepted"),
                                  "waiting":text("선행 수락 대기","Waiting for the prerequisite to be accepted")
                                  }.get(item["status"],text("확인 필요","Check status"))
                        name = escape(item["title"])
                        if work_link:
                            name = '<a href="'+work_link(item["work"])+'">'+name+'</a>'
                        return ('<li><strong>'+name+'</strong> · '+status+'<p>'
                                +escape(record_label(item["next_action"]))+'</p></li>')
                    result.append(expandable_list(following,next_item,visible_rows=2))
                if row.get("next_partial"):
                    result.append('<p>'+text("다음 Work의 연결을 더 확인하려면 프로젝트 기록을 여세요.",
                                             "Open the project records to check for more linked Work.")+'</p>')
                elif not following:
                    result.append('<p>'+text("연결된 다음 Work를 기록에서 찾지 못했어요.",
                                             "No linked next Work was found in the records checked.")+'</p>')
            else:
                result.append('<p>'+escape(document_work_status(row))+text(
                    " 문서에 적힌 결정과 다음 행동을 원문에서 읽을 수 있습니다.",
                    " You can still read the decision and next action in the document.")+'</p>')
            result.append('</article>')
        result.append('</section>')
    elif value["claims"] or focused:
        result.append('<p class="state-note">'+text(
            "이 문서와 연결된 수락판을 확인하지 못했어요. 관련 Work의 수락 이력에서 어느 판에 적용됐는지 확인하세요.",
            "No accepted revision was verified for these documents. Check the relevant Work’s acceptance history for the revision they apply to.")+'</p>')
    supplemental = ("plan","execution","related")
    count = sum(len(grouped[role]) for role in supplemental)
    if count:
        result.append('<details class="decision-related"><summary>'
                      +text(f"관련 기록 보기 · {count}개",f"Show related records · {count}")
                      +'</summary>')
        result.extend(group(role) for role in supplemental if grouped[role])
        result.append('</details>')
    result.append('</section>')
    return ''.join(result)


def comparison_panel(value):
    if value is None:
        return ""
    parts = ['<section class="accepted-comparison"><h2>'+text("바뀐 구절 비교","Compare changed lines")+'</h2>']
    if not value.get("changes"):
        parts.append('<p>'+text("이 화면에서 바뀐 구절을 안전하게 표시할 수 없습니다. 수락 이력에서 본문을 확인하세요.",
                                "Changed lines cannot be displayed safely here. Read the verified text in the acceptance history.")+'</p>')
    for change in value.get("changes",[]):
        parts.append('<div class="comparison-pair">')
        for side,label in (("accepted",text("수락판","Accepted revision")),("current",text("현재 파일","Current file"))):
            lines = change[side]
            heading = text(f'{change[side+"_line"]}행', f'line {change[side+"_line"]}')
            body = escape("\n".join(lines)) if lines else text("이 구간에 해당하는 줄 없음","No lines on this side")
            parts.append('<div><h3>'+label+' · '+heading+'</h3><pre>'+body+'</pre></div>')
        parts.append('</div>')
    if value.get("partial"):
        parts.append('<p class="secondary">'+text("바뀐 구절 일부만 표시합니다.","Some changed lines are shown.")+'</p>')
    return ''.join(parts)+'</section>'


STYLE = """
.decision-panel { margin: 1.25rem 0; padding: 1rem 1.25rem; border: 1px solid var(--line); border-radius: .9rem; }
.decision-stages { list-style: none; padding: 0; display: grid; gap: .75rem;
                  grid-template-columns: repeat(auto-fit,minmax(min(100%,15rem),1fr)); }
@media (min-width: 38rem) {
    .question-stages { grid-template-columns: repeat(2,minmax(0,1fr)); }
}
.decision-stages > li { border-inline-start: 2px solid var(--line); padding-inline-start: .75rem; min-width: 0; }
.decision-stages h3, .decision-stages h4, .decision-stages p { margin: .45rem 0; }
.decision-stages ul { list-style: none; padding: 0; }
.decision-stages ul li + li { margin-top: .7rem; }
.decision-stages small { display: block; }
.decision-panel a, .comparison-pair pre { overflow-wrap: anywhere; }
.decision-role, .decision-related, .decision-works { margin-block-start: .85rem; }
.decision-role ul { list-style: none; padding-inline-start: 0; }
.decision-role li + li { margin-block-start: .65rem; }
.decision-role small { display: block; }
.decision-current { border-inline-start: .23rem solid var(--accent); padding: .6rem .75rem;
  background: var(--soft); border-radius: .4rem; }
.decision-related { border-block-start: 1px solid var(--line); padding-block-start: .65rem; }
.decision-works article { border-inline-start: .2rem solid var(--line); margin-top: .65rem; }
.comparison-pair { display: grid; gap: .6rem; grid-template-columns: repeat(auto-fit,minmax(min(100%,14rem),1fr)); }
.comparison-pair > div { min-width: 0; }
.comparison-pair pre { white-space: pre-wrap; }
"""
