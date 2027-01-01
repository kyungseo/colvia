"""Owner-side PPTX conversion for an approved Colvia Work."""

from bisect import bisect_right
import re
from zipfile import BadZipFile

from ..ui_language import ui_text as _t
from .._copydesk.answer_names import LABEL
from .._copydesk.engine.copy_names import EXTRA_PARTICLES, Name, PreviewError, joined_name_spans, key, validate_text, word_pattern
from .._copydesk.engine.copy_office import (
    EXTRACTED_TEXT_LIMIT, READING_NOTES, VISIBLE_OMISSIONS, ExtractedTextLimit, extract_bytes,
)
from .._copydesk.engine.copy_ooxml import OfficeResourceLimit
from .._copydesk.engine.copy_xlsx import SpreadsheetLayoutError
from .._copydesk.engine.copy_docx import TrackedReadingRequired
from .._copydesk.review_masks import MaskedCopy, selected_phrase, value_matches
from .._copydesk.text_render import CsvStructureError, MarkdownStructureError, render
from ..codec import RecordError, require
from ..credentials import copy_secret_label, copy_secret_spans
from ..pseudonym_result_names import UnresolvedReferences, joined_label_spans, references, restore_names
from ..scoped_git_records import LIMIT
from ..pseudonym_limits import COPY_LIMIT, NAMES_COUNT, NAME_CHARACTERS, PSEUDONYM_RESULT_LIMIT

ERROR = 'scoped-git-pseudonym-copy-unproven'
_MAX_TEXT = 8192
_REVIEW_PAGE_CHOICES = 12
_REVIEW_PAGE_UNITS = 3600
_LOCAL_OFFICE_NOTICES = (
    'hidden_slide','notes','hidden_text','comments','unread_comments','hidden_sheet',
    'hidden_row','hidden_col','hidden_format','merged_covered','formula',
)
_RESTRICTED_TERMS = ('source.pptx', 'names.json', 'grant.json', 'source-locator.json',
                     'approved.txt', 'approved-word.json', 'restored.md', 'pseudonym-work')


def source_text(raw):
    """Prefer a declared encoding. Never silently replace undecodable bytes."""
    try:
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            text = raw.decode('utf-16')
        else:
            try:
                text = raw.decode('utf-8-sig')
            except UnicodeDecodeError:
                if raw.startswith(b'\xef\xbb\xbf'):
                    raise
                text = raw.decode('cp949')
                # Some Western punctuation plus a Latin letter forms a
                # valid CP949 extension syllable. Require at least one
                # ordinary Korean syllable before inferring this encoding.
                if not any('가' <= ch <= '힣' and len(ch.encode('euc_kr')) == 2 for ch in text):
                    raise UnicodeError
        validate_text(text)
    except (LookupError, UnicodeError, PreviewError):
        raise ReviewLimit(reason='source-unreadable') from None
    return text


def _shape_note(notices, language):
    locations, total = [], 0
    for kind, count, where in notices:
        if kind in ('declined_text_box', 'unread_text_box', 'text_shape'):
            total += count
            locations.extend(where)
    if not total:
        return ''
    places = ', '.join(dict.fromkeys(locations))
    detail = (' · ' + places) if places else ''
    if language == 'ko':
        return f'〔원본 확인 · 글상자·도형의 글 {total}개 제외{detail}〕'
    return f'[Check the original · Text omitted from shapes or text boxes ({total}){detail}]'


class JoinedName(RecordError):
    """A possible registered spelling still needs masking in the local copy."""


class MissingOriginalNames(RecordError):
    """The requested name replacements matched no original text."""


class ReviewLimit(RecordError):
    def __init__(self, *, occurrences=None, groups=None, reason='extracted-text', copy_bytes=None, pages=None):
        super().__init__('scoped-git-pseudonym-copy-limit')
        self.occurrences, self.groups, self.reason = occurrences, groups, reason
        self.copy_bytes, self.pages = copy_bytes, pages


