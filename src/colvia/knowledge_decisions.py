"""Read-only evidence for the local decision panel."""
from difflib import SequenceMatcher
from html import escape
from time import monotonic
import re

from .knowledge_match import DECISION_MAKER, DRAFT_REVIEW, LINK_TARGET, LIST_ITEM, SENTENCE_END
from .knowledge_relations import LINK, REPLACES, declared_markdown, display_work_references
from .knowledge_ui import document_work_status, record_label, text

HEADING = re.compile(r"^ {0,3}#{1,6}\s+(?:\d+[.)]\s+)?(.+)$")
FORMAL_DECISION = re.compile(r"(?:결정|의결|최종 결정|decision|the decision|final decision)\s*[:：]?",re.I)
FORMAL_REASON = re.compile(r"(?:근거|이유|채택 이유|rationale|reason|reasons|reasoning)\s*[:：]?",re.I)
TABLE_DECISION = re.compile(r"(?:결정|의결|채택안|결정 사항|decision|decisions|resolution|agreed action)",re.I)
TABLE_RULE = re.compile(r"(?:규칙|정책|표준|값|policy|rule|standard|value)",re.I)
TABLE_REASON = re.compile(r"(?:이유|근거|선택 이유|reason|rationale|basis)",re.I)
TABLE_STATUS = re.compile(r"(?:상태|판정|status|state|disposition)",re.I)
TABLE_DIVIDER = re.compile(r":?-{3,}:?")
APPROVED = re.compile(
    r"^\s*(?:[-*]\s+)?(?:\*\*)?(?:status|decision status|문서 상태|상태)(?:\*\*)?\s*[:：]"
    r"\s*(?:\*\*)?\s*(?:accepted|approved|final|current|수락|승인|확정|현행)(?=$|[\s.*(])",re.I)
FORMAL_ACTION = re.compile(
    r"확정|채택|결정|허용|금지|\b(?:is|are|uses?|keeps?|allows?|requires?|remains?|adopts?|sets?)\b|"
    r"(?:한다|합니다|된다|됩니다|이다|입니다)(?:[.!。\s]|$)",re.I)
INACTIVE = re.compile(
    r"폐기|미채택|불승인|무효|효력\s*없|검토\s*중|결정\s*전|확정이\s*아니|"
    r"\b(?:discarded|obsolete|retired|abandoned|invalid|provisional|not (?:a |the )?(?:choice|policy|decision))\b",re.I)
ALTERNATIVES = re.compile(r"^(?:대안|비교|선택지|options|alternatives)(?:\s|$)",re.I)
TABLE_CELL_END = re.compile(r"(?<!\\)\|")
HTML_CODE_TAG = re.compile(r"(?<!\\)<(?P<end>/)?(?P<tag>pre|code|script|style)(?=[ \t\r\n>])(?P<tail>[^<>]*)>",re.I)
INLINE_CODE = re.compile(r"(?<![`\\])(`+)(?!`)(?:[^\r\n]|\r?\n(?![ \t]*\r?\n))*?(?<!`)\1(?!`)")


DENIAL = re.compile(r"\b(?:ain|aren|can|couldn|didn|doesn|don|hasn|haven|isn|wasn|weren|won|wouldn|shouldn)"
                    r"['’]t\b",re.I)
PREVIOUS = re.compile(r"(?:이전\s*(?:제안|결정)|당시\s*(?:제안|후보)|previous (?:proposal|decision)|earlier proposal)", re.I)
REASON = re.compile(r"(?:변경 (?:이유|근거)|결정 (?:이유|근거)|(?:분리|통합|변경|결정).{0,16}근거|reason for|decision and reason|why (?:we |the ))", re.I)
CURRENT = re.compile(r"(?:현행 결정|현재 결정|current decision|effective decision)", re.I)
EXECUTION = re.compile(r"(?:이관 (?:결과|검증)|출처와 이관|구현 결과|실행 결과|execution results|migration results)", re.I)
CANDIDATE = re.compile(r"(?:\bv?\d+(?:\.\d+){1,2}\s*(?:후보|candidate\b))", re.I)

# Statements in minutes, brief notes and formal notices share the same
# completions. A noun or an embedded verb (결정함을, 한다면) is not a finding.
COMPLETED = r"했(?:다|습니다|음)|하였(?:다|습니다|음)|함"
ACTIVE = COMPLETED + r"|합니다|한다"
PASSIVE = r"(?:됐|되었)(?:다|습니다|음)|됨"
ACTOR = rf"\b(?:we|(?:the |our )?{DECISION_MAKER})\s+(?:(?:has|have)\s+)?(?:(?:unanimously|finally)\s+)?"
BE = r"\b(?:was|were|been|is|are)\s+(?:later\s+)?"


