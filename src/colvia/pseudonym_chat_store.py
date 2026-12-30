"""Immutable, local chat copies. They never grant permission to run Work."""
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import re
from secrets import token_hex
from types import SimpleNamespace

from .adapters.git import read_file
from .codec import RecordError, canonical_bytes, decode_canonical, require
from .platforms.windows_pseudonym_work import SOURCE_TYPES
from .pseudonym_intake import LOCATOR, LOCATOR_LIMIT, SOURCE_CHANGED, _outside, ensure_pseudonym_store
from .pseudonym_limits import COPY_LIMIT, NAMES_COUNT, NAMES_LIMIT, NAME_CHARACTERS, SOURCE_LIMIT
from .scoped_git_records import digest

ERROR = 'local-copy-unavailable'
FORMAT = 'local-chat-v1'
APPROVED = 'approved.txt'
MASKS = 'chat-mask-positions.json'
MASK_LIMIT = 1024 * 1024
_FIELDS = {'format', 'code', 'registration_sha256', 'document_id', 'source_sha256',
           'names_sha256', 'source_locator_sha256', 'preview_sha256', 'masks_sha256'}
_HASHES = tuple(field for field in _FIELDS if field.endswith('_sha256'))


def sha(raw):
    return sha256(raw).hexdigest()


def validate_record(record):
    require(type(record) is dict and record.keys() == _FIELDS and record['format'] == FORMAT
            and type(record['code']) is str and re.fullmatch('[0-9a-f]{12}', record['code'])
            and type(record['document_id']) is str and re.fullmatch('[0-9a-f]{32}', record['document_id']), ERROR)
    for field in _HASHES:
        digest(record[field])
    return record


def validate_mapping(raw, code):
    names = decode_canonical(raw)
    require(type(names) is dict and len(names) <= NAMES_COUNT and len(raw) <= NAMES_LIMIT
            and all(re.fullmatch(r'⟦[^⟦⟧·\r\n]{1,100}·' + code + '⟧', k)
                    and type(v) is str and 0 < len(v) <= NAME_CHARACTERS for k, v in names.items()), ERROR)
    return names


def validate_masks(raw):
    value = decode_canonical(raw)
    require(type(value) is dict and value.keys() in (
            {'text_sha256','language','ranges'}, {'text_sha256','language','ranges','kept'})
            and value['language'] in ('ko','en')
            and type(value['ranges']) is list and len(value['ranges']) <= 16384, ERROR)
    digest(value['text_sha256'])
    for positions in (value['ranges'],value.get('kept',[])):
        require(type(positions) is list and len(positions) <= 16384, ERROR)
        previous = 0
        for pair in positions:
            require(type(pair) is list and len(pair)==2 and type(pair[0]) is type(pair[1]) is int
                    and previous <= pair[0] < pair[1] <= COPY_LIMIT, ERROR)
            previous = pair[1]
    return value


@dataclass(frozen=True)
class Approved:
    commitment: str
    root: Path
    source: Path
    code: str
    text: str
    mapping: dict
    source_current: bool = field(default=True, compare=False)


class ProjectSource(RecordError):
    """A project original needs a new owner choice, before any file read."""


class SourceUnavailable(RecordError):
    """Only the separate source check failed. The approval must still verify."""


def _kept(document, verified):
    # Only explicit Keeps of ordinary reversible detections are reusable.
    # Never generalize a contact disclosure or an ambiguous password policy.
    occupied = {document.original[e.start:e.end] for e in document.edits}
    return [[a,b] for a,b in sorted(document.kept)
            if (a,b) in verified.detections and verified.detections[a,b].reversible
            and document.original[a:b] not in occupied]


