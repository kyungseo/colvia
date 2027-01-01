"""Restore one selected V4 reviewed Markdown in the local owner area."""

from contextlib import ExitStack, closing, contextmanager, nullcontext
from hashlib import sha256

from .codec import RecordError, canonical_bytes, decode_canonical, require
from .platforms.windows_pseudonym_work import ERROR, PSEUDONYM_RESULT_LIMIT, inspect_grant
from .pseudonym_approved_copy import read_approved
from .pseudonym_intake import NAMES_LIMIT, _mapping
from .pseudonym_result_names import UnresolvedReferences, restore_names
from .scoped_git_records import LIMIT, PSEUDONYM_PLANS, digest, pseudonym_target
_MASKS = ('〔가림〕', '〔Masked〕')


class _RestoreSizeLimit(RecordError):
    def __init__(self, code, actual_bytes, limit_bytes):
        super().__init__(code)
        self.actual_bytes = actual_bytes
        self.limit_bytes = limit_bytes


def _selection(service, work, revision, submission, *, saved_id=None):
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
    if saved_id is not None:
        require(reviewed.get('review_restoration') == {'status':'saved','result_id':saved_id}, ERROR)
    content = reviewed['reviewed']
    require(type(content) is dict and set(content) == {target} and type(content[target]) is str, ERROR)
    return root, grant, target, content[target]


def _restored(files, root, grant, text, destination):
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
    approved, _ = read_approved(files, root, grant)
    approved_text = approved.decode('utf-8') if approved is not None else None
    # An existing local result (even a proof left by an interrupted save)
    # may commit to the exact bytes produced before particle correction.
    try:
        proof = files.read(destination.with_suffix('.sha'),64)
    except FileNotFoundError:
        try:
            proof = sha256(files.read(destination,LIMIT)).hexdigest().encode('ascii')
        except FileNotFoundError:
            proof = None
    if proof is not None:
        # Earlier saves can predate either particle correction or stricter
        # filename and chat-marker checks. Replay only bytes pinned by proof.
        for correct in (False, True):
            legacy, _, notes = restore_names(text,mapping,input_size=input_bytes,max_bytes=LIMIT,
                                             correct_particles=correct,approved_text=approved_text,
                                             replay_legacy=True)
            if legacy is not None and sha256(legacy).hexdigest().encode('ascii') == proof:
                return legacy, notes
    result, result_bytes, notes = restore_names(text,mapping,input_size=input_bytes,max_bytes=LIMIT,
                                                approved_text=approved_text)
    if result is None:
        raise _RestoreSizeLimit('restored-size',result_bytes,LIMIT)
    require(len(result) == result_bytes and bool(result), ERROR)
    return result, notes


def _restore_key(grant, revision, submission):
    return sha256(canonical_bytes([grant['result_id'],revision,submission])).hexdigest()[:32]


def _saved(files, root, grant, text, key):
    """Read only the bound result. Never recreate a missing file or proof."""
    destination = root/('v4-'+key+'.md')
    try:
        saved = files.read(destination,LIMIT)
    except FileNotFoundError:
        return None
    require(saved == _restored(files,root,grant,text,destination)[0], ERROR)
    try:
        proof = files.read(destination.with_suffix('.sha'),64)
    except FileNotFoundError:
        # Legacy saves can still be verified against the exact approved bytes.
        proof = None
    else:
        require(proof == sha256(saved).hexdigest().encode('ascii'), ERROR)
    return saved, proof


def review_restoration_status(service, plan, review):
    """Confirm a view's selected V4 result using local bytes only."""
    try:
        target, = pseudonym_target(plan['preimages'])
        root, grant = inspect_grant(service,plan['pseudonym_grant'],plan['work'],target)
        key = _restore_key(grant,review['revision'],review['submission'])
        if _saved(service.authority.files,root,grant,review['reviewed'][target],key) is None:
            return {'status':'not-saved','result_id':None}
        return {'status':'saved','result_id':'result-v4-'+key}
    except (OSError,ValueError):
        return {'status':'unknown','result_id':None}


