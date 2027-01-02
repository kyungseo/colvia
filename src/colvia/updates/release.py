"""Signed-target preparation and explicit activation through the shared manager.

A download is not installation; preparation never changes runtime selection.
Activation reuses the exact signed target and backs up all registered authorities.
"""
from pathlib import Path
import hashlib,re,uuid
from ..codec import RecordError,canonical_bytes,decode_canonical,require
from ..storage.sqlite import _token
from .package import stage_archive,descriptor
from .space import windows_write_space
from .slots import pointer
from .staging import StagingAttempt
from .native_entry import NativeEntryUpdate
from .notice_app import MacNoticeFiles
from .reauthentication import forward_allowed,effective,renew,target_identity

def _activation_children(home, plan):
    files = home.files
    operation = plan['operation']
    child_name = re.compile(re.escape(operation) + r'-(?:activate|resume-[a-f0-9]{32})')
    selection_hash = hashlib.sha256(canonical_bytes(plan['before'])).hexdigest()
    for child in sorted((home.root/'operations').iterdir(), key=lambda path: path.name):
        if not child_name.fullmatch(child.name):
            continue
        files.private_directory(child)
        if not files.exists(child/'intent.json'):
            continue
        intent = decode_canonical(files.read(child/'intent.json'))
        require(intent['version'] == 1 and intent['operation'] == child.name
                and intent['target'] == plan['target'] and intent['selection_sha256'] == selection_hash,
                'release-child-operation-mismatch')
        yield child


def require_release_completion(home, target):
    """Require the exact selected Windows update to finish before another attempt."""
    operation = target['slot']
    files = home.files
    evidence = home.root/'operations'/operation/'release.json'
    if not files.exists(evidence):
        return
    files.private_directory(evidence.parent)
    plan = decode_canonical(files.read(evidence, 4*1024*1024))
    require(plan['version'] == 1 and plan['operation'] == operation
            and not plan['unchanged'] and plan['target'] == target, 'release-operation-mismatch')
    for child in _activation_children(home, plan):
        done = child/'completed.json'
        if files.exists(done):
            result = decode_canonical(files.read(done))
            require(result['version'] == 1 and result['selection']['selected'] == target,
                    'release-child-operation-mismatch')
            return
    error = RecordError('release-update-recovery-required')
    error.operation = operation
    raise error


def inspect_release(home,operation):
    """Read release and activation evidence without fetching or changing state."""
    _token(operation);f=home.files;area=home.root/'operations'/operation
    f.private_directory(area)
    if not f.exists(area/'download-intent.json'):return home.inspect_update(operation)
    intent=decode_canonical(f.read(area/'download-intent.json'))
    result=dict(operation=operation,state='download-incomplete',prepared=False,automatic_retry=False)
    if not f.exists(area/'release.json'):return result
    raw=f.read(area/'release.json',4*1024*1024);plan=decode_canonical(raw)
    require(plan['operation']==operation and plan['channel']==intent['channel'] and
            plan['before']==intent['before'],'release-operation-mismatch')
    result.update(state='prepared',prepared=True,receipt=hashlib.sha256(raw).hexdigest(),target=plan['target'],activations=[])
    followup_required = False
    for child in _activation_children(home, plan):
        try:
            activation = home.inspect_update(child.name)
        except RecordError as error:
            if error.code != 'manager-update-followup-required':
                raise
            # A later, completed resume can establish the outcome even when
            # the live records have moved on from an interrupted attempt.
            followup_required = True
            activation = dict(state='followup-required')
        result['activations'].append(dict(operation=child.name,**activation))
    require(not followup_required or any(row['state']=='completed' for row in result['activations']),
            'manager-update-followup-required')
    if f.exists(area/'rollback.json'):
        rollback=decode_canonical(f.read(area/'rollback.json',4*1024*1024))
        own={row['name']:row['token'].encode() for row in rollback['components']}
        for name,path,key in (('entry','native-update.json','native_pending'),('app','notice-app.pending','app_pending')):
            token=f.read(home.root/path) if f.exists(home.root/path) else None
            result[key]=token is not None and token==own.get(name)
            if token is not None and token!=own.get(name):result['other_or_changed_pending']=True
        result['state']='rolled-back' if f.exists(area/'rollback-completed.json') and not result['native_pending'] and not result['app_pending'] else 'rollback-pending'
        result['forward_resume_allowed']=False
        return result
    result['selected']=home.slots.selection()[1]['selected']==plan['target']
    result['native_pending']=f.exists(home.root/'native-update.json')
    result['app_pending']=f.exists(home.root/'notice-app.pending')
    if result['selected'] and not result['native_pending'] and not result['app_pending']:
        if plan['unchanged']:
            result['state'] = 'current'
        elif any(row['state'] == 'completed' for row in result['activations']):
            result['state'] = 'updated'
            from .completion import read_completion
            completion = read_completion(home, plan)
            if completion is not None:
                result['completion'] = completion
        elif any(row['state'] == 'activated-unrecorded' for row in result['activations']):
            result['state'] = 'activated-unrecorded'
    return result


