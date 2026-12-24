"""Application observation port for plain/Git workspaces.

Observations do not connect projects, register workspaces, advance a Work baseline
or write Git. Callers supply the authority's verified workspace registrations.
"""
from dataclasses import dataclass,replace
from pathlib import Path
import stat

from .adapters.git import discover
from .adapters.opaque_git import inspect_gitlink,placeholders
from .binding import Topology,WorkspaceRegistration
from .codec import RecordError,require
from .observation import Policy,policy_transition
from .platforms.posix import ObservationBudget,Snapshot,same_file_except_touch
from .platforms.observation_port import directory_location, snapshot
from .platforms.structural import StructuralProof,prove
from .tree import logical_path


@dataclass(frozen=True)
class Observation:
    topology:object
    snapshot:Snapshot
    policy:Policy
    structural:StructuralProof
    opaque:tuple = ()


class ExternalAddition(RecordError):
    """Signal one discarded read, never a substitute for a complete new observation."""
    def __init__(self, code, topology):
        super().__init__(code)
        self.topology = topology


def require_topology(before, after, code, independent):
    if before == after:
        return
    if (independent and before.kind == after.kind == 'git' and before.root == after.root
            and before.gitdir == after.gitdir and before.common == after.common
            and len(after.members) == len(before.members) + 1
            and set(before.members) < set(after.members)):
        added, = set(after.members) - set(before.members)
        # Both membership lists already passed native location and backlink
        # checks. Be conservative on aliases, casing and nested boundaries.
        import unicodedata
        def canonical(loc):
            path = Path(loc.path)
            try:
                resolved = path.resolve(strict=True)
            except (OSError,RuntimeError) as exc:
                raise RecordError(code) from exc
            if resolved != path:
                raise RecordError(code)
            return Path(unicodedata.normalize('NFC', str(path)).casefold())
        root, other = canonical(before.root), canonical(added.root)
        if not (other.is_relative_to(root) or root.is_relative_to(other)):
            raise ExternalAddition(code, after)
    raise RecordError(code)


def _same_inventory(before, after, admitted, *, rehash=None):
    if len(before) != len(after):
        return False
    for a, b in zip(before, after):
        if a == b:
            continue
        if not stat.S_ISREG(a.mode):
            return False
        path = logical_path(a.native_path)
        if path in admitted:
            from .outside_review import ordinary_path
            if (rehash is None or not ordinary_path(path) or not same_file_except_touch(a, b)):
                return False
            rehash.add(path)
            continue
        # Ignore saves in ignored files only. Preserve identity, type, permissions,
        # Windows attributes, name, exact membership and order.
        if replace(a, size=b.size, mtime_ns=b.mtime_ns, ctime_ns=b.ctime_ns) != b:
            return False
    return True