class ChatStore:
    """Reopen the same project for each short read or write, outside the UI wait."""
    def __init__(self, entry, project):
        self.entry, self.project = entry, project
        self.binding = None

    @contextmanager
    def access(self):
        with self.entry.lease.hold():
            authority, store, workspace = self.entry.workspace(
                self.project, readonly=True, allow_registration=False, observe_git=True)
            with closing(store):
                registration, topology, _ = workspace.verify()
                current = (authority.root, store.project, store.instance, store.generation,
                           store.identity, workspace.workspace, registration.sha256, topology.root)
                if self.binding is None:
                    self.binding = current
                require(current == self.binding, ERROR)
                yield SimpleNamespace(authority=authority), topology, registration.sha256
                require(workspace.verify()[:2] == (registration, topology), ERROR)
                store.root()

    def select(self, path, *, result=False):
        suffixes = ('.txt', '.md') if result else SOURCE_TYPES
        require(path.is_absolute() and path.suffix.lower() in suffixes, ERROR)
        with self.access() as (service, topology, _):
            if not result and path.is_relative_to(topology.root.path) and path == path.resolve(strict=True):
                raise ProjectSource(ERROR)
            path = _outside(path, service, topology, error=ERROR)
            body = read_file(path, COPY_LIMIT if result else SOURCE_LIMIT)
            require(bool(body), ERROR)
            return body

    def approve(self, path, source, document):
        from .pseudonym_detection import contains_private, private_pattern
        from .pseudonym_document import Document

        # Bind what was shown to a second rendering of the selected bytes.
        # Never trust the editable view, its counters or its mapping alone.
        verified = Document.extract(source, path.suffix.lower(), document.language,
                                    allow_disclosure=document.allow_disclosure)
        require(verified.original == document.original, ERROR)
        locked = {pair for pair, hit in verified.detections.items() if hit.locked}
        require(locked <= {(e.start, e.end) for e in document.edits if e.locked and not e.reversible}, ERROR)
        verified.code = document.code
        verified._render(document.edits)
        require((verified.text, verified.mapping) == (document.text, document.mapping), ERROR)
        private = private_pattern((verified.original[i:j] for i,j in locked), chat_names=True)
        require(not any(contains_private(v, private) for v in verified.mapping.values()), ERROR)
        preview = document.text.encode()
        locator = canonical_bytes(str(path))
        mapping = canonical_bytes(document.mapping)
        validate_mapping(mapping, document.code)
        # Retain offsets, not the original secrets or a reversible name for them.
        positions = {'text_sha256':sha(document.original.encode()), 'language':document.language,
                     'ranges':document.masked_ranges()}
        kept = _kept(document, verified)
        if kept:
            positions['kept'] = kept
        masks = canonical_bytes(positions)
        require(len(masks) <= MASK_LIMIT, ERROR)
        validate_masks(masks)
        require(len(locator) <= LOCATOR_LIMIT and 0 < len(preview) <= COPY_LIMIT, ERROR)
        with self.access() as (service, topology, registration):
            require(read_file(_outside(path, service, topology, error=ERROR), SOURCE_LIMIT) == source,
                    SOURCE_CHANGED)
            record = canonical_bytes(validate_record({
                'format': FORMAT, 'code': document.code, 'document_id': token_hex(16),
                'registration_sha256': registration, 'source_sha256': sha(source),
                'source_locator_sha256': sha(locator), 'names_sha256': sha(mapping),
                'preview_sha256': sha(preview), 'masks_sha256': sha(masks)}))
            owner = ensure_pseudonym_store(service)
            files = service.authority.files
            stage = owner / ('.intake-' + token_hex(12))
            files.create_directory(stage)
            identity = files.directory_identity(stage)
            for name, raw in (('grant.json', record), (LOCATOR, locator),
                              ('names.json', mapping), (MASKS, masks), (APPROVED, preview)):
                files.create(stage / name, raw)
            commitment = sha(record)
            files.publish_directory(stage, owner / commitment, identity)
        return self.load(commitment)

    def _read(self, service, topology, registration, commitment, *, hidden=False, local=False):
        digest(commitment)
        root = Path(service.authority.root) / 'pseudonym-work' / commitment
        files = service.authority.files
        files.private_directory(root.parent)
        identity = files.directory_identity(root)
        raw = files.read(root / 'grant.json', 16384)
        require(sha(raw) == commitment, ERROR)
        record = validate_record(decode_canonical(raw))
        require(record['registration_sha256'] == registration, ERROR)
        locator = files.read(root / LOCATOR, LOCATOR_LIMIT)
        names = files.read(root / 'names.json', NAMES_LIMIT)
        preview = files.read(root / APPROVED, COPY_LIMIT)
        masks = files.read(root / MASKS, MASK_LIMIT)
        require(sha(masks) == record['masks_sha256'], ERROR)
        positions = validate_masks(masks)
        require(sha(locator) == record['source_locator_sha256'] and sha(names) == record['names_sha256']
                and sha(preview) == record['preview_sha256'], ERROR)
        path = Path(decode_canonical(locator))
        require(path.is_absolute() and path.suffix.lower() in SOURCE_TYPES, ERROR)
        # Verify the saved approval independently. Never use the bytes of
        # a modified or relocated original to interpret an earlier reply.
        mapping = validate_mapping(names, record['code'])
        try:
            source = read_file(_outside(path, service, topology, error=ERROR), SOURCE_LIMIT)
            require(sha(source) == record['source_sha256'], SOURCE_CHANGED)
        except (OSError, ValueError, RuntimeError) as error:
            if not local:
                raise SourceUnavailable(SOURCE_CHANGED) from error
            source = None
        require(identity == files.directory_identity(root), ERROR)
        copy = Approved(commitment, root, path, record['code'], preview.decode(),
                        mapping, source is not None)
        if hidden:
            return copy, source, positions
        return copy

    def load(self, commitment, *, local=False):
        with self.access() as scope:
            return self._read(*scope, commitment, local=local)

    def recent(self):
        # Only list approvals in this registration. Results and source
        # locators are not needed to sort. Reopen each selection separately.
        with self.access() as (service, _, registration):
            parent = Path(service.authority.root) / 'pseudonym-work'
            files = service.authority.files
            try:
                files.private_directory(parent)
            except FileNotFoundError:
                return []
            items = []
            for folder in parent.iterdir():
                if not re.fullmatch('[0-9a-f]{64}', folder.name):
                    continue
                try:
                    files.private_directory(folder)
                    path = folder / 'grant.json'
                    raw = files.read(path, 16384)
                    require(sha(raw) == folder.name, ERROR)
                    record = decode_canonical(raw)
                    if (type(record) is dict and record.get('format') == FORMAT
                            and validate_record(record)['registration_sha256'] == registration):
                        items.append((path.stat().st_mtime_ns, folder.name))
                except (OSError, ValueError):
                    # A damaged grant must neither be offered nor hide intact ones.
                    continue
            return sorted(items, reverse=True)

    def masked_values(self, copy):
        return self.filters(copy)[0]

    def filters(self, copy, *, local=False):
        from ._copydesk.engine.copy_names import PreviewError
        from .platforms.pptx_pseudonym_driver import PptxDriver, ReviewLimit
        from .pseudonym_document import lines

        with self.access() as scope:
            verified, source, info = self._read(*scope, copy.commitment, hidden=True, local=local)
            require(verified == copy, ERROR)
        if source is None:
            return None, ()
        if not info['ranges'] and not info.get('kept'):
            return (), ()
        # Only a new follow-up needs this comparison. Never re-render the
        # approved copy or use positions with a changed extraction.
        reader = PptxDriver(source, {}, lambda: None, source_type=copy.source.suffix.lower(),
                            language=info['language'])
        try:
            if reader.source_type in ('.pdf', '.docx', '.xlsx'):
                text, _, _, _, _, footer = reader.chat_source()
                body = lines(text) + lines(footer)
                if sha(body.encode()) != info['text_sha256']:
                    # Old copies stored positions before page and shape notices.
                    body = lines(reader.chat_source(legacy=True)[0])
            else:
                body = lines(reader._extract_source()[0])
        except (ReviewLimit, PreviewError, UnicodeError) as error:
            # Keep this narrow. No failure of the registration, approval,
            # source digest or mask file may enter the local reply fallback.
            raise RecordError('copy-reading-changed') from error
        require(sha(body.encode()) == info['text_sha256'], 'copy-reading-changed')
        def values(key):
            spans = info.get(key, ())
            require(not spans or spans[-1][1] <= len(body), ERROR)
            return tuple(dict.fromkeys(body[left:right] for left,right in spans))
        return values('ranges'), values('kept')

    def save_result(self, copy, body):
        """Use the same digest proofs and knowledge exclusion as protected restores."""
        require(0 < len(body) <= COPY_LIMIT, ERROR)
        with self.access() as scope:
            require(self._read(*scope, copy.commitment) == copy, ERROR)
            return self._save_result(scope[0].authority.files, copy, body)

    @staticmethod
    def _save_result(files, copy, body):
        path = copy.root / ('v4-' + token_hex(16) + '.md')
        files.create(path.with_suffix('.sha'), sha(body).encode('ascii'))
        create = getattr(files, 'create_private_output', files.create)
        create(path, body)
        require(files.read(path, COPY_LIMIT) == body, ERROR)
        return path
