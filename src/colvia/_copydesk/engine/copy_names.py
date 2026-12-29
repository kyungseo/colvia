"""Match registered names on a comparison view; edit only their original spans."""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
import re
import unicodedata


class PreviewError(ValueError):
    def __init__(self, ko, en):
        super().__init__(ko)
        self.en = en


def validate_text(value):
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} and c not in "\r\n\t" for c in value):
        raise PreviewError("표시할 수 없는 제어 문자가 있습니다.", "The text contains unsupported control characters.")


# Fold only fullwidth ASCII spellings. General compatibility normalization
# would also equate unrelated symbols (for example, circled letters).
WIDTH = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}
WIDTH[ord("’")] = ord("'")


def folded(value):
    return unicodedata.normalize("NFD", value.translate(WIDTH).casefold())


def key(value):
    return re.sub(r"\s+", " ", folded(value))


def comparison(value):
    """Build the lookup key and map valid match boundaries into the original."""
    if value.isascii() and not re.search(r"[^\S ]| {2}", value):
        return value.lower(), range(len(value) + 1)
    parts = []
    end = 0
    boundaries = {0: 0}
    for match in re.finditer(r"\s+|\S", value):
        segment = match.group()
        part = " " if segment.isspace() else folded(segment)
        parts.append(part)
        end += len(part)
        boundaries[end] = match.end()
    return "".join(parts), boundaries


PARTICLES = "와의 과의 에서의 까지 부터 께서 처럼 보다 한테 에게는 에는 으로는 로서 로써 만큼 마다 이나 이랑 이란 이라는 이다 입니다 이며 이고 였다 이었다 에게서 에서는 으로 에서 에게 은 는 이 가 을 를 의 과 와 도 만 로 게 에 님".split()
SUFFIX = "|".join(key(p) for p in sorted(PARTICLES, key=len, reverse=True))
# Paired forms among the supported particles. For 로/으로, a final ㄹ
# takes the same form as a vowel. Other scripts have no inferred ending.
AFTER_CONSONANT = {"은", "이", "을", "과", "과의", "이나", "이랑", "이란", "이라는", "이었다"}
AFTER_VOWEL = {"는", "가", "를", "와", "와의", "였다"}


# An apostrophe can be a possessive or an internal name connector. Keep
# both ends of a compound intact on the folded and the literal editing paths.
_LETTER = r"(?:[^\W\d_]|[\u0300-\u036f])"
_JOINER = r"[-‐‑－'’ʼ＇]"
_INSIDE = re.compile(rf"(?<={_LETTER}{_JOINER})(?={_LETTER})")
_CONTINUES = re.compile(rf"(?<={_LETTER})(?!['’ʼ＇][sSｓＳ](?!\w)){_JOINER}{_LETTER}")


def compound_edge(text, first, last):
    return bool(_INSIDE.match(text, first) or _CONTINUES.match(text, last))


def word_pattern(tokens):
    """Match whole spellings and trailing Korean particles in a key() view."""
    word = r"[\w\u0300-\u036f]"
    choices = "|".join(map(re.escape, sorted(set(tokens) - {""}, key=len, reverse=True)))
    if not choices:
        return None
    return re.compile(rf"(?<!{word})(?!{_INSIDE.pattern})(?:{choices})(?!{_CONTINUES.pattern})"
                      rf"(?=(?P<particle>{SUFFIX})?(?!{word}))")


def contains_label(view, label):
    """Compare a complete replacement label in a normalized source view."""
    word = r"[\w\u0300-\u036f]"
    token = key(label)
    if token not in view:
        return False
    return re.search(r"(?<!"+word+")"+re.escape(token)+r"(?=(?:"+SUFFIX+")?(?!"+word+"))", view) is not None


class ProtectedSpans:
    def __init__(self, text, pattern):
        self.spans = [m.span() for m in pattern.finditer(text)] if pattern else []
        self.ends = [end for _, end in self.spans]

    def overlaps(self, first, last):
        index = bisect_right(self.ends, first)
        return index < len(self.spans) and self.spans[index][0] < last


def particle_fits(spelling, particle):
    if not particle:
        return True
    ending = unicodedata.normalize("NFC", spelling)[-1]
    if not "가" <= ending <= "힣":
        return True
    final = (ord(ending) - ord("가")) % 28
    suffix = unicodedata.normalize("NFC", particle)
    if suffix in {"으로", "으로는", "로", "로서", "로써"}:
        return suffix.startswith("으로") == (final not in {0, 8})
    if suffix in AFTER_CONSONANT:
        return final != 0
    if suffix in AFTER_VOWEL:
        return final == 0
    return True


KINDS = ("사람", "업체", "운송사", "기관", "부서", "제품", "프로젝트", "장소",
         "Person", "Vendor", "Carrier", "Organization", "Department", "Product", "Project", "Place")


@dataclass(frozen=True)
class Name:
    original: str
    replacement: str
    aliases: tuple = ()