class PagedReview:
    """Accept the complete list only after every local review page is confirmed."""

    def __init__(self, make_review):
        self.make_review = make_review
        self.pages = ()
        self.index = 0
        self.current = None
        self.status = 'not-shown'

    def _open_page(self):
        self.current = self.make_review()
        title = _t('가림 항목 {0}/{1}', 'Mask review {0} of {1}').format(self.index + 1, len(self.pages))
        page = self.pages[self.index]
        self.current.open((title + '\n' + page[0], *page[1:]))

    def open(self, passages):
        require(self.status == 'not-shown' and bool(passages), ERROR)
        pages, page, units = [], [], 0
        for passage in passages:
            length = len(passage.encode('utf-16-le')) // 2 + 2
            require(length <= _REVIEW_PAGE_UNITS, ERROR)
            if page and (len(page) == _REVIEW_PAGE_CHOICES or units + length > _REVIEW_PAGE_UNITS):
                pages.append(tuple(page))
                page, units = [], 0
            page.append(passage)
            units += length
        pages.append(tuple(page))
        self.pages, self.status = tuple(pages), 'waiting'
        self._open_page()

    def decision(self):
        if self.status != 'waiting':
            return self.status
        state = self.current.decision()
        if state == 'confirmed':
            self.current.close()
            self.current = None
            self.index += 1
            if self.index == len(self.pages):
                self.status = 'confirmed'
            else:
                self._open_page()
        elif state in ('dismissed','closed','declined'):
            self.close()
        return self.status

    def close(self):
        if self.current is not None:
            self.current.close()
            self.current = None
        if self.status == 'waiting':
            self.status = 'closed'


def _secret_matches(body, kind, replacements):
    """Inspect pre-substitution values, then project spans onto the reviewed copy."""
    # A registered name can be inside a value, or can obscure its field label.
    # Use the serialized spelling so CSV quoting and generated notes stay aligned.
    pieces, starts, spans = [], [], []
    cursor = shift = 0
    for first, last, _, original in replacements:
        pieces.extend((body[cursor:first], original))
        start = first + shift
        starts.append(start)
        spans.append((start + len(original), first, last))
        cursor = last
        shift += len(original) - (last-first)
    pieces.append(body[cursor:])

    def translated(pos, right):
        index = bisect_right(starts, pos) - 1
        if index < 0:
            return pos
        end, first, last = spans[index]
        if pos < end:
            return last if right and pos > starts[index] else first
        return last + pos-end

    for hit in value_matches(''.join(pieces), kind, copy_secret_label, copy_secret_spans):
        yield type(hit)(translated(hit.start, False), translated(hit.end, True),
                        hit.kind, hit.location, hit.passage)


def _repeat_masks(document, hits, protected, seeds):
    """Extend only names already masked in this Work. Keep earlier masks intact."""
    if not seeds:
        return
    matcher = word_pattern(seeds, extra_particles=EXTRA_PARTICLES)
    # Read the same decoded fields as the first pass, including escaped cells.
    suggestions = ((seeds, matcher), {}, None)
    occupied = sorted((*protected, *((hit.start, hit.end) for hit in hits)))
    for hit in document.matches(suggestions=suggestions, protected=protected):
        if hit.kind not in ('person', 'vendor'):
            continue
        index = bisect_right(occupied, hit.start, key=lambda pair: pair[1])
        if index == len(occupied) or occupied[index][0] >= hit.end:
            yield hit