def observe(root:Path,budget:ObservationBudget,*,git=None,registrations:tuple[WorkspaceRegistration,...]=(),
            protected=frozenset(),previous_containers=frozenset(),previous_policy=None,
            approved_policy_paths=frozenset(),plain_repository=None,cancelled=lambda:False,
            remember_inventory=False,plan_inventory=None,verify_touches=False,independent_scope=None):
    if plain_repository is None:
        topology,info_path=discover(root,git,with_exclude=True)
    else:
        topology=discover(root,git)
        info_path=None
    actual_root=Path(topology.root.path)
    import sys
    stable_read = {'verify_touches':True} if verify_touches and sys.platform=='darwin' else {}
    native_options = dict(stable_read)
    boundary = None
    if independent_scope is not None:
        from .outside_observation import ReadBoundary
        boundary = ReadBoundary(independent_scope)
        native_options['boundary_policy'] = boundary
    if remember_inventory or verify_touches:
        native_options['remember_inventory'] = True
    if plan_inventory is not None:
        from .platforms.windows_directory import DirectoryObservationUnavailable
        from .platforms.windows_plan_inventory import topology_key
        if topology_key(topology) != plan_inventory.topology or plain_repository is not None:
            raise DirectoryObservationUnavailable('topology-or-mode')
        native_options['plan_inventory'] = plan_inventory
    opaque={};opaque_state={};opaque_bytes=0
    if topology.kind=='plain' or plain_repository is not None:
        proof=StructuralProof({},frozenset(),frozenset())
        native = topology
        if plain_repository is not None:
            require(native == plain_repository, 'project-topology-changed')
            admin, live_identity = directory_location(actual_root / '.git')
            require(admin == native.gitdir, 'structural-boundary-changed')
            proof = StructuralProof({'.git': live_identity}, frozenset(), frozenset())
            topology = Topology('plain', native.root)
        policy=Policy((),(),'plain-observation-v1')
        if plan_inventory is not None and policy.digest != plan_inventory.policy_digest:
            raise DirectoryObservationUnavailable('policy-changed')
        result=snapshot(actual_root,budget,boundaries=proof.boundaries,protected=protected,cancelled=cancelled,
                        reject_nested_git=True,reject_nested_colvia=True,**native_options)
        require(discover(root,git)==native,'project-topology-changed')
    else:
        ordinary = bool(independent_scope)
        proof=prove(topology,registrations,previous_containers=previous_containers,protected=protected,ordinary=ordinary)
        if plan_inventory is not None and proof.boundaries != plan_inventory.boundaries:
            raise DirectoryObservationUnavailable('boundary-changed')
        index=git.index(actual_root)
        repositories = None
        if ordinary:
            from .outside_observation import NestedRepositories
            repositories = NestedRepositories(independent_scope,protected,index,topology,registrations)
            native_options['repositories'] = repositories
        if boundary is not None:
            from .work_impact import key as work_key
            for path,indexed in index.items():
                if indexed.mode not in ('100644','100755'):
                    boundary.strict.add(work_key(path))
        for indexed in index.values():
            if indexed.mode=='160000':
                opaque[indexed.native_path],opaque_state[indexed.path],used=inspect_gitlink(
                    git,actual_root,indexed,ObservationBudget(budget.entries,budget.read_bytes-opaque_bytes))
                opaque_bytes+=used
        inventory=snapshot(actual_root,ObservationBudget(budget.entries,0),admit=lambda _:False,
            boundaries=proof.boundaries,cancelled=cancelled,reject_nested_git=True,reject_nested_colvia=True,
            opaque_entries=opaque,**native_options)
        if repositories is not None:
            repositories.finish_pass()
        if boundary is not None:
            # Only the content pass determines presence. Never carry a
            # provisional absence across the two directory enumerations.
            boundary.departed.clear()
            boundary.changing.clear()
            boundary.linked.clear()
        native=[s.native_path for s in inventory.inventory if not stat.S_ISDIR(s.mode)]
        policy=git.policy(topology,inventory.inventory,info_path=info_path)
        if plan_inventory is not None and policy.digest != plan_inventory.policy_digest:
            raise DirectoryObservationUnavailable('policy-changed')
        ignored=git.ignored(actual_root,native)
        admitted={logical_path(p) for p in native}-ignored|set(index)|set(protected)
        modes = {p:e.mode for p,e in index.items() if e.mode in ('100644','100755')}
        result=snapshot(actual_root,ObservationBudget(budget.entries,budget.read_bytes-opaque_bytes),admit=lambda p:p in admitted,protected=protected,
                        boundaries=proof.boundaries,cancelled=cancelled,reject_nested_git=True,reject_nested_colvia=True,opaque_entries=opaque,
                        modes=modes,**native_options)
        if repositories is not None:
            repositories.finish_pass()
        rehash = set() if verify_touches else None
        if boundary is None:
            require(_same_inventory(inventory.inventory, result.inventory, admitted, rehash=rehash),
                    'observation-inventory-changed')
        else:
            measured = {e['path'] for e in result.entries}
            for a,b in boundary.compare(inventory.inventory,result.inventory,measured):
                require(a and b and _same_inventory((a,), (b,), admitted, rehash=rehash),
                        'observation-inventory-changed')
            if boundary.changing:
                excluded = git.ignored(actual_root,sorted(boundary.changing)) - admitted
                boundary.changing.difference_update(excluded)
                boundary.departed.difference_update(excluded)
            boundary.linked.intersection_update(admitted)
        if rehash:
            # One native pass for all touched paths. No cached handles or directory hints.
            remaining = budget.read_bytes - opaque_bytes - result.bytes_read
            again = snapshot(actual_root, ObservationBudget(budget.entries, remaining),
                             admit=rehash.__contains__, protected=rehash,
                             boundaries=proof.boundaries, cancelled=cancelled,
                             reject_nested_git=True, reject_nested_colvia=True, opaque_entries=opaque,
                             remember_inventory=True,
                             modes=modes,repositories=repositories,**stable_read)
            if repositories is not None:
                repositories.finish_pass()
            expected = tuple(e for e in result.entries if e['path'] in rehash)
            checked = set()
            require(again.root == result.root and len(expected) == len(rehash)
                    and tuple(e for e in again.entries if e['path'] in rehash) == expected
                    and _same_inventory(result.inventory, again.inventory, admitted, rehash=checked)
                    and checked <= rehash, 'workspace-observation-changed')
            result = replace(result, bytes_read=result.bytes_read + again.bytes_read)
        result=placeholders(git,actual_root,index,result)
        for indexed in index.values():
            if indexed.mode=='160000':
                proof_now,state_now,used=inspect_gitlink(git,actual_root,indexed,
                    ObservationBudget(budget.entries,budget.read_bytes-opaque_bytes-result.bytes_read))
                opaque_bytes+=used
                require(proof_now==opaque[indexed.native_path] and state_now==opaque_state[indexed.path],'gitlink-observation-changed')
        result=replace(result,bytes_read=result.bytes_read+opaque_bytes)
        require(git.policy(topology,result.inventory)==policy,'observation-policy-changed')
        require(git.index(actual_root)==index,'git-observation-changed')
        require_topology(topology,git.topology(actual_root),'git-observation-changed',verify_touches)
        again=prove(topology,registrations,previous_containers=previous_containers,protected=protected,ordinary=ordinary)
        require(again==proof,'structural-observation-changed')
    if previous_policy is not None:
        policy_transition(previous_policy,policy,verified_structural=proof.containers|proof.nested,
                          protected=frozenset(protected),approved_policy_paths=approved_policy_paths)
    if boundary is not None and (boundary.changing or boundary.linked):
        result = boundary.finish(result)
    if topology.kind=='git' and repositories is not None and repositories.previous:
        proof = replace(proof, nested=proof.nested.union(repositories.previous),
                        boundaries={**proof.boundaries,**{p:v[0] for p,v in repositories.previous.items()}})
    return Observation(topology,result,policy,proof,tuple(sorted(opaque_state.items())))