def statement(stems, endings=ACTIVE+"|"+PASSIVE):
    return rf"(?:{stems})\s*(?:{endings})(?=$|[.!。,\s;])"


DECISION_STEMS = r"(?<!미)결정|(?<![가-힣])정|합의|(?<!미)확정|의결"
# A present-tense decision verb can assign responsibility for choosing later.
# Require the value it sets, including in a "current decision" section.
QUANTITY = (r"(?:(?<!\d)\d+(?:[.,]\d+)?|\b(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열))\s*"
            r"(?:회|번|차례|건|개|명|년|개월|주|일|시간|분|초|%)")
DECISION = (statement(DECISION_STEMS,COMPLETED+"|"+PASSIVE)
            + rf"|{QUANTITY}\s*(?:으)?로\s*{statement(DECISION_STEMS,'합니다|한다')}")
DECIDED = re.compile(
    rf"{DECISION}|{statement('기로|키로',ACTIVE)}|"
    rf"{ACTOR}(?:decided|agreed|confirmed|settled on|resolved|voted to)\b|"
    rf"{BE}(?:decided|agreed|confirmed)\b",re.I)
OVERRIDES = re.compile(r"(?:에 우선한다|에 우선합니다|supersedes|takes precedence over)", re.I)
RATIONALE = re.compile(r"(?:중복된다고|변경 (?:이유|근거)\s*[:：]|reason for (?:the )?change\s*:|(?:이전|기존).{0,35}(?:과|와) 중복)", re.I)
TEXT_SIZE = 128 * 1024
LINE_COUNT = 800
MAX_CHANGES = 4
VISIBLE_LINES = 3
NOTE = 240
EXPLICIT_REASON = re.compile(
    r"^(?:(?:변경|결정|바꾼|바뀐) (?:이유|근거)|why (?:we|it) changed|decision and reason|reason for (?:the )?change)$",re.I)
CAUSE = re.compile(r"때문|이유|으므로|중복|어렵|쉬워|위해|because|therefore|so that|duplicat|to avoid",re.I)
EARLY_SPLIT = re.compile(r"(?:분리 쪽 근거가 더 강|^.+별도 제품으로의 분리를 제안)",re.I)
NEXT_CONDITION = re.compile(r"(?:검증(?:한)? 뒤|검증을 마친 뒤|after verification).{0,110}(?:README|반영)",re.I)


EXACT_CURRENT = re.compile(r"(?:현행\s*결정|현재\s*결정|current decision|effective decision)\s*[:：]?",re.I)
UNRESOLVED = re.compile(
    r"초안|논의\s*중|결정(?:이|은)?\s*아(?:님|니)|않기로|안\s+(?:결정했|정했)|정하지\s*않|결정하지\s*않|정해지지\s*않|"
    r"미정|미결정|미확정|미승인|결정\s*없|철회|취소(?!\s*(?:건|결제|거래))|무효|보류|대체됨|검토\s*(?:중|예정)|"
    r"(?:승인|결정|계획)(?:이|을|은|는)?\s*취소|"
    r"(?:승인|확정|결정|채택|적용)(?:이|을|은|는)?\s*(?:전|대기|되지\s*않|하지\s*않)|"
    r"아직|만약|조건부|번복|(?:승인|확정|검토)(?:되면|하면|된\s*뒤|한\s*뒤|될\s*때)|"
    r"바꾸자는\s*제안|제안(?:이다|입니다|을\s*검토)|"
    r"\b(?:no (?:current |effective )?decision|undecided|unapproved|not yet|pending|"
    r"no longer|not in effect|decided not to|did not decide|not\s+(?:been\s+)?(?:approved|accepted|decided|adopted|confirmed|effective|final)|"
    r"withdrawn|rescinded|revoked|cancell?ed(?!\s+(?:orders?|payments?|transactions?)\b)|rejected|under (?:review|discussion|consideration)|"
    r"tentative|draft|proposed|conditional|proposal|if|subject to|awaiting|superseded)\b",re.I)
STATUS_ONLY = re.compile(r"^(?:[-*]\s*)?(?:(?:문서\s*)?상태\s*[:：]|판정\s*[:：]|(?:(?:document|decision) )?status\s*:)",re.I)
OPERATIVE = re.compile(
    r"^(?:[-*]\s*|\d+[.)]\s+)?(?:use|keep|set|enable|disable|adopt|limit|allow|require|start|publish|deploy|"
    r"retain|store|remove|reject|reduce|choose|ship|run|replace|migrate|switch|continue)\b|"
    r"\b(?:must|is set to|has been approved|is approved|was approved|was adopted)\b|"
    r"(?:유지|사용|적용|설정|변경|제한|허용|금지|배포|전환|승인|채택|시작|저장|제거|선택|수행|진행|고정|중단|열|둔)"
    r"(?:한|했|합|하|한\s*상태|어)\s*(?:다|니다|습니다)[.!。]?(?:\s|$)", re.I)