class PptxDriver:
    def __init__(self, source, mapping, checkpoint, review=None, *, source_type='.pptx',
                 owner_confirm=None, manual_review=False, csv_headings=False, language="ko"):
        self.source, self.mapping, self.source_type = source, mapping, source_type
        self.checkpoint, self.review = checkpoint, review
        self.document = self.candidate = self.masked = None
        self.hits = self.suggestions = ()
        self.owner_confirm = owner_confirm
        self.owner_decision = None
        require(language in ('ko', 'en'), ERROR)
        self.language = language
        self.marker = '〔가림〕' if language == 'ko' else '〔Masked〕'
        self.manual_review = manual_review
        self.csv_headings = csv_headings
        self.office_notices = ()
        self.pdf_notes = ()
        self.source_sections = ()
        self.replacements = ()
        self.replacement_origins = ()
        self.forbidden = tuple(key(value) for value in (*mapping.values(), *_RESTRICTED_TERMS))
        self.names_in_copy = {}
        # A short name like HR is not present in Chrome. Only registered
        # short names get word boundaries. Never exempt a hidden secret.
        self._short_names = frozenset(key(v) for v in mapping.values()
                                      if len(v) <= 3 and v.isalpha())
        self._forbidden_pattern = None
        self._extracted = None
        self._legacy_omissions = False
        self._legacy_particles = False
        self.masked_names = ()

    def _extract_source(self, *, legacy=False):
        slide_notes, omissions, notices, structure = None, False, (), None
        if self.source_type in ('.pptx','.docx','.xlsx'):
            # Decline transformations requiring interpretation or additional source reads.
            try:
                options = {'legacy_omissions': True} if legacy else {}
                text, counts = extract_bytes(self.source, self.source_type, self.language, lambda _: 'n', **options)
            except (OfficeResourceLimit, ExtractedTextLimit):
                raise
            except SpreadsheetLayoutError:
                raise ReviewLimit(reason='spreadsheet-layout') from None
            except TrackedReadingRequired:
                raise ReviewLimit(reason='word-tracked') from None
            except (BadZipFile, PreviewError):
                raise ReviewLimit(reason='office-unreadable') from None
            omissions = any(counts[name] for name in VISIBLE_OMISSIONS)
            slide_notes = counts.slide_notes
            structure = counts.section_lines
            categories = dict.fromkeys((*_LOCAL_OFFICE_NOTICES, *sorted(VISIBLE_OMISSIONS), *sorted(READING_NOTES)))
            notices = tuple((key,counts[key],tuple(counts.locations.get(key,()))) for key in categories if counts[key])
            self._legacy_omissions = legacy
            if not legacy and self.source_type == '.docx':
                annotation = _shape_note(notices, self.language)
                if annotation:
                    text += '\n' + annotation
            kind = 'txt'
        elif self.source_type == '.pdf':
            from .pdf_owner_text import PdfResourceLimit, available, extract

            if not available():
                raise ReviewLimit(reason='source-unsupported')
            if not self.source.startswith(b'%PDF-'):
                raise ReviewLimit(reason='pdf-unreadable')

            try:
                text, slide_notes, structure = extract(
                    self.source, self.checkpoint, with_sections=True, legacy=legacy, language=self.language)
            except PdfResourceLimit as limit:
                raise ReviewLimit(reason=limit.code,pages=limit.pages) from None
            kind = 'txt'
        else:
            require(self.source_type in ('.md','.txt','.csv'), ERROR)
            text, kind = source_text(self.source), self.source_type[1:]
        if len(text.encode('utf-8')) > EXTRACTED_TEXT_LIMIT:
            raise ReviewLimit()
        return text, kind, slide_notes, omissions, notices, structure

    def chat_source(self, *, legacy=False):
        """Insert page notices before computing edit, mask and section offsets."""
        text, kind, notes, omitted, notices, sections = (
            self._extract_source(legacy=True) if legacy else self._extract_source())
        pages = ()
        if self.source_type == '.pdf' and notes and not legacy:
            marked, adjusted = [], {}
            for index, line in enumerate(text.split('\n'), 1):
                if index in sections:
                    adjusted[len(marked) + 1] = sections[index]
                marked.append(line)
                if index in notes:
                    marked.append(notes[index][1])
            text, sections = '\n'.join(marked), adjusted
            pages = tuple(sorted({page for page, _ in notes.values()}))
        self.office_notices = notices
        # Metadata and deliberately hidden comments are not unreadable text.
        attention = any(k != 'comments' for k, _, _ in notices)
        footer = ''
        if self.source_type == '.xlsx' and not legacy:
            note = _shape_note(notices, self.language)
            if note:
                footer = '\n' + note
        return text, kind, bool(omitted or attention or pages), sections, pages, footer

    def reconfigure(self, mapping):
        candidate = PptxDriver(self.source,mapping,self.checkpoint,
                               source_type=self.source_type,manual_review=self.manual_review,
                               csv_headings=self.csv_headings,language=self.language)
        candidate._extracted = self._extracted
        candidate._legacy_omissions = self._legacy_omissions
        candidate._render()
        return candidate

    def _render(self, *, extend_masks=True):
        try:
            if self._extracted is None:
                self._extracted = self._extract_source()
            text, kind, slide_notes, omissions, self.office_notices, structure = self._extracted
            if self.source_type == '.pdf':
                self.pdf_notes = tuple((slide_notes or {}).values())
            replacements = [Name(value, label) for label, value in self.mapping.items()]
            selection = ('*','*') if kind == 'csv' else set()
            spans, display_sections = [], []
            _, body, _, omitted = render(text, '', replacements, selection, kind=kind, lang=self.language,
                                         slide_notes=slide_notes, question_required=False,replacements=spans,
                                         name_limit=NAMES_COUNT, spelling_limit=NAME_CHARACTERS,
                                         source_sections=structure,display_sections=display_sections,
                                         extra_particles=() if self._legacy_particles else EXTRA_PARTICLES)
            require(not (any(omitted) if kind == 'csv' else omitted), ERROR)
            require(all(body[first:last] == label for first,last,label,_ in spans), ERROR)
            used = {label:self.mapping[label] for _,_,label,_ in spans}
            if self.mapping and not used:
                raise MissingOriginalNames(ERROR)
            protected = tuple((first,last) for first,last,_,_ in spans)
            # Word already marks each unextracted drawing at its anchor.
            # Keep the general notice for omissions that have no inline marker.
            marked_inline = self.source_type == '.docx' and {
                key for key, count, _ in self.office_notices if count and key in VISIBLE_OMISSIONS
            } == {'objects'}
            shape = _shape_note(self.office_notices, self.language)
            if self.source_type == '.xlsx' and shape and not self._legacy_omissions:
                body += '\n' + shape
            if shape and body.endswith('\n' + shape):
                marked_inline = all(k in ('text_shape', 'declined_text_box', 'unread_text_box')
                                    for k, _, _ in self.office_notices if k in VISIBLE_OMISSIONS)
            if omissions and not marked_inline:
                note = ('〔원본 확인 필요 · 사본에서 제외된 표, 그림 또는 다른 읽지 못한 요소가 있습니다〕'
                        if self.language == 'ko' else
                        '[Check the original. Some tables, images or other content are missing from this copy.]')
                body = body + ('\n' + note + '\n' if kind != 'csv' else '\n"' + note + '"\n')
            document = MaskedCopy(body,'csv' if kind == 'csv' else 'md',self.language,csv_headings=self.csv_headings)
            if len(body.encode('utf-8')) > EXTRACTED_TEXT_LIMIT:
                raise ReviewLimit()
            hits = list(document.matches(protected=protected))
            seeds = {}
            for hit in hits:
                if hit.kind in ('person', 'vendor'):
                    name = selected_phrase(body[hit.start:hit.end], document.kind)
                    seeds.setdefault(key(name), set()).add(hit.kind)
            self.masked_names = tuple(seeds)
            if extend_masks:
                hits.extend(_repeat_masks(document, hits, protected, seeds))
            # A literal spelling that looks like a registered alias cannot
            # safely survive into a result the owner might later restore.
            actual = set(protected)
            literal = {(match.start(),match.end()):match.group() for match in LABEL.finditer(body)
                       if match.group() in used and match.span() not in actual}
            if used and not self._legacy_particles:
                ends = [b for _, b in protected]
                for i, j in joined_label_spans(body, used):
                    if (i, j) in actual:
                        continue
                    # A new suffix such as -1 must never turn a replacement
                    # into a different registered identifier.
                    k = bisect_right(ends, i)
                    require(k == len(ends) or protected[k][0] >= j, ERROR)
                    literal[i,j] = body[i:j]
            detected = {(hit.start,hit.end) for hit in hits}
            for label in dict.fromkeys(literal.values()):
                for hit in document.matches(label,protected=protected):
                    bounds = hit.start,hit.end
                    if bounds in literal and bounds not in detected:
                        hits.append(type(hit)(*bounds,'label-collision',hit.location,hit.passage))
                        detected.add(bounds)
            suggestions = []
            for hit in _secret_matches(body, document.kind, spans):
                if hit.kind == 'possible-secret':
                    suggestions.append(hit)
                elif (hit.start,hit.end) not in detected:
                    hits.append(hit)
                    detected.add((hit.start,hit.end))
            self.suggestions = tuple(hit for hit in sorted(suggestions, key=lambda hit:hit.start)
                                     if (hit.start,hit.end) not in detected)
            require(used or hits or self.suggestions or self.manual_review, ERROR)
        except OfficeResourceLimit:
            raise ReviewLimit(reason='office-package') from None
        except ExtractedTextLimit:
            raise ReviewLimit() from None
        except CsvStructureError:
            raise ReviewLimit(reason='csv-structure') from None
        except MarkdownStructureError:
            raise ReviewLimit(reason='markdown-structure') from None
        except (ReviewLimit, MissingOriginalNames):
            raise
        except (BadZipFile, PreviewError, OSError, ValueError, LookupError, RecursionError):
            raise RecordError(ERROR) from None
        self.names_in_copy = used
        self.source_sections = tuple(display_sections)
        self.replacements = tuple((first,last,label) for first,last,label,_ in spans)
        self.replacement_origins = tuple((first,last,original) for first,last,_,original in spans)
        self.hits, self.document = tuple(sorted(hits,key=lambda hit:hit.start)), document
        self.forbidden += tuple(dict.fromkeys(key(body[hit.start:hit.end]) for hit in hits
                                             if hit.kind != 'secret' and body[hit.start:hit.end] not in used))

    def groups(self):
        groups = {}
        for hit in self.hits:
            value = selected_phrase(self.document.source[hit.start:hit.end], self.document.kind)
            groups.setdefault((hit.kind, value), []).append(hit)
        return groups

    def find(self, phrase):
        return tuple(self.document.matches(phrase))

    def mask_ranges(self, selected):
        allowed = ((hit.start,hit.end) for hit in self.hits)
        ranges = []
        for first,last in sorted(set(allowed).union(selected)):
            if ranges and first < ranges[-1][1]:
                ranges[-1] = ranges[-1][0],max(last,ranges[-1][1])
            else:
                ranges.append((first,last))
        return ranges

    def preview(self, selected=()):
        try:
            copy = self.document.preview(self.mask_ranges(selected))
        except PreviewError:
            raise RecordError(ERROR) from None
        copy_bytes = len(copy.encode('utf-8'))
        if copy_bytes > COPY_LIMIT:
            raise ReviewLimit(occurrences=len(self.hits),groups=len(self.groups()),
                              reason='copy',copy_bytes=copy_bytes)
        if not self._legacy_particles and self.has_joined_name(copy):
            raise JoinedName(ERROR)
        safe = self._safe_text(copy, COPY_LIMIT, kind=self.document.kind,
                               delivery=not self._legacy_particles)
        if not safe and not self._legacy_particles:
            # The existing full-string check also rejects long names inside
            # a word. Let the owner mask those names before retrying preview.
            names = {key(n) for n in (*self.mapping.values(), *self.masked_names)}
            exact = names.intersection(self.forbidden) - self._short_names
            view = key(copy)
            if any(name in view for name in exact):
                raise JoinedName(ERROR)
        require(safe, ERROR)
        return copy

    def prepare(self):
        self.checkpoint()
        if self.document is None:
            self._render()
        if self.masked is None and self.owner_decision is None:
            if self.owner_confirm is not None and (self.hits or self.suggestions or self.manual_review):
                selected = self.owner_confirm(self)
                if selected is None:
                    self.owner_decision = 'closed'
                    return None
                offsets, approved_preview = selected
                self.masked = self.preview(offsets)
                require(self.masked == approved_preview, ERROR)
                self._forbid_hidden(offsets)
                self.owner_decision = 'confirmed'
            else:
                self.masked = self.preview()
                if self.hits or self.suggestions:
                    caution = _t('직접 확인 · 가리지 않음', 'Review · Still visible')
                    self.review.open(tuple(hit.passage for hit in self.hits) +
                                     tuple(caution+' · '+hit.passage for hit in self.suggestions))
                    return None
        if (self.hits or self.suggestions or self.manual_review) and self.review_status() != 'confirmed':
            return None
        self.checkpoint()
        if self.candidate is None:
            # As with manual choices, never forbid a fragment still required
            # in visible text (for example a one-letter password in a heading).
            self._forbid_hidden((h.start,h.end) for h in self.hits if h.kind == 'secret')
        # A prior local rendering may still contain a registered name. Check
        # the entire copy before making it available, even if sent in parts.
        if self._legacy_particles:
            require(self._safe_text(self.masked, COPY_LIMIT, kind=self.document.kind,
                                    delivery=True), 'scoped-git-pseudonym-preview-changed')
        self.candidate = self.masked
        return self.candidate

    def _forbid_hidden(self, offsets):
        hidden = {key(selected_phrase(self.document.source[first:last], self.document.kind))
                  for first,last in offsets}
        if hidden:
            visible = key(self.masked)
            self._short_names = self._short_names.difference(hidden)
            self._forbidden_pattern = None
            self.forbidden += tuple(term for term in hidden if term and term not in visible)

    def review_status(self):
        if self.document is None:
            return 'not-shown'
        if not self.hits and not self.suggestions and not self.manual_review:
            return 'not-needed'
        if self.owner_confirm is not None:
            return self.owner_decision or 'waiting'
        return {'confirmed':'confirmed','dismissed':'closed','closed':'closed','declined':'closed',
                'pending':'waiting','waiting':'waiting'}.get(self.review.decision(),'unknown')

    def ready(self):
        return self.candidate is not None and self.review_status() in ('not-needed', 'confirmed')

    def has_joined_name(self, text):
        originals = (*self.mapping.values(), *self.masked_names)
        return next(joined_name_spans(text, originals), None) is not None

    def safe_for_agent(self, text):
        return self._safe_text(text, _MAX_TEXT, delivery=True)

    def safe_for_result(self, text):
        return self._safe_text(text, PSEUDONYM_RESULT_LIMIT, delivery=True)

    def _safe_text(self, text, limit, *, kind='md', delivery=False):
        if type(text) is not str:
            return False
        try:
            if not 0 < len(text.encode('utf-8')) <= limit:
                return False
            validate_text(text)
            normalized = key(text)
            known = tuple(ref.span for ref in references(text,self.names_in_copy) if ref.resolved)
            forbidden = self._forbidden_pattern
            if forbidden is None or forbidden[0] != self.forbidden:
                exact = tuple(value for value in self.forbidden if value not in self._short_names)
                pattern = (re.compile('|'.join(map(re.escape,exact)))
                           if exact and sum(map(len,exact)) <= COPY_LIMIT else None)
                forbidden = (self.forbidden, pattern, exact, word_pattern(self._short_names),
                             word_pattern(self._short_names, extra_particles=EXTRA_PARTICLES))
                self._forbidden_pattern = forbidden
            _, pattern, exact, saved_names, delivery_names = forbidden
            found = (pattern.search(normalized) is not None if pattern is not None
                     else any(value in normalized for value in exact))
            short_names = delivery_names if delivery else saved_names
            if short_names and short_names.search(normalized):
                return False
            if delivery and self.has_joined_name(text):
                return False
            return (not found
                    and not any(hit.kind == 'secret' for hit in
                                value_matches(text,kind,copy_secret_label,copy_secret_spans))
                    and not any(MaskedCopy(text,kind,self.language,csv_headings=self.csv_headings).matches(protected=known)))
        except (PreviewError, ValueError):
            return False

    def restore(self, text):
        self.checkpoint()
        require(self.ready() and self.safe_for_result(text), ERROR)
        try:
            result, _, _ = restore_names(text,self.names_in_copy,
                                         input_size=len(text.encode('utf-8')),max_bytes=LIMIT,
                                         approved_text=self.candidate if self.review_status() == 'confirmed' else None)
        except UnresolvedReferences:
            raise RecordError(ERROR) from None
        require(result is not None,ERROR)
        return result
