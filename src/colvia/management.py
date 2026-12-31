"""User-data management composition; no host settings or network by default.

The manager owns registered authority directories and pre-update logical backups.
Runtime selection holds an exclusive lease while it checks every retained store;
managed transactions share that lease. A runtime rollback never rolls data back.
"""
from pathlib import Path
import hashlib,uuid
from .codec import canonical_bytes,decode_canonical,require
from .storage.authority import Authority
from .storage.sqlite import _token
from .storage.files import platform_files
from .updates.slots import RuntimeSlots
from .updates.space import windows_write_space
from .updates.lease import open_managed_store
from .effects import PENDING
from .records import application_registry
from .graph import BACKUP_GRAPH
from .backup_service import export_backup, verify_published_backup

class ManagerHome:
    def __init__(self,root,*,os_name,architecture,files=None):
        self.root=Path(root);self.files=files or platform_files();self.files.private_directory(self.root)
        self.os_name=os_name;self.architecture=architecture
        value=decode_canonical(self.files.read(self.root/'home.json'))
        require(value==dict(version=1,os=os_name,architecture=architecture),'manager-home-platform-mismatch')
        self.slots=RuntimeSlots(self.root/'runtime',os_name=os_name,architecture=architecture,files=self.files)
        for name in ('authorities','operations','backups'):self.files.private_directory(self.root/name)
    @classmethod
    def create(cls,root,*,os_name,architecture,files=None):
        root=Path(root);files=files or platform_files()
        require((os_name,architecture) in (('macos','arm64'),('windows','arm64'),('windows','x64')),'manager-platform-unavailable')
        files.create_directory(root)
        for name in ('authorities','operations','backups'):files.create_directory(root/name)
        RuntimeSlots.create(root/'runtime',os_name=os_name,architecture=architecture,files=files)
        files.create(root/'management.lock',b'')
        files.create(root/'home.json',canonical_bytes(dict(version=1,os=os_name,architecture=architecture)))
        return cls(root,os_name=os_name,architecture=architecture,files=files)
    def authority(self,project):
        require(type(project) is str and str(uuid.UUID(project))==project,'invalid-project-id')
        return Authority(self.root/'authorities'/project,project=project,files=self.files)
    def _project_entries(self):
        return (self.root/'authorities').iterdir()
    def projects(self):
        names=[]
        for path in self._project_entries():
            require(len(names)<4096,'manager-project-count-limit')
            require(str(uuid.UUID(path.name))==path.name,'manager-project-entry-unavailable')
            authority=self.authority(path.name);names.append(authority.project)
        return tuple(sorted(names))
    def store(self,project,*,readonly=False):
        return open_managed_store(self.authority(project),self.slots,readonly=readonly)
    def requirements(self):
        readers=set();writers=set();states=[]
        for project in self.projects():
            authority=self.authority(project);store=authority.store(readonly=True)
            try:
                require(store.head(PENDING) is None,'manager-project-effect-pending')
                require(not authority.files.exists(authority.root/'pending.json'),'manager-project-activation-pending')
                requirements=store.requirements();readers.update(requirements['read']);writers.update(requirements['write'])
                states.append(dict(project=project,pointer=authority.pointer_value(),root=store.root().ref.as_dict()))
            finally:store.close()
        return readers,writers,states
    def _has_exact_backups(self, area, intent, states):
        # The earlier activation and its independent export remain the same
        # recovery point. Missing provenance falls back to a fresh export.
        files = self.files
        try:
            require(area.parent == self.root/'operations', 'manager-backup-operation-changed')
            files.private_directory(area)
            require(not files.exists(area/'completed.json') and
                    decode_canonical(files.read(area/'intent.json')) == dict(intent, operation=area.name),
                    'manager-backup-operation-changed')
            prepared = decode_canonical(files.read(area/'prepared.json',4*1024*1024))
            require(prepared['version'] == 1 and prepared['states'] == states
                    and len(prepared['backups']) == len(states), 'manager-backup-state-changed')
            for state, backup in zip(states, prepared['backups'], strict=True):
                project = state['project']
                path = self.root/'backups'/area.name/(project+'.colvia-export')
                require(backup['published'] is True and backup['root'] == state['root'] and
                        backup['destination'] == str(path), 'manager-backup-unconfirmed')
                verify_published_backup(files, path, backup, project=project)
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return True

    def update(self,*,operation,target,expected_selection,recovery=False,replacement=False,checkpoint=lambda _:None,activation_guard=lambda:None,expected_states=None,entry_activation=None,prepared_attempt=None,reinstall=None):
        _token(operation)
        with self.files.exclusion(self.root/'management.lock'):
            if self.files.exists(self.root/'native-update.json'):
                pending=decode_canonical(self.files.read(self.root/'native-update.json'))
                require(pending['target']==target and entry_activation is not None,'native-entry-update-pending')
            if self.files.exists(self.root/'notice-app.pending'):
                pending=decode_canonical(self.files.read(self.root/'notice-app.pending'))
                require(pending['target']==target and entry_activation is not None,'notice-app-update-pending')
            area = self.root/'operations'/operation
            intent = dict(version=1, operation=operation, target=target,
                          selection_sha256=hashlib.sha256(expected_selection).hexdigest(),
                          recovery=recovery, replacement=replacement)

            def start():
                self.files.create_directory(area)
                self.files.create(area/'intent.json', canonical_bytes(intent))

            if prepared_attempt is None:
                start()

            def preflight(candidate):
                nonlocal area
                # RuntimeSlots holds the exclusive lease. No managed-store
                # transaction can publish between these reads and activation.
                read,write,states=self.requirements()
                require(expected_states is None or states==expected_states,'manager-review-state-changed')
                require(read<=candidate.read_capabilities and write<=candidate.write_capabilities,'runtime-capability-unavailable')
                unchanged = prepared_attempt is not None and self._has_exact_backups(prepared_attempt, intent, states)
                if unchanged:
                    require(self.requirements()==(read,write,states),'manager-project-state-changed')
                    area = prepared_attempt
                else:
                    with windows_write_space(self, self.root/'backups', 'project-backup'):
                        if prepared_attempt is not None:
                            start()
                        destination=self.root/'backups'/operation;self.files.create_directory(destination)
                        backups=[]
                        for row in states:
                            authority=self.authority(row['project']);scratch=area/row['project'];self.files.create_directory(scratch)
                            result=export_backup(authority,destination=destination/(row['project']+'.colvia-export'),scratch=scratch,
                                operation=operation+'-'+row['project'],graph_budget=BACKUP_GRAPH,
                                registry=application_registry(),retire_audit=self.os_name in ('windows','macos'),
                                **({'apfs_retention': True} if self.os_name == 'macos' else {}))
                            require(result['published'] and result['root']==row['root'],'manager-backup-unconfirmed');backups.append(result)
                        require(self.requirements()==(read,write,states),'manager-project-state-changed')
                        self.files.create(area/'prepared.json',canonical_bytes(dict(version=1,states=states,backups=backups)))
                checkpoint('backed-up');activation_guard()
                if entry_activation is not None:entry_activation()
                activation_guard();return read,write
            with windows_write_space(self, self.slots.root, 'runtime-activation'):
                result=self.slots.activate(target,expected_selection=expected_selection,read_requirements=(),write_requirements=(),
                                           recovery=recovery,replacement=replacement,before_activate=preflight,
                                           reinstall=reinstall)
            checkpoint('activated')
            if reinstall is not None:
                require(self.slots.selection()[0]==canonical_bytes(result),'runtime-selection-changed')
            with windows_write_space(self, area, 'activation-record'):
                self.files.create(area/'completed.json',canonical_bytes(dict(version=1,selection=result)))
            return dict(state='updated',records_preserved=True,settings_preserved=True,recovery_available=result['recovery'] is not None)
    def inspect_update(self,operation):
        """Inspect an interrupted update without retrying or restoring old data."""
        _token(operation);area=self.root/'operations'/operation
        intent=decode_canonical(self.files.read(area/'intent.json'));raw,state=self.slots.selection()
        require(intent['operation']==operation,'manager-update-identity-mismatch')
        if self.files.exists(area/'completed.json'):
            completed=decode_canonical(self.files.read(area/'completed.json'))
            return dict(state='completed' if completed['selection']==state else 'subsequently-changed')
        if hashlib.sha256(raw).hexdigest()==intent['selection_sha256']:return dict(state='not-activated')
        if state['selected']==intent['target'] and self.files.exists(area/'prepared.json'):
            prepared=decode_canonical(self.files.read(area/'prepared.json',4*1024*1024))
            _,_,states=self.requirements()
            require(states==prepared['states'],'manager-update-followup-required')
            self.slots.verify(state['selected']);return dict(state='activated-unrecorded',records_preserved=True)
        return dict(state='unknown')
