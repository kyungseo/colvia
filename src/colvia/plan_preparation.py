"""Preparation of a canonical ordinary plan. Unpublished rows are never observations."""
from dataclasses import asdict
import hashlib
import sys

from .codec import canonical_bytes, require
from .connection import workspace_key
from .maps import map_get, map_update
from .records import head_summary, link
from .storage import sqlite


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def plan_payload(work, workspace, title, goal, scope, checks, excludes):
    return dict(work=work, workspace=workspace, title=title, goal=goal, scope=scope,
                checks=list(checks), excludes=list(excludes))


def owner_pid(owner):
    parts = owner.split('.')
    require(len(parts) == 4 and parts[0] == 'plan1' and
            all(len(d) == 64 and all(c in '0123456789abcdef' for c in d) for d in parts[1:3]) and
            parts[3].isascii() and parts[3].isdigit() and 1 < int(parts[3]) < 2**32, 'plan-request-conflict')
    return int(parts[3])


def process_present(pid):
    # A reused PID is conservatively busy. Never signal or adopt its process.
    if sys.platform == 'win32':
        from .platforms.windows_process_identity import process_birth
    else:
        from .platforms.darwin_execution import process_birth
    return bool(process_birth(pid))


def baseline_id(store, observed, registration, tree, prior):
    top = observed.topology
    topology = [asdict(top.root), top.kind, asdict(top.gitdir) if top.gitdir else None,
                asdict(top.common) if top.common else None]
    return digest([store.project, store.instance, store.generation, registration.as_dict(),
                   prior.as_dict() if prior else None, tree.root.as_dict(), observed.policy.digest, topology,
                   sorted(observed.structural.containers), sorted(observed.structural.nested),
                   [[path, list(state)] for path, state in observed.opaque]])


def replay(service, operation, payload, replace_receipt):
    store = service.store
    result = store.operation_result(operation)
    if result is None:
        return None
    store.verify_recorded_plan_owner(operation, digest([payload,replace_receipt]))
    require(not store.needs_rebind(), 'instance-rebind-required')
    registration, _, _ = service.workspace.verify()
    key = 'work:' + payload['work']
    with store._read_snapshot() as view:
        before, after = (store._decode_root(ref,view.load) for ref in result)
        prior = map_get(before.heads,key,view.load)
        ref = map_get(after.heads,key,view.load)
        require(ref is not None and ref != prior and ref.kind == 'work.head', 'plan-request-conflict')
        require(map_update(before.heads, {key:ref}, view.load).root == after.heads, 'plan-request-conflict')
        head, plan, _, _ = head_summary(ref,view.load)
        require(head.payload['phase'] == 'planned' and link(head,'previous') == prior and
                all(plan.payload.get(k) == v for k,v in payload.items()), 'plan-request-conflict')
        expected_receipt = service._receipt('approve',payload['work'],prior) if prior is not None else None
        if prior is not None:
            require(replace_receipt == expected_receipt, 'stale-plan-receipt')
        if view.head(key) == ref:
            snapshot = service._object(link(plan,'baseline'), view.load)
            require(view.head(workspace_key(payload['workspace'])) == registration == link(snapshot,'workspace'),
                    'workspace-location-changed')
            return service._plan_review_result(ref, plan, snapshot.payload['nested'])
    return dict(work=payload['work'], operation=operation, recorded=True, state='superseded',
                message='계획이 기록된 뒤 Work가 변경되었습니다. 현재 Work 상태를 확인하세요.')


def publication_objects(store, operation, owner, objects, head):
    if len(head[1]) + sum(len(raw) for _, raw in objects) <= sqlite.PUBLICATION_METADATA_BYTES:
        return objects
    tree = []
    direct = []
    for pair in objects:
        (tree if pair[0].kind in sqlite.PLAN_METADATA_KINDS else direct).append(pair)
    require(len(head[1]) + sum(len(raw) for _, raw in direct) <= sqlite.PUBLICATION_METADATA_BYTES,
            'publication-metadata-limit')
    store.stage_plan_tree(operation, owner, tree)
    return direct
