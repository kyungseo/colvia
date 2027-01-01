"""Owner-side creation of the existing hash-bound pseudonym Work grant."""
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from struct import Struct

from .adapters.git import read_file
from . import pseudonym_approved_copy as snapshot
from .codec import RecordError, canonical_bytes, decode_canonical, require
from .platforms.windows_pseudonym_work import ERROR, SOURCE_LIMIT, SOURCE_TYPES, inspect_grant
from .scoped_git_records import digest, pseudonym_target
from .storage.sqlite import _token

from .pseudonym_limits import NAMES_COUNT, NAMES_LIMIT, NAME_CHARACTERS, NAME_LABEL_CHARACTERS


class MappingLimit(RecordError):
    def __init__(self):
        super().__init__('scoped-git-pseudonym-names-limit')



class PseudonymSourcePathRefused(RecordError):
    """The newly picked source failed a path check before review began."""


_SOURCE_PATH_REFUSALS = frozenset({
    'windows-reparse-or-changing-file', 'windows-sync-placeholder-unavailable',
    'windows-local-ntfs-required', 'windows-final-path-query-unavailable',
    'windows-final-path-response-invalid', 'windows-final-path-mismatch',
    'windows-local-path-required', 'windows-path-alias', 'windows-path-noncanonical',
    'windows-parent-not-directory',
})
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


def render_review(source, source_type, names, stored, *, manual_review, csv_headings=False,
                  owner_confirm=None, preview_sha256=None, word=None):
    """Recover the approved rendering without changing old grants or stored positions."""
    from ._copydesk.engine.copy_names import PreviewError
    from .platforms.pptx_pseudonym_driver import MissingOriginalNames, PptxDriver, ReviewLimit
    from .ui_language import ui_language

    def projection(language, extracted, *, legacy, extend_masks):
        def reader():
            return PptxDriver(source,names,lambda:None,source_type=source_type,language=language,
                              manual_review=manual_review,csv_headings=csv_headings,owner_confirm=owner_confirm)

        driver = reader()
        driver._extracted = driver._extract_source(legacy=True) if legacy else extracted
        if stored is not None and names:
            # Only reuse the earlier spelling rules for the exact reviewed
            # source. Its offsets must never move onto a different projection.
            prior = reader()
            prior._extracted = driver._extracted
            prior._legacy_particles = True
            try:
                prior._render(extend_masks=extend_masks)
            except MissingOriginalNames:
                pass
            else:
                if stored[:32] == encode_review_positions(prior.document.source, ()):
                    return prior
            driver._extracted = prior._extracted
        driver._render(extend_masks=extend_masks)
        return driver

    def rendered(language, extracted=None, *, legacy=False):
        current = projection(language, extracted, legacy=legacy, extend_masks=True)
        # Earlier owners could have manually hidden only part of a repeat.
        # Reuse that projection only for the same source, positions and preview.
        if (stored is not None and preview_sha256 and current.masked_names
                and review_positions(stored, current.document.source) and not matches_preview(current)):
            prior = projection(language, current._extracted, legacy=False, extend_masks=False)
            if prior.document.source == current.document.source and matches_preview(prior):
                return prior
        return current

    def matches_preview(driver):
        spans = review_positions(stored,driver.document.source)
        try:
            body = driver.document.preview(driver.mask_ranges(spans))
        except PreviewError:
            return False
        return _sha(body.encode('utf-8')) == preview_sha256

    if word is not None:
        # Only reuse extraction. Always run the current replacement, masking
        # and safety checks, including the approved source-position binding.
        require(source_type == '.docx' and stored is not None, snapshot.CHANGED)
        language, extracted = snapshot.decode_word(word, _sha(source))
        driver = rendered(language, extracted)
        document = driver.document.source
        require(stored == encode_review_positions(document, review_positions(stored, document)),
                snapshot.CHANGED)
        return driver

    # A legacy start with no stored rendering predates the language choice.
    if stored is None:
        return rendered('ko' if owner_confirm is not None else ui_language())
    # Page titles, shape notices and masked spans are language-dependent.
    # A legacy reading is eligible only for the exact saved source digest.
    language = ui_language()
    alternate = 'en' if language == 'ko' else 'ko'
    localized = source_type in ('.pptx', '.docx', '.xlsx', '.pdf')
    recover = localized
    first_error = fallback = None
    for legacy in ((False, True) if recover else (False,)):
        for choice in (language, alternate):
            extracted = fallback._extracted if not localized and fallback else None
            try:
                current = rendered(choice, extracted, legacy=legacy)
            except (MissingOriginalNames, ReviewLimit) as error:
                if isinstance(error, ReviewLimit) and error.reason not in ('extracted-text', 'pdf-output', 'pdf-no-text'):
                    raise
                if first_error is None:
                    first_error = error
                if not localized:
                    raise
                continue
            if choice == language and not legacy:
                fallback = current
            if stored[:32] != encode_review_positions(current.document.source, ()):
                if not localized:
                    break
                continue
            if not preview_sha256 or matches_preview(current):
                return current
    # No old extraction may silently reassign saved masks. The caller
    # still requires an exact approval or a fresh owner review.
    if fallback is None:
        require(first_error is not None, snapshot.CHANGED)
        raise first_error
    return fallback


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

    require(type(raw) is dict, ERROR)
    if len(raw) > NAMES_COUNT or any(type(value) is str and len(value) > NAME_CHARACTERS
                                     for value in raw.values()):
        raise MappingLimit()
    require(all(type(label) is str and len(label) <= NAME_LABEL_CHARACTERS and LABEL.fullmatch(label)
                    and type(value) is str and value == value.strip() and 0 < len(value) <= NAME_CHARACTERS
                    for label, value in raw.items()), ERROR)
    for value in raw.values():
        validate_text(value)
    require(len({key(value) for value in raw.values()}) == len(raw), ERROR)
    encoded = canonical_bytes(raw)
    if len(encoded) > NAMES_LIMIT:
        raise MappingLimit()
    return encoded


