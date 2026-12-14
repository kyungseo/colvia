"""Bounded literal and paragraph matching with source locations."""
from dataclasses import dataclass

from .codec import require
import heapq
import re
import unicodedata

WORD = re.compile(r"[가-힣]+|[a-zA-Z]+[a-zA-Z0-9]*|[0-9]+(?:\.[0-9]+)*")
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(?:```|~~~)")
DECISION = re.compile(r"(?:하기로\s*(?:결정|확정)|결정했다|확정했다|에\s*우선한다|decided to|supersedes)",re.I)
SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+(?=\S)")
LINK_TARGET = re.compile(r"(?<=\])\((?:[a-zA-Z][a-zA-Z0-9+.-]*:|[./])[^)\n]*\)")
LIST_ITEM = re.compile(r"^ {0,3}(?:[|]|[-*+]\s+|[0-9]{1,4}[.)]\s+)")
QUESTION_FILLER = set("전에 예전 지난번 이번 프로젝트 건지 어떤 보여 보여줘 주세요 부탁 정리였지 did does can could you we what how where when why the our this about please show tell from for".split())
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


def compact(text):
    return "".join(unicodedata.normalize("NFC", text).casefold().split())


def term_word(word, stops, suffixes):
    if word in stops:
        return None
    if "가" <= word[0] <= "힣":
        for suffix in suffixes:
            if word.endswith(suffix) and len(word)-len(suffix)>=2:
                word = word[:-len(suffix)]
                break
    return word if len(word)>1 and word not in stops else None


def terms(text, *, conversational=False):
    stops = STOP | QUESTION_FILLER if conversational else STOP
    suffixes = QUESTION_ENDINGS + SUFFIXES if conversational else SUFFIXES
    return tuple(dict.fromkeys(word for token in WORD.finditer(unicodedata.normalize("NFC",text).casefold())
                               if (word := term_word(token.group(),stops,suffixes))))[:16]


def term_pattern(term):
    if term[0].isdigit() or term[0].isascii():
        return rf"(?<![a-zA-Z0-9.]){re.escape(term)}(?![a-zA-Z0-9])"
    return r"\s*".join(map(re.escape, term))


@dataclass(frozen=True)
class Passage:
    line: int
    start: int
    end: int
    heading: str
    mode: str
    score: tuple


class Search:
    def __init__(self, query):
        phrase = query.strip(" ?!。.？！\t\n")
        self.exact = compact(query.strip(" ?!。？！\t\n"))
        self.intent = next((kinds for pattern,kinds in RECALL if pattern.fullmatch(phrase)),())
        question = bool(re.search(r"[?？]|^(?:why|what|where|how)\b|(?:했지|해줘|했나요|됐어|되지)$",query,re.I))
        self.long_query = len(query)>160
        self.stops = STOP | QUESTION_FILLER if question else STOP
        self.suffixes = QUESTION_ENDINGS + SUFFIXES if question else SUFFIXES
        self.terms = (frozenset(word for _,word in self.text_terms(query)) if self.long_query
                      else terms(query,conversational=question))
        self.initials = {self.exact[:1], *(term[0] for term in self.terms)}
        self.why = bool(re.search(r"왜|이유|\\bwhy\\b",query,re.I))
        self.versions = {term for term in self.terms if term[0].isdigit() and "." in term} if self.long_query else ()
        self.version_patterns = (() if self.long_query else
                                 tuple(re.compile(term_pattern(term)) for term in self.terms
                                       if term[0].isdigit() and "." in term))
        self.expressions = (() if self.long_query else
                            tuple(re.compile(term_pattern(item), re.IGNORECASE) for item in self.terms))
        self.any_term = re.compile("|".join(expr.pattern for expr in self.expressions), re.IGNORECASE) if self.expressions else None

    def text_terms(self, value):
        for token in WORD.finditer(unicodedata.normalize("NFC",value).casefold()):
            if word := term_word(token.group(),self.stops,self.suffixes):
                yield token.start(),word

    def score(self, text):
        if "](" in text:
            text = LINK_TARGET.sub("",text)
        exact = bool(self.exact and self.exact in compact(text))
        if self.long_query:
            hits = self.terms.intersection(word for _,word in self.text_terms(text))
            count, weight = len(hits), sum(map(len,hits))
        else:
            if not exact and (not self.any_term or not self.any_term.search(text)):
                return 0, 0, 0
            weights = [len(term) for term, expression in zip(self.terms, self.expressions) if expression.search(text)]
            count, weight = len(weights), sum(weights)
        level = 3 if exact else 2 if count and count==len(self.terms) else 1 if count else 0
        return level, count, weight

    def mode(self, score):
        return {1:"partial", 2:"paragraph", 3:"exact"}[score[0]]

    def passages(self, content, *, matching_lines=None, line_iter=None):
        """Rank sentence or paragraph occurrences, retaining actual offsets and heading."""
        # If every term starts with a missing Hangul syllable, neither a
        # literal nor a token can match. Normalize decomposed file text first.
        if self.exact and "](" not in content and all("가" <= c <= "힣" for c in self.initials):
            normalized = unicodedata.normalize("NFC", content)
            if not any(c in content or c in normalized for c in self.initials):
                return [], 0
        best = []
        count = 0
        heading = ""
        fenced = False
        group = []

        def submit():
            nonlocal count
            if not group:
                return
            paragraph = group[0][1] if len(group) == 1 else "\n".join(line for _, line in group)
            para_score = self.score(paragraph)
            if not para_score[0]:
                return
            for number, line in group:
                if not line.strip():
                    continue
                start = 0
                spans = []
                for boundary in SENTENCE_END.finditer(line):
                    spans.append((start, boundary.start()))
                    start = boundary.end()
                spans.append((start, len(line)))
                for start, end in spans:
                    sentence = line[start:end]
                    score = para_score if len(group) == 1 and len(spans) == 1 else self.score(sentence)
                    if not score[0]:
                        continue
                    if score[0] < 2 and para_score[0] < 2 and len(self.terms) > 2 and para_score[1] < 2:
                        continue
                    if len(sentence) > PASSAGE_WIDTH:
                        focus = self.any_term.search(sentence) if self.any_term else None
                        if self.long_query:
                            position = next((offset for offset,word in self.text_terms(sentence)
                                             if word in self.terms),0)
                        elif focus is None and self.exact:
                            position = sentence.casefold().find(self.exact)
                        else:
                            position = focus.start() if focus else 0
                        start += max(0, position - 66)
                        end = min(end, start + PASSAGE_WIDTH)
                    prose = not (sentence.lstrip().startswith(("[","#","|")) and
                                 len(LINK_TARGET.sub("",sentence)) < len(sentence) * .55)
                    # Sentence-local hits break ties between equally matching paragraphs.
                    version_context = bool(self.why and DECISION.search(sentence) and
                                           (any(v.search(sentence) for v in self.version_patterns) or
                                            self.versions and any(word in self.versions for _,word in self.text_terms(sentence))))
                    rank = (para_score[0],int(version_context),*para_score[1:],*score,int(prose),-number,-start)
                    result = Passage(number, start, end, heading, self.mode(max(score,para_score)),rank)
                    count += 1
                    if matching_lines is not None:
                        matching_lines.setdefault(number, line[start:end])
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
