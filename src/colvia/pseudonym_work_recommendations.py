"""Owner-only name and mask suggestions for a protected Work review."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from ._copydesk.engine.copy_names import PreviewError, key
from ._copydesk.review_masks import csv_records
from .pseudonym_detection import definite_copy_values, detect, label_for
from .pseudonym_limits import NAME_CHARACTERS
from .pseudonym_name_clues import attached_name_spans, english_name_clues
from .pseudonym_result_names import references
from .pseudonym_rules import kind_name
from .ui_language import ui_language, ui_text


@dataclass(frozen=True, slots=True)
class Recommendation:
    start: int
    end: int
    kind: str

    @property
    def span(self):
        return self.start, self.end


@dataclass(frozen=True, slots=True)
class NameRecommendation:
    original: str
    label: str
    occurrences: tuple[Recommendation, ...]


def category(kind):
    if kind == 'attached-name':
        return ui_text('이름과 같은 부분', 'Text matching a name')
    if kind == 'possible-secret':
        return ui_text('민감한 번호 또는 코드', 'Potentially sensitive number or code')
    return kind_name(kind, ui_language())


def covered(ranges, span):
    first, last = span
    at = bisect_right(ranges, first, key=lambda pair: pair[0]) - 1
    if at < 0:
        return False
    end = ranges[at][1]
    while end < last and at + 1 < len(ranges) and ranges[at+1][0] == end:
        at += 1
        end = ranges[at][1]
    return last <= end


def overlaps(ranges, span):
    index = bisect_left(ranges, span[1], key=lambda pair: pair[0]) - 1
    return index >= 0 and span[0] < ranges[index][1]


def suggested_names(draft, groups, protected, reserved):
    """Offer one free alias per spelling and keep protected occurrences intact."""
    language = ui_language()
    used = {key(label) for label in (*draft, *reserved)}
    originals = {key(name) for name in draft.values()}
    counts = {}
    for spelling, (original, kind, occurrences) in groups.items():
        if (spelling in originals or not occurrences
                or any(overlaps(protected, hit.span) for hit in occurrences)):
            continue
        while True:
            counts[kind] = counts.get(kind, 0) + 1
            label = label_for(kind, counts[kind], language)[1:-1]
            if key(label) not in used:
                break
        used.add(key(label))
        yield NameRecommendation(original, label, tuple(sorted(occurrences, key=lambda hit: hit.span)))


def _cell_locations(text, suggestions, *, workbook):
    """Prove candidate offsets remain inside a single serialized cell."""
    index = 0
    rows = enumerate(csv_records(text), 1)
    for row, cells in rows:
        if workbook and row == 1:
            continue
        for column, (start, value, _) in enumerate(cells, 1):
            end = start + len(value)
            while index < len(suggestions) and suggestions[index].start < end:
                hit = suggestions[index]
                index += 1
                if start <= hit.start < hit.end <= end:
                    if workbook:
                        if len(cells) == 3 and column == 3:
                            yield hit, f'{cells[0][1]} · {cells[1][1]}'
                    else:
                        yield hit, ui_text('CSV {0:,}행 {1:,}열', 'CSV row {0:,}, column {1:,}').format(row, column)


def default_private_positions(driver, original):
    """Project definite private values onto a new Work draft's selected masks."""
    aliases = []
    shift = 0
    for first, last, original_value in driver.replacement_origins:
        start = first + shift
        end = start + len(original_value)
        aliases.append((start, end, first, last))
        shift += len(original_value) - (last - first)

    def project(offset, *, right=False):
        index = bisect_right(aliases, offset, key=lambda alias: alias[0]) - 1
        if index < 0:
            return offset
        start, end, first, last = aliases[index]
        if offset < end:
            return last if right and offset > start else first
        return last + offset - end

    automatic = driver.mask_ranges(())
    body = driver.document.source
    private_aliases = set()
    for hit in definite_copy_values(original, kind=driver.source_type):
        span = project(hit.start), project(hit.end, right=True)
        if not covered(automatic, span):
            yield span
        first_alias = bisect_right(aliases, hit.start, key=lambda alias: alias[1])
        last_alias = bisect_left(aliases, hit.end, key=lambda alias: alias[0])
        private_aliases.update(body[first:last] for _, _, first, last in aliases[first_alias:last_alias])
    # Keep the alias's exact range even inside a larger mask. Replay uses
    # these positions both to render the copy and to forbid a result from
    # bringing back a registered fragment of a credential or account number.
    if private_aliases:
        yield from ((first, last) for _, _, first, last in aliases if body[first:last] in private_aliases)