def _outside(path, service, topology, *, error=INTAKE_ERROR):
    authority = service.authority
    roots = Path(topology.root.path), Path(getattr(authority,'management_root',authority.root))
    real = path.resolve(strict=True)
    require(path == real and all(not real.is_relative_to(root.resolve(strict=True)) for root in roots),
            error)
    return real


def verify_source(service, root, grant, *, previous_stamp=None, with_stamp=False):
    """Check the selected original for new grants. Legacy grants pin their local snapshot."""
    if 'source_locator_sha256' not in grant:
        return None
    try:
        locator = service.authority.files.read(root / LOCATOR, LOCATOR_LIMIT)
        require(_sha(locator) == grant['source_locator_sha256'], SOURCE_CHANGED)
        path = Path(decode_canonical(locator))
        _, topology = service.current_binding()
        require(path.is_absolute() and path.suffix.lower() == grant.get('source_type','.pptx'), SOURCE_CHANGED)
        selected = _outside(path, service, topology)
        if with_stamp:
            from .platforms.observation_port import file_stamp

            observed = file_stamp(selected)
            require(previous_stamp is None or observed == previous_stamp, SOURCE_CHANGED)
        require(_sha(read_file(selected,SOURCE_LIMIT)) == grant['source_sha256'], SOURCE_CHANGED)
        if with_stamp:
            require(observed == file_stamp(selected), SOURCE_CHANGED)
            return observed
        return locator
    except (OSError, ValueError, TypeError):
        raise RecordError(SOURCE_CHANGED) from None