KEEP = object()


class RegisteredNames:
    def __init__(self, names, *, name_limit=64, spelling_limit=128):
        self.names = tuple(names)
        self.options = defaultdict(list)
        self.primary = {}
        self.counts = {}
        self.alias_counts = {}
        self.kept = 0
        self.source_views = []
        self.confirm_merge = None
        error = PreviewError("등록 이름·별칭·대체 이름의 값과 중복을 확인해 주세요.",
                             "Check the registered names, aliases and replacements for invalid or duplicate entries.")
        if len(self.names) > name_limit or sum(len(n.aliases) for n in self.names) > 128:
            raise error
        for name in self.names:
            if (not re.fullmatch(r"(?:" + "|".join(KINDS) + r") [A-Z]+(?:-[0-9]+)?", name.replacement)
                    or name.replacement in self.counts):
                raise error
            self.counts[name.replacement] = self.alias_counts[name.replacement] = 0
            for spelling in (name.original, *name.aliases):
                validate_text(spelling)
                if not spelling.strip() or spelling.strip() != spelling or len(spelling)>spelling_limit or any(c in spelling for c in "\r\n\t"):
                    raise error
                token = key(spelling)
                if name in self.options[token]:
                    raise error
                self.options[token].append(name)
            self.primary[key(name.original)] = name
        if any(len(self.options[s]) != 1 for s in self.primary):
            raise error
        if any(spelling in key(n.replacement) for spelling in self.options for n in self.names):
            raise error
        # A shared initial and surname is only a prompt for human review.
        # A unique abbreviation remains untouched until the user registers it.
        initials = defaultdict(list)
        for name in self.names:
            words = key(name.original).split(" ")
            if len(words) >= 2 and re.fullmatch(r"[a-z]+", words[0]):
                initials[words[0][0] + ". " + words[-1]].append(name)
        for spelling, candidates in initials.items():
            if spelling in self.primary or (spelling not in self.options and len(candidates) == 1):
                continue
            options = self.options[spelling]
            options.extend(name for name in candidates if name not in options)
        self.review_residual = None
        # Residual review must use the same boundaries as replacement. A short
        # spelling inside an unrelated word is not a remaining identity.
        self.pattern = word_pattern(self.options)

    def check_collisions(self, text, *, allow_literal_labels=False):
        view = key(text)
        self.source_views.append(view)
        if not allow_literal_labels and any(contains_label(view, n.replacement) for n in self.names):
            raise PreviewError("원문이나 질문에 이미 있는 대체 이름입니다.", "A replacement name already occurs in the source or question.")

    def replace(self, text, where, resolve=None, *, protected_pattern=None, replacements=None):
        validate_text(text)
        if not self.pattern:
            return text
        protected = ProtectedSpans(text, protected_pattern)
        view, boundaries = comparison(text)
        parts = []
        previous = 0
        identities = {}
        decisions = {}
        kept_positions = set()
        for m in self.pattern.finditer(view):
            if m.start() not in boundaries or m.end() not in boundaries:
                continue
            first, last = boundaries[m.start()], boundaries[m.end()]
            if protected.overlaps(first, last):
                continue
            if not particle_fits(m.group(), m.group("particle")):
                continue  # The residual review will ask before altering this span.
            options = self.options[m.group()]
            if len(options)==1:
                chosen = options[0]
            else:
                if resolve is None:
                    raise PreviewError("이 별칭이 가리키는 대상을 확인해 주세요.", "Review the context and choose who this alias refers to.")
                begin = max(text.rfind("\n", 0, first)+1, first-80)
                newline = text.find("\n", last)
                end = min(newline if newline >= 0 else len(text), last+80)
                context = text[begin:first]+"⟦"+text[first:last]+"⟧"+text[last:end]
                chosen = resolve(where, context, tuple(options))
                if chosen is KEEP:
                    kept_positions.add((first,last))
                    continue
                chosen = self.resolve_choice(text[first:last],chosen,options)
                if chosen not in options:
                    raise PreviewError("별칭의 대상을 확인해야 합니다.", "Choose the identity for this occurrence before continuing.")
            if not where.startswith("CSV ") and re.search(r"[.!?。！？](?:\s|$)|[\r\n]", text[previous:first]):
                identities.clear()
            other = identities.get(chosen.replacement)
            if other and key(text[other[0]:other[1]]) != m.group():
                earlier = text[other[0]:other[1]]
                if not self.confirm_merge:
                    raise PreviewError("같은 대상인지 확인해 주세요.", "Confirm the identity before proceeding.")
                if not self.confirm_merge(where, text, text[:first]+chosen.replacement+text[last:],
                                          earlier, text[first:last], chosen.replacement):
                    # Revisit the alias, even when it preceded the full name.
                    span = (first,last) if m.group() not in self.primary else other
                    options_here = self.options[key(text[span[0]:span[1]])]
                    if not resolve:
                        raise PreviewError("별칭의 대상을 선택해 주세요.", "Choose the identity for this alias.")
                    alternate = resolve(where, self.context(text,*span), tuple(options_here))
                    alternate=self.resolve_choice(text[span[0]:span[1]],alternate,options_here)
                    if alternate is not KEEP and (alternate not in options_here or alternate == chosen):
                        raise PreviewError("다른 대상 또는 유지를 선택해 주세요.", "Choose a different identity or keep this spelling.")
                    if span == other:
                        decisions.pop(other, None)
                        if alternate is KEEP:
                            kept_positions.add(other)
                        else:
                            decisions[other] = alternate
                        identities.pop(chosen.replacement, None)
                    elif alternate is KEEP:
                        kept_positions.add(span)
                        continue
                    else:
                        chosen = alternate
            previous=last
            identities[chosen.replacement] = (first,last)
            decisions[first,last] = chosen
        previous = 0
        approved_keeps = set()
        length = 0
        for first,last in sorted(set(decisions) | kept_positions):
            parts.append(text[previous:first])
            length += first-previous
            spelling = text[first:last]
            choice = decisions.get((first,last),KEEP)
            result = self.apply_decision(spelling,choice,self.options[key(spelling)])
            parts.append(result)
            if choice is KEEP:
                approved_keeps.add((length,length+len(result)))
            elif replacements is not None:
                replacements.append((length,length+len(result),result,spelling))
            length += len(result)
            previous = last
        parts.append(text[previous:])
        return self.review_remaining("".join(parts),where,approved_keeps,protected_pattern)

    def review_remaining(self,text,where,approved_keeps,protected_pattern=None):
        # Check the actual revised value, including both edges of each replacement.
        for _ in range(8):
            protected = ProtectedSpans(text, protected_pattern)
            folded, offsets = comparison(text)
            edits = []
            pos = 0
            while match := self.pattern.search(folded,pos):
                if match.start() not in offsets or match.end() not in offsets:
                    raise PreviewError("글자 경계를 확인할 수 없습니다.", "Could not resolve the original character boundaries.")
                first,last = offsets[match.start()],offsets[match.end()]
                # Keeping an occurrence does not decide another name starting inside it.
                pos = match.start()+1
                if protected.overlaps(first,last) or (first,last) in approved_keeps:
                    continue
                if not self.review_residual:
                    raise PreviewError("남은 등록 이름을 확인해 주세요.", "Review the remaining registered spelling before saving.")
                options = self.options[match.group()]
                decision = self.review_residual(where,self.context(text,first,last),tuple(options))
                value = self.apply_decision(text[first:last],decision,options)
                if decision is KEEP:
                    approved_keeps.add((first,last))
                else:
                    edits.append((first,last,value))
                    pos = match.end()
            if not edits:
                return text
            previous = 0
            parts = []
            for first,last,value in edits:
                parts.extend((text[previous:first],value))
                previous = last
            parts.append(text[previous:])
            # Carry a decision only if all of its original characters survived.
            surviving = set()
            shift = edit_index = 0
            for first,last in sorted(approved_keeps):
                while edit_index < len(edits) and edits[edit_index][1] <= first:
                    left,right,value = edits[edit_index]
                    shift += len(value)-(right-left)
                    edit_index += 1
                if edit_index == len(edits) or edits[edit_index][0] >= last:
                    surviving.add((first+shift,last+shift))
            text = "".join(parts)
            approved_keeps = surviving
        raise PreviewError("서로 겹치는 이름을 다시 등록해 주세요.", "Review the overlapping replacement names before saving.")

    @staticmethod
    def context(text, first, last):
        return text[max(0,first-80):first]+"⟦"+text[first:last]+"⟧"+text[last:last+80]

    def resolve_choice(self,spelling,chosen,options):
        if isinstance(chosen, str):
            kind = options[0].replacement.rsplit(" ", 1)[0]
            if (not re.fullmatch(re.escape(kind) + " [A-Z]+", chosen)
                    or chosen in self.counts
                    or any(contains_label(source, chosen) for source in self.source_views)
                    or any(token in key(chosen) for token in self.options)):
                raise PreviewError("새 대체 이름이 원문·역할 또는 등록한 이름과 겹칩니다.",
                                   "Choose an unused replacement of the same kind, distinct from source text and roles.")
            chosen = Name(spelling, chosen)
            options.append(chosen)
            self.counts[chosen.replacement] = self.alias_counts[chosen.replacement] = 0
        return chosen

    def apply_decision(self, spelling, choice, options):
        if choice is KEEP:
            self.kept += 1
            return spelling
        choice=self.resolve_choice(spelling,choice,options)
        if choice not in options:
            raise PreviewError("대상을 선택해 주세요.", "Choose the identity for this occurrence.")
        self.counts[choice.replacement] += 1
        if key(spelling) not in self.primary:
            self.alias_counts[choice.replacement] += 1
        return choice.replacement
