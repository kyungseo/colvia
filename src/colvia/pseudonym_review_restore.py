"""Restore one selected V4 reviewed Markdown in the local owner area."""

from hashlib import sha256

from .codec import RecordError, canonical_bytes, decode_canonical, require
from .platforms.windows_pseudonym_work import ERROR, PSEUDONYM_RESULT_LIMIT, inspect_grant
from .pseudonym_intake import NAMES_LIMIT, _mapping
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
    from ._copydesk.answer_names import LABEL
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
    require(all(match.group() in mapping for match in LABEL.finditer(text)), ERROR)
    result = LABEL.sub(lambda match:mapping[match.group()],text).encode('utf-8')
    if len(result) > LIMIT:
        raise _RestoreSizeLimit('restored-size',len(result),LIMIT)
    require(bool(result), ERROR)
    return result


def restore_review(service, work, revision, submission, *, confirm):
    """Return a status and opaque result ID. Keep destination and contents local."""
    try:
        root, grant, target, text = _selection(service,work,revision,submission)
        files = service.authority.files
        # The grant is already scoped to the connected project and one Work.
        key = sha256(canonical_bytes([grant['result_id'],revision,submission])).hexdigest()[:32]
        destination = root/('v4-'+key+'.md')
        result_id = 'result-v4-'+key
        with files.empty_lock(root/('v4-'+key+'.lock')):
            result = _restored(files,root,grant,text)
            if confirm(work,revision,submission,target,destination,any(mask in text for mask in _MASKS)) is not True:
                return {'status':'closed','result_id':None}
            require(_selection(service,work,revision,submission)==(root,grant,target,text)
                    and _restored(files,root,grant,text)==result, ERROR)
            try:
                existing = files.read(destination,LIMIT)
            except FileNotFoundError:
                create = getattr(files,'create_private_output',files.create)
                create(destination,result)
            else:
                require(existing==result, ERROR)
            require(files.read(destination,LIMIT)==result, ERROR)
        return {'status':'saved','result_id':result_id}
    except _RestoreSizeLimit as limit:
        outcome = {'status':'denied','result_id':None,'reason':limit.code,'limit_bytes':limit.limit_bytes}
        if limit.code=='review-size':
            outcome['actual_bytes'] = limit.actual_bytes
        return outcome
    except (OSError,ValueError):
        return {'status':'denied','result_id':None}
