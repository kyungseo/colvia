"""Owner-side PPTX conversion for an approved Colvia Work."""

from zipfile import BadZipFile

from .._copydesk.answer_names import LABEL
from .._copydesk.engine.copy_names import Name, PreviewError, key, validate_text
from .._copydesk.engine.copy_office import (
    EXTRACTED_TEXT_LIMIT, VISIBLE_OMISSIONS, ExtractedTextLimit, extract_bytes,
)
from .._copydesk.engine.copy_ooxml import OfficeResourceLimit
from .._copydesk.review_masks import MaskedCopy, selected_phrase
from .._copydesk.text_render import render
from ..codec import RecordError, require
from .windows_pseudonym_work import COPY_LIMIT, PSEUDONYM_RESULT_LIMIT

ERROR = 'scoped-git-pseudonym-copy-unproven'
_MAX_TEXT = 8192
_REVIEW_PAGE_CHOICES = 12
_REVIEW_PAGE_UNITS = 3600
_RESTRICTED_TERMS = ('source.pptx', 'names.json', 'grant.json', 'source-locator.json', 'restored.md', 'pseudonym-work')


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
        title = f'가림 항목 {self.index + 1}/{len(self.pages)}'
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


class PptxDriver:
    def __init__(self, source, mapping, checkpoint, review=None, *, source_type='.pptx',
                 owner_confirm=None, manual_review=False):
        self.source, self.mapping, self.source_type = source, mapping, source_type
        self.checkpoint, self.review = checkpoint, review
        self.document = self.candidate = self.masked = None
        self.hits = ()
        self.owner_confirm = owner_confirm
        self.owner_decision = None
        self.manual_review = manual_review
        self.replacements = ()
        self.replacement_origins = ()
        self.forbidden = tuple(key(value) for value in (*mapping.values(), *_RESTRICTED_TERMS))
        self.names_in_copy = {}

    def _render(self):
        try:
            slide_notes, omissions = None, False
            if self.source_type in ('.pptx','.docx','.xlsx'):
                # Decline transformations requiring interpretation or additional source reads.
                text, counts = extract_bytes(self.source, self.source_type, 'ko', lambda _: 'n')
                omissions = any(counts[name] for name in VISIBLE_OMISSIONS)
                slide_notes = counts.slide_notes
                kind = 'txt'
            elif self.source_type == '.pdf':
                from .pdf_owner_text import PdfResourceLimit, extract

                try:
                    text, slide_notes = extract(self.source,self.checkpoint)
                except PdfResourceLimit as limit:
                    raise ReviewLimit(reason=limit.code,pages=limit.pages) from None
                kind = 'txt'
            else:
                require(self.source_type in ('.md','.txt','.csv'), ERROR)
                text, kind = self.source.decode('utf-8-sig'), self.source_type[1:]
            if len(text.encode('utf-8')) > EXTRACTED_TEXT_LIMIT:
                raise ReviewLimit()
            replacements = [Name(value, label) for label, value in self.mapping.items()]
            selection = ('*','*') if kind == 'csv' else set()
            spans = []
            _, body, _, omitted = render(text, '', replacements, selection, kind=kind, lang='ko',
                                         slide_notes=slide_notes, question_required=False,replacements=spans)
            require(not (any(omitted) if kind == 'csv' else omitted), ERROR)
            require(all(body[first:last] == label for first,last,label,_ in spans), ERROR)
            used = {label:self.mapping[label] for _,_,label,_ in spans}
            require(not self.mapping or used, ERROR)
            protected = tuple((first,last) for first,last,_,_ in spans)
            if omissions:
                note = '〔원본 확인 필요 · 사본에서 제외된 표, 그림 또는 다른 읽지 못한 요소가 있습니다〕'
                body = body + ('\n' + note + '\n' if kind != 'csv' else '\n"' + note + '"\n')
            document = MaskedCopy(body, 'csv' if kind == 'csv' else 'md', 'ko')
            if len(body.encode('utf-8')) > EXTRACTED_TEXT_LIMIT:
                raise ReviewLimit()
            hits = list(document.matches(protected=protected))
            # A literal spelling that looks like a registered alias cannot
            # safely survive into a result the owner might later restore.
            actual = set(protected)
            literal = {(match.start(),match.end()):match.group() for match in LABEL.finditer(body)
                       if match.group() in used and match.span() not in actual}
            detected = {(hit.start,hit.end) for hit in hits}
            for label in dict.fromkeys(literal.values()):
                for hit in document.matches(label,protected=protected):
                    bounds = hit.start,hit.end
                    if bounds in literal and bounds not in detected:
                        hits.append(type(hit)(*bounds,'label-collision',hit.location,hit.passage))
            require(used or hits or self.manual_review, ERROR)
        except OfficeResourceLimit:
            raise ReviewLimit(reason='office-package') from None
        except ExtractedTextLimit:
            raise ReviewLimit() from None
        except ReviewLimit:
            raise
        except (BadZipFile, PreviewError, OSError, ValueError, LookupError, RecursionError):
            raise RecordError(ERROR) from None
        self.names_in_copy = used
        self.replacements = tuple((first,last,label) for first,last,label,_ in spans)
        self.replacement_origins = tuple((first,last,original) for first,last,_,original in spans)
        self.hits, self.document = tuple(sorted(hits,key=lambda hit:hit.start)), document
        self.forbidden += tuple(dict.fromkeys(key(body[hit.start:hit.end]) for hit in hits
                                             if body[hit.start:hit.end] not in used))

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
        require(self._safe_text(copy,COPY_LIMIT,kind=self.document.kind), ERROR)
        return copy

    def prepare(self):
        self.checkpoint()
        if self.document is None:
            self._render()
            if self.owner_confirm is not None and (self.hits or self.manual_review):
                selected = self.owner_confirm(self)
                if selected is None:
                    self.owner_decision = 'closed'
                    return None
                offsets, approved_preview = selected
                self.masked = self.preview(offsets)
                require(self.masked == approved_preview, ERROR)
                visible = key(self.masked)
                hidden = {key(selected_phrase(self.document.source[first:last],self.document.kind))
                          for first,last in offsets}
                self.forbidden += tuple(term for term in hidden if term and term not in visible)
                self.owner_decision = 'confirmed'
            else:
                self.masked = self.preview()
                if self.hits:
                    self.review.open(tuple(hit.passage for hit in self.hits))
                    return None
        if (self.hits or self.manual_review) and self.review_status() != 'confirmed':
            return None
        self.checkpoint()
        self.candidate = self.masked
        return self.candidate

    def review_status(self):
        if self.document is None:
            return 'not-shown'
        if not self.hits and not self.manual_review:
            return 'not-needed'
        if self.owner_confirm is not None:
            return self.owner_decision or 'waiting'
        return {'confirmed':'confirmed','dismissed':'closed','closed':'closed','declined':'closed',
                'pending':'waiting','waiting':'waiting'}.get(self.review.decision(),'unknown')

    def ready(self):
        return self.candidate is not None and self.review_status() in ('not-needed', 'confirmed')

    def safe_for_agent(self, text):
        return self._safe_text(text, _MAX_TEXT)

    def safe_for_result(self, text):
        return self._safe_text(text, PSEUDONYM_RESULT_LIMIT)

    def _safe_text(self, text, limit, *, kind='md'):
        if type(text) is not str:
            return False
        try:
            if not 0 < len(text.encode('utf-8')) <= limit:
                return False
            validate_text(text)
            normalized = key(text)
            known = tuple(match.span() for match in LABEL.finditer(text) if match.group() in self.names_in_copy)
            return (not any(value in normalized for value in self.forbidden)
                    and not any(MaskedCopy(text,kind,'ko').matches(protected=known)))
        except (PreviewError, ValueError):
            return False

    def restore(self, text):
        self.checkpoint()
        require(self.ready() and self.safe_for_result(text), ERROR)
        require(all(match.group() in self.names_in_copy for match in LABEL.finditer(text)), ERROR)
        restored = LABEL.sub(lambda match: self.names_in_copy[match.group()], text)
        return restored.encode('utf-8')