class ReleaseUpdate:
    def __init__(self,home,trust,*,channel,replacement=False,reinstall=None):
        self.home=home;self.trust=trust;_token(channel);self.channel=channel
        require(type(replacement) is bool and (reinstall is None or replacement),'runtime-repair-mode-invalid')
        self.replacement=replacement
        self.reinstall=reinstall
    def _reinstall_guard(self, operation, plan=None):
        marker=self.home.root/'uninstall.json'
        if self.reinstall is None:
            require(not self.home.files.exists(marker),'uninstall-transition-pending')
            if plan is not None:require('uninstall' not in plan,'uninstall-reinstall-required')
        else:
            transition,binding=self.reinstall
            transition.reinstall_guard(binding,operation)
            if plan is not None:require(plan.get('uninstall')==binding,'uninstall-reinstall-intent-changed')
    def _read(self,operation):
        _token(operation);area=self.home.root/'operations'/operation
        plan=decode_canonical(self.home.files.read(area/'release.json',4*1024*1024))
        require(plan['operation']==operation and plan['channel']==self.channel,'release-operation-mismatch')
        self._reinstall_guard(plan['operation'],plan)
        return plan,hashlib.sha256(canonical_bytes(plan)).hexdigest()
    def rollback_preview(self,*,operation,receipt):
        from .rollback import ReleaseRollback
        return ReleaseRollback(self).preview(operation=operation,receipt=receipt)
    def rollback(self,*,operation,receipt,rollback_receipt,checkpoint=lambda _:None):
        from ..agent_skills import after_activation
        from .rollback import ReleaseRollback

        result = ReleaseRollback(self).apply(operation=operation, receipt=receipt,
                                             rollback_receipt=rollback_receipt, checkpoint=checkpoint)
        after_activation(self.home, result)
        return result

    def refresh(self,*,operation,receipt,renewal,cancelled=lambda:False):
        with self.home.files.exclusion(self.home.root/'management.lock'):
            plan,expected=self._read(operation);require(receipt==expected,'release-review-changed')
            return renew(self.home,self.trust,operation=operation,original=expected,download=plan['download'],
                         renewal=renewal,cancelled=cancelled)

    def _expectation(self,selection,download):
        return hashlib.sha256(canonical_bytes({'before':selection,'target':target_identity(download)})).hexdigest()

    def check(self,target):
        with self.home.files.exclusion(self.home.root/'management.lock',shared=True):
            require(not self.home.files.exists(self.home.root/'uninstall.json'),'uninstall-transition-pending')
            require(not self.home.files.exists(self.home.root/'native-update.json'),'native-entry-update-pending')
            require(not self.home.files.exists(self.home.root/'notice-app.pending'),'notice-app-update-pending')
            before,selection=self.home.slots.selection()
            current=self.home.slots.verify(selection['selected'])
            download=self.trust.inspect(target)
            info=descriptor(download['custom'],channel=self.channel,os_name=self.home.os_name,
                            architecture=self.home.architecture)
            require(self.home.slots.selection()[0]==before,'runtime-selection-changed')
            installed=dict(release=current.release,sequence=current.sequence)
            if info['manifest_sha256']==current.manifest_sha256:
                require(installed=={key:info[key] for key in installed},'release-descriptor-mismatch')
                return dict(state='current',installed=installed)
            require(info['sequence']>selection['high_sequence'],'runtime-sequence-rollback')
            return dict(state='available',installed=installed,
                        candidate=dict(release=info['release'],sequence=info['sequence']),
                        expected=self._expectation(selection,download))

    def prepare(self,*,operation,target,cancelled=lambda:False,expected=None,bootstrap_archive=None):
        _token(operation)
        with self.home.files.exclusion(self.home.root/'management.lock'):
            self._reinstall_guard(operation)
            require(not self.home.files.exists(self.home.root/'native-update.json'),'native-entry-update-pending')
            require(not self.home.files.exists(self.home.root/'notice-app.pending'),'notice-app-update-pending')
            before,selection=self.home.slots.selection()
            if self.home.os_name == 'windows' and not self.replacement:
                require_release_completion(self.home, selection['selected'])
            if self.replacement:
                try:self.home.slots.verify(selection['selected'])
                except (RecordError,FileNotFoundError):pass
                else:raise RecordError('runtime-replacement-not-required')
            operations = self.home.root/'operations'
            area = operations/operation
            with windows_write_space(self.home, operations, 'target-download'):
                self.home.files.create_directory(area)
                self.home.files.create(area/'download-intent.json', canonical_bytes(dict(
                    version=1, target=target, channel=self.channel, before=selection)))
            current=None
            def present(description):
                nonlocal current
                if expected is not None:
                    require(expected==self._expectation(selection,description),'release-update-approval-changed')
                if self.replacement:return False
                info=descriptor(description.get('custom'),channel=self.channel,os_name=self.home.os_name,architecture=self.home.architecture)
                if bootstrap_archive is not None:
                    require(info['manifest_sha256']==bootstrap_archive.manifest_sha256,
                            'release-update-approval-changed')
                if info['manifest_sha256']!=selection['selected']['manifest_sha256']:return False
                current=self.home.slots.verify(selection['selected'])
                require((current.release,current.sequence)==(info['release'],info['sequence']),'release-descriptor-mismatch')
                return True
            staging=StagingAttempt(self.home,area)
            try:
                options = {'bootstrap':bootstrap_archive} if bootstrap_archive is not None else {}
                download=self.trust.stage(target,destination=area/'release.zip',cancelled=cancelled,already_present=present,
                                          staging=staging,**options)
                if download['staged'] is None:
                    require(current is not None,'release-current-unverified');verified=current
                else:
                    verified=stage_archive(area/'release.zip',root=self.home.slots.root,slot=operation,target=download,channel=self.channel,
                        os_name=self.home.os_name,architecture=self.home.architecture,files=self.home.files,cancelled=cancelled,staging=staging)

                if self.home.os_name == 'windows':
                    from .windows_package import paths, require_uninstall_version
                    from ..platforms.owned_install_files import present
                    if present(paths(self.home.root)[0]):
                        require_uninstall_version(verified)
                require(self.home.slots.selection()[0]==before,'runtime-selection-changed')
                unchanged=not self.replacement and verified.manifest_sha256==selection['selected']['manifest_sha256']
                if unchanged:self.home.slots.verify(selection['selected'])
                plan=dict(version=1,operation=operation,channel=self.channel,before=selection,
                    target=selection['selected'] if unchanged else pointer(verified),download=download,unchanged=unchanged,replacement=self.replacement)
                if self.reinstall is not None:
                    transition,binding=self.reinstall
                    transition.verify_reinstall_download(binding,operation,download,verified,before=selection)
                    plan['uninstall']=binding
                with windows_write_space(self.home, area, 'preparation-record'):
                    self.home.files.create(area/'release.json',canonical_bytes(plan))
            except Exception as error:
                staging.failed(error)
                raise
            staging.prepared()
            receipt=hashlib.sha256(canonical_bytes(plan)).hexdigest()
            preview = dict(operation=operation,state='current' if unchanged else 'prepared',release=verified.release,receipt=receipt,
                question='기록과 설정의 복구본을 남기고 갱신할까요?')
            if detail := staging.advisory():
                preview['staging'] = detail
            return preview
    def apply(self,*,operation,receipt,checkpoint=lambda _:None):
        plan,expected=self._read(operation);require(receipt==expected,'release-review-changed')
        forward_allowed(self.home,operation)
        self.trust.activation_check(plan['download'])
        if plan['unchanged']:
            with self.home.files.exclusion(self.home.root/'management.lock'):
                with self.home.files.exclusion(self.home.slots.root/'runtime.lock',shared=True):
                    forward_allowed(self.home,operation)
                    require(self.home.slots.selection()[0]==canonical_bytes(plan['before']),'runtime-selection-changed')
                    self.home.slots.verify(plan['target']);self.trust.activation_check(plan['download'])
                    NativeEntryUpdate(self.home,plan['target'],operation).apply()
                    MacNoticeFiles(self.home,plan['target'],operation).apply()
                    from .windows_package import synchronize_after_activation
                    result = dict(state='current',records_preserved=True,settings_preserved=True)
                    if status := synchronize_after_activation(self.home):
                        result['registration'] = status
            if self.home.os_name == 'windows':
                from .release_cleanup import ReleaseCleanup

                # The previous session may have committed before starting
                # cleanup. Claim only the current completed archive.
                cleanup = ReleaseCleanup(self.home).after_install(plan['target']['slot'])
                if cleanup['state'] != 'nothing-to-clean':
                    result['cleanup'] = cleanup
            return result
        return self._activate(plan,operation+'-activate',checkpoint)

    def _reinstall_publication(self, plan):
        from .initial_files import InitialFiles
        entries=NativeEntryUpdate(self.home,plan['target'],plan['operation'])
        raw=entries.candidate()
        require(raw is not None,'uninstall-native-entry-required')
        return InitialFiles(self.home,plan['operation'],plan['target'],raw,reinstall=self.reinstall)

    def _finish_entries(self, plan):
        if self.reinstall is None:
            NativeEntryUpdate(self.home,plan['target'],plan['operation']).finish()
            MacNoticeFiles(self.home,plan['target'],plan['operation']).finish()
        else:
            self._reinstall_guard(plan['operation'],plan)
            self._reinstall_publication(plan).verify_final(sync=True)
            transition,binding=self.reinstall
            from .recovered_reinstall import check_selected
            check_selected(self.home,plan,self.home.slots.selection()[1])
            transition.finish_reinstall(binding,plan['operation'])
        from .windows_package import synchronize_after_activation
        return synchronize_after_activation(self.home, restore=self.reinstall is not None)

    def _activate(self,plan,activation_operation,checkpoint,*,prepared_attempt=None):
        if self.home.os_name == "windows":
            from .windows_package import check_activation
            check_activation(self.home, plan["target"], download=plan["download"])
        def guard():
            self._reinstall_guard(plan['operation'],plan)
            forward_allowed(self.home,plan['operation']);self.trust.activation_check(plan['download'])
        def change_entries():
            guard()
            if self.reinstall is not None:
                self._reinstall_publication(plan).publish(guard=guard,checkpoint=checkpoint)
            else:
                entries=NativeEntryUpdate(self.home,plan['target'],plan['operation'])
                notices=MacNoticeFiles(self.home,plan['target'],plan['operation'])
                entries.prepare();entries.apply(guard=guard,checkpoint=checkpoint)
                notices.prepare();notices.apply(guard=guard,checkpoint=checkpoint)
        result=self.home.update(operation=activation_operation,target=plan['target'],expected_selection=canonical_bytes(plan['before']),
            checkpoint=checkpoint,replacement=plan.get('replacement',False),activation_guard=guard,
            entry_activation=change_entries,prepared_attempt=prepared_attempt,
            reinstall=(*self.reinstall,plan) if self.reinstall is not None else None)
        with self.home.files.exclusion(self.home.root/'management.lock'):
            with self.home.files.exclusion(self.home.slots.root/'runtime.lock'):
                forward_allowed(self.home,plan['operation'])
                if status := self._finish_entries(plan):
                    result['registration'] = status
        return result

    def _confirm_selected(self, plan, selection):
        # The selection changed before the original completion write. An exact
        # recorded backup state can confirm the outcome without making new
        # backups, copying media, or rewriting the selection.
        home, files = self.home, self.home.files
        children = list(_activation_children(home, plan))
        for child in children:
            if files.exists(child/'completed.json'):
                value = decode_canonical(files.read(child/'completed.json'))
                require(value == dict(version=1, selection=selection), 'release-child-operation-mismatch')
                return
        for child in children:
            try:
                observed = home.inspect_update(child.name)
            except RecordError as error:
                if error.code != 'manager-update-followup-required':
                    raise
                continue
            if observed['state'] == 'activated-unrecorded':
                with windows_write_space(home, child, 'activation-record'):
                    files.create(child/'completed.json', canonical_bytes(dict(version=1, selection=selection)))
                return
        raise RecordError('manager-update-followup-required')

    def resume(self,*,operation,receipt,renewal=None,checkpoint=lambda _:None):
        """Explicit resume, never automatic retry or download.

        Before activation, resume the original Windows recovery point when its
        exact independent exports still verify. Otherwise create fresh backups.
        Previous backups and failure evidence stay.
        An already selected target only needs exact completion verification.
        """
        plan,expected=self._read(operation);require(receipt==expected,'release-review-changed')
        require(not plan['unchanged'],'release-resume-not-required')
        with self.home.files.exclusion(self.home.root/'management.lock'):
            forward_allowed(self.home,operation)
            with self.home.files.exclusion(self.home.slots.root/'runtime.lock'):
                raw,state=self.home.slots.selection()
                if state['selected']==plan['target']:
                    candidate=self.home.slots.verify(plan['target'])
                    if self.reinstall is not None:
                        from .recovered_reinstall import check_pending, check_selected
                        check_selected(self.home,plan,state)
                        check_pending(self.home.slots,plan['before'],candidate,(*self.reinstall,plan))
                    self._confirm_selected(plan, state)
                    result = dict(state='updated',records_preserved=True,settings_preserved=True,recovery_available=state['recovery'] is not None)
                    if status := self._finish_entries(plan):
                        result['registration'] = status
                    return result
                require(raw==canonical_bytes(plan['before']),'runtime-selection-changed')
                plan=dict(plan,download=effective(self.home,self.trust,operation=operation,original=expected,download=plan['download'],renewal=renewal))
                prepared_attempt = None
                if self.home.os_name in ('macos', 'windows') and not self.replacement:
                    try:
                        prepared_attempt = next((child for child in _activation_children(self.home, plan)
                                                 if self.home.files.exists(child/'prepared.json')), None)
                    except (OSError, ValueError, TypeError, KeyError):
                        pass
        return self._activate(plan,operation+'-resume-'+uuid.uuid4().hex,checkpoint,prepared_attempt=prepared_attempt)