NUMERIC_RULE = re.compile(rf"{QUANTITY}\s*(?:으)?로\s*한다[.!。]?(?:\s|$)")
# A list of decisions records a choice. It does not say that it is current,
# implemented or accepted as Work. Require a concrete item, not just a topic.
MINUTES = re.compile(r"(?:\d+[.)]\s+)?(?:(?:결정|합의)\s*사항|decisions|agreements)\s*[:：]?",re.I)
DECISION_LABEL = re.compile(r"(?<!\w)(?:결정|합의|decision|agreement)\s*[:：]\s*(?=\S)",re.I)
ITEM_VALUE = re.compile(
    rf"(?:{QUANTITY}(?:까지)?|제한|허용|금지|유지|설정|적용|사용|배포|전환|고정|채택|저장|중단|"
    r"\b(?:\d+(?:[.,]\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)"
    r"(?: (?:times?|attempts?|retries|days?|hours?|minutes?|seconds?|requests?))?)[.!。]?\s*$",re.I)
OPEN_ITEM = re.compile(
    r"검토|논의|제안|보류|후보|잠정|또는|혹은|결정\s*필요|\[\s*\]|"
    r"\b(?:discuss(?:ed|ion)?|review(?:ed)?|consider(?:ed)?|propose|plans?|decide|defer(?:red)?|"
    r"on hold|options?|maybe|possibly|pending|tbd|not|whether|or)\b",re.I)
DRAFT_LABEL = re.compile(r"^\s*(?:[-*+]\s+)?(?:초안|draft)\s*[:：]",re.I)


DRAFT = re.compile(rf"초안|늘리자는|{statement('제안')}|제안(?:했|한|이었다)|\b(?:draft|propose[ds]?|proposal)\b", re.I)
# Distinguish the old value in a comparison from the status of the text.
# Keep the unaltered sentence for excerpts and source offsets.
DRAFT_VALUE = re.compile(
    r"초안(?:보다|에\s*비해|과\s*(?:달리|비교해)|\s*대비)|"
    r"\b(?:compared (?:with|to)|unlike) (?:the )?draft\b|"
    r"\b(?:from|than) \w+ in (?:the )?draft\b|"
    r"초안(?:의|에\s*있던)?\s*(?=(?:최대\s*)?\d+\s*[가-힣]{1,6}\s*(?:최대\s*)?\d+\s*[가-힣]{0,4}로)|"
    r"\bfrom (?:the )?draft\s+(?=(?:limit of )?[\w.-]+\s+(?:\w+\s+)?to\s+\w+)",re.I)
REPLACEMENT_STATEMENT = re.compile(rf"{statement('대체',ACTIVE)}|\b(?:replaces|supersedes)\b",re.I)
NEGATIVE_STATUS = re.compile(r"(?:^|[|·])\s*(?:논의\s*중|under discussion)|결정\s*아님|\bnot a decision\b", re.I)
OPEN_QUESTION = re.compile(
    rf"미정|미확정|미결|(?:{DECISION_STEMS})(?:하|되)지\s*(?:않|못)|정해지지\s*않|논의\s*중|"
    r"\b(?:undecided|unresolved|pending|not (?:yet )?(?:been )?(?:decided|agreed|confirmed)|"
    r"(?:did|have|has) not (?:yet )?decide|no (?:final )?decision)\b",re.I)
DECLINED = re.compile(
    rf"(?:않기로|안\s*하기로)\s*(?:{statement(DECISION_STEMS)}|{ACTIVE})(?=$|[.!。,\s;])|{statement('거절|기각|반려')}|"
    rf"\b(?:decided|agreed|resolved|voted) (?:not to|against|to not|to reject)\b|"
    rf"(?:{ACTOR}|{BE})rejected\b",re.I)
SUPERSEDED = re.compile(rf"{statement('대체',PASSIVE)}|{BE}superseded\b",re.I)
REVOKE = statement("철회|번복|취소|무효화")
WITHDRAWN = re.compile(
    rf"{REVOKE}|{BE}(?:withdrawn|revoked|rescinded)\b|{ACTOR}(?:withdrew|revoked|rescinded)\b",re.I)