def recommendations(driver, original, untouched, *, include_names):
    """Offer the common detector's findings without changing any Work policy.

    Findings belong to the original spelling. Only an unchanged slice can
    become a selectable range in the exact protected copy. Registered names
    continue through the Work's own alias review. The name catalogue records
    blocked occurrences too, so a different occurrence cannot reintroduce them.
    """
    fmt = driver.source_type[1:]
    kind = fmt if fmt in ('md', 'csv', 'xlsx', 'pdf') else 'txt'
    current = driver.document.source
    automatic = driver.mask_ranges(())
    candidates = {(hit.start, hit.end): Recommendation(hit.start, hit.end, hit.kind)
                  for hit in driver.suggestions if not covered(automatic, (hit.start, hit.end))}
    marked = tuple(references(current, ())) if include_names else ()
    marked_ranges = tuple(ref.span for ref in marked)
    blocked = set()
    names = {}

    def offer_name(raw, kind_hint, span, in_copy):
        value = ' '.join(raw.split())
        spelling = key(value)
        if (not in_copy or not value or len(value) > NAME_CHARACTERS
                or overlaps(automatic, span) or overlaps(marked_ranges, span)):
            blocked.add(spelling)
            return
        _, previous, hits = names.setdefault(spelling, (value, kind_hint, []))
        if previous != kind_hint:
            blocked.add(spelling)
        hits.append(Recommendation(*span, kind_hint))

    evidence = original
    if kind == 'xlsx' and driver._extracted and original.startswith(driver._extracted[0]):
        # A generated omission notice is not a cell in the validated stream.
        evidence = driver._extracted[0]
    # A proposed name must list the same occurrences that a new registration
    # will replace. Keep the exact selection check when applying the proposal.
    findings = tuple(detect(evidence, language=driver.language, kind=kind,
                            limit_aliases=False, chat_names=include_names))
    for found in findings:
        raw = original[found.start:found.end]
        span = untouched((found.start, found.end))
        in_copy = span is not None and current[span[0]:span[1]] == raw
        if found.reversible and found.kind in ('person', 'organization'):
            if include_names:
                offer_name(raw, found.kind, span, in_copy)
            continue
        if found.kind != 'name' and in_copy and not covered(automatic, span):
            candidates[span] = Recommendation(*span, found.kind)

    if include_names:
        occupied = tuple((hit.start, hit.end) for hit in findings)
        detected_names = {key(' '.join(original[hit.start:hit.end].split()))
                          for hit in findings if hit.reversible and hit.kind in ('person', 'organization')}
        for start, end, clue_kind in english_name_clues(original, kind=kind, chat_names=include_names):
            raw = original[start:end]
            spelling = key(' '.join(raw.split()))
            if overlaps(occupied, (start, end)):
                if spelling not in detected_names:
                    blocked.add(spelling)
                continue
            # Keep the stronger category when the two sources describe the same spelling.
            kind_hint = names[spelling][1] if spelling in detected_names and spelling in names else clue_kind
            span = untouched((start, end))
            in_copy = span is not None and current[span[0]:span[1]] == raw
            offer_name(raw, kind_hint, span, in_copy)


    # A suffix can be part of another word. Offer only an optional location,
    # never another selected alias or an edit to an approved copy.
    if include_names and (driver.mapping or driver.masked_names):
        # Preserve complete fields and secrets, even if the relevant name
        # suggestion cannot be offered. Use original offsets for both lists.
        occupied = sorted((found.start, found.end) for found in findings)
        used = iter(occupied)
        current_field = next(used, None)
        for start, end in attached_name_spans(evidence, (*driver.mapping.values(), *driver.masked_names)):
            while current_field and current_field[1] <= start:
                current_field = next(used, None)
            if current_field and current_field[0] < end:
                continue
            span = untouched((start, end))
            if (span and current[span[0]:span[1]] == original[start:end]
                    and not overlaps(automatic, span) and not overlaps(marked_ranges, span)):
                candidates.setdefault(span, Recommendation(*span, 'attached-name'))

    ordered = tuple(candidates[span] for span in sorted(candidates))
    if (ordered or names) and kind in ('csv', 'xlsx'):
        all_hits = sorted(set(ordered).union(hit for _, _, hits in names.values() for hit in hits),
                          key=lambda hit: hit.span)
        try:
            locations = dict(_cell_locations(current, all_hits, workbook=kind == 'xlsx'))
        except PreviewError:
            # The standard Work driver may include a generated final note.
            # Retain only legacy choices if cell boundaries cannot be proven.
            locations = {}
        legacy = {(hit.start, hit.end) for hit in driver.suggestions}
        ordered = tuple(hit for hit in ordered if hit in locations or hit.span in legacy)
        blocked.update(spelling for spelling, (_, _, hits) in names.items()
                       if any(hit not in locations for hit in hits))
    else:
        locations = {}
    return ordered, locations, {name: entry for name, entry in names.items() if name not in blocked}, marked
