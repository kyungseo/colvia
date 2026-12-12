"""Owner-side creation of the existing hash-bound pseudonym Work grant."""
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from struct import Struct

from .adapters.git import read_file
from .codec import RecordError, canonical_bytes, decode_canonical, require
from .platforms.windows_pseudonym_work import ERROR, SOURCE_LIMIT, SOURCE_TYPES, inspect_grant
from .scoped_git_records import digest, pseudonym_target
from .storage.sqlite import _token

NAMES_LIMIT = 8192
INTAKE_ERROR = 'scoped-git-pseudonym-owner-selection-required'
SOURCE_CHANGED = 'scoped-git-pseudonym-source-changed'
LOCATOR = 'source-locator.json'
LOCATOR_LIMIT = 16384
REVIEW_POSITIONS = 'mask-positions-v1'
_POSITION = Struct('!II')
# A distinct selected position consumes at least one byte of the bounded extraction.
_REVIEW_LIMIT = 32 + 8 * 1024 * 1024


def read_review_positions(files, root):
    try:
        return files.read(root/REVIEW_POSITIONS,_REVIEW_LIMIT)
    except FileNotFoundError:
        return None


def review_positions(value, document):
    if value is None:
        return ()
    body_hash = sha256(document.encode('utf-8')).digest()
    if len(value) < len(body_hash) or value[:32] != body_hash or (len(value)-32) % _POSITION.size:
        return ()
    spans = tuple(_POSITION.iter_unpack(value[32:]))
    if any(not 0 <= first < last <= len(document) for first,last in spans):
        return ()
    return spans


def encode_review_positions(document, spans):
    value = sha256(document.encode('utf-8')).digest() + b''.join(_POSITION.pack(*span) for span in spans)
    require(len(value) <= _REVIEW_LIMIT, ERROR)
    return value


def save_review_positions(files, root, previous, document, spans):
    if not spans and previous is None:
        return
    value = encode_review_positions(document,spans)
    if previous is None:
        files.create(root/REVIEW_POSITIONS,value)
    elif value != previous:
        files.replace(root/REVIEW_POSITIONS,value,previous,limit=_REVIEW_LIMIT)


def _draft(files, path, source):
    try:
        raw=files.read(path,68+NAMES_LIMIT+_REVIEW_LIMIT)
    except FileNotFoundError:
        return None,None
    if len(raw)<68 or raw[:64]!=_sha(source).encode('ascii'):
        return raw,None
    length=int.from_bytes(raw[64:68],'big')
    require(0<length<=NAMES_LIMIT and 68+length<=len(raw),ERROR)
    names=raw[68:68+length]
    require(_mapping(decode_canonical(names))==names,ERROR)
    return raw,(names,raw[68+length:])


def _save_draft(files,path,earlier,source,names,positions):
    raw=_sha(source).encode('ascii')+len(names).to_bytes(4,'big')+names+positions
    if earlier is None:
        files.create(path,raw)
    elif raw!=earlier:
        files.replace(path,raw,earlier,limit=68+NAMES_LIMIT+_REVIEW_LIMIT)


def _sha(body):
    return sha256(body).hexdigest()


def _root(service):
    return Path(service.authority.root) / 'pseudonym-work'


def ensure_pseudonym_store(service):
    owner = _root(service)
    files = service.authority.files
    try:
        files.create_directory(owner)
    except FileExistsError:
        files.private_directory(owner)
    return owner


def _key(registration, work, target):
    _token(work)
    pseudonym_target([target])
    return _sha(canonical_bytes([registration.sha256, work, target]))


def _index(service, key):
    return _root(service) / f'i-{key[:32]}.json'


def _read_index(service, registration, work, target):
    key = _key(registration, work, target)
    path = _index(service, key)
    try:
        selection = decode_canonical(service.authority.files.read(path, 1024))
    except FileNotFoundError:
        return None
    require(type(selection) is dict and set(selection) == {'key', 'grant'}
            and selection['key'] == key, ERROR)
    digest(selection['grant'])
    root, grant = inspect_grant(service, selection['grant'], work, target)
    return selection['grant'], root, grant