RETRACTION = re.compile(
    rf"(?:^|,\s*(?:but\s+)?)(?:(?:이|그)\s*결정[은이가을]?\s*{REVOKE}|"
    rf"{ACTOR}(?:withdrew|revoked|rescinded) (?:that|the|this) decision\b|"
    rf"(?:(?:the|this) decision|it) {BE}(?:withdrawn|revoked|rescinded)\b)",re.I)
CHANGED = re.compile(
    rf"{statement('변경|대체')}|바꿨(?:다|습니다)|바뀌었|"
    rf"(?:{ACTOR}|{BE})(?:changed|replaced)\b",re.I)
CONDITION = re.compile(
    # Scheduling a decision is different from scheduling its implementation.
    r"(?:추후|차후|향후|내일|다음\s*(?:주|달|회의|회차|번))(?:에서|에)?\s+[^.?!。]{0,48}"
    rf"(?:{DECISION_STEMS}|철회|변경|대체|거절|기각)(?:한다|합니다|함)(?=$|[.!。,\s;])|"
    r"만약|예정|가정|조건부|예시|인용|예를\s*들어|(?:으|하|되|다|라|이|지)면(?=[,\s]|$)|"
    r"(?:결정|확정|승인)(?:한|된)\s*(?:뒤|후)|경우(?:에(?:만|는)?)?(?=[,\s]|$)|조건에(?:만|는)|"
    r"(?:검토|보류|논의|결정|협의|검증)(?:하기|키)로|(?:결정|합의|의결)할\s*계획|"
    r"\b(?:if|unless|pending approval|subject to|provided that|(?:once|when) approved|might|may|could|will|would|example|suppose|hypothetical|"
    r"quoted?|to (?:review|consider|discuss|defer|postpone|decide|revisit|evaluate|propose))\b",re.I)
# A quotation or an example can contain a complete decision verb. Mask quoted
# text only for classification. A standalone apostrophe is not a quote.
QUOTED = re.compile(r"""“[^“”]*”|‘[^‘’]*’|"[^"]*"|(?<!\w)'[^']*'|\x60[^\x60]*\x60|「[^「」]*」""")
NONFINAL = re.compile(
    r"예시|인용|가정|계획|조건부|제안서|결정(?:이)?\s*필요|"
    r"\b(?:examples?|quotations?|plans?|hypothetical|open decisions?|decisions? (?:needed|required|to make))\b",re.I)
# A review may name a different subject from the action that followed.
REVIEW = re.compile(
    r"(?:검토|보류|논의)(?:하고|했으며|한\s*(?:뒤|후))\s*|"
    r"\b(?:after|before) (?:reviewing|discussing|considering)\b|,\s*(?:and\s+)?(?=(?:we|the \w+) (?:decided|agreed))",re.I)
NEGATIVE_OUTCOMES = {"withdrawn":WITHDRAWN,"superseded":SUPERSEDED,"rejected":DECLINED}
CONCLUSIONS = ("current","recorded","rejected","withdrawn","changed")
MAIN_ROLES = CONCLUSIONS + ("unsettled","reason","proposal","superseded")
OTHER_ROLES = ("execution","plan","related")


def decision_lines(content):
    """Apply decision-only example masking while preserving original offsets."""
    active = declared_markdown(content)
    if "<" not in active:
        return active.splitlines()
    # A quoted tag cannot open or close an HTML example. Mask bounded
    # multiline literals too so decision text inside them is not evidence.
    def hide_code(match):
        body = match[0]
        return re.sub(r"[^\r\n]"," ",body) if "\n" in body or HTML_CODE_TAG.search(body) else body

    active = INLINE_CODE.sub(hide_code,active)
    opening = {}
    blocks = []
    for match in HTML_CODE_TAG.finditer(active):
        tag = match["tag"].lower()
        if not match["end"]:
            if not match["tail"].rstrip().endswith("/"):
                opening.setdefault(tag,[]).append(match.start())
        elif not match["tail"].strip() and opening.get(tag):
            blocks.append((opening[tag].pop(),match.end()))
    pieces = []
    cursor = 0
    for start,end in sorted(blocks):
        if cursor < start:
            pieces.append(active[cursor:start])
        if cursor < end:
            pieces.append(re.sub(r"[^\r\n]"," ",active[max(cursor,start):end]))
            cursor = end
    pieces.append(active[cursor:])
    return "".join(pieces).splitlines()


def uncertain_section(heading):
    return bool(UNRESOLVED.search(heading) or NONFINAL.search(heading))


def early_status(lines):
    """Only explicit status text can qualify a decision outside its own section."""
    for raw in lines[:8]:
        line = raw.strip()
        label = line.replace("**","")
        if NEGATIVE_STATUS.search(label) or (
                STATUS_ONLY.search(label) and not APPROVED.match(label) and inactive_assertion(label)):
            return True
    return False


