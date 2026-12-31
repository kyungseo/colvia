"""Find passages for compound decision questions without changing search ranks."""
import re
from time import monotonic

from .knowledge_decisions import CONDITION, DECIDED, HEADING, QUOTED, UNRESOLVED
from .knowledge_match import SENTENCE_END, VERSION, WHY, term_pattern, terms
from .knowledge_relations import LINK

SPLIT = re.compile(r"분리|떼어|뺐|별도\s*(?:도구|제품|저장소)|\b(?:split|separat\w*|spin[ -]?off|spun off)\b", re.I)
INTEGRATE = re.compile(r"(?:재\s*)?통합|합쳤|합치|합친|되가져|넣었|넣고|다시.{0,20}(?:넣|묶|합)|"
                       r"\b(?:merg\w*|integrat\w*|bring back|brought back|move back)\b", re.I)
RELEASE = re.compile(r"포함|편입|출시|배포|\b(?:includ\w*|add(?:s|ed|ing)?|releas\w*|ship\w*)\b", re.I)
CONTRAST = re.compile(r";\s*|(?:,\s*|\s+)\b(?:but|whereas|however)\b[,\s]*|(?:했|였|되었)지만\s*", re.I)
NOT_RELEASE = re.compile(
    r"(?:출시|배포|포함|편입)(?:을|를)?\s*하(?:지\s*않|지\s*못|지\s*말)|넣지\s*않|"
    r"\b(?:not to|never to|to not|to never|never decided|did not decide|decided against|instead of|unless|no earlier than|"
    r"at least|or later|or earlier|and later)\b", re.I)
VERSION_RANGE = re.compile(r"^\s*\x60?\s*(?:이후|이상|이전|이하)")
KOREAN_TARGET = re.compile(r"^\x60?\s*(?:에|으로|로)\s*(?:(?:함께|같이|정식으로|우선)\s*)?(?:출시|배포|포함|편입|넣)")
KOREAN_OBJECT = re.compile(r"[가-힣]+(?:을|를)(?=\s|[,.:])")
ENGLISH_TARGET = re.compile(r"\b(?:in|for|with)\s+(?:the\s+)?(?:(?:release|version)\s+)?\x60?$", re.I)
CANDIDATE_AFTER = re.compile(
    r"^\x60?\s*(?:(?:출시\s*|릴리스\s*)?후보"
    r"(?:(?:로|였(?:다|고|지만)|이었(?:다|고|지만)|이다|입니다|가|는|를)(?=\s|[.,;!?。！？]|$)"
    r"|(?=\s*(?:[.,;:!?。！？)\]]|$)))"
    r"|(?:as\s+(?:a\s+|the\s+)?)?(?:release\s+)?candidate\b"
    r"(?=\s*(?:[.,;:!?)\]]|$)|\s+(?:because|pending|until|due|while|was|would)\b))", re.I)
CANDIDATE_BEFORE = re.compile(
    r"\b(?:release\s+)?candidate\s+for\s+(?:version\s+)?\x60?$", re.I)
MOTIVE = re.compile(r"근거|이유|때문|중복|쉬워|수록|비용|늘어|줄이|어렵|위해|"
                    r"\b(?:because|since|reason|easier|cost|delay|duplicat\w*|so that|avoid\w*)\b", re.I)
CHANGE_SECTION = re.compile(r"무엇이 바뀌|달라진 점|변경 (?:이유|근거)|what changed|reason", re.I)
OPPOSITION = re.compile(r"망설|반대|보류|against|rejected", re.I)
EXPLICIT_RELEASE = re.compile(r"하기로\s*(?:결정|확정)|결정했다|확정했다|\bdecided\s+to\b", re.I)
QUERY_FILLER = frozenset(
    "왜 무슨 배경 이유 때문에 결국 처음 예전 당시 나중 이후 다시 비교 결정 설명 변경 방향 독립 별도 도구 "
    "후보 언제 들어 갔어 넣었고 옮겼고 우리 결과 제품 전환 검토 "
    "why when first then after before did was were and later finally back we it into in by "
    "a an is be originally now set moved move brought bring separate standalone tool product "
    "reason rationale decision considered consider version candidate changed".split()
)


def release_versions(text):
    # The lexical scan consumes malformed build chains in one pass. Never
    # attribute a decision to one of their version-like fragments.
    return (match for match in VERSION.finditer(text) if (match[3] or "").count("+")<=1)


def version_key(match):
    parts = match[1].lower().removesuffix(".x").split(".")
    return tuple(parts), (match[2] or "").lower(), (match[3] or "").lower()


def release_candidate(line):
    # Navigation and benchmark links do not state that a release was a candidate.
    prose = LINK.sub(" ",line)
    return any(CANDIDATE_AFTER.match(prose[match.end():]) or
               CANDIDATE_BEFORE.search(prose[:match.start()])
               for match in release_versions(prose))


STAGES = ("separation", "integration", "candidate", "release")


