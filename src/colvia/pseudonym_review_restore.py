"""Restore one selected V4 reviewed Markdown in the local owner area."""

from hashlib import sha256

from .codec import RecordError, canonical_bytes, decode_canonical, require
from .platforms.windows_pseudonym_work import ERROR, PSEUDONYM_RESULT_LIMIT, inspect_grant
from .pseudonym_intake import NAMES_LIMIT, _mapping
from .pseudonym_result_names import UnresolvedReferences, restore_names
from .scoped_git_records import LIMIT, PSEUDONYM_PLANS, digest, pseudonym_target
_MASKS = ('〔가림〕', '〔Masked〕')


class _RestoreSizeLimit(RecordError):
    def __init__(self, code, actual_bytes, limit_bytes):
        super().__init__(code)
        self.actual_bytes = actual_bytes
        self.limit_bytes = limit_bytes


def _selection(service, work, revision, submission):
    require(type(revision) is int and 0 < revision < 2**31, ERROR)
    digest(submission)
    _, chain = service.get(work)
    plan = chain['plan']
    require(plan.ref.version in PSEUDONYM_PLANS and plan.payload['work'] == work, ERROR)
    target, = pseudonym_target(plan.payload['preimages'])
    root, grant = inspect_grant(service,plan.payload['pseudonym_grant'],work,target)
    # The normal V4 read verifies the sealed session, grant and postimage digest.
    reviewed = service.view(work,revision)
    require((reviewed.get('state'),reviewed.get('revision'),reviewed.get('submission'),
             reviewed.get('submission_version')) == ('submission',revision,submission,4), ERROR)
    content = reviewed['reviewed']
    require(type(content) is dict and set(content) == {target} and type(content[target]) is str, ERROR)
    return root, grant, target, content[target]


def _restored(files, root, grant, text):
    from ._copydesk.engine.copy_names import validate_text

    input_bytes = len(text.encode('utf-8'))
    if input_bytes > PSEUDONYM_RESULT_LIMIT:
        raise _RestoreSizeLimit('review-size',input_bytes,PSEUDONYM_RESULT_LIMIT)
    require(input_bytes > 0, ERROR)
    validate_text(text)
    names = files.read(root/'names.json',NAMES_LIMIT)
    require(sha256(names).hexdigest() == grant['names_sha256'], ERROR)
    mapping = decode_canonical(names)
    require(_mapping(mapping) == names, ERROR)
    result, result_bytes, notes = restore_names(text,mapping,input_size=input_bytes,max_bytes=LIMIT)
    if result is None:
        raise _RestoreSizeLimit('restored-size',result_bytes,LIMIT)
    require(len(result) == result_bytes and bool(result), ERROR)
    return result, notes


def _restore_key(grant, revision, submission):
    return sha256(canonical_bytes([grant['result_id'],revision,submission])).hexdigest()[:32]


def review_restoration_status(service, plan, review):
    """Confirm a view's selected V4 result using local bytes only."""
    status = {'status':'unknown','result_id':None}
    try:
        target, = pseudonym_target(plan['preimages'])
        root, grant = inspect_grant(service,plan['pseudonym_grant'],plan['work'],target)
        key = _restore_key(grant,review['revision'],review['submission'])
        files = service.authority.files
        destination = root/('v4-'+key+'.md')
        try:
            saved = files.read(destination,LIMIT)
        except FileNotFoundError:
            return {'status':'not-saved','result_id':None}
        if saved != _restored(files,root,grant,review['reviewed'][target])[0]:
            return status
        try:
            proof = files.read(destination.with_suffix('.sha'),64)
        except FileNotFoundError:
            # Legacy restores can be identified from the approved bytes.
            # Confirmation is still needed to publish a missing proof.
            pass
        else:
            if proof != sha256(saved).hexdigest().encode('ascii'):
                return status
        return {'status':'saved','result_id':'result-v4-'+key}
    except (OSError,ValueError):
        pass
    return status


def restore_review(service, work, revision, submission, *, confirm, review_names=None):
    """Return a status and opaque result ID. Keep destination and contents local."""
    try:
        root, grant, target, text = _selection(service,work,revision,submission)
        files = service.authority.files
        # The grant is already scoped to the connected project and one Work.
        key = _restore_key(grant,revision,submission)
        destination = root/('v4-'+key+'.md')
        result_id = 'result-v4-'+key
        with files.empty_lock(root/('v4-'+key+'.lock')):
            try:
                result, notes = _restored(files,root,grant,text)
            except UnresolvedReferences as unresolved:
                if review_names is not None:
                    try:
                        review_names(target,revision,text,unresolved.matches,blocked=True)
                    except (OSError,RecordError):
                        pass
                return {'status':'denied','result_id':None,'reason':'restore-names-unresolved'}
            if notes:
                if review_names is None:
                    return {'status':'denied','result_id':None,'reason':'restore-names-review-required'}
                try:
                    approved = review_names(target,revision,text,notes,blocked=False)
                except (OSError,RecordError):
                    return {'status':'denied','result_id':None,'reason':'restore-names-review-required'}
                if approved is not True:
                    return {'status':'closed','result_id':None}
            if confirm(work,revision,submission,target,destination,any(mask in text for mask in _MASKS)) is not True:
                return {'status':'closed','result_id':None}
            require(_selection(service,work,revision,submission)==(root,grant,target,text)
                    and _restored(files,root,grant,text)==(result,notes), ERROR)
            # Keep the content deny proof in the local grant even if the
            # user later moves the restored Markdown out of its saved folder.
            create = getattr(files,'create_private_output',files.create)
            proof = destination.with_suffix('.sha')
            fingerprint = sha256(result).hexdigest().encode('ascii')
            try:
                try:
                    existing = files.read(destination,LIMIT)
                except FileNotFoundError:
                    existing = None
                else:
                    if existing != result:
                        return {'status':'denied','result_id':None,'reason':'restore-file-conflict'}
                try:
                    previous = files.read(proof,64)
                except FileNotFoundError:
                    create(proof,fingerprint)
                else:
                    if previous != fingerprint:
                        return {'status':'denied','result_id':None,'reason':'restore-file-conflict'}
                require(files.read(proof,64) == fingerprint,ERROR)
                if existing is None:
                    try:
                        create(destination,result)
                    except FileExistsError:
                        return {'status':'denied','result_id':None,'reason':'restore-file-conflict'}
                require(files.read(destination,LIMIT)==result, ERROR)
            except OSError:
                return {'status':'denied','result_id':None,'reason':'restore-save-unavailable'}
        return {'status':'saved','result_id':result_id}
    except _RestoreSizeLimit as limit:
        outcome = {'status':'denied','result_id':None,'reason':limit.code,'limit_bytes':limit.limit_bytes}
        if limit.code=='review-size':
            outcome['actual_bytes'] = limit.actual_bytes
        return outcome
    except (OSError,ValueError):
        return {'status':'denied','result_id':None}
