"""Manager-owned project setup, using retained-original ordered effects.

This source composition does not install a runtime, change host permissions or
choose Git from PATH. The native entry inventory is prepared by the installer.
"""
from pathlib import Path
from dataclasses import asdict
from contextlib import closing,contextmanager,nullcontext
import base64,hashlib,os,shlex,uuid,sys
from .ui_language import ui_text
from .codec import canonical_bytes,decode_canonical,require
from .binding import persistent,Locator,ProjectBinding,WorkspaceRegistration,require_connection_root,same_plain_location
from .connection import Connections,PROJECT_KEY,workspace_key,workspace_payload
from .connection_boundary import check_connection_boundary, verified_reservation
from .platforms.owned_install_files import present
from .adapters.git import discover,read_file
from .platforms.observation_port import location
from .platforms.project_launcher import project_launcher
from . import guide_blocks as guides
from .lifecycle import ConnectFiles,Detach,owned_block
from .records import link,record,application_registry,operation_closure
from .graph import validate_closure
from .effects import PENDING, guard
from .storage.authority import Authority
from .storage.sqlite import _token

LEGACY_BLOCK=b'<!-- colvia:managed:start -->\nThis project uses Colvia to retain agreed scope, submitted results and human decisions.\nRead `./colvia guide` once. For a project overview use `./colvia --json project status`; for the Work list use `./colvia ordinary list`. Use command help only for the next needed action.\nProject rules still apply. An approved task includes preparation of its reviewable result; final result acceptance remains separate.\nDo not quote internal identifiers or instruction paths in normal replies.\n<!-- colvia:managed:end -->\n'

PORTAL_BLOCK = LEGACY_BLOCK.replace(
    b'Read `./colvia guide` once.',
    b'In an ordinary local chat, if the user explicitly asks to open this project\'s '
    b'knowledge search portal and `open_project_knowledge_portal` is registered, '
    b'call it with no arguments as the first action. Follow the project rules and host approvals. '
    b'For another project, ask to switch chats. After the portal opens, read the general CLI guide.\n'
    b'For other tasks or if the tool is unavailable, read `./colvia guide` once.',
)

PREVIOUS_BLOCK = PORTAL_BLOCK.replace(
    b'For a project overview use `./colvia --json project status`; for the Work list use `./colvia ordinary list`.',
    b'For an overview or to resume in a new chat, use `./colvia --json project status`. '
    b'Pick the recorded Work kind and state. For accepted results use `./colvia --json project status --accepted`.',
)


SIGNED_BLOCK = PREVIOUS_BLOCK.replace(
    b'start -->\n',
    b'start -->\n\nOnly follow this section after verifying a local Colvia connection for this folder. '
    b'Never run a copied launcher. On Windows use .\\colvia.cmd in place of ./colvia.\n',
).replace(b'\n<!-- colvia:managed:end', b'\n\n<!-- colvia:managed:end')


BLOCK = SIGNED_BLOCK.replace(
    b'In an ordinary local chat,',
    b'For a Work status summary on Mac Codex with separately registered get_project_work_status, '
    b'use only that tool once without arguments. Respect host approvals. Report partial or unknown results and stop.\n'
    b'In an ordinary local chat,',
)


def sha(raw):return hashlib.sha256(raw).hexdigest()
def topology_value(top):
    value=asdict(top);value['members']=list(value['members']);return value
def b64(raw):return None if raw is None else base64.b64encode(raw).decode('ascii')
def unpack(raw):return None if raw is None else base64.b64decode(raw,validate=True)

def plain_resume(home, operation):
    """Route only. Resume validates the journal, receipt and topology under lock."""
    from .platforms.owned_install_files import present
    _token(operation)
    area = home.root / 'operations' / operation
    if present(area/'first-git.json') or not present(area/'connect.json'):
        return False
    record = decode_canonical(home.files.read(area/'connect.json', 8*1024*1024))
    plan = record.get('plan') if isinstance(record, dict) else None
    topology = plan.get('topology') if isinstance(plan, dict) else None
    return isinstance(topology, dict) and topology.get('kind') == 'plain'


