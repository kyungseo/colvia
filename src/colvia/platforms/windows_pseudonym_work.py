"""Owner approvals and bytes for a managed pseudonym Work.

The release supplies the document transformation and its local review. This
module owns the managed Work binding and never publishes owner-private bytes.
"""

from contextlib import contextmanager, nullcontext
from hashlib import sha256
import json
from pathlib import Path
import re

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..pseudonym_approved_copy import CHANGED, read_approved
from ..scoped_git_records import digest, pseudonym_target

ERROR = 'scoped-git-pseudonym-copy-unproven'


class ReadPartUnavailable(RecordError):
    """A page outside the verified document is a correctable request."""

    def __init__(self):
        super().__init__(ERROR)


SINGLE_EDIT_FILE_ID = 'approved-file'
EMPTY_EDIT_SHA256 = sha256(b'').hexdigest()
EDIT_SIZE_ERROR = 'scoped-git-pseudonym-edit-too-large'
RESULT_SIZE_ERROR = 'scoped-git-pseudonym-result-too-large'
_IDENTIFIERS = ('project_id', 'document_id', 'copy_id', 'result_id')
from ..pseudonym_limits import COPY_LIMIT, NAMES_LIMIT, PSEUDONYM_RESULT_LIMIT, SOURCE_LIMIT
SOURCE_TYPES = frozenset(('.pptx','.docx','.xlsx','.md','.txt','.csv','.pdf'))
_TOKEN = re.compile(r'[a-z0-9][a-z0-9-]{0,63}', re.ASCII)
_LOCAL_TEXT_LIMIT = 8192
# Leave room for tool metadata and threefold JSON escaping in a 64 KiB input frame.
PSEUDONYM_EDIT_LIMIT = 20 * 1024
_COPY_PART_LIMIT = 3584
# A UTF-8 boundary can move the cut back by up to three bytes.
_COPY_PART_MIN_FILL = _COPY_PART_LIMIT - 3
COPY_PART_MAXIMUM = (max(COPY_LIMIT, PSEUDONYM_RESULT_LIMIT) + _COPY_PART_MIN_FILL - 1) // _COPY_PART_MIN_FILL
READ_RESULT = 'read_result'
_COPY_PAYLOAD_LIMIT = 12288
_COPY_FRAME_HEADROOM = 320
_ENGLISH_SLIDE = re.compile(r'^Slide [1-9][0-9]*$')
_LOCATION = re.compile(r'^(?:슬라이드 [1-9][0-9]*|## 원본 [1-9][0-9]*쪽)$')


def _sha(data):
    return sha256(data).hexdigest()


def inspect_grant(service, commitment, work, target):
    digest(commitment)
    pseudonym_target([target])
    current, _ = service.current_binding()
    root = Path(service.authority.root) / 'pseudonym-work' / commitment
    raw = service.authority.files.read(root / 'grant.json', _LOCAL_TEXT_LIMIT)
    require(_sha(raw) == commitment, ERROR)
    grant = validate_grant_record(raw)
    require(grant['work'] == work and grant['target'] == target and
            grant['registration_sha256'] == current.sha256, ERROR)
    read_approved(service.authority.files, root, grant)
    return root, grant


def validate_grant_record(raw):
    # Structural validation only. Execution must also verify the current binding.
    grant = decode_canonical(raw)
    required = set(_IDENTIFIERS) | {'work','target','registration_sha256','source_sha256','names_sha256'}
    require(type(grant) is dict and required <= grant.keys() <=
            required | {'source_type','source_locator_sha256','manual_review','preview_sha256','csv_headings',
                        'approved_copy_version','approved_word_sha256'}, ERROR)
    if 'approved_copy_version' in grant:
        require(type(grant['approved_copy_version']) is int and grant['approved_copy_version'] == 1
                and 'preview_sha256' in grant, ERROR)
    word = 'approved_copy_version' in grant and grant.get('source_type') == '.docx'
    require(('approved_word_sha256' in grant) == word, ERROR)
    if word:
        digest(grant['approved_word_sha256'])
    if 'csv_headings' in grant:
        require(grant['csv_headings'] is True and grant.get('source_type') == '.csv'
                and 'preview_sha256' in grant,ERROR)
    if 'manual_review' in grant:
        require(grant['manual_review'] is True, ERROR)
    if 'source_type' in grant:
        require(type(grant['source_type']) is str and grant['source_type'] in SOURCE_TYPES - {'.pptx'}, ERROR)
    if 'source_locator_sha256' in grant:
        digest(grant['source_locator_sha256'])
    if 'preview_sha256' in grant:
        digest(grant['preview_sha256'])
        require(grant.get('manual_review') is True,ERROR)
    require(all(type(grant[key]) is str and _TOKEN.fullmatch(grant[key]) is not None for key in _IDENTIFIERS), ERROR)
    digest(grant['registration_sha256'])
    digest(grant['source_sha256'])
    digest(grant['names_sha256'])
    return grant