class DecisionQuestion:
    def __init__(self, anchors, kinds, versions, deadline):
        self.anchors = tuple(re.compile(term_pattern(term), re.I) for term in anchors)
        self.kinds, self.versions = kinds, versions
        self.deadline = deadline
        self.entries = {kind: [] for kind in kinds}
        self.limited = False

    @classmethod
    def parse(cls, question, *, deadline):
        if not WHY.search(question):
            return None
        specified = {version_key(match) for match in release_versions(question)}
        exact = {value for value in specified if len(value[0])==3 or value[1] or value[2]}
        exact_families = {parts[:2] for parts, _, _ in exact}
        families = {parts for parts, _, _ in specified-exact if parts not in exact_families}
        versions = exact,families
        kinds = tuple(kind for kind, pattern in (("separation", SPLIT), ("integration", INTEGRATE))
                      if pattern.search(question))
        if specified and (kinds or RELEASE.search(question)):
            kinds += ("candidate", "release")
        if len(kinds) < 2:
            return None
        anchors = [term for term in terms(question, conversational=True)
                   if term not in QUERY_FILLER and not term[0].isdigit()
                   and not any(pattern.search(term) for pattern in (SPLIT, INTEGRATE, RELEASE))]
        # No subject or only a generic action: leave the ordinary results in place.
        if len(anchors) < 2:
            return None
        return cls(anchors[:2], kinds, versions, deadline)

    def topic(self, text):
        return all(anchor.search(text) for anchor in self.anchors)

    def has_release_mismatch(self, line):
        return ("release" in self.entries and RELEASE.search(line) and next(release_versions(line),None)
                and not any(self.release_passages(line)))

    def release_passages(self, line):
        exact,families = self.versions
        if (UNRESOLVED.search(line) or CONDITION.search(line)
                or any(DECIDED.search(item[0]) or EXPLICIT_RELEASE.search(item[0]) for item in QUOTED.finditer(line))):
            return
        for sentence in SENTENCE_END.split(line):
            for clause in CONTRAST.split(sentence):
                if (not RELEASE.search(clause) or not self.topic(clause)
                        or not (EXPLICIT_RELEASE.search(clause) or DECIDED.search(clause))
                        or NOT_RELEASE.search(clause)):
                    continue
                # A version in a link destination is not a release decision.
                prose = LINK.sub(lambda link: link[1],clause)
                versions = {version_key(match):match for match in release_versions(prose)}
                if len(versions)!=1:
                    continue
                value,match = next(iter(versions.items()))
                before,after = prose[:match.start()],prose[match.end():]
                if VERSION_RANGE.match(after):
                    continue
                if not self.release_target(before,after):
                    continue
                if value in exact or value[0][:2] in families:
                    yield clause,match[0]

    def release_target(self, before, after):
        # Attach the topic to the release action, not to another clause
        # that happens to discuss the same topic.
        if KOREAN_TARGET.match(after):
            objects = list(KOREAN_OBJECT.finditer(before))
            if len(objects)>1:
                before = before[objects[-2].end():]
            return self.topic(before)
        if ENGLISH_TARGET.search(before):
            verbs = list(RELEASE.finditer(before))
            return bool(verbs and self.topic(before[verbs[-1].end():]))
        return False

    def consider(self, key, title, lines, state):
        if monotonic() >= self.deadline:
            self.limited = True
            return
        topical_title = self.topic(title)
        join_title = INTEGRATE.search(title)
        section = ""
        for number, row in enumerate(lines, 1):
            if number % 64 == 0 and monotonic() >= self.deadline:
                self.limited = True
                return
            if match := HEADING.match(row):
                section = match[1].strip(" #")
                continue
            line = row.strip()
            if not line or line.startswith(("<", "|")):
                continue
            local_topic = self.topic(line) or self.topic(section)
            if not topical_title and not local_topic:
                continue
            motives = MOTIVE.findall(line)
            if "separation" in self.entries and motives and not OPPOSITION.search(section):
                in_section = SPLIT.search(section)
                if in_section or SPLIT.search(line):
                    self.add("separation", key, title, number, row, section,
                             (bool(in_section), bool(MOTIVE.search(section)), len(motives)))
            if "integration" in self.entries and motives:
                in_section = ((INTEGRATE.search(section) and WHY.search(section))
                              or (join_title and CHANGE_SECTION.search(section)))
                causal_line = any(word.casefold() not in {"이유","근거","reason"} for word in motives)
                if in_section or (local_topic and causal_line and INTEGRATE.search(line)):
                    self.add("integration", key, title, number, row, section,
                             (bool(in_section), bool(join_title), len(motives)))
            if "candidate" in self.entries and release_candidate(line):
                self.add("candidate", key, title, number, row, section, (bool(motives), bool(join_title), len(motives)))
            if ("release" in self.entries and state not in {"draft","superseded","in review","초안","대체됨","검토 중"}
                    and local_topic):
                for clause,version in self.release_passages(line):
                    start = row.index(clause)
                    self.add("release",key,title,number,row,section,(bool(EXPLICIT_RELEASE.search(clause)),),
                             span=(start,start+len(clause)),version=version)

    def add(self, kind, key, title, number, row, section, strength, *, span=None, version=""):
        start, stop = span or (len(row)-len(row.lstrip()),len(row))
        self.limited |= stop > start+280
        record = (strength,-number,key,title,start,min(stop,start+280),section[:150],version)
        entries = self.entries[kind]
        entries.append(record)
        entries.sort(reverse=True)
        if version:
            unique = {}
            for entry in entries:
                unique.setdefault(entry[-1].lstrip("vV"),entry)
            self.limited |= len(unique)>3
            entries[:] = list(unique.values())[:3]
        else:
            limit = 2 if kind=="separation" else 1
            self.limited |= len(entries)>limit
            del entries[limit:]

    def results(self):
        present = sum(bool(items) for items in self.entries.values())
        if not present or (present==1 and "release" not in self.entries):
            return ()
        return tuple((kind,self.entries[kind]) for kind in STAGES if kind in self.entries)