def table_cells(line):
    """Cell contents and their original one-line source ranges."""
    begins = len(line)-len(line.lstrip())
    end = len(line.rstrip())
    if begins >= end:
        return ()
    if line[begins] == "|":
        begins += 1
    if line[end-1] == "|" and (end<2 or line[end-2] != chr(92)):
        end -= 1
    cells = []
    for boundary in [*TABLE_CELL_END.finditer(line,begins,end), None]:
        stop = boundary.start() if boundary else end
        raw = line[begins:stop]
        left = begins+len(raw)-len(raw.lstrip())
        cells.append((raw.strip(),left,stop-len(raw)+len(raw.rstrip())))
        if boundary:
            begins = boundary.end()
    return cells


def structured_claims(lines, query, *, pending=False, deadline=float("inf")):
    """Find explicit decision and rationale sections and decision-table rows."""
    if pending:
        return
    active, columns, sections = 0, None, {}
    affected = set()
    records = []
    for index,line in enumerate(lines):
        if index % 64 == 0 and monotonic() >= deadline:
            # A later status may still disqualify earlier lines.
            return
        if heading := HEADING.match(line):
            level = len(line.lstrip().split(None,1)[0])
            label = heading[1].strip(" #")
            for depth in list(sections):
                if depth>=level:
                    del sections[depth]
            sections[level] = index,label
            columns = None
            continue
        plain = line.strip()
        if not plain:
            columns = None
            continue
        if line.startswith(("    ","\t")) or plain.startswith(("<",">")):
            continue
        stack = tuple(sections.values())
        names = [name for _,name in stack]
        markers = tuple(section for section,_ in stack)
        if any(inactive_assertion(name) or ALTERNATIVES.search(name) for name in names):
            continue
        decision = any(FORMAL_DECISION.fullmatch(name) for name in names)
        reason = any(FORMAL_REASON.fullmatch(name) for name in names)
        label = names[-1] if names else ""
        if decision and STATUS_ONLY.match(plain.replace("**","")) and inactive_assertion(plain):
            affected.update(markers[-1:])
            continue
        if "|" in plain:
            next_line = lines[index+1] if index+1<len(lines) else ""
            divider = table_cells(next_line) if "|" in next_line else ()
            cells = table_cells(line)
            if len(divider)==len(cells)>=2 and all(TABLE_DIVIDER.fullmatch(value) for value,_,_ in divider):
                columns = {}
                for i,(value,_,_) in enumerate(cells):
                    header = value.replace("*","").strip()
                    if TABLE_DECISION.fullmatch(header) or decision and TABLE_RULE.fullmatch(header):
                        columns.setdefault("recorded",i)
                    if TABLE_REASON.fullmatch(header):
                        columns.setdefault("reason",i)
                    if TABLE_STATUS.fullmatch(header):
                        columns.setdefault("status",i)
                active = index+2
                continue
            if not columns or "recorded" not in columns or index<active or max(columns.values())>=len(cells):
                continue
            row = " ".join(value for value,_,_ in cells)
            status = cells[columns["status"]][0] if "status" in columns else ""
            chosen = cells[columns["recorded"]][0]
            if (not chosen or inactive_assertion(status) or inactive_assertion(chosen)
                    or CONDITION.search(chosen) or chosen.endswith(("?","？"))
                    or not (topical_match(query,row) or any(query.same_subject(name) for name in names))):
                continue
            for role in ("recorded","reason"):
                if role not in columns:
                    continue
                value,left,right = cells[columns[role]]
                if value and not inactive_assertion(value):
                    records.append((markers,role,index+1,label,left,right))
            continue
        columns = None
        if not (decision or reason):
            continue
        relevant_context = any(query.same_subject(name) for name in names)
        offset = len(line)-len(line.lstrip())
        if reason:
            if (relevant_context or topical_match(query,plain)) and not inactive_assertion(plain):
                records.append((markers,"reason",index+1,label,offset,len(line.rstrip())))
            continue
        if inactive_assertion(plain) or STATUS_ONLY.match(plain):
            continue
        body = LIST_ITEM.sub("",plain)
        body_offset = offset + len(plain)-len(body)
        left = 0
        for boundary in [*SENTENCE_END.finditer(body), None]:
            end = len(body) if boundary is None else boundary.start()
            value = body[left:end]
            assertion = QUOTED.sub(" ",value)
            if (not CONDITION.search(assertion) and not value.endswith(("?","？"))
                    and (decided_action(assertion) or FORMAL_ACTION.search(assertion))
                    and (topical_match(query,value) or relevant_context and query.score(value)[1])):
                records.append((markers,"recorded",index+1,label,body_offset+left,body_offset+end))
            if boundary is not None:
                left = boundary.end()
    for markers,*record in records:
        if affected.isdisjoint(markers):
            yield tuple(record)