_MILESTONES = ('mask-not-needed','mask-waiting','mask-confirmed','mask-closed','copy-delivered','restored')


def pseudonym_status(service, plan):
    target, = pseudonym_target(plan['preimages'])
    root, grant = inspect_grant(service,plan['pseudonym_grant'],plan['work'],target)
    observed = set()
    for event in _MILESTONES:
        try:
            value = service.authority.files.read(root/('state-'+event+'.json'),512)
        except FileNotFoundError:
            continue
        require(value==canonical_bytes({'grant':plan['pseudonym_grant'],'event':event}),ERROR)
        observed.add(event)
    mask = next((state for state in ('confirmed','closed','not-needed','waiting') if 'mask-'+state in observed),'unknown')
    restored = 'restored' in observed and service.authority.files.exists(root/'restored.md')
    result = dict(masking=mask,copy='delivered' if 'copy-delivered' in observed else 'unknown',
                  local_restoration='saved' if restored else 'unknown')
    if 'copy-delivered' in observed:
        result['copy_id'] = grant['copy_id']
    if restored:
        result['result_id'] = grant['result_id']
    return result


def owner_inputs(service, plan):
    target, = pseudonym_target(plan.payload['preimages'])
    root, grant = inspect_grant(service,plan.payload['pseudonym_grant'],plan.payload['work'],target)
    files = service.authority.files
    source = files.read(root / 'source.pptx', SOURCE_LIMIT)
    names = files.read(root / 'names.json', NAMES_LIMIT)
    require(_sha(source) == grant['source_sha256'] and _sha(names) == grant['names_sha256'], ERROR)
    from ..pseudonym_intake import _mapping

    mapping = decode_canonical(names)
    require(_mapping(mapping) == names, ERROR)
    return root, grant, source, mapping


@contextmanager
def open_pseudonym_work(service, plan, checkpoint, read_edit, provider):
    root, grant, source, mapping = owner_inputs(service,plan)
    target = grant['target']
    approved = getattr(service,'pseudonym_owner_review',None)
    if 'approved_copy_version' in grant or getattr(service,'requires_pseudonym_owner_review',False):
        require(approved is not None and approved[0] == plan.ref and approved[1].ready(), ERROR)
    if approved is not None:
        require(approved[0] == plan.ref and approved[1].ready(), ERROR)
        approved[1].checkpoint = checkpoint
        driver_context = nullcontext(approved[1])
    else:
        source_type = grant.get('source_type')
        extra = {} if source_type is None else {'source_type':source_type}
        if grant.get('csv_headings'):
            extra['csv_headings'] = True
        driver_context = provider(source,mapping,checkpoint,**extra)
    checkpoint()
    original = read_edit()
    work = None
    try:
        with driver_context as driver:
            work = PseudonymWork(service,plan,checkpoint,read_edit,driver,_sha(original))
            if approved and len(approved) == 3 and approved[2] is not None:
                prior, masks, preview = approved[2]
                require(prior == work.initial and original and driver.review_status() == 'confirmed', ERROR)
                work.previous_result_sha256 = prior
                work._review_masks = masks, preview
                work.verify_approval()
            if original:
                work.check_text(original.decode('utf-8'))
            else:
                entry=plan.payload['preimages'][target]['entry']
                require(entry is None or entry['sha256']==_sha(b''),ERROR)
            for raw in service.input_bytes(plan).values():
                require(driver.safe_for_agent(raw.decode('utf-8')) is True, ERROR)
            require(driver.safe_for_agent(plan.payload['title']) is True and driver.safe_for_agent(target) is True, ERROR)
            yield work
    finally:
        if work is not None and work.review_observed:
            work.record_review()


def _wire_safe(response):
    # The Codex reply wraps the document result in an additional JSON string.
    inner = canonical_bytes(response).decode('utf-8')
    return (len(inner.encode('utf-8')) <= _COPY_PAYLOAD_LIMIT
            and len(json.dumps(inner, ensure_ascii=False).encode('utf-8')) + _COPY_FRAME_HEADROOM <= 16384)