class ProjectSetup:
    def __init__(self,home,git=None,*,runtime_lease=None):self.home=home;self.git=git;self.runtime_lease=runtime_lease
    @contextmanager
    def management(self):
        # Same lock order as update: management, then runtime. Keep a slot
        # pinned over each short native setup step, never over a user wait.
        with self.home.files.exclusion(self.home.root/'management.lock'):
            with self.runtime_lease.hold() if self.runtime_lease else nullcontext():yield
    def preview(self,root,*,init_git=False,git_executable=None):
        with self.runtime_lease.hold() if self.runtime_lease else nullcontext():
            require(init_git or git_executable is None, 'first-git-option-required')
            preview = self._preview(root)
            if init_git:
                from .first_git import git_preview
                return git_preview(self, preview, executable=git_executable)
            if preview['plan']['topology']['kind'] == 'plain':
                from .first_git import unavailable_reason
                reason = unavailable_reason(self.home, preview['plan'])
                preview['git_choice_available'] = reason is None
                if reason:
                    preview['git_choice_unavailable_reason'] = reason
                    return preview
                preview['question'] = ui_text(
                    '일반 폴더로 연결할까요? Git을 쓰려면 새 Git 저장소를 만드는 미리보기를 먼저 확인하세요.',
                    'Connect this as an ordinary folder? To use Git, first review creating a new Git repository.')
            return preview
    def require_identity_capability(self,top):
        if self.runtime_lease is not None and persistent(top.root):
            slot=self.runtime_lease.verified
            required={'schema:connection.identity:1','schema:observation.snapshot:2'}
            require(required<=slot.read_capabilities and required<=slot.write_capabilities,
                    'runtime-capability-unavailable')
    def _entry(self):
        require(sys.platform in ('darwin','win32'),'connect-platform-port-unavailable')
        registry=decode_canonical(self.home.files.read(self.home.root/'entry.json'))
        require(type(registry) is dict and set(registry)=={'version','sha256','os','architecture'} and
                registry['version']==1 and registry['os']==self.home.os_name and registry['architecture']==self.home.architecture,'managed-entry-inventory-invalid')
        entry=self.home.root/'bin'/('colvia.exe' if self.home.os_name=='windows' else 'colvia');raw=self.home.files.read(entry,64*1024*1024)
        require(sha(raw)==registry['sha256'] and (self.home.os_name=='windows' or entry.stat().st_mode&0o111),'managed-entry-changed')
        return entry,registry
    def _plan(self,root,project,instance,workspace,nonce,*,reservation=None,own=None):
        root=Path(root);top=discover(root,self.git);require_connection_root(location(root),top)
        self.require_identity_capability(top)
        from .first_git import check_reservation
        check_reservation(self.home, top.root, reservation)
        check_connection_boundary(self.home, self.git, top, overlap_code='connect-project-overlap', historical=True, own=own)
        entry,inventory=self._entry();launcher_name,launcher_mode,launcher=project_launcher(entry,self.home.root,self.home.os_name);locator=Locator(project,instance,1,nonce,workspace if top.kind=='plain' else None)
        locator_root=Path(top.common.path) if top.kind=='git' else root
        locator_path='colvia/connection.json' if top.kind=='git' else '.colvia-link.json'
        target=locator_root/locator_path;require(not present(target),'project-already-connected-or-repair-required')
        require(not any(present(root/name) for name in ('colvia','colvia.cmd','colvia.exe','colvia.ps1')),'project-launcher-already-present')
        require(self.home.os_name!='windows' or root!=Path(root.anchor),'windows-volume-root-project-unavailable')
        changes=[]
        shared={}
        long_guide=False
        for name in ('AGENTS.md','CLAUDE.md'):
            path=root/name
            before=guides.read_guide(path)
            if before and guides.MARK in before:
                require(guides.recognized(before),'entry-already-managed-or-ambiguous')
                shared[name]=sha(before)
                if name=="AGENTS.md" and len(before)>=32768:long_guide=True
                continue
            block = SIGNED_BLOCK if self.home.os_name == 'windows' else BLOCK
            after=(before or b'')+guides.suffix(before,block,self.home.os_name)
            require(len(after)<=guides.LIMIT,'guide-size-limit')
            if name=='AGENTS.md' and len(after)>=32768:long_guide=True
            mode='100755' if self.home.os_name!='windows' and before is not None and path.stat().st_mode&0o111 else '100644'
            changes.append(dict(role='entry',root='project',path=name,before=b64(before),after=b64(after),mode=mode))
        changes.append(dict(role='entry',root='project',path=launcher_name,before=None,after=b64(launcher),mode=launcher_mode))
        changes.append(dict(role='locator',root='locator',path=locator_path,before=None,after=b64(canonical_bytes(locator.payload())),mode='100644'))
        tool = {}
        if top.kind == 'git' and self.runtime_lease is not None:
            from .first_git import tool_identity
            from .git_registration import registered_origin
            tool['observed_git'] = dict(tool_identity(self), origin=registered_origin(self.git))
        return dict(version=1,project=project,instance=instance,workspace=workspace,nonce=nonce,topology=topology_value(top),root=str(root),**tool,
                    locator_root=str(locator_root),locator=locator.payload(),entry=inventory,changes=changes,**({'shared':shared} if shared else {}),
                    **({'long_guide':True} if long_guide else {}))
    def _preview(self,root):
        value=self._plan(root,str(uuid.uuid4()),str(uuid.uuid4()),str(uuid.uuid4()),os.urandom(32).hex())
        # Normalize tuple-valued topology members to the canonical JSON shape.
        value=decode_canonical(canonical_bytes(value))
        return dict(plan=value,receipt=sha(canonical_bytes(value)),files=[c['path'] for c in value['changes']],
                    question=ui_text('이 폴더에 Colvia를 적용할까요? 기존 파일과 규칙을 보존하고 작업 기록은 별도 보관합니다.', 'Connect this folder to Colvia? Its files and rules will be preserved. Work records will be stored separately.'))
    def _changes(self,plan):
        return [{**c,'before':unpack(c['before']),'after':unpack(c['after'])} for c in plan['changes']]
    def _port(self,authority,plan):
        if self.home.os_name=='windows':
            from .platforms.windows_connect import WindowsConnect as Port
        else:
            from .platforms.darwin_connect import DarwinConnect as Port
        return Port(authority.root,dict(project=Path(plan['root']),locator=Path(plan['locator_root'])))
    def start(self,*,operation,plan,receipt,statement):
        _token(operation);require(type(statement) is str and 0<len(statement)<=16384,'connect-statement-required')
        require(receipt==sha(canonical_bytes(plan)),'connect-review-changed')
        with self.management():
            if plan.get('action') == 'first-connect-git':
                from .first_git import begin
                return begin(self, operation, plan, receipt, statement)
            actual=self._plan(plan['root'],plan['project'],plan['instance'],plan['workspace'],plan['nonce'])
            require(canonical_bytes(actual)==canonical_bytes(plan),'connect-review-changed')
            area=self.home.root/'operations'/operation;self.home.files.create_directory(area)
            # The private directory is bound to this operation before any
            # binding is written. Publish the binding before integration so
            # that even a paused connection excludes overlapping projects.
            stage = area/'connecting'
            candidate = Authority.create(stage, project=plan['project'], instance=plan['instance'],
                                         generation='initial', files=self.home.files)
            journal = dict(version=2, operation=operation, plan=plan, receipt=receipt,
                           statement=statement, stage=self.home.files.directory_identity(stage))
            raw = canonical_bytes(journal)
            self.home.files.create(area/'connect.json', raw)
            self._reserve_connection(area, journal, raw, candidate=candidate)
        return dict(operation=operation,state='pending',project=plan['project'])

    def _check_resume_git(self, plan):
        if plan['topology']['kind'] != 'git':
            return
        image = getattr(self.git, 'registered_image', self.git)
        if 'observed_git' in plan:
            from .first_git import tool_identity
            from .git_registration import matches_registered_policy, registered_origin
            from .managed_entry import read_git_registration
            original = plan['observed_git']
            current = tool_identity(self)
            if dict(current, origin=registered_origin(image)) != original:
                # A reserved operation may follow a newly registered image
                # of the same origin. Fresh approvals always match exactly.
                require(original.get('origin') and current == read_git_registration(self.home)[1] and
                        matches_registered_policy(image, original['version']+' sha256:'+original['sha256'],
                                                  origin=original['origin']), 'managed-git-changed')
        else:
            # A pending journal from the previous manager has no tool field.
            # Keep its exact-registration rule. Never upgrade the old receipt.
            require(not getattr(image, 'changed_since_registration', False), 'managed-git-changed')

    def _reserve_connection(self, area, journal, raw, *, candidate=None):
        from .platforms.owned_install_files import capture, move
        files = self.home.files
        plan, operation = journal['plan'], journal['operation']
        stage = area/'connecting'
        target = self.home.root/'authorities'/plan['project']
        retry = candidate is None
        staged = present(stage)
        require(staged != present(target), 'connect-authority-changed')
        source = stage if staged else target
        require(canonical_bytes(files.directory_identity(source)) == canonical_bytes(journal['stage']), 'connect-authority-changed')
        prior = None
        if retry:
            candidate = Authority(source, project=plan['project'], files=files)
            pointer = candidate.pointer_value()
            require(pointer['instance'] == plan['instance'] and pointer['generation'] == 'initial',
                    'connect-authority-changed')
            with closing(candidate.store(readonly=True)) as store:
                prior = store.operation_result(operation+'-binding')
                require(staged or prior is not None, 'connect-reservation-changed')
                own = None
                if prior is not None:
                    top = discover(Path(plan['root']), self.git)
                    verified = verified_reservation(store, plan, top, prior)
                    if not staged:
                        own = verified
            actual = self._plan(plan['root'], plan['project'], plan['instance'], plan['workspace'],
                                plan['nonce'], own=own)
            self._check_resume_git(plan)
            if 'observed_git' in plan:
                actual['observed_git'] = plan['observed_git']
            else:
                actual.pop('observed_git', None)
            require(canonical_bytes(actual) == canonical_bytes(plan), 'connect-review-changed')
        if staged:
            expected = capture(files, stage)
            if prior is None:
                with closing(candidate.store()) as store:
                    self._bind_connection(store, plan, operation)
            require(files.directory_identity(stage) == journal['stage'], 'connect-authority-changed')
            move(files, stage, target, expected, verified_tree=True)
        require(files.directory_identity(target) == journal['stage'], 'connect-authority-changed')
        authority = self.home.authority(plan['project'])
        self._prepare_connection(authority, plan, operation, journal['statement'], bound=True, retry=retry)
        # Seal as the existing immutable journal before the first external
        # effect. A missing previously published store cannot be rebuilt.
        ready = dict(journal, version=1)
        del ready['stage']
        sealed = canonical_bytes(ready)
        files.replace(area/'connect.json', sealed, raw, limit=8*1024*1024)
        return ready, sealed

    def _bind_connection(self, store, plan, operation):
        top=discover(Path(plan['root']),self.git)
        require(canonical_bytes(topology_value(top)) == canonical_bytes(plan['topology']), 'connect-topology-changed')
        locator=Locator.parse(canonical_bytes(plan['locator']),kind=top.kind)
        binding=ProjectBinding(locator,top.kind,top.common if top.kind=='git' else top.root)
        Connections(store).connect(operation=operation+'-binding',binding=binding,observed=top,
            workspace=WorkspaceRegistration(plan['workspace'],top.root,top.gitdir),verify_topology=lambda:discover(Path(plan['root']),self.git))

    def _prepare_connection(self,authority,plan,operation,statement,*,bound=False,retry=False):
        store=authority.store()
        try:
            if not bound:
                self._bind_connection(store, plan, operation)
            binding_ref=store.head(PROJECT_KEY);entries=[]
            for c in self._changes(plan):
                owned=c['after'] if c['before'] is None else c['after'][len(c['before']):]
                entries.append(dict(role=c['role'],root=c['root'],path=c['path'],owned=b64(owned),existed=c['before'] is not None,mode=c['mode']))
            config=record('project.integration',dict(entries=entries),{'binding':('decision',binding_ref),'workspace':('decision',store.head(workspace_key(plan['workspace'])))})
            registry=application_registry()
            def check(view):
                guard(view);require(view.head(PROJECT_KEY)==binding_ref,'connect-binding-changed')
                validate_closure([config[0]],view,registry,operation_closure(registry))
            if retry and store.operation_result(operation+'-integration') is not None:
                require(store.head('project:integration') == config[0], 'connect-review-changed')
            else:
                store.commit_heads(operation=operation+'-integration',expected={'project:integration':None},
                    changes={'project:integration':config[0]},objects=[config],validate=check)
            service=ConnectFiles(store,self._port(authority,plan));changes=self._changes(plan);preview=service.preview(changes)
            previous = store.head(service.key(operation)) if retry else None
            if previous is not None:
                state = service._load(previous)
                saved = service._load(link(state, 'plan'))
                require(state.payload['phase'] == 'ready' and state.payload['next'] == 0 and
                        state.payload['operation'] == saved.payload['operation'] == operation and
                        saved.payload['statement'] == statement and link(saved, 'binding') == binding_ref and
                        saved.payload['preview_sha256'] == sha(canonical_bytes(service.port.preview(changes))) and
                        store.head(PENDING) == previous, 'connect-review-changed')
            else:
                service.begin(operation=operation,changes=changes,receipt=preview['receipt'],statement=statement)
        finally:store.close()

    def _resume_context(self,operation,*,readonly=False):
        """Caller owns management/runtime exclusion; never reacquire its locks."""
        _token(operation)
        area=self.home.root/'operations'/operation;raw=self.home.files.read(area/'connect.json',8*1024*1024)
        value=decode_canonical(raw)
        require(type(value) is dict and type(value.get('version')) is int and value['version'] in (1, 2)
                and value.get('operation') == operation and type(value.get('plan')) is dict and
                value.get('receipt') == sha(canonical_bytes(value['plan'])), 'connect-journal-changed')
        plan=value['plan']
        self._check_resume_git(plan)
        if value['version'] == 2:
            require(set(value) == {'version','operation','plan','receipt','statement','stage'} and
                    type(value['statement']) is str and 0 < len(value['statement']) <= 16384 and
                    type(value['stage']) is list and
                    type(plan.get('project')) is str and str(uuid.UUID(plan['project'])) == plan['project'],
                    'connect-journal-changed')
            require(not readonly and not present(area/'first-git.json'), 'connect-preparation-incomplete')
            value, raw = self._reserve_connection(area, value, raw)
        else:
            require('stage' not in value, 'connect-journal-changed')
        authority=self.home.authority(plan['project']);require(authority.pointer_value()['instance']==plan['instance'],'connect-authority-changed')
        store=authority.store(readonly=readonly)
        try:
            published = store.operation_result(operation+'-binding')
            service = ConnectFiles(store, self._port(authority, plan))
            state_ref = store.head(service.key(operation))
            require(published is not None and store.head(PROJECT_KEY) is not None and state_ref is not None,
                    'connect-preparation-incomplete')
            top=discover(Path(plan['root']),self.git)
            require(canonical_bytes(topology_value(top))==canonical_bytes(plan['topology']),'connect-topology-changed')
            _,entry=self._entry();require(entry==plan['entry'],'managed-entry-changed')
            state = service._load(state_ref)
            if state.payload['phase'] != 'completed':
                guides.verify_shared(plan)
                own = verified_reservation(store, plan, top, published)
                check_connection_boundary(self.home, self.git, top, overlap_code='connect-resume-project-overlap', own=own)
            return authority,store,service,value,raw
        except BaseException:store.close();raise

    def _resume_locked(self,operation,*,event=lambda _:None):
        authority,store,service,_,_=self._resume_context(operation)
        try:return service.advance(operation,event=event)
        finally:store.close()

    def resume(self,operation,*,event=lambda _:None):
        _token(operation)
        with self.management():
            area = self.home.root/'operations'/operation
            if present(area/'first-git.json'):
                from .first_git import resume
                return resume(self, area, operation, event)
            return self._resume_locked(operation,event=event)

    def _detach_port(self,authority,locations):
        if self.home.os_name=='windows':
            from .platforms.windows_connect import WindowsDetach as Port
        else:
            from .platforms.darwin_detach import DarwinDetach as Port
        return Port(authority.root,locations)

    def detach_context(self,project,root):
        """Read stored ownership, not a guessed marker or a private trial journal."""
        from .records import link
        authority=self.home.authority(project);store=authority.store()
        try:
            connections=Connections(store);binding_ref,binding=connections.binding()
            top=discover(Path(root),self.git);require_connection_root(location(Path(root)),top)
            require(top.common==binding.location if top.kind=='git' else
                    same_plain_location(top.root,binding.location),'project-location-changed')
            # The managed files belong to the originally connected workspace.
            # Linked workspaces get their own identity, not ownership of these files.
            ref=store.head('project:integration');require(ref is not None,'managed-integration-unavailable')
            obj=application_registry().inspect(ref,store.load(ref),required=True)
            require(link(obj,'binding')==binding_ref,'managed-integration-stale')
            registered=application_registry().inspect(link(obj,'workspace'),store.load(link(obj,'workspace')),required=True)
            _,effective,_=connections.workspace(workspace_payload(registered.payload).workspace)
            registered_root=effective.root
            require(registered_root==top.root if top.kind=='git' else
                    same_plain_location(registered_root,top.root),'integration-owner-workspace-required')
            locations=dict(project=Path(root),locator=Path(top.common.path) if top.kind=='git' else Path(root));changes=[]
            for e in obj.payload['entries']:
                path=locations[e['root']]/e['path'];current=read_file(path,1024*1024);owned=unpack(e['owned'])
                if e['role']=='entry' and e['path'] in ('AGENTS.md','CLAUDE.md'):
                    after=owned_block(current,owned)
                    if not e['existed'] and not after:after=None
                else:require(current==owned,'managed-integration-edited');after=None
                changes.append(dict(role=e['role'],root=e['root'],path=e['path'],before=current,after=after))
            port=self._detach_port(authority,locations);return authority,store,Detach(store,port),changes
        except BaseException:store.close();raise

    def detach_begin(self,*,operation,project,root,receipt,statement):
        _token(operation)
        with self.management():
            authority,store,service,changes=self.detach_context(project,root)
            try:
                preview=service.preview(changes);require(preview['receipt']==receipt,'detach-review-changed')
                top=discover(Path(root),self.git)
                value=dict(version=1,operation=operation,project=project,instance=authority.pointer_value()['instance'],
                    root=str(Path(root)),locator_root=top.common.path if top.kind=='git' else str(Path(root)))
                area=self.home.root/'operations'/operation;self.home.files.create_directory(area)
                self.home.files.create(area/'detach.json',canonical_bytes(value))
                return service.begin(operation=operation,changes=changes,receipt=receipt,statement=statement)
            finally:store.close()

    def detach_resume(self,operation):
        _token(operation)
        with self.management():
            value=decode_canonical(self.home.files.read(self.home.root/'operations'/operation/'detach.json'))
            require(value['version']==1 and value['operation']==operation,'detach-journal-changed')
            authority=self.home.authority(value['project'])
            require(authority.pointer_value()['instance']==value['instance'],'detach-authority-changed')
            store=authority.store()
            try:
                port=self._detach_port(authority,dict(project=Path(value['root']),locator=Path(value['locator_root'])))
                return Detach(store,port).advance(operation)
            finally:store.close()
