"""Present ordinary Work interruptions using recorded and already compared files."""

import json
import sys

from .codec import RecordError, canonical_bytes
from .records import link
from .storage.sqlite import _token


def command(work, group, action, *options):
    try:
        _token(work)
    except RecordError:
        return None
    launcher = r'.\colvia.cmd' if sys.platform == 'win32' else './colvia'
    return ' '.join((launcher,group,action,work,*options))


def _path(authority, ref):
    return authority.root/('work-stop-'+ref.sha256+'.json')


def read_note(authority, ref):
    try:
        raw = authority.files.read(_path(authority,ref),65536)
        data = json.loads(raw)
        if type(data) is dict and data.get('anchor') == ref.sha256:
            return data
    except (OSError,ValueError):
        pass
    return None


def remember(authority, ref, details):
    try:
        path = _path(authority,ref)
        if read_note(authority,ref) is None:
            authority.files.create(path,canonical_bytes(dict(details,anchor=ref.sha256)))
    except (OSError,RecordError):
        # The original refusal and any earlier receipt remain authoritative.
        pass


def ordinary_status(work, head=None, *, revision=None, note=None, changed=None, action='submit', code=None):
    if changed is None and note is None and code is None:
        return None
    action = note['action'] if note else action
    code = note['error'] if note else code
    if changed is not None:
        if code is None:
            code = 'reviewed-files-changed'
        state, basis = 'changed-since-review','current-approved-scope'
        next_action = 'compare-and-resubmit'
    elif note is not None and action == 'submit' and code == 'outside-scope-change':
        state, basis = 'outside-scope-change','at-failed-submission'
        next_action = 'attribute-changes'
    else:
        state = 'changes-observed' if note is not None and note.get('changes') is not None else 'check-required'
        basis = 'at-failed-submission' if state == 'changes-observed' else 'unknown'
        next_action = 'check-work-status'
    current_review = None
    if revision is not None:
        current_review = command(work,'ordinary','review' if head.payload['phase']=='review' else 'history')
    result = dict(kind='ordinary',work=work,stage='accept' if action=='accept' else action,
                  title=head.payload['title'] if head is not None else None,
                  file_status=state,comparison_basis=basis,
                  new_review='unknown' if head is None else 'none',
                  review_revision=revision,review_command=current_review,
                  command=command(work,'ordinary','view'),next_action=next_action)
    if changed is not None:
        result['changes'] = changed
    if note is not None:
        for key in ('outside_scope','changes','boundary_issue','approved_path'):
            if key in note and key not in result:
                result[key] = note[key]
    if code:
        result['first_failure'] = code
    return result


def view_status(authority, service, value):
    ref, head = service._head(value['work'],same_workspace=False)
    if value['state'] != head.payload['phase'] or value['title'] != head.payload['title']:
        return None
    if head.payload['workspace'] != service.workspace.workspace:
        return None
    note = read_note(authority,ref)
    changed = value.get('review_changes') if value['state']=='review' else None
    return ordinary_status(value['work'],head,revision=value.get('revision'),note=note,
                           changed=changed,action='accept' if changed is not None else 'submit')


def error_status(authority, service, work, action, code, diagnostic):
    ref, head = service._head(work)
    result = link(head,'result')
    revision = service._object(result).payload['revision'] if result is not None else None
    observed = service.interruption_observation
    if observed is not None and observed[0] != ref:
        # Publication or another command moved the head. Read it separately.
        return ordinary_status(work,action=action,code=code)
    details = dict(action=action,error=code)
    changed = None
    if observed is not None:
        from .rework import bounded, changes

        _, before, after, scope = observed
        difference = bounded(changes(before,after,scope))
        if code == 'reviewed-files-changed':
            changed = difference
        else:
            details['changes'] = difference
    from .rework import boundary_guidance
    issue = diagnostic.get('boundary_issue') if isinstance(diagnostic, dict) else None
    if code == 'outside-scope-change' and boundary_guidance(issue):
        details['boundary_issue'] = issue
        items = diagnostic.get('items')
        if (observed is not None and isinstance(items,list) and len(items)==1
                and isinstance(items[0],dict) and isinstance(items[0].get('path'),str)
                and items[0]['path'] in observed[3]):
            details['approved_path'] = items[0]['path']
    elif (code == 'outside-scope-change' and isinstance(diagnostic, dict)
            and isinstance(diagnostic.get('items'), list) and diagnostic['items']
            and type(diagnostic.get('omitted')) is int and diagnostic['omitted'] >= 0
            and type(diagnostic.get('total')) is int
            and diagnostic['total'] == len(diagnostic['items']) + diagnostic['omitted']
            and all(isinstance(item, dict) and isinstance(item.get('path'), str)
                    and isinstance(item.get('change'), str) for item in diagnostic['items'])):
        details['outside_scope'] = {key:diagnostic[key] for key in ('items','total','omitted')}
    phase = head.payload['phase']
    if (action,phase) in (('start','approved'),('submit','active'),('accept','review')):
        remember(authority,ref,details)
    # "Files changed after review" remains live and takes precedence over past notes.
    return ordinary_status(work,head,revision=revision,note=details if issue else read_note(authority,ref) or details,
                           changed=changed,action=action,code=code)