def _copy_parts(candidate, reply, *, limit=COPY_LIMIT, english_slides=False):
    require(0 < len(candidate.encode('utf-8')) <= limit, ERROR)
    # Prefer original locations, falling back to packed UTF-8 for a dense copy.
    location = _ENGLISH_SLIDE if english_slides else _LOCATION
    slides = []
    for line in candidate.splitlines(keepends=True):
        if location.fullmatch(line.rstrip('\r\n')) or not slides:
            slides.append([])
        slides[-1].append(line)
    parts = _pack_copy(slides)
    if len(parts) > COPY_PART_MAXIMUM:
        parts = _pack_copy([[candidate]])
    require(1 <= len(parts) <= COPY_PART_MAXIMUM, ERROR)
    # Combine adjacent chunks only when the actual JSON fits on the wire.
    compact = []
    for section in parts:
        merged = compact[-1] + section if compact else section
        if compact and len(merged.encode('utf-8')) <= _LOCAL_TEXT_LIMIT and _wire_safe({
            **reply, 'markdown':merged, 'part':COPY_PART_MAXIMUM, 'parts':COPY_PART_MAXIMUM
        }):
            compact[-1] = merged
        else:
            compact.append(section)
    return tuple(compact)


def _pack_copy(slides):
    parts = []
    current = bytearray()
    for slide in slides:
        raw = ''.join(slide).encode('utf-8')
        if current and len(current) + len(raw) > _COPY_PART_LIMIT:
            parts.append(current.decode('utf-8'))
            current.clear()
        start = 0
        while len(raw) - start > _COPY_PART_LIMIT:
            end = start + _COPY_PART_LIMIT
            while raw[end] & 0xc0 == 0x80:
                end -= 1
            parts.append(raw[start:end].decode('utf-8'))
            start = end
        current.extend(raw[start:])
    if current:
        parts.append(current.decode('utf-8'))
    return parts

