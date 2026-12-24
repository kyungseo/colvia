"""Concrete workspace port; domain Work services receive this as an interface."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
from .binding import resolve,require_registered,same_plain_location,revalidates,creation_identity_changed
from .bodies import submission_size
from .codec import require
from .connection import Connections
from .maps import build_map
from .observe import observe,require_topology
from .platforms.posix import ObservationBudget
from .platforms.observation_port import location,selected,capture
from .storage.sqlite import SnapshotBudget


class LocalWorkspace:
    def __init__(self,store,root:Path,workspace:str,*,locator_reader,git=None,budget=None):
        self.store=store;self.root=Path(root);self.workspace=workspace
        self.locator_reader=locator_reader;self.git=git
        self.budget=budget or ObservationBudget(100000,2*1024*1024*1024)
        self.plan_budget=budget or ObservationBudget(125000,self.budget.read_bytes)
        self.connections=Connections(store)

    def topology(self):
        from .connection_boundary import workspace_topology
        return workspace_topology(self.root, self.git)

    def verify(self):
        verified,_ = self._verify()
        return verified

    def _verify(self):
        # A publication validator must record every consulted head in its CAS view.
        can_snapshot = getattr(self.store, '_can_read_snapshot', None)
        if type(self.connections) is Connections and can_snapshot is not None and can_snapshot():
            try:
                verified = self._verify_connection(snapshot=True)
            except SnapshotBudget:
                pass
            else:
                if verified is not None:
                    return verified
        return self._verify_connection(snapshot=False)

    def _verify_connection(self, *, snapshot):
        from .connection_identity import PROJECT_IDENTITY
        store = self.store

        def read_records():
            return store._read_snapshot(bounded=True) if snapshot else nullcontext(store)

        resolved_identities = {}
        with read_records() as records:
            store.pin_workspace_location(PROJECT_IDENTITY, records.head(PROJECT_IDENTITY))
            position = records.root().ref if snapshot else None
            connections = Connections(records) if snapshot else self.connections
            reference, registration, bound = connections.workspace(self.workspace, _resolved=resolved_identities)

        # Live topology and locator observation must not hold the record view.
        topology=self.topology()
        current=topology.common if topology.kind=='git' else topology.root
        locator=self.locator_reader()
        if locator==bound.locator and topology.kind==bound.kind and revalidates(bound.location,current):
            from .connection_boundary import ConnectionBoundaryError
            raise ConnectionBoundaryError('connection-identity-review-required',topology.root.path)
        if locator==bound.locator and topology.kind==bound.kind and any(
                creation_identity_changed(old,new) for old,new in (
                    (bound.location,current),(registration.root,topology.root),(registration.gitdir,topology.gitdir))):
            from .connection_boundary import ConnectionBoundaryError
            raise ConnectionBoundaryError('connection-creation-identity-changed',topology.root.path)
        with read_records() as records:
            if snapshot and records.root().ref != position:
                return None
            connections = Connections(records) if snapshot else self.connections
            registrations=connections.registrations(topology,_resolved=resolved_identities)
        if snapshot and store.root().ref != position:
            return None
        resolved=resolve(locator,bound,topology,registrations)
        require(require_registered(resolved)==self.workspace,'wrong-workspace')
        require(same_plain_location(topology.root,registration.root) if topology.kind=='plain' else
                topology.root==registration.root,'workspace-location-changed')
        return (reference,topology,registrations),locator

    def observe(self,*,reuse_middle=False,plan_budget=False,**options):
        stamp = None
        if reuse_middle and type(self) is LocalWorkspace:
            inputs = self.store,self.root,self.workspace,self.git,self.locator_reader
            stamp = self.store.workspace_verification_stamp()
            (reference,topology,registrations),locator = self._verify()
        else:
            reference,topology,registrations = self.verify()
        budget = self.plan_budget if plan_budget else self.budget
        plan_inventory = options.get('plan_inventory')
        if plan_inventory is None:
            result=observe(self.root,budget,git=self.git,registrations=registrations,**options)
        else:
            from .platforms.windows_directory import DirectoryObservationUnavailable, report_full_fallback
            try:
                if reference != plan_inventory.workspace:
                    raise DirectoryObservationUnavailable("workspace-reference")
                result=observe(self.root,budget,git=self.git,registrations=registrations,**options)
            except DirectoryObservationUnavailable as exc:
                report_full_fallback(exc.reason)
                options.pop('plan_inventory')
                result=observe(self.root,budget,git=self.git,registrations=registrations,**options)
        require_topology(topology,result.topology,'workspace-observation-changed',options.get('verify_touches'))
        if stamp is None:
            self.verify()
        else:
            from .connection_boundary import workspace_topology
            # Observation has already checked the live native topology again.
            # Recheck outer workspace-marker rules and the actual locator, then
            # compare authority, connection and concurrent/local write stamps.
            workspace_topology(self.root,self.git,observed=result.topology)
            if ((self.store,self.root,self.workspace,self.git,self.locator_reader)!=inputs
                    or self.locator_reader()!=locator or self.store.workspace_verification_stamp()!=stamp):
                self.verify()
        return reference,result

    def capture(self,paths,observed,import_id,*,verify_touches=False):
        self.verify()
        entries={e['path']:e for e in observed.snapshot.entries}
        from .outside_review import ordinary_path
        objects=[];bodies={};sizes=[]
        for path in sorted(paths):
            if path not in entries:continue
            entry=entries[path];require(entry['kind']=='regular','opaque-edit-not-supported')
            sizes.append(entry['size']);submission_size(sizes)
            ref,raw=capture(Path(observed.topology.root.path),path,entry,self.store,import_id,
                            verify_touches=verify_touches and ordinary_path(path))
            bodies[path]=ref;objects.append((ref,raw))
        mapping=build_map(bodies.items());objects.extend(mapping.objects)
        if verify_touches and sys.platform == 'darwin':
            with self.selected_reader(verify_touches=True) as read:
                captured=read(paths,self.budget.read_bytes)
        else:
            captured=self.selected(paths)
        require(captured==tuple(e for e in observed.snapshot.entries if e['path'] in paths),'body-observation-changed')
        return mapping.root,objects,sum(sizes)

    @contextmanager
    def selected_reader(self, *, verify_path=False,verify_touches=False,move_pages=(),selected_ids=None):
        _, topology, _ = self.verify()
        root = Path(topology.root.path)
        windows_git = sys.platform == 'win32' and self.git and topology.kind == 'git'
        index = self.git.index(root) if windows_git else {}
        modes = {p: e.mode for p, e in index.items() if e.mode in ('100644', '100755')}

        def read(paths, byte_limit):
            stamps = {}
            entries = selected(root, paths, byte_limit=byte_limit, modes=modes, verify_path=verify_path,
                               **({'stamps':stamps} if move_pages or selected_ids is not None else {}),
                               **({'verify_touches':True} if verify_touches else {}))
            if move_pages or selected_ids is not None:
                from .outside_observation import check_selected
                if sys.platform == 'win32':
                    require(all(s.volume == topology.root.volume for s in stamps.values()),
                            'file-observation-changed')
                tokens = check_selected(move_pages, topology.root.volume, stamps, entries, paths)
                if selected_ids is not None:
                    selected_ids.update(tokens)
            if index:
                from .platforms.posix import Snapshot
                from .adapters.opaque_git import placeholders
                entries = placeholders(self.git, root, index, Snapshot(topology.root, entries, (), 0)).entries
            return entries

        yield read
        require(location(root) == topology.root, 'workspace-location-changed')
        if verify_path and windows_git:
            require(self.git.index(root) == index, 'git-observation-changed')
        self.verify()

    def selected(self, paths):
        with self.selected_reader() as read:
            return read(paths, self.budget.read_bytes)