def commitment_for(service, work, target):
    registration, _ = service.current_binding()
    result = _read_index(service, registration, work, target)
    require(result is not None, INTAKE_ERROR)
    return result[0]


def _result(grant):
    return {'kind': 'pseudonym-request', 'status': 'approved', 'document_id': grant['document_id'],
            'copy_id': grant['copy_id'], 'result_id': grant['result_id']}


def _mapping(raw):
    from ._copydesk.answer_names import LABEL
    from ._copydesk.engine.copy_names import key, validate_text

    require(type(raw) is dict and len(raw) <= 64
            and all(type(label) is str and len(label) <= 128 and LABEL.fullmatch(label)
                    and type(value) is str and value == value.strip() and 0 < len(value) <= 128
                    for label, value in raw.items()), ERROR)
    for value in raw.values():
        validate_text(value)
    require(len({key(value) for value in raw.values()}) == len(raw), ERROR)
    encoded = canonical_bytes(raw)
    require(len(encoded) <= NAMES_LIMIT, ERROR)
    return encoded


def _outside(path, *roots):
    real = path.resolve(strict=True)
    require(path == real and all(not real.is_relative_to(root.resolve(strict=True)) for root in roots),
            INTAKE_ERROR)
    return real


def verify_source(service, root, grant):
    """Check the selected original for new grants. Legacy grants pin their local snapshot."""
    if 'source_locator_sha256' not in grant:
        return None
    try:
        locator = service.authority.files.read(root / LOCATOR, LOCATOR_LIMIT)
        require(_sha(locator) == grant['source_locator_sha256'], SOURCE_CHANGED)
        path = Path(decode_canonical(locator))
        _, topology = service.current_binding()
        require(path.is_absolute() and path.suffix.lower() == grant.get('source_type','.pptx'), SOURCE_CHANGED)
        selected = _outside(path, Path(topology.root.path), Path(service.authority.root))
        require(_sha(read_file(selected,SOURCE_LIMIT)) == grant['source_sha256'], SOURCE_CHANGED)
        return locator
    except (OSError, ValueError, TypeError):
        raise RecordError(SOURCE_CHANGED) from None


def _load_prior(service, registration, reuse):
    work, target = reuse
    prior = _read_index(service, registration, work, target)
    require(prior is not None, INTAKE_ERROR)
    _, root, grant = prior
    files = service.authority.files
    source = files.read(root / 'source.pptx', SOURCE_LIMIT)
    names = files.read(root / 'names.json', NAMES_LIMIT)
    require(_sha(source) == grant['source_sha256'] and _sha(names) == grant['names_sha256'], ERROR)
    require(_mapping(decode_canonical(names)) == names, ERROR)
    locator = verify_source(service,root,grant)
    return (source,names,grant['document_id'],grant.get('source_type','.pptx'),locator,
            grant.get('manual_review',False),read_review_positions(files,root))