def _load_prior(service, registration, reuse):
    work, target = reuse
    prior = _read_index(service, registration, work, target)
    require(prior is not None, INTAKE_ERROR)
    commitment, root, grant = prior
    files = service.authority.files
    source = files.read(root / 'source.pptx', SOURCE_LIMIT)
    names = files.read(root / 'names.json', NAMES_LIMIT)
    require(_sha(source) == grant['source_sha256'] and _sha(names) == grant['names_sha256'], ERROR)
    require(_mapping(decode_canonical(names)) == names, ERROR)
    locator = verify_source(service,root,grant)
    return (source,names,grant['document_id'],grant.get('source_type','.pptx'),locator,
            grant.get('manual_review',False),read_review_positions(files,root),commitment)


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
            return {**_result(existing[2]), 'existing':True}
        prior = _load_prior(service, registration, reuse) if reuse is not None else None
        choice = True if prior and review is not None else select(work, target, prior[2] if prior else None)
        if choice is None:
            return {'kind': 'pseudonym-request', 'status': 'closed'}
        if prior:
            require(choice is True, INTAKE_ERROR)
            source, names, document, source_type, locator, manual, positions, prior_id = prior
            require(_load_prior(service,registration,reuse) == prior, INTAKE_ERROR)
        else:
            require(type(choice) in (list,tuple) and len(choice) in (2,3)
                    and type(choice[0]) is str and (len(choice) == 2 or type(choice[2]) is bool), INTAKE_ERROR)
            positions = prior_id = None
            path, owner_mapping = choice[:2]
            manual = len(choice) == 3 and choice[2] is True
            path = Path(path)
            source_type = path.suffix.lower()
            require(path.is_absolute(), INTAKE_ERROR)
            try:
                path = _outside(path, service, topology,error='source-location')
            except RecordError as error:
                if error.code != 'source-location':
                    raise
                return {'kind':'pseudonym-request','status':'limit','reason':error.code}
            except OSError:
                return {'kind':'pseudonym-request','status':'limit','reason':'source-unavailable'}
            if source_type not in SOURCE_TYPES:
                return {'kind':'pseudonym-request','status':'limit','reason':'source-unsupported'}
            locator = canonical_bytes(str(path))
            require(len(locator) <= LOCATOR_LIMIT, INTAKE_ERROR)
            try:
                if path.stat(follow_symlinks=False).st_size > SOURCE_LIMIT:
                    return {'kind':'pseudonym-request','status':'limit','reason':'source-size',
                            'limit_bytes':SOURCE_LIMIT}
                source = read_file(path,SOURCE_LIMIT)
            except RecordError as error:
                if error.code in _SOURCE_PATH_REFUSALS:
                    raise PseudonymSourcePathRefused(error.code) from None
                raise
            except OSError:
                return {'kind':'pseudonym-request','status':'limit','reason':'source-unavailable'}
            if not source:
                return {'kind':'pseudonym-request','status':'limit','reason':'source-unreadable'}
            if source_type in ('.pptx','.docx','.xlsx'):
                if not source.startswith(b'PK\x03\x04'):
                    return {'kind':'pseudonym-request','status':'limit','reason':'office-unreadable'}
            elif source_type == '.pdf':
                from .platforms.pdf_owner_text import available
                if not available():
                    return {'kind':'pseudonym-request','status':'limit','reason':'source-unsupported'}
                if not source.startswith(b'%PDF-'):
                    return {'kind':'pseudonym-request','status':'limit','reason':'pdf-unreadable'}
            else:
                from .platforms.pptx_pseudonym_driver import ReviewLimit, source_text
                try:
                    source_text(source)
                except ReviewLimit:
                    return {'kind':'pseudonym-request','status':'limit','reason':'source-unreadable'}
            names, document = _mapping(owner_mapping), 'document-' + token_hex(12)
        approved = None
        # The same source bytes can have several independently approved mappings.
        # A draft follows the prior approval and the mask selection it started with.
        draft_key = key
        if prior_id is not None:
            prior_masks = _sha(positions) if positions is not None else None
            draft_key = _sha(canonical_bytes([key,prior_id,prior_masks]))
        draft_path = owner/f'i-{draft_key[:32]}.draft'
        earlier = None
        if review is not None:
            from .platforms.pptx_pseudonym_driver import ReviewLimit

            earlier,draft = _draft(files,draft_path,source)
            if draft is not None:
                names,positions=draft
            try:
                args = (work, target, source, source_type, decode_canonical(names), positions)
                if prior_id is not None and source_type == '.docx':
                    previous, record = inspect_grant(service, prior_id, *reuse)
                    _, word = snapshot.read_approved(files, previous, record)
                    if word is not None:
                        args += (word,)
                approved = review(*args)
            except ReviewLimit as limit:
                return {'kind':'pseudonym-request','status':'limit','reason':limit.reason,
                        'pages':limit.pages}
            if approved is None:
                return {'kind':'pseudonym-request','status':'closed'}
            names = _mapping(approved.names)
            positions = encode_review_positions(approved.document,approved.offsets)
            manual = True
            if approved.preview is None:
                # These choices remain local and bound to the reviewed bytes.
                # A move of the original must not turn cancellation into approval or lose the draft.
                if earlier is not None or approved.names or approved.offsets:
                    _save_draft(files,draft_path,earlier,source,names,positions)
                return {'kind':'pseudonym-request','status':'closed'}
            if locator is not None:
                try:
                    selected = _outside(Path(decode_canonical(locator)),service,topology)
                    require(read_file(selected,SOURCE_LIMIT) == source,SOURCE_CHANGED)
                except (OSError,RecordError):
                    raise RecordError(SOURCE_CHANGED) from None
            if prior:
                require(_load_prior(service,registration,reuse) == prior,INTAKE_ERROR)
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
            preview, word = snapshot.bind(grant, approved)
            if source_type == '.csv':
                grant['csv_headings'] = True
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
        if approved is not None:
            files.create(stage / snapshot.APPROVED, preview)
            if word is not None:
                files.create(stage / snapshot.WORD, word)
            require(snapshot.read_approved(files, stage, grant) == (preview, word), snapshot.CHANGED)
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
