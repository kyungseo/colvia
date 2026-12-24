"""Bind group checks to their actual data without extending any write grant."""
from dataclasses import replace
from uuid import uuid4

from . import group_records as gr
from .codec import RecordError, require
from .configuration_evidence import capture, family
from .git_registration import registered_origin
from .maps import build_map
from .outside_review import (check_basis, check_live_exclusions,
                             _control, _outside_role)
from .records import decode_policy, link, record
from .tree import build_tree, read_tree
from .worker_state import path_namespace


def check_destination(workspace, proof, scope):
    from .work_impact import git_basis as scoped
    # Domain-separated evidence is only valid for this exact union. A
    # pre-upgrade record must still match the complete legacy ref and index.
    if proof['git_basis'] == scoped(workspace,scope,policy='group.destination:1'):
        require(registered_origin(workspace.git) == proof['git_origin'],
                'managed-git-source-unverified')
    else:
        check_basis(workspace,proof)


def destination(workspace, observed, baseline, version, scope):
    from .work_impact import git_basis as scoped
    return record('group.destination', dict(
        git_basis=scoped(workspace,scope,policy='group.destination:1'), git_origin=registered_origin(workspace.git),
        settings=capture(workspace.root, observed.snapshot.entries, frozenset())),
        {'baseline': ('integrity', baseline)}, version=version)


def index(entries):
    return {e['path']: e for e in entries}


def difference(original, current):
    return {p for p in original.keys() | current.keys() if original.get(p) != current.get(p)}


def outside(original, current, scope, plan):
    """Immutable input rules. Live admission also checks policy and settings bodies."""
    changed = difference(original, current)
    require(not changed.intersection(scope), 'group-destination-baseline-changed')
    if changed:
        require(link(plan, 'baseline').kind == 'group.destination', 'group-destination-baseline-changed')
        path_namespace([*original, *current, *scope])
    for path in changed:
        require(all(path not in table or (table[path]['kind'], table[path]['mode']) == ('regular','100644')
                    for table in (original,current)), 'group-refresh-unsafe')
        if plan.ref.version in gr.WINDOWS_GROUP_ARCHITECTURES:
            gr.windows_path(path)
    return changed


def admission(service, plan, original, current, scope):
    changed = outside(original, current, scope, plan)
    if not changed:
        return
    settings = service._object(link(plan, 'baseline')).payload['settings']
    # Exclusion from an ordinary submission does not grant permission to
    # put arbitrary new scripts, instructions or credentials in a check copy.
    # Protect explicit interpreter inputs even if they have a document suffix.
    import posixpath
    arguments={posixpath.normpath(posixpath.join(check['cwd'],arg))
               for check in plan.payload['checks'] for arg in check.get('argv',())}
    for path in changed:
        require(path not in arguments and str(service.destination.root/path) not in arguments,
                'group-refresh-unsafe')
        if not family(path):
            role = _outside_role(path)
            require(not _control(path) and (role == 'metadata' or
                    (role == 'ordinary' and path.casefold().endswith(
                        ('.md','.txt','.rst','.csv','.tsv','.pdf','.docx','.xlsx','.pptx',
                         '.png','.jpg','.jpeg','.webp','.gif')))), 'group-refresh-unsafe')
    try:
        check_live_exclusions(service.destination.root, original.values(), current.values(),
                              [{'path': p} for p in changed], settings)
    except RecordError as error:
        if error.code != 'outside-scope-change':
            raise
        raise RecordError('group-refresh-unsafe') from None


def observe(service, plan, baseline, scope, *, installed=()):
    """Reconstruct pre-apply inputs. Only manifest transitions may be in flight."""
    original = index(read_tree(link(baseline, 'tree'), service.store.load))
    pinned = link(plan, 'baseline').kind == 'group.destination'
    if pinned:
        proof = service._object(link(plan, 'baseline')).payload
        check_destination(service.destination,proof,scope)
    current = service._observe(plan, baseline)
    if pinned:
        policy = decode_policy(link(baseline, 'policy'), service.store.load)
        require(replace(current.policy, tool=policy.tool) == policy, 'group-refresh-unsafe')
    present = index(current.snapshot.entries)
    for path in installed:
        if path in original:
            present[path] = original[path]
        else:
            present.pop(path, None)
    admission(service, plan, original, present, scope)
    return sorted(present.values(), key=lambda e: e['path'].encode())


def inputs(service, parts, *, pending=False):
    scope = {p for _, wp, _ in parts[-1] for p in wp.payload['scope']}
    installed = [item['path'] for item in parts[6]] if pending else ()
    return observe(service, parts[2], parts[3], scope, installed=installed)


def rebound(service, parts, before):
    """Use the same exact submission heads, decisions and body references."""
    candidate = parts[0]
    if before == parts[4]:
        return parts, []
    after = index(before)
    for item in parts[6]:
        if item['post'] is None:
            after.pop(item['path'])
        else:
            after[item['path']] = item['post']
    tree = build_tree(after.values())
    edges = {name: ('integrity' if name in ('tree','after') else 'decision',
                    tree.root if name == 'tree' else link(candidate, name))
             for name in candidate.payload['links']}
    pair = record('group.candidate', {'group': candidate.payload['group']}, edges, version=candidate.ref.version)
    objects = [*tree.objects, pair]
    overlay = dict(objects)
    def load(ref):
        return overlay[ref] if ref in overlay else service.store.load(ref)
    checked = gr.candidate_parts(pair[0], load)
    require(checked[4] == before and checked[6] == parts[6], 'group-effect-union-mismatch')
    return checked, objects


def checked_review(service, parts, operation, port):
    from .group_checks import run_checks
    evidence, objects = run_checks(service, parts[0], parts, operation, locked_port=port)
    mapping = build_map(evidence)
    review = record('group.review', {}, dict(candidate=('decision', parts[0].ref),
                    evidence=('decision', mapping.root)), version=parts[0].ref.version)
    return review, [*objects, *mapping.objects, review]


def refresh_pending(service, port, effect, auth, review, parts, before, event):
    from .group_effects import _next, _publish
    operation = 'recheck-' + uuid4().hex
    updated, extra = rebound(service, parts, before)
    with service.store.import_attempt(operation, 'group-check-evidence'):
        result, objects = checked_review(service, updated, operation, port)
        wrapped = record('group.recheck', {}, dict(
            authorization=('decision',auth.ref), review=('decision',result[0]),
            manifest=('integrity',gr.manifest_ref(effect,service.store.load)),
            previous=('provenance',effect.ref)), version=effect.ref.version)
        pair, mapping = _next(effect, 'pending', parts[2].payload['works'], manifest=wrapped[0])
        _publish(service, operation, port, effect, auth, review, updated, pair,
                 objects=[*extra,*objects,wrapped,*mapping], import_id=operation)
    event('recheck-published')
    return service._object(pair[0]), updated
