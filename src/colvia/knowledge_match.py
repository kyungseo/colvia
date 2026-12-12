"""Bounded literal and paragraph matching with source locations."""
from dataclasses import dataclass
import heapq
import re
import unicodedata

WORD = re.compile(r"[가-힣]+|[a-zA-Z]+[a-zA-Z0-9]*|[0-9]+(?:\.[0-9]+)*")
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(?:```|~~~)")
DECISION = re.compile(r"(?:하기로\s*(?:결정|확정)|결정했다|확정했다|에\s*우선한다|decided to|supersedes)",re.I)
SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+(?=\S)")
SPACE = re.compile(r"\s+")
LINK_TARGET = re.compile(r"(?<=\])\((?:[a-zA-Z][a-zA-Z0-9+.-]*:|[./])[^)\n]*\)")
LIST_ITEM = re.compile(r"^ {0,3}(?:[|]|[-*+]\s+|[0-9]{1,4}[.)]\s+)")
STOP = set("왜 뭐 무엇 뭘 어떻게 언제 어디 어느 이 그 설명 알려 줘 했지 한 했어 했나 이유 다음 것 되었나 그리고 에서 에게 대한 대한건 했는지 있지 있는지 어디서 고 어떻게".split())
SUFFIXES = ("했습니까", "하기로", "했는지", "했을까", "했다가", "했고", "했지", "했어", "했나", "한다면",
            "한다는", "하거나", "하면서", "했는데", "하는지", "되었고", "됐고", "었고", "기까지",
            "에서는", "에서도", "으로는", "이라면", "이라서", "부터", "까지", "에서", "에게", "으로",
            "에는", "에도", "하고", "하는", "하자", "하다", "했다", "했나", "되면", "된", "만", "의",
            "은", "는", "이", "가", "을", "를", "와", "과", "로", "에", "도", "다", "나")
MATCH_LIMIT = 12
PASSAGE_WIDTH = 320
PARAGRAPH_LINES = 12
PARAGRAPH_CHARS = 4096


def compact(text):
    return SPACE.sub("", unicodedata.normalize("NFC", text).casefold())


def terms(text):
    result = {}
    for match in WORD.finditer(unicodedata.normalize("NFC", text).casefold()):
        word = match.group()
        if word in STOP:
            continue
        if "가" <= word[0] <= "힣":
            for suffix in SUFFIXES:
                if word.endswith(suffix) and len(word) - len(suffix) >= 2:
                    word = word[:-len(suffix)]
                    break
        if len(word) > 1 and word not in STOP:
            result[word] = None
    return tuple(result)[:16]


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
        self.exact = compact(query.strip(" ?!。？！\t\n"))
        self.terms = terms(query)
        self.why = bool(re.search(r"왜|이유|\bwhy\b",query,re.I))
        self.versions = tuple(re.compile(term_pattern(term)) for term in self.terms if term[0].isdigit() and "." in term)
        self.expressions = tuple(re.compile(term_pattern(item), re.IGNORECASE) for item in self.terms)
        self.any_term = re.compile("|".join(expr.pattern for expr in self.expressions), re.IGNORECASE) if self.expressions else None

    def score(self, text):
        text = LINK_TARGET.sub("",text)
        exact = bool(self.exact and self.exact in compact(text))
        if not exact and (not self.any_term or not self.any_term.search(text)):
            return 0, 0, 0
        weights = [len(term) for term, expression in zip(self.terms, self.expressions) if expression.search(text)]
        level = 3 if exact else 2 if len(weights) == len(self.terms) else 1 if weights else 0
        return level, len(weights), sum(weights)

    def mode(self, score):
        return {1:"partial", 2:"paragraph", 3:"exact"}[score[0]]

    def passages(self, content):
        """Rank sentence or paragraph occurrences, retaining actual offsets and heading."""
        best = []
        count = 0
        heading = ""
        fenced = False
        group = []

        def submit():
            nonlocal count
            if not group:
                return
            paragraph = "\n".join(line for _, line in group)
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
                    score = self.score(sentence)
                    if not score[0]:
                        continue
                    if score[0] < 2 and para_score[0] < 2 and len(self.terms) > 2 and para_score[1] < 2:
                        continue
                    if len(sentence) > PASSAGE_WIDTH:
                        focus = self.any_term.search(sentence) if self.any_term else None
                        if focus is None and self.exact:
                            position = sentence.casefold().find(self.exact)
                        else:
                            position = focus.start() if focus else 0
                        start += max(0, position - 66)
                        end = min(end, start + PASSAGE_WIDTH)
                    prose = not (sentence.lstrip().startswith(("[","#","|")) and
                                 len(LINK_TARGET.sub("",sentence)) < len(sentence) * .55)
                    # Sentence-local hits break ties between equally matching paragraphs.
                    version_context = bool(self.why and any(v.search(sentence) for v in self.versions) and DECISION.search(sentence))
                    rank = (para_score[0],int(version_context),*para_score[1:],*score,int(prose),-number,-start)
                    result = Passage(number, start, end, heading, self.mode(max(score,para_score)),rank)
                    count += 1
                    item = (rank, count, result)
                    if len(best) < MATCH_LIMIT:
                        heapq.heappush(best,item)
                    elif rank > best[0][0]:
                        heapq.heapreplace(best,item)

        size = 0
        for number, line in enumerate(content.splitlines(), 1):
            headline = None if fenced else HEADING.match(line)
            if not line.strip() or headline or FENCE.match(line) or LIST_ITEM.match(line) or len(group) >= PARAGRAPH_LINES or size >= PARAGRAPH_CHARS:
                submit()
                group.clear()
                size = 0
            if FENCE.match(line):
                fenced = not fenced
                continue
            if headline:
                heading = headline[1][:150]
            if line.strip():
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