def inactive_assertion(text):
    return bool(uncertain_section(text) or INACTIVE.search(text) or NEGATIVE_STATUS.search(text)
                or DENIAL.search(text)
                or any(pattern.search(text) for pattern in NEGATIVE_OUTCOMES.values()))


def topical_match(query, text):
    if query.same_subject(text):
        return True
    # A named decision under a structural heading can omit part of a
    # conversational question. Require multiple matched words in its own text.
    level,count,_ = query.score(text)
    return level>=2 or count>=2


def assertion_text(clause):
    assertion = DRAFT_REVIEW.sub(" ",clause)
    if DRAFT.search(assertion) and (DECIDED.search(assertion) or CHANGED.search(assertion)):
        assertion = DRAFT_VALUE.sub(" ",assertion)
    return assertion


def direct_role(clause, query, *, pending, listed):
    if query.subject and not query.same_subject(clause):
        return None
    if not query.subject and not query.score(clause)[0]:
        return None
    # A completed review can introduce a decision. A draft label on the
    # document itself still applies, even to an otherwise definite sentence.
    assertion = assertion_text(clause)
    if query.decision_goal=="proposal":
        return "proposal" if DRAFT.search(assertion) and not REPLACEMENT_STATEMENT.search(assertion) else None
    if DRAFT.search(assertion) or assertion.rstrip().endswith(("?","？")):
        return None
    if OPEN_QUESTION.search(assertion) and not DECLINED.search(assertion):
        return "unsettled"
    if pending:
        return None
    for role,pattern in NEGATIVE_OUTCOMES.items():
        if pattern.search(assertion):
            return role
    if UNRESOLVED.search(assertion):
        return None
    if CHANGED.search(assertion):
        return "changed"
    if DECIDED.search(assertion):
        return "recorded"
    label = DECISION_LABEL.search(assertion)
    if (listed or label) and not OPEN_ITEM.search(assertion):
        item = assertion[label.end():] if label else LIST_ITEM.sub("",assertion)
        if OPERATIVE.search(item) or NUMERIC_RULE.search(item) or ITEM_VALUE.search(item):
            return "recorded"
    return None


def question_claims(line, query, *, pending=False, section=""):
    """Use the same assertion and original offsets for ranking and citations."""
    if len(line)>4096:
        return
    bullet = LIST_ITEM.match(line) if MINUTES.fullmatch(section) else None
    if not query.decision_goal and not (bullet or DECISION_LABEL.search(line)):
        return
    from .knowledge_question import CONTRAST
    # A quoted example can cross sentence boundaries. Keep the original
    # boundaries and widths so that links still point to the source text.
    prose = QUOTED.sub(lambda item: " "*len(item[0]),line)
    ends = [(boundary.start(),boundary.end()) for boundary in SENTENCE_END.finditer(line)]
    ends.append((len(line),len(line)))
    for index,(end,after) in enumerate(ends):
        start = ends[index-1][1] if index else 0
        sentence = LINK_TARGET.sub(" ",prose[start:end])
        if CONDITION.search(sentence):
            continue
        clauses = REVIEW.sub("; ",DRAFT_REVIEW.sub(" ",sentence))
        # Numbered lists may put "1." in a separate sentence. A list
        # heading qualifies only the item itself, not a later aside.
        listed = bullet and start in (0,bullet.end())
        uncertain = pending or DRAFT_LABEL.match(sentence)
        roles = {role for part,clause in enumerate(CONTRAST.split(clauses))
                 if (role := direct_role(clause,query,pending=uncertain,listed=listed and not part))}
        if len(roles)!=1:
            continue
        role, = roles
        if role in CONCLUSIONS:
            if RETRACTION.search(sentence):
                role = "withdrawn"
            if after<len(line):
                following = ends[index+1][0]
                adjacent = LINK_TARGET.sub(" ",prose[after:following])
                if RETRACTION.match(adjacent) and not CONDITION.search(adjacent):
                    role,end = "withdrawn",following
                elif query.why and CAUSE.search(adjacent) and not any(pattern.search(adjacent) for pattern in
                        (DECIDED,*NEGATIVE_OUTCOMES.values(),CHANGED,OPEN_QUESTION)):
                    end = following
        yield role,start,end


def priority(role, goal):
    if goal and role==goal and goal!="recorded":
        return 2
    return int(role in CONCLUSIONS or role=="unsettled")


