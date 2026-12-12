"""Approval-scoped NTFS batch effects and their path-local recovery proofs."""

import ctypes as C
from contextlib import ExitStack, contextmanager
from hashlib import sha256

from ..codec import RecordError, require
from ..managed_inputs import metadata, windows_security
from ..scoped_git_records import new_parents
from .windows_managed import ManagedWindowsEffects


class ScopedWindowsEffects(ManagedWindowsEffects):
    exact_names=True
    # The Windows path stays disabled until same-install NTFS qualification.
    parent_creation_qualified=False

    @contextmanager
    def create_relative_directory(self,parent,name):
        """Create this one new directory and return the creating handle."""
        a = self.api
        w = a.W
        class UnicodeName(C.Structure):
            _fields_ = [('length',w.USHORT),('maximum',w.USHORT),('buffer',w.LPWSTR)]
        class ObjectAttributes(C.Structure):
            _fields_ = [('length',w.ULONG),('root',w.HANDLE),('name',C.POINTER(UnicodeName)),
                        ('flags',w.ULONG),('security',C.c_void_p),('quality',C.c_void_p)]
        class IoStatus(C.Structure):
            _fields_ = [('status',C.c_void_p),('information',C.c_size_t)]
        ntdll = C.WinDLL('ntdll')
        create = ntdll.NtCreateFile
        create.argtypes = (C.POINTER(w.HANDLE),w.ULONG,C.POINTER(ObjectAttributes),C.POINTER(IoStatus),
                           C.c_void_p,w.ULONG,w.ULONG,w.ULONG,w.ULONG,C.c_void_p,w.ULONG)
        create.restype = w.LONG
        to_error = ntdll.RtlNtStatusToDosError
        to_error.argtypes = (w.LONG,)
        to_error.restype = w.ULONG
        value = C.create_unicode_buffer(name)
        size = C.sizeof(value)-C.sizeof(C.c_wchar)
        relative = UnicodeName(size,C.sizeof(value),C.cast(value,w.LPWSTR))
        # CASE_INSENSITIVE | DONT_REPARSE. FILE_CREATE must fail if the name
        # already exists. The OS applies default inheritance to the new child.
        attrs = ObjectAttributes(C.sizeof(ObjectAttributes),parent,C.pointer(relative),0x1040,None,None)
        handle = w.HANDLE()
        io = IoStatus()
        # SYNCHRONIZE | READ_CONTROL | FILE_READ_ATTRIBUTES | FILE_LIST_DIRECTORY.
        # Share read/write, but deny moving the created directory while held.
        status = create(C.byref(handle),0x120081,C.byref(attrs),C.byref(io),None,0,3,2,0x21,None,0)
        if status<0:
            raise C.WinError(to_error(status))
        try:
            require(handle.value and io.information==2,'scoped-git-parent-creation-unconfirmed')  # FILE_CREATED
            yield handle
        finally:
            if handle.value:
                a.close(handle)

    def create_approved_parents(self,manifest,verify):
        require(self.locked and self.parent_creation_qualified,'scoped-git-new-parent-effects-unqualified')
        resolved = dict(manifest['ancestors'])
        stage,_ = self.stage(manifest['application'],expected=manifest['stage'])
        marker = stage/'parents-creation-attempt'
        require(not self.files.exists(marker),'scoped-git-parent-creation-unconfirmed')
        a = self.api
        for index,name in enumerate(new_parents(resolved)):
            verify()
            prefix = name.rpartition('/')[0]
            expected = resolved[prefix] if prefix else self.root_identity
            with self.destination(name,resolved) as target:
                require(target is not None,'effect-ancestor-missing')
                with a.opened(target.parent,access=0x120081) as parent:
                    observed = self._effect_state(parent,target.parent)
                    require(observed['directory'] and list(observed['identity'])==expected,'effect-ancestor-changed')
                    if index==0:
                        self.files.create(marker,b'1')
                    with self.create_relative_directory(parent,target.name) as child:
                        state = self._effect_state(child,target)
                        require(state['directory'] and state['identity'][0]==self.root_identity[0],
                                'effect-ancestor-changed')
                        require(list(self._effect_state(parent,target.parent)['identity'])==expected,
                                'effect-ancestor-changed')
                        self.files.sync_directory(target.parent)
                        resolved[name] = list(state['identity'])
        require(self._ancestors(manifest['items'])==resolved,'effect-ancestor-changed')
        return resolved

    @staticmethod
    def item_manifest(manifest, item):
        # Bind the original reservation and the unique private staging names.
        return dict(manifest,items=[item],scoped_batch=True)

    def inherited_descriptor(self, target, ancestors):
        a = self.api
        with self.destination(target,ancestors) as path:
            require(path is not None,'effect-ancestor-missing')
            with a.opened(path.parent,access=0x20080) as handle:
                self._effect_state(handle,path.parent)
                parent = windows_security(a,handle,retained_original=False,raw=True)
        class Mapping(C.Structure):
            _fields_ = [(key,a.W.DWORD) for key in ('read','write','execute','all')]
        mapping = Mapping(0x120089,0x120116,0x1200A0,0x1F01FF)
        ptr = C.POINTER(C.c_void_p)
        a.bind(a.kernel,'GetCurrentProcess',a.W.HANDLE,())
        a.bind(a.adv,'OpenProcessToken',a.W.BOOL,(a.W.HANDLE,a.W.DWORD,C.POINTER(a.W.HANDLE)))
        a.bind(a.adv,'CreatePrivateObjectSecurityEx',a.W.BOOL,
               (C.c_void_p,C.c_void_p,ptr,C.c_void_p,a.W.BOOL,a.W.DWORD,a.W.HANDLE,C.POINTER(Mapping)))
        a.bind(a.adv,'DestroyPrivateObjectSecurity',a.W.BOOL,(ptr,))
        token = a.W.HANDLE()
        a.ok(a.OpenProcessToken(a.GetCurrentProcess(),8,C.byref(token)))
        try:
            child = C.c_void_p()
            a.ok(a.CreatePrivateObjectSecurityEx(C.create_string_buffer(parent),None,C.byref(child),
                                                 None,False,1,token,C.byref(mapping)))
            try:
                return self.descriptor_text(child),sha256(parent).hexdigest()
            finally:
                a.ok(a.DestroyPrivateObjectSecurity(C.byref(child)))
        finally:
            a.close(token)

    def prepare_batch(self, manifest, pins, initial_metadata, body, renamed):
        copied = {}
        stage,_ = self.stage(manifest['application'],expected=manifest['stage'])
        for item in manifest['items']:
            name = item['path']
            if item['pre'] is not None:
                copied[name] = self.recovery_inputs(self.item_manifest(manifest,item),body(name),pins[name]['metadata'])
        recovery,post = {},{}
        for item in manifest['items']:
            name = item['path']
            saved = copied.get(name)
            info = {'backup':saved['backup'] if saved else None,'before':saved['descriptor'] if saved else None,
                    'descriptor':None,'parent_security':None}
            if item['post'] is not None:
                origin = renamed.get(name,name)
                if origin in copied:
                    info['descriptor'] = copied[origin]['descriptor']
                    post[name] = initial_metadata(item)
                else:
                    sddl,parent_security = self.inherited_descriptor(name,manifest['ancestors'])
                    proof = self.prove_descriptor(stage,sddl,None)
                    info.update(descriptor=sddl,parent_security=parent_security)
                    post[name] = {'security':proof,'attributes':0x20}
            recovery[name] = info
        return recovery,post

    def require_inheritance(self, manifest, recovery):
        fingerprint = recovery['parent_security']
        if fingerprint is not None:
            descriptor,current = self.inherited_descriptor(manifest['items'][0]['path'],manifest['ancestors'])
            require(current==fingerprint and descriptor==recovery['descriptor'],'scoped-git-parent-permissions-changed')

    def inspect_batch(self, manifest, recovery, pre_metadata, post_metadata):
        item = manifest['items'][0]
        name = item['path']
        with self.destination(name,manifest['ancestors']) as target:
            require(target is not None,'effect-ancestor-missing')
            current,native = self.inspect(target,name)
            access = None if current is None else metadata(target,self)
            require(self.inspect(target,name)==(current,native),'managed-target-changed')
        if current is None:
            if item['pre'] is None:
                state = 'pre'
            else:
                try:
                    intent = self.files.read(self.removal_marker(manifest,False))
                except FileNotFoundError:
                    raise RecordError('effect-path-unknown') from None
                require(intent==b'1','managed-removal-intent-changed')
                state = 'post' if item['post'] is None else 'evacuated'
        elif current==item['pre'] and native==item['pre_native']:
            require(access==pre_metadata,'managed-target-metadata-changed')
            state = 'pre'
        elif item['post'] is not None and current==item['post'] and native[:2]==item['post_native'][:2]:
            births={value[2] for value in (item['pre_native'],item['post_native']) if value is not None}
            require(native[2] in births and access['attributes']==post_metadata['attributes'],'managed-target-changed')
            state = 'post' if access==post_metadata else 'permission-pending'
            if state=='permission-pending':
                source=self.copy_path(manifest,False)
                require(not self.files.exists(self.permission_marker(source,'attempt')),
                        'managed-permission-outcome-unknown')
                require(self.files.read(self.permission_marker(source,'prepared'))==access['security'].encode('ascii'),
                        'managed-target-metadata-changed')
        else:
            raise RecordError('effect-path-unknown')
        if item['pre'] is not None:
            self.verify_copy(manifest,recovery,True)
        if item['post'] is not None:
            if state in ('pre','evacuated'):
                self.verify_copy(manifest,recovery,False)
            else:
                require(self.inspect(self.copy_path(manifest,False),name)==(None,None),'managed-private-copy-changed')
        self.require_inheritance(manifest,recovery)
        status = {'pre':'original','evacuated':'missing','post':'published',
                  'permission-pending':'published-permission-pending'}[state]
        return dict(state=status,current=current,native=native,protection=access)

    def describe_parent_preparation_target(self, manifest, item, pre_metadata):
        # Parent preparation can leave directories, but it cannot publish files.
        name = item['path']
        with self.destination(name,manifest['ancestors']) as target:
            current,native = (None,None) if target is None else self.inspect(target,name)
            if current is None:
                return dict(state='missing',current=None,native=None,protection=None)
            access = metadata(target,self)
            require(self.inspect(target,name)==(current,native),'managed-target-changed')
        state = 'original' if (current,native,access)==(item['pre'],item['pre_native'],pre_metadata) else 'foreign'
        return dict(state=state,current=current,native=native,protection=access)

    def describe_batch_target(self, manifest, recovery, pre_metadata, post_metadata):
        try:
            return self.inspect_batch(manifest,recovery,pre_metadata,post_metadata)
        except (OSError,RecordError) as error:
            # A conflicted pathname can still be positively described for an
            # explicit keep-current release. Never use this path for effects.
            item=manifest['items'][0]
            current=native=access=None
            try:
                with self.destination(item['path'],manifest['ancestors']) as target:
                    if target is not None:
                        current,native=self.inspect(target,item['path'])
                        access=None if current is None else metadata(target,self)
            except (OSError,RecordError):
                pass
            state='foreign' if isinstance(error,RecordError) and error.code=='effect-path-unknown' and current is not None else 'unverifiable'
            return dict(state=state,current=current,native=native,protection=access,
                        reason=error.code if isinstance(error,RecordError) else f'os-error-{getattr(error,"winerror",None) or error.errno}')

    def apply_batch(self, manifest, recovery, pins, post_metadata, unchanged, verify, finish):
        items={item['path']:self.item_manifest(manifest,item) for item in manifest['items']}
        require(type(recovery) is dict and recovery.keys()==items.keys(),'scoped-git-reservation-invalid')
        def state(name,path):
            return self.inspect_batch(path,recovery[name],pins[name]['metadata'],post_metadata.get(name))['state']

        def before_item(current):
            verify()
            unchanged()
            # The mutation port validates the current item through its own held handle.
            for name,path in items.items():
                if name!=current:
                    state(name,path)

        verify()
        unchanged()
        for name,path in items.items():
            state(name,path)
        for name,path in items.items():
            info = recovery[name]
            prior = pins[name]['metadata']
            final = post_metadata.get(name)
            status = state(name,path)
            if status=='original' and prior is not None:
                def removing():
                    before_item(name)
                    self.mark_removal(path,reverse=False)
                with self.destination(name,path['ancestors']) as target:
                    require(target is not None,'effect-ancestor-missing')
                    self.remove_exact(target,pins[name]['entry'],pins[name]['native'],prior,removing)
                status='missing'
            if status=='published-permission-pending':
                before_item(name)
                self.resume_permissions(path,info,final,False)
            elif final is not None and status in ('original','missing'):
                before_item(name)
                self.require_inheritance(path,info)
                self.install_private(path,info,final,False)
            with self.destination(name,path['ancestors']) as target:
                require(target is not None,'effect-ancestor-missing')
                self.files.sync_directory(target.parent)
            require(state(name,path)=='published','scoped-git-effect-unresolved')
        def applied(_):
            verify()
            unchanged()
            require(all(state(name,path)=='published' for name,path in items.items()),'scoped-git-effect-unresolved')
        with ExitStack() as held:
            for name,path in items.items():
                target=held.enter_context(self.destination(name,path['ancestors']))
                require(target is not None,'effect-ancestor-missing')
                if name in post_metadata:
                    handle=held.enter_context(self.api.opened(target,access=0x80020080,share=1))
                    self._effect_state(handle,target)
            finish(applied)
