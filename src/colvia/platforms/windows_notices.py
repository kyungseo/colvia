"""User-scoped native notification registration with explicit partial recovery.

The Windows installer prepares a receiver after committing the installation.
Connections, delivery and preference changes never write registry keys.
"""
from pathlib import Path
import hashlib,re,uuid,subprocess,os
from ..codec import canonical_bytes,decode_canonical,require,RecordError
from ..ui_language import ui_scope, ui_text
from .windows_brand import NOTICE_ICON, NOTICE_ICON_SHA256

BASE=r'Software\Classes'

class Registry:
    def __init__(self):
        import winreg
        self.api=winreg;self.root=winreg.HKEY_CURRENT_USER
    def read(self,path):
        a=self.api
        try:key=a.OpenKey(self.root,path)
        except FileNotFoundError:return None
        with key:
            children,count,_=a.QueryInfoKey(key)
            return dict(children=sorted(a.EnumKey(key,i) for i in range(children)),
                values={n:[v,t] for n,v,t in (a.EnumValue(key,i) for i in range(count))})
    def write(self,path,value):
        a=self.api
        if value is None:
            if self.read(path) is not None:a.DeleteKey(self.root,path)
            return
        with a.CreateKeyEx(self.root,path,0,a.KEY_READ|a.KEY_WRITE) as key:
            old=self.read(path)
            for name in set(old['values'])-set(value):a.DeleteValue(key,name)
            for name,(raw,kind) in value.items():a.SetValueEx(key,name,0,kind,raw)
            a.FlushKey(key)