def prioritize_passages(content, query, passages):
    """Rank direct answers without changing the displayed lexical match."""
    first = passages[0]
    level,version = first.score[:2]
    if not query.decision_goal or len(content)>TEXT_SIZE:
        return level,0
    # A decision list can omit the verb from the question. Compare it to
    # paragraph hits only when the answer itself names the entire subject.
    # Literal and version matches retain their own precedence.
    direct = bool(query.subject and level<3 and not (query.version_patterns or query.version_phrase))
    lines = decision_lines(content)
    pending = early_status(lines) or (lines and HEADING.match(lines[0]) and uncertain_section(lines[0]))
    best = 0
    examined = {}
    for index,passage in enumerate(passages):
        if passage.line>len(lines) or passage.score[1]!=version:
            continue
        if passage.score[0]!=level and not direct:
            continue
        line = lines[passage.line-1]
        if HEADING.match(line) or line.lstrip().startswith(("<","|")):
            continue
        if passage.line not in examined:
            uncertain = pending or uncertain_section(passage.heading)
            examined[passage.line] = tuple(question_claims(line,query,pending=uncertain,section=passage.heading))
        for role,start,end in examined[passage.line]:
            weight = priority(role,query.decision_goal)
            if weight>best and passage.start<=start<passage.end:
                best,chosen = weight,index
    if best:
        passages.insert(0,passages.pop(chosen))
        if direct:
            level = 2
    return level,best


def nearby_replacement(lines,number):
    """A nearby statement is evidence to read, never a link to a guessed draft."""
    for previous in range(number-1,max(0,number-3),-1):
        line = lines[previous-1]
        if not line.strip():
            continue
        if (len(line)<=NOTE and not LINK.search(line)
                and REPLACEMENT_STATEMENT.search(line)):
            return previous
        break
    return None


def decided_action(line):
    return OPERATIVE.search(line) or DECIDED.search(line) or NUMERIC_RULE.search(line)


def line_roles(line, section, *, status=""):
    if CURRENT.search(section) or OVERRIDES.search(line):
        if CONDITION.search(line) or QUOTED.search(line) or uncertain_section(section):
            return "related"
        line = assertion_text(line)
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
        if query.subject:
            if query.same_subject(sentence):
                return True
        elif score[0]>=2 or score[1]>=2:
            return True
    return False


def replacement_reference_only(line):
    reference = LINK.search(line)
    return bool(reference and REPLACES.fullmatch(line[:reference.start()]) and not line[reference.end():].strip())


def section_status(lines, *, deadline):
    """An explicit unresolved status also governs a separate action in that section."""
    # Keep the line number only for a single explicit negative outcome.
    # It may be quoted as such, but cannot make this or another line current.
    affected = {}
    heading = 0
    current = False
    for number,line in enumerate(lines,1):
        if number % 64 == 0 and monotonic() >= deadline:
            return None
        if mark := HEADING.match(line):
            heading = number
            current = bool(CURRENT.search(mark[1]))
        elif current:
            outcome = any(pattern.search(line) for pattern in NEGATIVE_OUTCOMES.values())
            if not (outcome or uncertain_section(assertion_text(line))) or replacement_reference_only(line):
                continue
            first = line.strip()
            if outcome and not (STATUS_ONLY.search(first) or DRAFT.search(DRAFT_REVIEW.sub(" ",first))):
                affected[heading] = number if heading not in affected else None
            elif outcome or STATUS_ONLY.search(first) or not OPERATIVE.search(first):
                affected[heading] = None
    return affected