def request_copy(service, work, target, *, select, reuse=None, review=None):
    """Collect the local selection and publish the grant only after approval."""
    registration, topology = service.current_binding()
    key = _key(registration, work, target)
    files = service.authority.files
    owner = ensure_pseudonym_store(service)
    with files.empty_lock(owner / f'i-{key[:32]}.lock'):
        existing = _read_index(service, registration, work, target)
        if existing is not None:
            verify_source(service,existing[1],existing[2])
            return _result(existing[2])
        prior = _load_prior(service, registration, reuse) if reuse is not None else None
        choice = True if prior and review is not None else select(work, target, prior[2] if prior else None)
        if choice is None:
            return {'kind': 'pseudonym-request', 'status': 'closed'}
        if prior:
            require(choice is True, INTAKE_ERROR)
            source, names, document, source_type, locator, manual, positions = prior
            require(_load_prior(service,registration,reuse) == prior, INTAKE_ERROR)
        else:
            require(type(choice) in (list,tuple) and len(choice) in (2,3)
                    and type(choice[0]) is str and (len(choice) == 2 or type(choice[2]) is bool), INTAKE_ERROR)
            positions = None
            path, owner_mapping = choice[:2]
            manual = len(choice) == 3 and choice[2] is True
            path = Path(path)
            source_type = path.suffix.lower()
            require(path.is_absolute() and source_type in SOURCE_TYPES, INTAKE_ERROR)
            path = _outside(path, Path(topology.root.path), Path(service.authority.root))
            locator = canonical_bytes(str(path))
            require(len(locator) <= LOCATOR_LIMIT, INTAKE_ERROR)
            if path.stat(follow_symlinks=False).st_size > SOURCE_LIMIT:
                return {'kind':'pseudonym-request','status':'limit','reason':'source-size',
                        'limit_bytes':SOURCE_LIMIT}
            source = read_file(path,SOURCE_LIMIT)
            require(bool(source), INTAKE_ERROR)
            if source_type in ('.pptx','.docx','.xlsx'):
                require(source.startswith(b'PK\x03\x04'), INTAKE_ERROR)
            elif source_type == '.pdf':
                from .platforms.pdf_owner_text import available
                require(available() and source.startswith(b'%PDF-'), INTAKE_ERROR)
            else:
                try:
                    source.decode('utf-8-sig')
                except UnicodeDecodeError:
                    require(False, INTAKE_ERROR)
            names, document = _mapping(owner_mapping), 'document-' + token_hex(12)
        approved = None
        draft_path = owner/f'i-{key[:32]}.draft'
        earlier = None
        if review is not None:
            from .platforms.pptx_pseudonym_driver import ReviewLimit

            earlier,draft = _draft(files,draft_path,source)
            if draft is not None:
                names,positions=draft
            try:
                approved = review(work,target,source,source_type,decode_canonical(names),positions)
            except ReviewLimit as limit:
                return {'kind':'pseudonym-request','status':'limit','reason':limit.reason,
                        'pages':limit.pages}
            if approved is None:
                return {'kind':'pseudonym-request','status':'closed'}
            names = _mapping(approved.names)
            positions = encode_review_positions(approved.document,approved.offsets)
            manual = True
            if locator is not None:
                selected = _outside(Path(decode_canonical(locator)),Path(topology.root.path),Path(service.authority.root))
                require(read_file(selected,SOURCE_LIMIT) == source,SOURCE_CHANGED)
            if prior:
                require(_load_prior(service,registration,reuse) == prior,INTAKE_ERROR)
            if approved.preview is None:
                if earlier is not None or approved.names or approved.offsets:
                    _save_draft(files,draft_path,earlier,source,names,positions)
                return {'kind':'pseudonym-request','status':'closed'}
        current, current_topology = service.current_binding()
        require(current == registration and current_topology == topology, INTAKE_ERROR)
        grant = {'project_id': 'project-' + _sha(registration.sha256.encode())[:24],
                 'document_id': document, 'copy_id': 'copy-' + token_hex(12), 'result_id': 'result-' + token_hex(12),
                 'work': work, 'target': target, 'registration_sha256': registration.sha256,
                 'source_sha256': _sha(source), 'names_sha256': _sha(names)}
        if source_type != '.pptx':
            grant['source_type'] = source_type
        if manual:
            grant['manual_review'] = True
        if approved is not None:
            grant['preview_sha256'] = _sha(approved.preview.encode('utf-8'))
        if locator is not None:
            grant['source_locator_sha256'] = _sha(locator)
        approval = canonical_bytes(grant)
        commitment = _sha(approval)
        ready = owner / commitment
        stage = owner / ('.intake-' + token_hex(12))
        files.create_directory(stage)
        identity = files.directory_identity(stage)
        for name, body in (('source.pptx', source), ('names.json', names), ('grant.json', approval)):
            files.create(stage / name, body)
        if locator is not None:
            files.create(stage / LOCATOR, locator)
        if positions is not None:
            files.create(stage/REVIEW_POSITIONS,positions)
        files.publish_directory(stage, ready, identity)
        files.create(_index(service, key), canonical_bytes({'key': key, 'grant': commitment}))
        if earlier is not None:
            # The approval supersedes its local draft. A failed cleanup must
            # not turn a committed approval into an apparently failed request.
            try:
                files.remove(draft_path,earlier)
            except (OSError,RecordError):
                pass
        return _result(grant)