class WindowsNotices:
    _notice_scope = None
    receiver_identity=dict(id='windows-user',version=1)
    def __init__(self,home,*,registry=None):
        self.home=home;self.files=home.files;self.registry=registry or Registry()
        value=uuid.uuid5(uuid.NAMESPACE_URL,'colvia:foundation-notice:v1:'+str(home.root).casefold())
        self.app='Colvia.Work.'+value.hex;self.cls='{'+str(value).upper()+'}'
        self.keys=(BASE+'\\AppUserModelId\\'+self.app,BASE+'\\CLSID\\'+self.cls,BASE+'\\CLSID\\'+self.cls+'\\LocalServer32')
    @property
    def icon(self):
        return self.home.root/'notification-tools'/NOTICE_ICON

    def icon_bytes(self):
        self.files.private_directory(self.icon.parent)
        raw = self.files.read(self.icon, 8192)
        require(hashlib.sha256(raw).hexdigest() == NOTICE_ICON_SHA256, 'notice-native-icon-changed')
        return raw

    def expected(self,target,branded=False):
        if target is None:return [None,None,None]
        require(type(target) is str and re.fullmatch('[0-9a-f]{64}',target),'notice-native-digest-invalid')
        path=self.home.root/'notification-tools'/(target+'.exe')
        # subprocess.list2cmdline quotes native Windows argument boundaries.
        command=subprocess.list2cmdline([str(path),'manage','--management-root',str(self.home.root),'notice-activate'])
        values = {'DisplayName':['Colvia',1], 'CustomActivator':[self.cls,1]}
        if branded:
            values['IconUri'] = [str(self.icon), 1]
        return [dict(children=[],values=values), dict(children=['LocalServer32'],values={}),
                dict(children=[],values={'':[command,1]})]
    def state(self):return [self.registry.read(key) for key in self.keys]
    def executable(self,target):
        self.expected(target);path=self.home.root/'notification-tools'/(target+'.exe')
        self.files.private_directory(path.parent);raw=self.files.read(path,64*1024*1024)
        require(hashlib.sha256(raw).hexdigest()==target,'notice-native-file-changed');return path
    def _binding(self, *, reconcile=False):
        path=self.home.root/'notice-registration.json'
        state = self.state()
        if not self.files.exists(path):
            require(state == self.expected(None), 'notice-registration-foreign')
            return None, False
        raw = self.files.read(path)
        value = decode_canonical(raw)
        require(type(value) is dict and set(value) == {'version', 'target'} and
                type(value['version']) is int and value['version'] == 1, 'notice-registration-invalid')
        target = value['target']
        if target is None:
            require(state == self.expected(None), 'notice-registration-changed')
            return None, False
        branded = state == self.expected(target, True)
        if state == self.expected(None):
            # All three reads independently confirmed absence. A previously
            # recorded target grants no rights over keys in another view.
            if reconcile:
                require(self.state() == state, 'notice-registration-changed')
                self.files.replace(path, canonical_bytes(dict(version=1, target=None)), raw)
            return None, False
        require(branded or state == self.expected(target), 'notice-registration-changed')
        self.executable(target)
        if branded:
            self.icon_bytes()
        return target, branded

    def current(self):
        return self._binding()[0]
    def candidate_bytes(self, *, with_format=False, with_icon=False, selected=None):
        from ..managed_entry import single_pass_slots
        if selected is not None:
            slot = selected
        elif self._notice_scope is None:
            _, state = self.home.slots.selection()
            slot = single_pass_slots(self.home.slots).verify(state['selected'])
        else:
            # Recheck the selected inventory each time. Still hash the manifest
            # and receiver below, including after persisting the route.
            slot = self._notice_scope.checked_slot(self.home)
        from ..updates.installation import configuration
        location=self.home.slots.root/'slots'/slot.slot;config=configuration(self.files,location)
        manifest = self.files.read(location/'manifest.json',4*1024*1024)
        require(hashlib.sha256(manifest).hexdigest() == slot.manifest_sha256,'slot-manifest-mismatch')
        inventory = {item['path']:item for item in decode_canonical(manifest)['inventory']}
        name = 'native/colvia-notice.exe'
        if name not in inventory:
            name = config['native_entry']
        raw = self.files.read(location/name,64*1024*1024)
        require(hashlib.sha256(raw).hexdigest() == inventory[name]['sha256'],'notice-native-file-changed')
        if with_icon:
            from .windows_brand import NOTICE_ICON_MEMBER

            icon = None
            if NOTICE_ICON_MEMBER in inventory:
                row = inventory[NOTICE_ICON_MEMBER]
                require(row['sha256'] == NOTICE_ICON_SHA256 and row['size'] <= 8192, 'notice-native-icon-changed')
                icon = self.files.read(location/NOTICE_ICON_MEMBER, 8192)
                require(hashlib.sha256(icon).hexdigest() == NOTICE_ICON_SHA256, 'notice-native-icon-changed')
            return raw, name == 'native/colvia-notice.exe', icon
        return (raw, name=='native/colvia-notice.exe') if with_format else raw
    def candidate(self, raw):
        target=hashlib.sha256(raw).hexdigest()
        root=self.home.root/'notification-tools'
        if not root.exists():self.files.create_directory(root)
        self.files.private_directory(root);path=root/(target+'.exe')
        if path.exists():require(self.files.read(path,64*1024*1024)==raw,'notice-native-file-changed')
        else:
            self.files.create(path,raw,executable=True)
        return target
    def inspect(self):
        # A saved receipt alone is not evidence of a functioning receiver.
        rows = self.state()
        metadata = self.home.root/'notice-registration.json'
        value = decode_canonical(self.files.read(metadata)) if self.files.exists(metadata) else None
        pending = self.files.exists(self.home.root/'notice-registration.pending')
        if pending:
            state = 'pending'
        else:
            try:
                self.check(self.receiver_identity)
                state = 'recorded'
            except RecordError as error:
                state = {'notice-registration-required': 'unregistered',
                         'notice-registration-update-required': 'outdated'}.get(error.code, 'ownership-unconfirmed')
            except OSError:
                state = 'ownership-unconfirmed'
        return dict(state=state, registration=value, registry=[dict(key=k, observed=v) for k,v in zip(self.keys,rows)],
                    pending=pending, automatic_cleanup=False)

    def needs_setup(self):
        from ..notice_defaults import MODE_FILE, preference
        mode = preference(self.home)
        if mode == 'off':
            return False
        return (mode == 'auto' or self.files.exists(self.home.root/MODE_FILE)
                or self.files.exists(self.home.root/'notice-registration.json'))

    def require_standard_context(self):
        # Reject package identity, cache paths and redirected new siblings.
        # Path agreement alone never proves that two registry views coincide.
        import ctypes as c
        from ..storage.windows import local_path
        from ..updates.uninstall import require_default_home
        require_default_home(self.home)
        n = c.c_uint32()
        kernel = c.WinDLL('kernel32', use_last_error=True)
        require(kernel.GetCurrentPackageFullName(c.byref(n), None) == 15700,
                'notice-standard-terminal-required')
        parent = self.home.root.parent
        for directory in (str(parent), os.environ.get('LOCALAPPDATA', '')):
            require(not re.search(r'\\Packages\\[^\\]+\\LocalCache(?:\\|$)', directory, re.I),
                    'notice-standard-terminal-required')
        probe = parent / ('Colvia-check-' + uuid.uuid4().hex)
        api = self.files.api
        with api.ancestors(probe), api.security() as security:
            # CREATE_NEW, DELETE_ON_CLOSE, OPEN_REPARSE_POINT. Never open or
            # remove an existing name, including after a failed path check.
            h = api.CreateFileW(local_path(probe), 0x10080, 0, security, 1, 0x04200000, None)
            if h == api.invalid:
                raise c.WinError(c.get_last_error())
            try:
                api.check_final_path(h, probe)
            finally:
                api.close(h)

    def prepare_installed(self, target, *, automatic=True):
        """The caller is the installer or a standalone manager in normal PowerShell."""
        from ..updates.initial_home import require_initial_completion
        from ..updates.release import require_release_completion
        from ..updates.uninstall import MARKER
        from ..notice_defaults import preference
        from .owned_install_files import present

        home = self.home
        with self.files.exclusion(home.root/'management.lock'), self.files.exclusion(
                home.slots.root/'runtime.lock', shared=True):
            require(not present(home.root/MARKER), 'uninstall-transition-pending')
            require(home.slots.selection()[1]['selected'] == target, 'runtime-selection-changed')
            require_initial_completion(home, target)
            require_release_completion(home, target)
            require(not self.files.exists(home.root/'notice-registration.pending'), 'notice-registration-pending')
            if (automatic and not self.needs_setup()) or (not automatic and preference(home) == 'off'):
                return dict(state='skipped', changed=False)
            self.require_standard_context()
            return self._change_locked(True)

    def change(self, *, enable):
        require(type(enable) is bool,'notice-mode-invalid')
        with self.files.exclusion(self.home.root/'management.lock'):
            return self._change_locked(enable)

    def _change_locked(self, enable):
        require(not self.files.exists(self.home.root/'notice-registration.pending'),'notice-registration-pending')
        previous, was_branded = self._binding(reconcile=enable)
        target, icon = None, None
        if enable:
            raw, _, icon = self.candidate_bytes(with_icon=True)
            target = self.candidate(raw)
        return self._change_binding(previous, was_branded, target, icon)

    def _change_binding(self, previous, was_branded, target, icon):
        branded = icon is not None
        require(self.state() == self.expected(previous, was_branded), 'notice-registration-changed')
        if (previous, was_branded) == (target, branded):
            return dict(state='enabled' if target is not None else 'disabled',changed=False)
        if branded:
            if self.files.exists(self.icon):
                require(self.icon_bytes() == icon, 'notice-native-icon-changed')
            else:
                self.files.create(self.icon, icon)
        operation = 'notice-'+uuid.uuid4().hex
        area = self.home.root/'operations'/operation
        self.files.create_directory(area)
        plan = self._plan(operation, previous, target, was_branded, branded)
        raw = canonical_bytes(plan)
        self.files.create(area/'intent.json', raw)
        self.files.create(self.home.root/'notice-registration.pending', raw)
        return self._complete(plan, raw)

    def _plan(self, operation, previous, target, was_branded, branded):
        plan = dict(version=1, operation=operation, previous=previous, target=target)
        if was_branded or branded:
            plan.update(version=2, previous_brand=was_branded, target_brand=branded)
        return plan

    def _read_plan(self, raw):
        plan = decode_canonical(raw)
        fields = {'version','operation','previous','target'}
        require(type(plan) is dict and type(plan.get('operation')) is str
                and re.fullmatch('notice-[0-9a-f]{32}',plan['operation']), 'notice-registration-invalid')
        if plan.get('version') == 2:
            fields.update(('previous_brand','target_brand'))
            require(all(type(plan.get(k+'_brand')) is bool and (not plan[k+'_brand'] or plan.get(k) is not None)
                        for k in ('previous','target')), 'notice-registration-invalid')
        else:
            require(plan.get('version') == 1, 'notice-registration-invalid')
        require(set(plan) == fields, 'notice-registration-invalid')
        return plan
    def disable_for_uninstall(self, operation, previous):
        """Called under the uninstall operation's management exclusion."""
        if previous is None:
            require(self.current() is None and not self.files.exists(self.home.root/'notice-registration.pending'),
                    'notice-registration-foreign')
            return
        name='notice-'+hashlib.sha256(('uninstall:'+operation).encode()).hexdigest()[:32]
        pending=self.home.root/'notice-registration.pending'
        area=self.home.root/'operations'/name
        intent=area/'intent.json'
        completion=area/'completed.json'
        if self.files.exists(intent):
            raw = self.files.read(intent)
            plan = self._read_plan(raw)
            require(plan == self._plan(name, previous, None, plan.get('previous_brand', False), False),
                    'notice-registration-intent-changed')
        else:
            require(not self.files.exists(pending) and not self.files.exists(completion),
                    'notice-registration-intent-changed')
            actual, branded = self._binding()
            require(actual == previous, 'notice-registration-changed')
            plan = self._plan(name, previous, None, branded, False)
            raw = canonical_bytes(plan)
            if not self.files.exists(area):
                self.files.create_directory(area)
            self.files.create(intent, raw)
        if self.files.exists(pending):
            require(self.files.read(pending) == raw, 'notice-registration-intent-changed')
        elif self.files.exists(completion):
            require(self.files.read(completion) == canonical_bytes(dict(version=1,state=self.expected(None)))
                    and self.current() is None, 'notice-registration-completion-changed')
            return
        else:
            require(self._binding() == (previous, plan.get('previous_brand', False)), 'notice-registration-changed')
            self.files.create(pending, raw)
        self._complete(plan,raw)

    def resume(self):
        with self.files.exclusion(self.home.root/'management.lock'):
            raw=self.files.read(self.home.root/'notice-registration.pending');plan=self._read_plan(raw)
            require(self.files.read(self.home.root/'operations'/plan['operation']/'intent.json')==raw,'notice-registration-intent-changed')
            return self._complete(plan,raw)
    def partial(self,actual,before,after):
        for now,old,new in zip(actual,before,after):
            if now is None:continue
            allowed_children=set((old or {}).get('children',[]))|set((new or {}).get('children',[]))
            require(set(now['children'])<=allowed_children,'notice-registration-foreign')
            for name,value in now['values'].items():
                require(any(item is not None and item['values'].get(name)==value for item in (old,new)),'notice-registration-foreign')
    def _complete(self,plan,raw):
        before=self.expected(plan['previous'], plan.get('previous_brand', False))
        after=self.expected(plan['target'], plan.get('target_brand', False))
        actual=self.state()
        self.partial(actual,before,after)
        if plan['target'] is not None:self.executable(plan['target'])
        if plan.get('target_brand', False):
            self.icon_bytes()
        # Delete leaf before parent. Every observed field must still belong to
        # this recorded transition; foreign values are never reset wholesale.
        order=(0,2,1) if plan['target'] is None else (1,2,0)
        for i in order:
            require(self.state()==actual,'notice-registration-raced')
            if actual[i] != after[i]:
                self.registry.write(self.keys[i],None if after[i] is None else after[i]['values'])
                actual=self.state();self.partial(actual,before,after)
        require(actual==after,'notice-registration-unconfirmed')
        destination=self.home.root/'notice-registration.json';completed=canonical_bytes(dict(version=1,target=plan['target']))
        if self.files.exists(destination):
            prior=self.files.read(destination)
            require(prior in (canonical_bytes(dict(version=1,target=plan['previous'])),completed),'notice-registration-description-changed')
            if prior!=completed:self.files.replace(destination,completed,prior)
        else:
            require(plan['previous'] is None,'notice-registration-description-missing');self.files.create(destination,completed)
        area=self.home.root/'operations'/plan['operation'];receipt=canonical_bytes(dict(version=1,state=after))
        if self.files.exists(area/'completed.json'):require(self.files.read(area/'completed.json')==receipt,'notice-registration-completion-changed')
        else:self.files.create(area/'completed.json',receipt)
        self.files.remove(self.home.root/'notice-registration.pending',raw)
        return dict(state='enabled' if plan['target'] is not None else 'disabled',changed=True)
    def identity(self,source):
        require(not self.files.exists(self.home.root/'notice-registration.pending'),'notice-registration-pending')
        target=self.current();require(target is not None,'notice-registration-required')
        require(Path(source)==self.executable(target),'notice-receiver-source-mismatch')
        return dict(app=self.app,cls=self.cls)

    def check(self,identity,*,activation_format=False,selected=None):
        require(identity==dict(id='windows-user',version=1),'notice-receiver-mismatch')
        require(not self.files.exists(self.home.root/'notice-registration.pending'),'notice-registration-pending')
        target, branded = self._binding()
        require(target is not None, 'notice-registration-required')
        raw, bound, icon = self.candidate_bytes(with_icon=True, selected=selected)
        require(hashlib.sha256(raw).hexdigest() == target and (icon is None or branded),
                'notice-registration-update-required')
        if activation_format:
            return bound
        return dict(state='registered', receiver=self.receiver_identity, os_consent_verified=False)

    def emit_bound(self,event,digest,*,before_post=None):
        require(type(digest) is str and re.fullmatch('[0-9a-f]{64}',digest),'notice-route-digest-invalid')
        return self.emit(event,route_digest=digest,before_post=before_post)

    def emit(self,event,*,runner=None,system_directory=None,route_digest=None,before_post=None):
        require(type(event) is str and re.fullmatch('[0-9a-f]{32}',event),'notice-event-id-invalid')
        if route_digest is not None:
            require(type(route_digest) is str and re.fullmatch('[0-9a-f]{64}',route_digest),'notice-route-digest-invalid')
            if self.check(self.receiver_identity,activation_format=True):
                event=event+':'+route_digest
        else:
            self.check(self.receiver_identity)
        if self._notice_scope is not None:
            self._notice_scope.close()
        if system_directory is None:
            import ctypes
            api=ctypes.WinDLL('kernel32',use_last_error=True);buf=ctypes.create_unicode_buffer(32768)
            api.GetSystemDirectoryW.argtypes=[ctypes.c_wchar_p,ctypes.c_uint];api.GetSystemDirectoryW.restype=ctypes.c_uint
            size=api.GetSystemDirectoryW(buf,len(buf));require(0<size<len(buf),'notice-system-directory-unavailable');system_directory=Path(buf.value)
        executable=Path(system_directory)/'WindowsPowerShell/v1.0/powershell.exe'
        with ui_scope(self.home):
            title = ui_text("맡긴 작업을 확인해 주세요", "Review your Work")
            description = ui_text("알림을 열면 작업 상태와 다음에 할 일을 볼 수 있어요.",
                                  "Open this notification to see the status and next steps.")
            button = ui_text("보기", "View")
        code=("$ErrorActionPreference='Stop';"
            "$doc=[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]::new();"
            "$doc.LoadXml('<toast launch=\"b:"+event+"\"><visual><binding template=\"ToastGeneric\">"
            f"<text>{title}</text><text>{description}</text>"
            "</binding></visual><actions><action content=\""+button+"\" arguments=\"v:"+event+"\" activationType=\"foreground\"/></actions></toast>');"
            "$toast=[Windows.UI.Notifications.ToastNotification,Windows.UI.Notifications,ContentType=WindowsRuntime]::new($doc);"
            "[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]::CreateToastNotifier('"+self.app+"').Show($toast)")
        from ..notice_defaults import preference
        try:
            if preference(self.home) == 'off':
                return 'failed'
        except (OSError, ValueError):
            return 'failed'
        if before_post is not None and not before_post():
            return 'skipped'
        if runner is None:
            from .windows_child import WindowsChild
            area=self.home.root/'operations'/('notice-send-'+uuid.uuid4().hex);self.files.create_directory(area)
            runner=WindowsChild(area,files=self.files).run
        # No model, provider or arbitrary Work text is placed in the script.
        env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','USERPROFILE','LOCALAPPDATA','TEMP','TMP')}
        result=runner([str(executable),'-NoProfile','-NonInteractive','-Command',code],cwd=self.home.root,env=env,seconds=20,limit=65536)
        # A non-zero exit cannot prove no toast was queued. Core preserves the
        # emission intent and will never automatically repeat this attempt.
        return 'emitted' if result.code==0 else 'unknown'
