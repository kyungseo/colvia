"""Bounded literal and paragraph matching with source locations."""
from bisect import bisect_right
from dataclasses import dataclass

from .codec import require
import heapq
import re
import unicodedata

# Search and release evidence must agree on the whole version, including
# prerelease and build labels. A bare major.minor or major.minor.x names a series.
LEFT = r"(?<![a-zA-Z0-9.])"
RIGHT = r"(?![a-zA-Z0-9]|\.[0-9]|[-+][a-zA-Z0-9])"
IDENTIFIER = r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*"
# Consume a connected chain once, even when the build suffix has an extra
# plus. The release evidence parser rejects such malformed chains.
VERSION_TAIL = rf"(-{IDENTIFIER}|(?:alpha|beta|rc)(?:\.?[0-9]+)?|[ab][0-9]+)?((?:\+{IDENTIFIER})+)?"
NUMERIC = re.compile(r"v?[0-9]+(?:\.[0-9]+)+",re.I)
VERSION = re.compile(rf"{LEFT}v?([0-9]+\.[0-9]+(?:\.(?:[0-9]+|x))?){VERSION_TAIL}{RIGHT}",re.I)
# Product names and units such as rev0.7.0 and 1.5GB keep their own letters.
DOTTED = re.compile(rf"{VERSION.pattern}|{LEFT}[a-zA-Z0-9]+(?:\.[0-9]+)+(?:[a-zA-Z][a-zA-Z0-9]*)?",re.I)
WORD = re.compile(rf"[가-힣]+|{DOTTED.pattern}|[a-zA-Z]+[a-zA-Z0-9]*|[0-9]+",re.I)
WHY = re.compile(r"왜|이유|배경|때문|어쩌다|\b(?:why|reason|rationale)\b", re.I)
# Keep the words for the requested action out of the subject in both languages.
# The lexical search still uses the original query.
DRAFT_REVIEW = re.compile(
    r"(?:초안|제안)(?:을|를)?\s*검토한\s*(?:뒤|후)|"
    r"\bafter (?:reviewing|considering) (?:the |a )?(?:(?:earlier|previous) )?(?:draft|proposal)\b",re.I)