class PseudonymWork:
    """Keep the owner transformer outside the model's filesystem and protocol."""

    def __init__(self, service, plan, checkpoint, read_edit, provider, initial):
        self.service = service
        target, = pseudonym_target(plan.payload['preimages'])
        self.commitment = plan.payload['pseudonym_grant']
        self.root, self.grant = inspect_grant(service, self.commitment, plan.payload['work'], target)
        self.files, self.checkpoint = service.authority.files, checkpoint
        self.create_output = getattr(self.files, 'create_private_output', self.files.create)
        self.plan = plan
        self.read_edit, self.driver, self.initial = read_edit, provider, initial
        self.markdown = self.delivered = self.source_stamp = None
        self.parts = ()
        self.review_observed = False
        self.previous_result_sha256 = None
        self._review_masks = None

    def mark(self, event):
        try:
            path = self.root/('state-'+event+'.json')
            if not self.files.exists(path):
                self.create_output(path,canonical_bytes({'grant':self.commitment,'event':event}))
        except (OSError,RecordError):
            # Local display evidence cannot authorize an edit or change its result.
            pass

    def record_review(self):
        status = getattr(self.driver,'review_status',None)
        if callable(status):
            try:
                value = status()
                if 'mask-'+value in _MILESTONES:
                    self.mark('mask-'+value)
            except (OSError,RecordError):
                pass

    def check_text(self, text):
        require(self.result_is_safe(text), ERROR)

    def result_is_safe(self, text):
        # Only an explicit False can be handled as a correctable draft.
        require(type(text) is str and bool(text), ERROR)
        require(len(text.encode('utf-8')) <= PSEUDONYM_RESULT_LIMIT, RESULT_SIZE_ERROR)
        safe = self.driver.safe_for_result(text)
        require(type(safe) is bool, ERROR)
        return safe

    def copy_response(self, thread, turn, part=1):
        if self.delivered is None:
            require(part == 1, ERROR)
            return self.prepare()
        return self.read_part(thread, turn, part)

    def prepare(self):
        require(self.delivered is None, ERROR)
        self.review_observed = True
        self.verify_approval()
        candidate = self.driver.prepare()
        self.record_review()
        if candidate is None:
            return {'status':'pending_review'}
        self.verify_approval()
        require(self.driver.ready() is True and _sha(self.read_edit()) == self.initial, ERROR)
        if 'approved_copy_version' in self.grant and self._review_masks is None:
            # A revision has separate, per-invocation consent for its new masks.
            require(_sha(candidate.encode('utf-8')) == self.grant['preview_sha256'], CHANGED)
        response = {'status':'ready', 'copy_id':self.grant['copy_id'],
                    'file_id':SINGLE_EDIT_FILE_ID, 'before_sha256':self.initial,
                    'target_empty':self.initial == EMPTY_EDIT_SHA256}
        if self.previous_result_sha256 is not None:
            response['previous_result_sha256'] = self.previous_result_sha256
        inline = {**response, 'markdown':candidate}
        if len(candidate.encode('utf-8')) <= _LOCAL_TEXT_LIMIT and _wire_safe(inline):
            require(self.driver.safe_for_agent(candidate) is True, ERROR)
            self.parts = (candidate,)
            response = inline
        else:
            english_slides = (getattr(self.driver,'source_type',None) == '.pptx'
                              and getattr(self.driver,'language',None) == 'en')
            self.parts = _copy_parts(candidate,response,english_slides=english_slides)
            count = len(self.parts)
            for part, section in enumerate(self.parts, 1):
                require(self.driver.safe_for_agent(section) is True, ERROR)
                require(_wire_safe({**response,'markdown':section,'part':part,'parts':count}), ERROR)
            response.update(markdown=self.parts[0], part=1, parts=count)
        self.checkpoint()
        self.markdown = candidate
        return response

    def verify_selected_source(self):
        from ..pseudonym_intake import verify_source

        self.source_stamp = verify_source(self.service,self.root,self.grant,
                                          previous_stamp=self.source_stamp,with_stamp=True)

    def verify_approval(self):
        self.checkpoint()
        root, grant = inspect_grant(self.service,self.commitment,self.grant['work'],self.grant['target'])
        require((root,grant) == (self.root,self.grant), ERROR)
        if self._review_masks is not None:
            from ..pseudonym_intake import read_review_positions
            masks, preview = self._review_masks
            require(self.driver.ready() is True and self.driver.review_status() == 'confirmed'
                    and self.service.pseudonym_owner_review == (self.plan.ref, self.driver,
                        (self.previous_result_sha256, masks, preview))
                    and self.previous_result_sha256 == self.initial
                    and read_review_positions(self.files,root) == masks
                    and _sha(self.driver.candidate.encode('utf-8')) == preview, ERROR)
        self.verify_selected_source()
        self.checkpoint()

    def verify_delivery(self, thread, turn):
        require(self.delivered == (thread,turn) and self.driver.ready() is True, ERROR)
        self.verify_approval()
        require(self.driver.ready() is True, ERROR)

    def read_part(self, thread, turn, part):
        self.verify_delivery(thread,turn)
        if type(part) is not int or not 1 <= part <= len(self.parts):
            raise ReadPartUnavailable()
        response = {'status':'section', 'copy_id':self.grant['copy_id'], 'part':part,
                    'parts':len(self.parts), 'markdown':self.parts[part-1]}
        require(_wire_safe(response), ERROR)
        return response

    def read_result(self, thread, turn, expected, latest, part, *, read=None):
        self.verify_delivery(thread,turn)
        require(latest is not None and expected == latest, ERROR)
        raw = (self.read_edit if read is None else read)()
        require(_sha(raw) == latest, ERROR)
        try:
            text = raw.decode('utf-8')
        except UnicodeError as error:
            raise RecordError(ERROR) from error
        self.check_text(text)
        response = {'status':'result', 'copy_id':self.grant['copy_id'], 'sha256':latest}
        parts = _copy_parts(text,response,limit=PSEUDONYM_RESULT_LIMIT)
        if type(part) is not int or not 1 <= part <= len(parts):
            raise ReadPartUnavailable()
        response.update(markdown=parts[part-1],part=part,parts=len(parts))
        if self._review_masks is not None:
            self.verify_delivery(thread,turn)
        require(_wire_safe(response), ERROR)
        self.checkpoint()
        require(self.driver.ready() is True, ERROR)
        return response

    def delivered_to(self, thread, turn):
        self.checkpoint()
        require(self.markdown is not None and self.delivered is None and self.driver.ready() is True, ERROR)
        self.delivered = (thread,turn)
        self.mark('copy-delivered')

    def authorize_edit(self, thread, turn, target):
        self.checkpoint()
        require(self.delivered == (thread,turn) and target.name == self.grant['target']
                and self.driver.ready() is True, ERROR)

    def finish(self, postimage):
        self.checkpoint()
        require(self.delivered is not None and self.driver.ready() is True, ERROR)
        approved = self.read_edit()
        require(_sha(approved) == postimage and postimage != self.initial, ERROR)
        self.check_text(approved.decode('utf-8'))
        return {'grant_sha256': self.commitment, 'copy_sha256': _sha(self.markdown.encode('utf-8')),
                'edit_sha256': postimage}
