"""Managed CLI/desktop composition. No PATH fallback, setup or permission changes.

The native launcher chooses an immutable slot. The selected Python revalidates
that exact choice before opening authority, and every transaction retains the
runtime lease. A source fixture is not installed-entry qualification.
"""
from contextlib import ExitStack
from pathlib import Path
import argparse,platform,sqlite3,sys,uuid,hashlib,os,threading
from .codec import decode_canonical,require,RecordError
from .management import ManagerHome
from .guide_topics import GUIDE_FILES
from .storage.authority import Authority
from .updates.lease import RuntimeLease,open_managed_store
from .adapters.git import Git,discover
from .binding import WorkspaceRegistration,resolve,require_registered,revalidates,creation_identity_changed
from .connection import Connections
from .workspace import LocalWorkspace


def process_runtime():return str(Path(sys.executable).absolute()),platform.python_version(),sqlite3.sqlite_version

def current_platform():
    require(not (sys.platform=='win32' and any(os.environ.get(k) for k in ('WSL_INTEROP','WSL_DISTRO_NAME'))),
            'wsl-native-interop-unqualified')
    machine=platform.machine().lower()
    if sys.platform=='darwin' and machine in ('arm64','aarch64'):return 'macos','arm64'
    if sys.platform=='win32' and machine in ('arm64','aarch64','amd64','x86_64'):return 'windows','arm64' if machine in ('arm64','aarch64') else 'x64'
    raise RecordError('runtime-platform-unavailable')

class ManagedAuthority(Authority):
    def __init__(self,root,*,project,slots,pointer,files,_entry=None):
        super().__init__(root,project=project,files=files);self.slots=slots;self.runtime_pointer=pointer
        self._entry=_entry
    def store(self,*,readonly=False):
        return open_managed_store(self,self.slots,readonly=readonly,expected_pointer=self.runtime_pointer,_entry=self._entry)

def authority_for_locator(entry, locator):
    authority = ManagedAuthority(entry.home.root / 'authorities' / locator.project, project=locator.project,
                                 slots=entry.home.slots,pointer=entry.pointer,files=entry.home.files,
                                 _entry=entry if isinstance(entry,ManagedEntry) else None)
    require(authority.pointer_value()['instance'] == locator.instance, 'stale-or-foreign-binding')
    return authority


def read_git_registration(home):
    try:
        raw = home.files.read(home.root / 'tools.json', 32 * 1024)
    except FileNotFoundError:
        return None, None
    tools = decode_canonical(raw)
    require(type(tools) is dict and set(tools) == {'version', 'git'} and
            type(tools['version']) is int and tools['version'] == 1, 'managed-tools-invalid')
    tool = tools['git']
    if tool is not None:
        require(type(tool) is dict and set(tool) == {'path', 'sha256', 'version'} and
                all(type(value) is str for value in tool.values()) and
                len(tool['sha256']) == 64 and all(c in '0123456789abcdef' for c in tool['sha256']) and
                tool['version'].startswith('git version '), 'managed-git-invalid')
    return raw, tool


def configured_git(home):
    _, tool = read_git_registration(home)
    if tool is None:
        return None
    git = Git(tool['path'], expected_sha256=tool['sha256'])
    require(git.version == tool['version'], 'managed-git-changed')
    return git