DECISION_MAKER = r"(?:team|committee|board|council|group|members)"
ASK_ACTOR = re.compile(rf"\b(?:did|has|have) (?:the |our )?{DECISION_MAKER}(?= (?:decide|agree|confirm|resolve|propose|reject|withdraw|change))",re.I)
ASK_EARLIER = re.compile(r"당초|초안|제안|원래|처음에|당시|이전\s*(?:안|제안|검토)|\b(?:originally|initially|propose[ds]?|draft|proposal)\b", re.I)
PROPOSAL_MODIFIER = re.compile(r"\b(?:initial|first|original|earlier)\s+(?=(?:proposal|draft)\b)",re.I)
DECISION_WORDS = r"확정|결정|합의|의결|정했|정한|하기로|키로|\b(?:decide[ds]?|decisions?|agree[ds]?|settle[ds]?|finali[sz]ed|confirm(?:ed)?|resolve[ds]?)\b"
REQUESTED_STATE = (
    ("withdrawn", re.compile(r"철회|번복|\b(?:withdrawn?|withdrew|revoked|rescinded)\b",re.I)),
    ("unsettled", re.compile(r"미정|미확정|아직\s*(?:결정|정하)|\b(?:undecided|not yet decided)\b",re.I)),
    ("rejected", re.compile(r"않기로|거절|기각|\b(?:not to|against|reject(?:ed)?)\b",re.I)),
    ("changed", re.compile(r"변경|바꿨|바뀌|\bchanged?\b",re.I)),
    ("proposal", ASK_EARLIER),
    ("recorded", re.compile(DECISION_WORDS,re.I)),
)
QUESTION_ACTION = re.compile(
    rf"(?:{DECISION_WORDS}|처음|당시|당초|원래|이전|초안|제한|철회|변경|번(?:으)?|회(?:로)?|제안|"
    r"(?:확정|결정|합의|의결|제안|변경|철회|거절|정)(?:했|하였|한|해졌|함|됨).{0,4}|하기|했나요|했습니까|아직|않기|하지|않기로|미정|미확정|"
    r"are|is|was|were|we|set|limit|limited|to|at|many|times|did|has|have|had|been|on|finally|allowed|"
    r"draft|proposal|propose[ds]?|original|originally|initially|earlier|not|yet|against|undecided|reject(?:ed)?|"
    r"withdrawn?|withdrew|revoked|rescinded|changed?|reason|rationale)",re.I)
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(?:```|~~~)")
DECISION = re.compile(r"(?:하기로\s*(?:결정|확정)|결정했다|확정했다|에\s*우선한다|decided to|supersedes)",re.I)
SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+(?=\S)")
LINK_TARGET = re.compile(
    r"(?<=\])\((?:<[^<>\n]*>|[^\s()<>]+)(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'))?\)")
LIST_ITEM = re.compile(r"^ {0,3}(?:[|]|[-*+]\s+|[0-9]{1,4}[.)]\s+)")
QUESTION_FILLER = set("전에 예전 지난번 이번 프로젝트 건지 어떤 보여 보여줘 주세요 부탁 정리였지 did does can could you we what how where when why the our this about please show tell from for".split())
QUESTION_WORDS = frozenset(
    "뭐지 뭐였지 뭔지 뭘까 뭘까요 무언가 되나 되나요 되지 돼요 인가요 인가 "
    "있었어 있었지 되었지 였나요 인지 해요 하나요 어떻게됐지 아무 어떤가 몇 했나요 됐나요 "
    "did do does have has had which who how many much should would could can are is were was "
    "that it its such this any at a an of on in with into and or be been to about originally finally".split()
)
QUESTION_VERB = re.compile(
    r"(?:정|결정|확정|합의|정리|선택|채택|검토|논의|처리|지정|분류|등록|옮겼|바꿨|됐|했)"
    r"(?:(?:했|하였|됐|되었|한|된|해)(?:었)?(?:지|나|니|나요|어요|어|을까|을까요|는지)?"
    r"|(?:었)?(?:지|나|니|나요|어요|어|을까|을까요|는지))"
)
QUESTION = re.compile(r"[?？]|^(?:why|what|where|how|when|which|who)\b|"
                      r"(?:했지|해줘|했나요|됐어|되지|되나|뭐지|인가요)$",re.I)
LEGACY_QUESTION = re.compile(r"[?？]|^(?:why|what|where|how)\b|(?:했지|해줘|했나요|됐어|되지)$",re.I)
NATURAL_TERM_LIMIT = 10
# A short question can use either spelling of a common borrowed term.
QUESTION_ALIASES = (
    ("runtime","런타임"), ("release","릴리스","릴리즈"), ("archive","아카이브"),
    ("repository","repositories","저장소"), ("version","버전"), ("branch","브랜치"),
    ("framework","프레임워크"), ("project","프로젝트"), ("agent","에이전트"),
    ("macos","mac","맥","맥오에스"), ("retention","보존","보관"), ("preview","미리보기","프리뷰"),
    ("documentation","docs","문서"), ("manual","guide","안내서","가이드","매뉴얼"),
    ("deployment","deploy","배포"), ("installation","install","설치"),
    ("policy","policies","정책"), ("artifact","artifacts","산출물"),
    ("record","records","기록"), ("status","상태"), ("support","supported","지원"),
)
ALIASES = {name: group for group in QUESTION_ALIASES for name in group}
QUESTION_ENDINGS = ("했었던","했던","됐었던","됐던","했었지","했으면","했던지","했나요","됐나요","인가요","했는가","해줘","해주세요")
RECALL = (
    (re.compile(r"(?:이\s*프로젝트(?:는|에서)?\s*)?어디까지\s*(?:했(?:었)?지|했어|했나요|됐지|됐어|왔지|진행했지|진행됐어)"
                r"|(?:where (?:did we leave off|are we (?:now|on this))|how far (?:did|have) we (?:get|got))"
                r"(?: on this project)?",re.I),("progress","plan")),
    (re.compile(r"(?:전에\s*|지난번에\s*)?왜\s*(?:이|그)\s*방향(?:으로|을)\s*(?:바꿨지|바뀌었지|바꿨어|변경했지)"
                r"|why did we (?:change|switch) (?:direction|to (?:this|that) approach)(?: last time)?",re.I),("decision","review")),
    (re.compile(r"(?:전에|예전에|지난번에)\s*실패(?:했던|한)\s*(?:방법|접근)(?:은|이 뭐였지|이 뭐야)"
                r"|what (?:failed|didn['’]t work)(?: before| last time)?",re.I),("resolution","retrospective")),
    (re.compile(r"(?:다른 사람(?:한테|에게)\s*)?넘기려면\s*(?:뭘|무엇을)\s*보면\s*(?:되지|돼)"
                r"|(?:what should (?:i|we|they) (?:read|look at|open) (?:for (?:a|the) handoff|to hand (?:this|the project) over))",re.I),("handoff",)),
)
STOP = set("왜 뭐 무엇 뭘 어떻게 언제 어디 어느 이 그 설명 알려 줘 했지 한 했어 했나 이유 다음 것 되었나 그리고 에서 에게 대한 대한건 했는지 있지 있는지 어디서 고 어떻게".split())
SUFFIXES = ("했습니까", "하기로", "했는지", "했을까", "했다가", "했고", "했지", "했어", "했나", "한다면",
            "한다는", "하거나", "하면서", "했는데", "하는지", "되었고", "됐고", "었고", "기까지",
            "에서는", "에서도", "으로는", "이라면", "이라서", "부터", "까지", "에서", "에게", "으로",
            "에는", "에도", "하고", "하는", "하자", "하다", "했다", "했나", "되면", "된", "만", "의",
            "은", "는", "이", "가", "을", "를", "와", "과", "로", "에", "도", "다", "나")
QUERY_BYTES = 64 * 1024
MATCH_LIMIT = 12
PASSAGE_WIDTH = 320
PARAGRAPH_LINES = 12
PARAGRAPH_CHARS = 4096


def checked_query(query):
    require(isinstance(query, str) and len(query) <= QUERY_BYTES
            and len(query.encode("utf-8")) <= QUERY_BYTES, "knowledge-query-invalid")
    return query


def folded(text):
    return unicodedata.normalize("NFC",text).casefold()


def compact(text):
    return "".join(folded(text).split())


def term_word(word, stops, suffixes, *, natural=False):
    if "." in word and (version := VERSION.fullmatch(word)):
        if version[1].endswith(".x"):
            return version[1][:-2]
        return word.removeprefix("v")
    if word.startswith("v") and NUMERIC.fullmatch(word):
        return word[1:]
    if word in stops:
        return None
    if "가" <= word[0] <= "힣":
        for suffix in suffixes:
            if word.endswith(suffix):
                base = word[:-len(suffix)]
                if len(base)>=2 or natural and base in ALIASES:
                    word = base
                    break
    return word if word not in stops and (len(word)>1 or natural and word in ALIASES) else None


def terms(text, *, conversational=False, natural=False):
    stops = STOP | QUESTION_FILLER if conversational else STOP
    if natural:
        stops = stops | QUESTION_WORDS
    suffixes = QUESTION_ENDINGS + SUFFIXES if conversational else SUFFIXES
    if natural:
        suffixes = ("에서만","에만","한테서","였는지") + suffixes
    return tuple(dict.fromkeys(word for token in WORD.finditer(folded(text))
                               if not (natural and QUESTION_VERB.fullmatch(token.group()))
                               if (word := term_word(token.group(),stops,suffixes,natural=natural))))[:16]


def question_forms(term):
    if term in ALIASES:
        return ALIASES[term]
    if not (term.isascii() and term.isalpha() and len(term)>3):
        return term,
    if term.endswith("ies") and len(term)>5:
        return term,term[:-3]+"y"
    if term.endswith("s") and not term.endswith(("ss","us","is")):
        return term,term[:-1]
    if term.endswith("y"):
        return term,term[:-1]+"ies"
    return term,term+"s"


def term_pattern(term, *, series=True, following=""):
    if "." in term:
        version = VERSION.fullmatch(term)
        if not version:
            literal = "v?"+re.escape(term.lstrip("vV")) if NUMERIC.fullmatch(term) else re.escape(term)
            end = r"(?![a-zA-Z0-9]|\.[0-9])"
        else:
            number = term.lstrip("vV")
            if series and re.fullmatch(r"[0-9]+\.[0-9]+",number):
                return rf"{LEFT}v?{re.escape(number)}(?:\.(?:[0-9]+|x))?{VERSION_TAIL}{RIGHT}"
            literal = "v?"+re.escape(number)
            end = RIGHT
            if (version[2] or "").startswith("-") or version[3]:
                end += r"(?!\.[a-zA-Z0-9-])"
        # A query can include the delimiter itself, e.g. a wheel filename.
        # Then the next literal, not a contradictory assertion, binds it.
        if following and not re.match(end,following,re.I):
            end = ""
        return LEFT+literal+end
    if term[0].isdigit() or term[0].isascii():
        return rf"(?<![a-zA-Z0-9.]){re.escape(term)}(?![a-zA-Z0-9])"
    return r"\s*".join(map(re.escape, term))


def version_phrase(phrase):
    # Literal hits require the actual version at this position in the query.
    phrase = " ".join(folded(phrase).split())
    parts = []
    start = 0
    for match in DOTTED.finditer(phrase):
        parts.append(re.escape(phrase[start:match.start()]).replace(r"\ ",r"\s+"))
        parts.append(term_pattern(match[0],series=False,following=phrase[match.end():]))
        start = match.end()
    parts.append(re.escape(phrase[start:]).replace(r"\ ",r"\s+"))
    return re.compile("".join(parts),re.I)


def source_offset(text, offset, *, joined):
    # Match offsets belong to normalized text. Map just the chosen offset
    # back to the original without allocating a table for a whole long line.
    previous = 0
    for run in re.finditer(r"\S+",text):
        if not joined:
            offset -= run.start()-previous
        word = run[0]
        width = len(word) if word.isascii() else len(compact(word))
        if offset < width:
            if not word.isascii():
                offset = bisect_right(range(len(word)+1),offset,key=lambda n:len(compact(word[:n])))-1
            return run.start()+offset
        offset -= width
        previous = run.end()
    return 0


@dataclass(frozen=True)
class Passage:
    line: int
    start: int
    end: int
    heading: str
    mode: str
    score: tuple


class Search:
    def __init__(self, query, *, natural=False):
        phrase = query.strip(" ?!。.？！\t\n")
        self.exact = compact(query.strip(" ?!。？！\t\n"))
        self.intent = next((kinds for pattern,kinds in RECALL if pattern.fullmatch(phrase)),())
        question = bool(QUESTION.search(query))
        self.long_query = len(query.strip())>160
        natural_terms = None
        if natural and question and not self.long_query:
            proposed = terms(query,conversational=True,natural=True)
            legacy_question = bool(LEGACY_QUESTION.search(query))
            legacy_terms = terms(query,conversational=legacy_question)
            if max(len(proposed),len(legacy_terms))<NATURAL_TERM_LIMIT:
                natural_terms = proposed
            else:
                # Multi-clause questions retain the original lexical search.
                question = legacy_question
        self.question = natural_terms is not None
        display_terms = terms(query,conversational=question) if self.question else ()
        self.stops = STOP | QUESTION_FILLER if question else STOP
        self.suffixes = QUESTION_ENDINGS + SUFFIXES if question else SUFFIXES
        self.terms = (frozenset(word for _,word in self.text_terms(folded(query),query=True)) if self.long_query
                      else terms(query,conversational=question) if natural_terms is None else natural_terms)
        self.initials = {self.exact[:1], *(term[0] for term in self.terms)}
        self.why = bool(WHY.search(query))
        self.decision_goal = ""
        if not self.long_query:
            intent = DRAFT_REVIEW.sub(" ",phrase)
            short = question and re.search(r"(?:은|는)$|^what about\b|^how many\b",intent,re.I)
            self.decision_goal = next((role for role,pattern in REQUESTED_STATE if pattern.search(intent)),
                                      "recorded" if self.why or short else "")
        dotted = {term for term in self.terms if "." in term}
        self.versions = dotted if self.long_query else ()
        self.version_patterns = (() if self.long_query else
                                 tuple(re.compile(term_pattern(term),re.I) for term in dotted
                                       if VERSION.fullmatch(term)))
        self.version_phrase = version_phrase(phrase) if not self.long_query and DOTTED.search(phrase) else None
        self.forms = (() if self.long_query else tuple(
            question_forms(term) if self.question else (term,) for term in self.terms))
        self.expressions = tuple(re.compile("|".join(map(term_pattern,forms)),re.I) for forms in self.forms)
        self.join_hints = any(not word.isascii() for forms in self.forms for word in forms)
        self.subject = ()
        if not self.long_query and (self.decision_goal or question):
            # "First" describes the record in "first proposal", but can
            # identify the subject in "first payment".
            intent = PROPOSAL_MODIFIER.sub(" ",ASK_ACTOR.sub(" ",intent))
            subject_words = self.terms if phrase==intent else terms(
                intent,conversational=question,natural=self.question)
            self.subject = tuple(expression for word,expression in zip(self.terms,self.expressions)
                                 if word in subject_words and not QUESTION_ACTION.fullmatch(word))
        # An elliptical question can ask for the original proposal without
        # naming its subject. Keep those expansions in the query language.
        if self.decision_goal=="proposal" and not self.subject and self.terms and question:
            korean = re.search(r"당초|원래|처음|초안|제안",phrase)
            wording = r"초안|제안(?:했|한|하였|함|합니다|됨|입니다)" if korean else r"\b(?:draft|propose[ds]?|proposal)\b"
            # Count the proposal once, irrespective of grammatical words
            # like "was" or an unrelated "original" in the same paragraph.
            self.terms = ("제안" if korean else "proposal",)
            self.subject = self.expressions = (re.compile(wording,re.I),)
            self.forms = (("초안","제안") if korean else ("draft","propose","proposal"),)
            self.join_hints = bool(korean)
            if korean:
                self.initials.update(("초","제"))
        # Numeric parts of filenames, product names and ranges improve recall
        # only. Keep them out of literal matching and release evidence.
        self.number_parts = {
            term: re.compile(r"(?<![0-9])(?<![0-9]\.)"+re.escape(term)+r"(?![0-9]|\.[0-9])")
            for term in dotted if NUMERIC.fullmatch(term)
        } if not self.long_query else {}
        self.any_term = re.compile("|".join(expr.pattern for expr in self.expressions), re.IGNORECASE) if self.expressions else None
        self.display_fill = tuple(re.compile(term_pattern(term),re.I) for term in display_terms
                                  if term not in self.terms)

    def text_terms(self, value, *, query=False):
        for token in WORD.finditer(value):
            if word := term_word(token.group(),self.stops,self.suffixes):
                yield token.start(),word
                # Only expand source tokens, never turn a specific query into a series.
                if not query and self.versions and "." in word and (version := VERSION.fullmatch(word)):
                    series = ".".join(version[1].split(".")[:2])
                    if series != word and series in self.versions:
                        yield token.start(),series

    def literal(self, text):
        return self.literal_folded(folded(text))

    def literal_folded(self, text):
        if self.version_phrase:
            return bool(self.version_phrase.search(text))
        return bool(self.exact and self.exact in "".join(text.split()))

    def term_text(self, text):
        # Unicode re.I also matches ASCII i against dotless i. A coarse
        # substring check must allow every match that the regex could allow.
        hint = text.replace("ı","i")
        return "".join(hint.split()) if self.join_hints else hint

    def score(self, text, *, literal=True):
        if "](" in text:
            text = LINK_TARGET.sub(" ",text)
        text = folded(text)
        exact = literal and self.literal_folded(text)
        if self.long_query:
            hits = self.terms.intersection(word for _,word in self.text_terms(text))
            exact = exact and self.versions.issubset(hits)
            count, weight = len(hits), sum(map(len,hits))
        else:
            hint = self.term_text(text) if self.join_hints or "ı" in text else text
            count = weight = 0
            for term,forms,expression in zip(self.terms,self.forms,self.expressions):
                if any(word in hint for word in forms) and expression.search(text):
                    count += 1
                    weight += len(term)
                elif term in self.number_parts and self.number_parts[term].search(text):
                    # Count the term but reserve its ranking weight for a full version.
                    count += 1
        level = 3 if exact else 2 if count and count==len(self.terms) else 1 if count else 0
        return level, count, weight

    def same_subject(self, text):
        if not self.subject:
            return False
        content = folded(LINK_TARGET.sub(" ",text) if "](" in text else text)
        return all(expression.search(content) for expression in self.subject)

    def mode(self, score):
        return {1:"partial", 2:"paragraph", 3:"exact"}[score[0]]

    def window_start(self, sentence, level):
        # Search on the same text as score(), keeping original offsets even for
        # hidden link destinations, whitespace, decomposed text and case folds.
        if "](" in sentence:
            sentence = LINK_TARGET.sub(lambda match: " " * len(match[0]),sentence)
        if level==3:
            if self.version_phrase:
                offset = self.version_phrase.search(folded(sentence)).start()
                position = source_offset(sentence,offset,joined=False)
            else:
                position = source_offset(sentence,compact(sentence).index(self.exact),joined=True)
            # Retain leading context only if the whole phrase fits.
            start = max(0,position-66)
            return start if self.literal(sentence[start:start+PASSAGE_WIDTH]) else position
        normalized = folded(sentence)
        if self.long_query:
            offset = next(offset for offset,word in self.text_terms(normalized) if word in self.terms)
        else:
            # Prefer the requested version over an earlier, unrelated word.
            groups = (self.version_patterns,self.number_parts.values()) if self.number_parts else ()
            for patterns in groups:
                starts = [hit.start() for pattern in patterns if (hit := pattern.search(normalized))]
                if starts:
                    offset = min(starts)
                    break
            else:
                offset = self.any_term.search(normalized).start()
        position = source_offset(sentence,offset,joined=False)
        return max(0,position-66)

    def passages(self, content, *, matching_lines=None, line_iter=None, selected_line=None):
        """Rank sentence or paragraph occurrences, retaining actual offsets and heading."""
        # If every term starts with a missing Hangul syllable, neither a
        # literal nor a token can match. Normalize decomposed file text first.
        if self.exact and not any(term in ALIASES for term in self.terms) and "](" not in content and all(
                "가" <= c <= "힣" for c in self.initials):
            normalized = unicodedata.normalize("NFC", content)
            if not any(c in content or c in normalized for c in self.initials):
                return [], 0
        # Link destinations can disappear when a passage is measured.
        # Otherwise an absent literal need not be retried for each paragraph.
        normalized = folded(content)
        literal = self.version_phrase is not None or "](" in content or self.exact in "".join(normalized.split())
        if not literal and not self.long_query and not self.number_parts:
            hint = self.term_text(normalized)
            if not any(word in hint for forms in self.forms for word in forms):
                return [], 0
        best = []
        count = 0
        heading = ""
        fenced = False
        group = []

        def submit():
            nonlocal count
            if not group or (selected_line is not None and not group[0][0] <= selected_line <= group[-1][0]):
                return
            paragraph = group[0][1] if len(group) == 1 else "\n".join(line for _, line in group)
            para_score = self.score(paragraph,literal=literal)
            if not para_score[0]:
                return
            for number, line in group:
                if not line.strip() or (selected_line is not None and number != selected_line):
                    continue
                best_on_line = None
                start = 0
                spans = []
                for boundary in SENTENCE_END.finditer(line):
                    spans.append((start, boundary.start()))
                    start = boundary.end()
                spans.append((start, len(line)))
                for start, end in spans:
                    sentence = line[start:end]
                    score = para_score if len(group) == 1 and len(spans) == 1 else self.score(sentence,literal=literal)
                    if not score[0]:
                        continue
                    direct = int(self.same_subject(sentence))
                    if not (direct and self.decision_goal) and score[0] < 2 and para_score[0] < 2 and len(self.terms) > 2 and para_score[1] < 2:
                        continue
                    if len(sentence) > PASSAGE_WIDTH:
                        start += self.window_start(sentence,score[0])
                        end = min(end, start + PASSAGE_WIDTH)
                    prose_text = LINK_TARGET.sub("",sentence) if "](" in sentence else sentence
                    prose = not (sentence.lstrip().startswith(("[","#","|")) and
                                 len(prose_text) < len(sentence) * .55)
                    # Sentence-local hits break ties between equally matching paragraphs.
                    version_context = bool(self.why and DECISION.search(prose_text) and
                                           (any(v.search(prose_text) for v in self.version_patterns) or
                                            self.versions and any(word in self.versions for _,word in self.text_terms(folded(prose_text)))))
                    # Among equal hits prefer the requested subject in one
                    # sentence. "How many?" and "At what interval?" can both
                    # match a paragraph, but refer to different statements.
                    rank = (para_score[0],int(version_context),*para_score[1:],*score,int(prose),direct,-number,-start)
                    # A sibling sentence can complete a paragraph, never a literal hit.
                    mode = "paragraph" if score[0]<3 and para_score[0]>=2 else self.mode(score)
                    if mode=="paragraph" and self.display_fill and not all(
                            term.search(folded(paragraph)) for term in self.display_fill):
                        mode = "partial"
                    result = Passage(number, start, end, heading, mode,rank)
                    count += 1
                    if matching_lines is not None and (best_on_line is None or rank>best_on_line):
                        best_on_line = rank
                        matching_lines[number] = line[start:end]
                    item = (rank, count, result)
                    if len(best) < MATCH_LIMIT:
                        heapq.heappush(best,item)
                    elif rank > best[0][0]:
                        heapq.heapreplace(best,item)

        size = 0
        for number, line in enumerate(content.splitlines() if line_iter is None else line_iter, 1):
            headline = None if fenced else HEADING.match(line)
            fence = FENCE.match(line)
            nonempty = line.strip()
            if not nonempty or headline or fence or LIST_ITEM.match(line) or len(group) >= PARAGRAPH_LINES or size >= PARAGRAPH_CHARS:
                submit()
                group.clear()
                size = 0
            if fence:
                fenced = not fenced
                continue
            if headline:
                heading = headline[1][:150]
            if nonempty:
                group.append((number,line))
                size += len(line)
        submit()
        return [item[2] for item in sorted(best,reverse=True)], count


def passage_excerpt(content, line, start, end):
    lines = content.splitlines() if isinstance(content,str) else content
    if not 1 <= line <= len(lines) or not 0 <= start < end <= len(lines[line-1]):
        return None
    selected = lines[line-1]
    before = lines[max(0,line-3):line-1] + ([selected[:start]] if start else [])
    after = ([selected[end:]] if end < len(selected) else []) + lines[line:line+2]
    return selected[start:end], {
        "start":max(1,line-2), "before":"\n".join(item[-360:] for item in before),
        "after":"\n".join(item[:360] for item in after),
    }