def document_claims(content, query, *, choose=3, active_lines=None, deadline=float("inf"), limits=None):
    """Return quoted lines. Labels alone are never interpreted as a Work decision."""
    title = ""
    section = ""
    candidates = {}
    heading_number = 0
    lines = decision_lines(content) if active_lines is None else active_lines
    affected = section_status(lines,deadline=deadline)
    if affected is None:
        if limits is not None:
            limits.add("budget")
        return []
    pending = early_status(lines)
    structured = {}
    for kind,number,label,left,right in structured_claims(lines,query,pending=pending,deadline=deadline):
        structured.setdefault(number,[]).append((kind,label,left,right))
    plausible = 0
    direct_counts = {}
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
        for kind,label,left,right in structured.get(number,()):
            plausible += 1
            # A table can place the decision and rationale on the same line.
            # The link retains that exact row and the UI labels its use.
            score = query.score(line[left:right])
            rank = (priority(kind,query.decision_goal),score,-number)
            group = ("structured",kind)
            chosen = candidates.get(group)
            if chosen is None or rank>chosen[0]:
                candidates[group] = (rank,{"role":kind,"line":number,"heading":label[:150],
                    "start":left,"end":left+min(NOTE,right-left),"title":title[:150]})
        plain = line.strip()
        if not plain or plain.startswith(("<", "|")) or number in structured:
            continue
        status = pending or heading_number in affected
        role = line_roles(plain, section, status=status)
        if role in (None,"related") or (query.decision_goal and CURRENT.search(section)):
            explicit = not pending and affected.get(heading_number)==number
            uncertain = (status and not explicit) or uncertain_section(title) or uncertain_section(section)
            found = False
            for kind,left,right in question_claims(plain,query,pending=uncertain,section=section):
                if explicit and kind not in NEGATIVE_OUTCOMES and kind!="unsettled":
                    continue
                if role=="current" and kind=="recorded":
                    kind = "current"
                found = True
                plausible += 1
                # Preserve competing assertions without allowing an unbounded panel.
                direct_counts[kind] = direct_counts.get(kind,0)+1
                if direct_counts[kind]>2:
                    continue
                start = len(line)-len(line.lstrip())+left
                score = query.score(plain[left:right])
                rank = (priority(kind,query.decision_goal),score,-number)
                candidates[kind,number,left] = (rank,{"role":kind,"line":number,"heading":section[:150],
                    "start":start,"end":start+min(NOTE,right-left),"title":title[:150]})
            if found:
                continue
            if role=="current" and (uncertain or REVIEW.search(plain)):
                role = "related"
        if role is None:
            continue
        if query.subject and not any(query.same_subject(s) for s in SENTENCE_END.split(plain)):
            if not (role=="reason" and (query.same_subject(section) or query.same_subject(title))):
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
            end = len(line)
            if specific and specific.start() >= NOTE//2:
                focus = start + specific.start()
                start = max((m.end() for m in SENTENCE_END.finditer(line[:focus])),default=start)
            candidates[role] = (rank, {"role":role,"line":number,"heading":section[:150],
                                       "start":start,"end":min(start+NOTE,end),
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


def needs_decision_comparison(value):
    if not value:
        return False
    roles = [entry["role"] for entry in value["claims"]]
    conclusions = sum(role in CONCLUSIONS for role in roles)
    return conclusions > 1 or (conclusions == 1 and "unsettled" in roles)


def decision_panel(value, link, *, work_link=None, results_anchor="#knowledge-results"):
    if not value:
        return ""
    role_labels = {
        "unsettled":text("아직 정하지 않았다고 적은 구절", "Passages describing an open question"),
        "recorded":text("결정을 적은 구절", "Passages recording a decision"),
        "rejected":text("하지 않기로 한 결정", "Decisions against an action"),
        "withdrawn":text("철회된 결정", "Withdrawn decisions"),
        "superseded":text("대체된 이전 결정", "Superseded decisions"),
        "changed":text("문서에 적힌 변경", "Changes stated in the document"),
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
        additional = ""
        if prior := entry.get("nearby_replacement"):
            number = prior["line"]
            title = text(f"대체 대상 미확인 · 원문 {number}행", f"Replacement target unverified · line {number}")
            additional = ('<p><a href="'+link(prior["id"],line=True)+'">'+title+'</a><br>'
                          +escape(display_work_references(prior["excerpt"]))+'</p>')
        return ('<li><a href="'+link(source["id"],line=True)+'">'+escape(label+' · '+line)+'</a>'+version
                +'<p>'+escape(display_work_references(source["excerpt"]))+'</p>'+additional+'</li>')

    def group(role):
        return ('<div class="decision-role decision-'+role+'"><h3>'+role_labels[role]+'</h3>'
                +expandable_list(grouped[role],claim,visible_rows=2 if role in ("current","recorded") else 1)+'</div>')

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
    ordered_roles = tuple(dict.fromkeys(row["role"] for row in value["claims"] if row["role"] in MAIN_ROLES))
    if any(grouped[role] for role in ordered_roles):
        result.append('<div class="decision-document"><p class="secondary">'+text(
            "문서에 적힌 내용입니다. 실제 수락 여부는 Work 기록에서 확인하세요.",
            "These are statements from documents. Check the Work records for actual acceptance.")+'</p>')
        if needs_decision_comparison(value):
            result.append('<p class="state-note">'+text(
                "결정을 적은 기록이 여러 개예요. 어느 결정이 적용되는지 원문과 Work 기록을 대조하세요.",
                "Several sources describe decisions. Compare the sources and Work records to see which applies.")+'</p>')
        result.extend(group(role) for role in ordered_roles if grouped[role])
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