class ManagedEntry:
    def __init__(self,root,*,pointer,files=None,_resources=None):
        os_name,architecture=current_platform()
        self.home=ManagerHome(root,os_name=os_name,architecture=architecture,files=files);self.pointer=pointer
        self._inventory = None
        retain = None
        if _resources is not None and os_name == 'windows':
            from .storage.windows import WindowsFiles
            if type(self.home.files) is WindowsFiles:
                def retain(handles, verify):
                    self._inventory = handles, verify
                    _resources.callback(self._close_inventory)

        self.lease=RuntimeLease(self.home.slots,expected_pointer=pointer,_retain_inventory=retain);slot=self.lease.verified
        manifest=decode_canonical(self.home.files.read(self.home.slots.root/'slots'/slot.slot/'manifest.json',4*1024*1024))
        runtime = process_runtime()
        require(runtime==(slot.python,manifest['python_version'],manifest['sqlite_version']),'dedicated-runtime-mismatch')
        self.lease.check()
        if self._inventory is not None:
            files = self.home.files
            runtime_root = self.home.slots.root
            roots = (self.home.root, runtime_root, runtime_root/'slots'/slot.slot)
            identities = tuple(files.directory_identity(path) for path in roots)
            self._inventory_binding = ((os.getpid(), threading.get_ident()), files, roots, identities,
                                       runtime, files.identity(Path(runtime[0])), slot)

    def _close_inventory(self):
        inventory = getattr(self, '_inventory', None)
        if inventory is not None:
            self._inventory = None
            inventory[0].close()

    def _take_verified_lease(self, slots, pointer):
        # Only the immediate authority open in this entry can consume the
        # proof. The Windows file handles deny writes and deletes meanwhile.
        inventory = getattr(self, '_inventory', None)
        if inventory is None:
            return None
        _, verify = inventory
        lease = self.lease
        process, files, roots, identities, runtime, executable_identity, slot = self._inventory_binding
        if (os.getpid(), threading.get_ident()) != process:
            return None
        try:
            if (slots is not lease.slots or slots.files is not files or self.home.root != roots[0]
                    or slots.root != roots[1] or lease.verified != slot):
                return None
            if files.exists(slots.root.parent/'uninstall.json'):
                return None
            raw, selection = slots.selection()
            if raw != lease.expected or selection['selected'] != pointer:
                return None
            require(process_runtime() == runtime, 'dedicated-runtime-mismatch')
            require(tuple(files.directory_identity(path) for path in roots) == identities and
                    files.identity(Path(runtime[0])) == executable_identity, 'slot-file-changed')
            verify()
            lease.check()
            return lease
        finally:
            self._close_inventory()
    def optional_features(self):
        from .execution.managed_factory import qualified_release
        with self.lease.hold():
            try:qualified_release(self)
            except RecordError as error:
                if error.code in ('execution-platform-unqualified','execution-qualified-runtime-required'):return frozenset()
                raise
            require(self.document_execution_readiness().get('assets_verified') is True,'execution-assets-unavailable')
            # Availability is not project opt-in or authorization for a run.
            return frozenset({'official-execution'})
    def require_document_execution(self):
        from .execution.managed_factory import qualified_release
        with self.lease.hold():return qualified_release(self)
    def document_execution(self,args,store,workspace,authority):
        from .execution.managed_factory import create_driver
        from .codec import decode_canonical
        with self.lease.hold():
            driver=create_driver(self,store,workspace,authority)
            if args.action=='prepare':
                value=decode_canonical(self.home.files.read(Path(args.request),1024*1024))
                require(type(value) is dict and set(value)=={'contract','request'},'execution-request-shape')
                return driver.prepare(operation=args.operation,run=args.run,contract=value['contract'],request=value['request'])
            require(args.action=='start','execution-action-unavailable')
            return driver.start(operation=args.operation,run=args.run,receipt=args.receipt,statement=args.statement)
    def run_document_delivery(self,args,store,workspace,authority):
        from .execution.managed_factory import create_driver
        with self.lease.hold():
            return create_driver(self,store,workspace,authority).delivery(operation=args.operation,delivery=args.delivery)
    def finish_document_delivery(self,args,store,workspace,authority):
        from .execution.driver import DocumentExecution
        from .execution.journal import ExecutionJournal
        from .work import WorkService
        from .platforms.effects_port import effects
        with self.lease.hold():
            driver=DocumentExecution(ExecutionJournal(WorkService(store,workspace)),lease=self.lease,
                effects=effects(workspace.root,authority.root),adapter=None)
            return driver.finish_delivery(operation=args.operation,delivery=args.delivery)
    def document_resolution(self,args,store,workspace,authority):
        from .execution.resolution import Resolution
        from .execution.journal import ExecutionJournal
        from .work import WorkService
        from .platforms.effects_port import effects
        from .platforms.darwin_execution import DarwinExecutionObservation
        require(current_platform()==('macos','arm64'),'execution-native-observer-unavailable')
        with self.lease.hold():
            journal=ExecutionJournal(WorkService(store,workspace))
            observer=DarwinExecutionObservation(journal,effects(workspace.root,authority.root))
            resolution=Resolution(journal,observer)
            if args.action=='resolve-preview':return resolution.preview(args.run)
            require(args.action=='resolve','execution-action-unavailable')
            return resolution.apply(operation=args.operation,run=args.run,receipt=args.receipt,statement=args.statement)
    def document_execution_readiness(self):
        from .execution.assets import inspect_assets
        with self.lease.hold():
            slot=self.home.slots.root/'slots'/self.pointer['slot']
            raw=self.home.files.read(slot/'manifest.json',4*1024*1024)
            require(hashlib.sha256(raw).hexdigest()==self.pointer['manifest_sha256'],'slot-manifest-mismatch')
            return inspect_assets(slot,decode_canonical(raw),self.home.files,platform=current_platform())

    def guide(self, topic=None):
        require(topic in GUIDE_FILES, 'invalid-guide-topic')
        name = 'adapters/colvia-work/' + GUIDE_FILES[topic]
        with self.lease.hold():
            slot=self.home.slots.root/'slots'/self.pointer['slot']
            raw_manifest=self.home.files.read(slot/'manifest.json',4*1024*1024)
            require(hashlib.sha256(raw_manifest).hexdigest()==self.pointer['manifest_sha256'],'slot-manifest-mismatch')
            manifest=decode_canonical(raw_manifest)
            matches=[row for row in manifest['inventory'] if row['path']==name]
            require(len(matches)==1,'managed-guide-unavailable')
            try:
                raw = self.home.files.read(slot/name, 128*1024)
            except (FileNotFoundError, NotADirectoryError, IsADirectoryError) as exc:
                raise RecordError('managed-guide-unavailable') from exc
            require(len(raw)==matches[0]['size'] and hashlib.sha256(raw).hexdigest()==matches[0]['sha256'],'managed-guide-changed')
            return raw.decode('utf-8')
    def git(self):
        return configured_git(self.home)
    def workspace(self,root,*,readonly,allow_registration=True,revalidate_git=False):
        from .cli import read_locator
        from .connection_boundary import workspace_topology
        self.lease.check()
        if revalidate_git:
            from .git_registration import work_git

            git = work_git(self.home, self.lease, publish=not readonly)
        else:
            git = self.git()
        topology = workspace_topology(root, git)
        root=Path(topology.root.path);locator=read_locator(root,git)
        authority=authority_for_locator(self, locator)
        store=authority.store(readonly=readonly)
        try:
            connections=Connections(store);_,binding=connections.binding()
            current=topology.common if topology.kind=='git' else topology.root
            if locator==binding.locator and topology.kind==binding.kind and revalidates(binding.location,current):
                from .connection_boundary import ConnectionBoundaryError
                raise ConnectionBoundaryError('connection-identity-review-required',topology.root.path)
            if locator==binding.locator and topology.kind==binding.kind and creation_identity_changed(binding.location,current):
                from .connection_boundary import ConnectionBoundaryError
                raise ConnectionBoundaryError('connection-creation-identity-changed',topology.root.path)
            from .binding import same_plain_location
            from .connection_identity import same_directory
            unchanged = (same_plain_location(binding.location, current) if topology.kind == 'plain'
                         else binding.location == current)
            if (locator == binding.locator and topology.kind == binding.kind and not unchanged
                    and same_directory(binding.location, current)):
                from .connection_boundary import ConnectionBoundaryError
                raise ConnectionBoundaryError('connection-move-review-required',topology.root.path)
            registrations=connections.registrations(topology);resolution=resolve(locator,binding,topology,registrations)
            if resolution.registration_required:
                require(not readonly and allow_registration,'workspace-registration-required')
                from .project_setup import ProjectSetup
                from .connection_boundary import check_connection_boundary
                with ProjectSetup(self.home,git,runtime_lease=self.lease).management():
                    fresh=discover(root,git)
                    require(fresh==topology and read_locator(root,git)==locator,'workspace-observation-changed')
                    bref,binding=connections.binding()
                    registrations=connections.registrations(fresh,current_only=True,complete=True)
                    resolution=resolve(locator,binding,fresh,registrations)
                    if resolution.registration_required:
                        check_connection_boundary(self.home,git,fresh,overlap_code='connect-project-overlap',
                                                  own=(store.project,store.instance,bref))
                        registration=WorkspaceRegistration(str(uuid.uuid4()),fresh.root,fresh.gitdir)
                        connections.register(operation='register-'+uuid.uuid4().hex,locator=locator,observed=fresh,
                            workspace=registration,registrations=registrations,verify_topology=lambda:discover(root,git))
                        workspace_id=registration.workspace
                    else:workspace_id=require_registered(resolution)
            else:workspace_id=require_registered(resolution)
            workspace=LocalWorkspace(store,root,workspace_id,git=git,locator_reader=lambda:read_locator(root,git))
            workspace.verify();self.lease.check();return authority,store,workspace
        except BaseException:store.close();raise

class RuntimeOptionOnce(argparse.Action):
    def __call__(self, parser, namespace, value, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f'duplicate runtime option: {option_string}')
        setattr(namespace, self.dest, True if self.nargs == 0 else value)


def main(argv=None):
    from .cli import main as product
    from .presentation import failure
    p=argparse.ArgumentParser(add_help=False,allow_abbrev=False)
    p.add_argument('--management-root',required=True,action=RuntimeOptionOnce)
    p.add_argument('--runtime-slot',required=True,action=RuntimeOptionOnce)
    p.add_argument('--runtime-manifest-sha256',required=True,action=RuntimeOptionOnce)
    prefix,rest=p.parse_known_args(argv)
    try:
        with ExitStack() as resources:
            entry=ManagedEntry(Path(prefix.management_root),
                               pointer=dict(slot=prefix.runtime_slot,manifest_sha256=prefix.runtime_manifest_sha256),
                               _resources=resources)
            return product(rest,entry=entry)
    except (RecordError,OSError,ValueError,TypeError) as exc:
        code=exc.code if isinstance(exc,RecordError) else 'runtime-access-unavailable'
        print(failure(code));return 2