def open_managed_restored(entry, project, work, revision, submission, result_id):
    """Reopen only the same connected workspace, database and active generation."""
    lease = entry.lease
    binding = None

    @contextmanager
    def access(owner):
        nonlocal binding
        with lease.hold():
            from .scoped_git import ScopedGitWork
            from .scoped_git_records import PSEUDONYM_HOSTS

            require((owner.home.os_name,owner.home.architecture) in PSEUDONYM_HOSTS, ERROR)
            authority, store, workspace = owner.workspace(
                project,readonly=True,allow_registration=False,observe_git=True)
            with closing(store):
                current = (authority.root,store.project,store.instance,store.generation,store.identity,
                           workspace.workspace)
                if binding is None:
                    binding = current
                require(current == binding, ERROR)
                yield ScopedGitWork(store,workspace,authority)
                # Recheck the live pointer, generation fence and file identity
                # after local file reads. The outer lease rechecks on exit.
                store.root()

    return open_restored(entry,work,revision,submission,result_id,access=access)


def _view_pages(label, saved):
    from .pseudonym_review_session import pages, screen
    from .ui_language import ui_text as tr

    parts = tuple(pages(saved.decode('utf-8')))
    heading = tr('저장한 원복본 · 읽기 전용','Saved copy · Read only')
    close = tr('닫기','Close')
    previous, following = tr('이전','Previous'), tr('다음','Next')
    for index, part in enumerate(parts):
        actions = []
        if index:
            actions.append(('prev',previous))
        if index+1 < len(parts):
            actions.append(('next',following))
        frame = screen(heading,f'{label} · {index+1}/{len(parts)}',part,
                       actions=actions,cancel_label=close)
        yield dict(frame,privateResult=True)


def open_restored(service, work, revision, submission, result_id, *, access=nullcontext):
    """Display one previously saved result locally. Return only a fixed status."""
    def selected(current):
        require(type(result_id) is str, ERROR)
        root, grant, _, text = _selection(current,work,revision,submission,saved_id=result_id)
        key = _restore_key(grant,revision,submission)
        require(result_id == 'result-v4-'+key, ERROR)
        snapshot = _saved(current.authority.files,root,grant,text,key)
        require(snapshot is not None, ERROR)
        return snapshot

    try:
        with ExitStack() as window:
            with access(service) as current:
                from .pseudonym_review_window import local_window
                from .pseudonym_review_session import screen
                from .ui_language import ui_text as tr

                before = selected(current)
                label = tr(f'Work {work} · {revision}판', f'Work {work} · Revision {revision}')
                prompt = screen(tr('저장한 원복본을 열까요?', 'Open the saved copy?'), label,
                                tr('이 화면에 실제 이름이 표시됩니다. 채팅에는 열기 상태만 전달됩니다.',
                                   'Original names will appear on this screen. Chat receives only the opening status.'),
                                actions=(('open',tr('원복본 열기','Open saved copy')),))
                ask = window.enter_context(local_window())
            action = ask(prompt)['action']
            if action == 'cancel':
                return {'status':'closed'}
            require(action == 'open', ERROR)
            with access(service) as current:
                require(selected(current) == before, ERROR)
                frames = tuple(_view_pages(label,before[0]))
            # From here on only the verified snapshot and the running local
            # window participate, even if the runtime changes while reading.
            index = 0
            while True:
                frame = frames[index]
                action = ask(frame)['action']
                if action == 'cancel':
                    return {'status':'opened'}
                require(action in dict(frame['actions']), ERROR)
                index += 1 if action == 'next' else -1
    except (OSError,ValueError):
        return {'status':'unavailable'}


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
                result, notes = _restored(files,root,grant,text,destination)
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
                    and _restored(files,root,grant,text,destination)==(result,notes), ERROR)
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
