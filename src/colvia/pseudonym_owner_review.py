"""Review a masking proposal on the owner desktop before reserving a Work."""
from contextlib import nullcontext
from hashlib import sha256

from .codec import RecordError, require
from .pseudonym_approved_copy import CHANGED, read_approved
from .platforms.pptx_pseudonym_driver import ReviewLimit
from .platforms.windows_pseudonym_work import ERROR, owner_inputs
from .pseudonym_intake import (SOURCE_CHANGED, encode_review_positions, read_review_positions, review_positions,
                               render_review, save_review_positions, verify_source)
from .pseudonym_owner_selection import confirm_masks, explain_mask_limit


def start_after_owner_review(service, operation, work, *, resume=nullcontext,
                             confirm=None, current_review=None, explain=explain_mask_limit):
    head, chain = service.get(work)
    approval = chain.get('revision') or chain.get('approval')
    require(approval is not None and head is approval, 'scoped-git-start-already-reserved')
    plan = chain['plan']
    service.require_managed_admission(plan)
    root, grant, source, mapping = owner_inputs(service,plan)
    try:
        verify_source(service,root,grant)
        files = service.authority.files
        positions = read_review_positions(files,root)
        approved_text, word = read_approved(files, root, grant)
        approved = None
        previous = None
        revision = chain.get('revision')
        if revision is not None and current_review is not None and confirm is None:
            submitted, _ = service.revision_predecessor(revision, chain['approval'])
            require(submitted.ref.version == 4, ERROR)
            bodies = service.reviewed_refs(plan, submitted)
            require(list(bodies) == [grant['target']], ERROR)
            body = service.raw(bodies[grant['target']])
            previous = (revision.payload['number'] - 1, submitted.ref.sha256, sha256(body).hexdigest())
        consent = None

        def apply_review(driver):
            nonlocal approved, consent
            driver.review_positions = review_positions(positions,driver.document.source)
            if 'preview_sha256' in grant and confirm is None and chain.get('revision') is None:
                require(positions is not None and
                        encode_review_positions(driver.document.source, driver.review_positions) == positions,
                        CHANGED)
                preview = driver.preview(driver.review_positions)
                raw = preview.encode('utf-8')
                require(sha256(raw).hexdigest() == grant['preview_sha256'], CHANGED)
                if approved_text is not None:
                    require(raw == approved_text, CHANGED)
                    preview = approved_text.decode('utf-8')
                approved = driver.review_positions, preview
            elif current_review is not None and confirm is None:
                approved=current_review(driver,target=grant['target'],encoded_positions=positions,
                                        agent=plan.payload.get('admission',{}).get('agent'),
                                        **({'previous':previous} if previous else {}))
                if previous and approved is not None:
                    # Only this window can consent to a read in this invocation.
                    require(len(approved) == 3 and approved[2] == previous, ERROR)
                    approved = approved[:2]
                    consent = previous
            else:
                callback = confirm_masks if confirm is None else confirm
                approved=callback(driver)
            return approved

        # This checkpoint belongs to the owner operation, before any protected
        # process or start reservation. The launch installs its normal guard.
        driver = render_review(source,grant.get('source_type','.pptx'),mapping,positions,
                               preview_sha256=grant.get('preview_sha256'),owner_confirm=apply_review,word=word,
                               csv_headings=grant.get('csv_headings',False),
                               manual_review=current_review is not None or grant.get('manual_review',False))
        if driver.prepare() is None:
            return _status('closed')
        require(driver.ready(), ERROR)
        if previous:
            # Stop while the revision is still pending if new masks affect the last review.
            require(consent == previous and driver.review_status() == 'confirmed', ERROR)
            require(driver.safe_for_result(body.decode('utf-8')) is True,
                    'scoped-git-pseudonym-previous-review-unsafe')
        require(owner_inputs(service,plan) == (root,grant,source,mapping), ERROR)
        verify_source(service,root,grant)
    except ReviewLimit as limit:
        if limit.pages is None:
            explain(limit.groups,limit.occurrences,limit.reason)
        else:
            explain(limit.groups,limit.occurrences,limit.reason,pages=limit.pages)
        return {**_status('limit'), 'reason':limit.reason}
    except RecordError as error:
        if error.code == SOURCE_CHANGED:
            return _status('source-changed')
        raise

    if approved is not None:
        # Only the connected owner's positive decision updates this private record.
        # Do not hold a lock while a human reviews the local preview.
        with files.empty_lock(root/'mask-positions-v1.lock'):
            current_head, _ = service.get(work)
            require(current_head.ref == head.ref, 'scoped-git-pseudonym-approval-changed')
            require(read_review_positions(files,root) == positions, ERROR)
            save_review_positions(files,root,positions,driver.document.source,approved[0])

    access = None
    if consent:
        expected = (encode_review_positions(driver.document.source,approved[0])
                    if positions is not None or approved[0] else None)
        access = (consent[2], expected, sha256(approved[1].encode('utf-8')).hexdigest())

    service.requires_pseudonym_owner_review = True
    service.pseudonym_owner_review = (plan.ref,driver,access)
    try:
        with resume():
            return service.start(operation,work,expected_approval=head.ref)
    finally:
        service.pseudonym_owner_review = None


def _status(status):
    return {'kind':'pseudonym-local-review','status':status}
