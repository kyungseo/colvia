"""One-file managed publication on local NTFS with a private recovery image."""
import ctypes as C
from contextlib import contextmanager
from hashlib import sha256

from ..codec import RecordError, require
from ..managed_inputs import metadata, windows_security
from ..storage.windows import local_path
from .windows_effects import WindowsEffects


class ManagedWindowsEffects(WindowsEffects):
    # The journal retains an independently created private preimage. The
    # original object is never parked under a second readable name.
    @contextmanager
    def _destination_with_parent(self, path, ancestors):
        with self.destination(path, ancestors) as target:
            require(target is not None, 'effect-ancestor-missing')
            yield target

    def recovery_inputs(self, manifest, body, expected):
        item = manifest['items'][0]
        stage, _ = self.stage(manifest['application'], expected=manifest['stage'])
        saved = stage / item['evacuated_name']
        with self.files.create_stream(saved) as stream:
            for block in body:
                stream.write(block)
        entry, identity = self.inspect(saved, item['path'])
        require(entry == item['pre'], 'managed-private-backup-changed')
        with self._destination_with_parent(item['path'], manifest['ancestors']) as target, self.api.opened(target) as handle:
            descriptor = windows_security(self.api, handle, retained_original=False, raw=True)
            require(sha256(descriptor).hexdigest() == expected['security'], 'managed-target-metadata-changed')
            sddl = self.descriptor_text(descriptor)
        require(expected['attributes'] == 0x20, 'managed-file-attributes')
        self.prove_descriptor(stage, sddl, expected['security'])
        self.files.sync_directory(stage)
        return dict(backup=identity, descriptor=sddl)

    def descriptor_text(self, descriptor):
        a = self.api
        a.bind(a.adv,'ConvertSecurityDescriptorToStringSecurityDescriptorW',a.W.BOOL,
               (C.c_void_p,a.W.DWORD,a.W.DWORD,C.POINTER(a.W.LPWSTR),C.c_void_p))
        value = a.W.LPWSTR()
        a.ok(a.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            C.create_string_buffer(descriptor) if isinstance(descriptor,bytes) else descriptor,
            1,7,C.byref(value),None))
        try:
            return value.value
        finally:
            a.LocalFree(C.cast(value,C.c_void_p))

    def prove_descriptor(self, stage, sddl, fingerprint):
        # Check round-tripping under the current token before touching the
        # destination. This exclusively held, delete-on-close file stays empty.
        a = self.api
        path = stage / 'empty-security-check'
        with a.ancestors(path), a.security() as security:
            handle = a.CreateFileW(local_path(path),0x00070080,0,security,1,0x04200000,None)
            if handle == a.invalid:
                raise C.WinError(C.get_last_error())
            try:
                self.apply_descriptor(handle, sddl)
                actual=windows_security(a,handle,retained_original=False,raw=True)
                require((self.descriptor_text(actual)==sddl) if fingerprint is None else (sha256(actual).hexdigest()==fingerprint),
                        'managed-target-permissions-unsupported')
                return sha256(actual).hexdigest()
            finally:
                a.close(handle)

    def copy_path(self, manifest, original):
        stage, _ = self.stage(manifest['application'], expected=manifest['stage'])
        item = manifest['items'][0]
        return stage / item['evacuated_name' if original else 'post_name']

    def verify_copy(self, manifest, recovery, original):
        item = manifest['items'][0]
        path = self.copy_path(manifest, original)
        entry, identity = self.inspect(path, item['path'])
        require(entry == item['pre' if original else 'post'] and
                identity == (recovery['backup'] if original else item['post_native']),
                'managed-private-copy-changed')
        with self.api.opened(path) as h:
            self.api.private(h)

    def removal_marker(self, manifest, reverse):
        stage, _ = self.stage(manifest['application'], expected=manifest['stage'])
        name = 'remove-post.intent' if reverse else 'remove-pre.intent'
        if manifest.get('scoped_batch'):
            name = manifest['items'][0]['evacuated_name']+'.'+name
        return stage/name

    def mark_removal(self, manifest, reverse):
        path = self.removal_marker(manifest, reverse)
        # Private, application-specific directory pinned by the reservation.
        # Write and flush the intent while the verified old file is still locked.
        if not self.files.exists(path):
            self.files.create(path, b'1')
        require(self.files.read(path) == b'1', 'managed-removal-intent-changed')

    def recoverable_gap(self, manifest, recovery, restoring):
        # A staged image consumed by a no-replace rename is evidence of a
        # completed move. Its disappearance is never evidence for recreating
        # a subsequently deleted public file.
        def staged(original):
            path = self.copy_path(manifest, original)
            if self.inspect(path, manifest['items'][0]['path'])[0] is None:
                return False
            self.verify_copy(manifest, recovery, original)
            return True

        if not staged(True):
            return False
        post_staged = staged(False)
        if not post_staged and not restoring:
            return False
        marker = self.removal_marker(manifest, reverse=not post_staged)
        try:
            contents = self.files.read(marker)
        except FileNotFoundError:
            return False
        require(contents == b'1', 'managed-removal-intent-changed')
        return True

    def remove_exact(self, target, entry, identity, expected, before_removal):
        a = self.api
        # The actual disposition is set on the very handle whose identity,
        # body and descriptor we have verified. No path-based delete.
        with a.opened(target, access=0x80030080, share=0) as h:
            info = self._effect_state(h, target)
            require(list(info['identity']) == identity and info['links'] == 1 and
                    not info['directory'] and info['size'] == entry['size'], 'managed-target-changed')
            with self.files._stream_handle(h) as stream:
                value = stream.read(entry['size'] + 1)
            require(sha256(value).hexdigest() == entry['sha256'] and
                    windows_security(a,h,retained_original=False) == expected['security'],
                    'managed-target-changed')
            self.check_stream_and_attributes(h, expected)
            before_removal()
            flag = C.c_ubyte(1)
            a.ok(a.SetFileInformationByHandle(h, 4, C.byref(flag), C.sizeof(flag)))

    def check_stream_and_attributes(self, h, expected):
        a = self.api
        # An exclusive handle pins the pathname and unnamed stream.
        streams = C.create_string_buffer(65536)
        a.ok(a.GetFileInformationByHandleEx(h,7,streams,len(streams)))
        offset, name_size = (int.from_bytes(streams.raw[i:i+4],'little') for i in (0,4))
        require(offset == 0 and name_size == 14 and streams.raw[24:38].decode('utf-16-le') == '::$DATA',
                'managed-extra-file-streams')
        basic = a.Basic()
        a.ok(a.GetFileInformationByHandleEx(h,0,C.byref(basic),C.sizeof(basic)))
        require(basic.attributes == expected['attributes'], 'managed-target-metadata-changed')

    def permission_marker(self, source, phase):
        return source.with_name(source.name + '.permission-' + phase)

    def finish_permissions(self, handle, source, recovery, expected):
        # Until this exclusive creation succeeds, this operation has never
        # attempted to grant the destination DACL. Never replay an ambiguous
        # setter based on private DACL equality alone.
        self.files.create(self.permission_marker(source, 'attempt'), b'1')
        self.apply_descriptor(handle, recovery['descriptor'])
        require(windows_security(self.api, handle, retained_original=False) == expected['security'],
                'managed-target-metadata-changed')
        self.api.ok(self.api.FlushFileBuffers(handle))

    def permission_snapshot(self, manifest, recovery, expected, original):
        item = manifest['items'][0]
        source = self.copy_path(manifest, original)
        entry = item['pre' if original else 'post']
        native = recovery['backup'] if original else item['post_native']
        require(self.files.read(self.permission_marker(source,'attempt')) == b'1' and
                self.inspect(source,item['path'])[0] is None,'managed-permission-choice-unavailable')
        prepared = self.files.read(self.permission_marker(source,'prepared')).decode('ascii')
        a = self.api
        with self._destination_with_parent(item['path'], manifest['ancestors']) as target, a.opened(target,access=0x80020080,share=0) as h:
            info = self._effect_state(h,target)
            identity = list(info['identity'])
            require(identity[:2] == native[:2] and not info['directory'] and info['links'] == 1 and
                    info['size'] == entry['size'],'managed-target-changed')
            self.check_stream_and_attributes(h,expected)
            security = windows_security(a,h,retained_original=False,raw=True)
            current = sha256(security).hexdigest()
            require(current != expected['security'],'managed-permission-choice-unavailable')
            with self.files._stream_handle(h) as stream:
                require(sha256(stream.read(entry['size']+1)).hexdigest()==entry['sha256'],'managed-target-changed')
            a.bind(a.adv,'ConvertSecurityDescriptorToStringSecurityDescriptorW',a.W.BOOL,
                   (C.c_void_p,a.W.DWORD,a.W.DWORD,C.POINTER(a.W.LPWSTR),C.c_void_p))
            value = a.W.LPWSTR()
            a.ok(a.ConvertSecurityDescriptorToStringSecurityDescriptorW(C.create_string_buffer(security),
                                                                        1,7,C.byref(value),None))
            try:
                current_sddl = value.value
            finally:
                a.LocalFree(C.cast(value,C.c_void_p))
            return dict(path=item['path'],direction='reverse' if original else 'forward',identity=identity,
                        size=entry['size'],body=entry['sha256'],attributes=expected['attributes'],
                        current=current,planned=expected['security'],current_sddl=current_sddl,
                        planned_sddl=recovery['descriptor'],prepared=prepared)

    def resume_permissions(self, manifest, recovery, expected, original):
        source = self.copy_path(manifest, original)
        item = manifest['items'][0]
        entry = item['pre' if original else 'post']
        native = recovery['backup'] if original else item['post_native']
        try:
            prepared = self.files.read(self.permission_marker(source, 'prepared'))
        except FileNotFoundError:
            require(False, 'managed-target-metadata-changed')
        require(not self.files.exists(self.permission_marker(source, 'attempt')),
                'managed-permission-outcome-unknown')
        require(self.inspect(source, item['path'])[0] is None, 'managed-private-copy-changed')
        a = self.api
        with self._destination_with_parent(item['path'], manifest['ancestors']) as target, a.opened(target, access=0xc0070080, share=0) as h:
            info = self._effect_state(h, target)
            births = {identity[2] for identity in (native,item['pre_native'],item['post_native']) if identity is not None}
            require(list(info['identity'][:2]) == native[:2] and info['identity'][2] in births and
                    not info['directory'] and info['links'] == 1 and info['size'] == entry['size'],
                    'managed-target-changed')
            a.private(h)
            require(windows_security(a, h, retained_original=False).encode('ascii') == prepared,
                    'managed-target-metadata-changed')
            self.check_stream_and_attributes(h, expected)
            with self.files._stream_handle(h) as stream:
                require(sha256(stream.read(entry['size'] + 1)).hexdigest() == entry['sha256'],
                        'managed-target-changed')
            self.finish_permissions(h, source, recovery, expected)
        self.files.sync_directory(target.parent)
        self.files.sync_directory(source.parent)

    def classify(self, manifest, recovery, expected):
        item = manifest['items'][0]
        with self._destination_with_parent(item['path'], manifest['ancestors']) as target:
            current, identity = self.inspect(target, item['path'])
            if current is None:
                return 'missing'
            return self.classify_observed(item, recovery, expected, current, identity,
                                          lambda: metadata(target, self))

    def classify_observed(self, item, recovery, expected, current, identity, observe_metadata):
        for state, entry, native in [('original',item['pre'],item['pre_native']),
                                     ('published',item['post'],item['post_native']),
                                     ('restored',item['pre'],recovery['backup'])]:
            if current == entry and identity[:2] == native[:2]:
                require(identity[2] in {native[2],item['pre_native'][2],item['post_native'][2]},
                        'managed-target-changed')
                actual = observe_metadata()
                if (state in ('published', 'restored') and actual['security'] != expected['security']
                        and actual['attributes'] == expected['attributes']):
                    return state + '-permission-pending'
                require(actual == expected, 'managed-target-metadata-changed')
                return state
        return 'foreign'

    def describe_recovery_target(self, manifest, recovery, expected):
        item=manifest['items'][0]
        name=item['path']
        with self.destination(name,manifest['ancestors']) as target:
            if target is None:
                return dict(state='unverifiable',current=None,native=None,protection=None,
                            reason='effect-ancestor-missing')
            current,identity=self.inspect(target,name)
            if current is None:
                return dict(state='missing',current=None,native=None,protection=None)
            actual=metadata(target,self)
            require(self.inspect(target,name)==(current,identity) and metadata(target,self)==actual,
                    'managed-target-changed')
            try:
                state=self.classify_observed(item,recovery,expected,current,identity,lambda:actual)
            except RecordError as error:
                return dict(state='unverifiable',current=current,native=identity,protection=actual,
                            reason=error.code)
            return dict(state=state,current=current,native=identity,protection=actual)

    def install_private(self, manifest, recovery, expected, original):
        item = manifest['items'][0]
        source = self.copy_path(manifest, original)
        entry = item['pre' if original else 'post']
        native = recovery['backup'] if original else item['post_native']
        self.verify_copy(manifest, recovery, original)
        a = self.api
        with a.ancestors(source), self.destination(item['path'], manifest['ancestors']) as dest:
            require(dest is not None,'effect-ancestor-missing')
            with a.opened(source, access=0xc0070080, share=0) as h:
                info = a.state(h, source)
                require(list(info['identity']) == native and info['links'] == 1 and
                        not info['directory'] and info['size'] == entry['size'], 'managed-private-copy-changed')
                a.private(h)
                with self.files._stream_handle(h) as stream:
                    require(sha256(stream.read(entry['size'] + 1)).hexdigest() == entry['sha256'],
                            'managed-private-copy-changed')
                private_digest = windows_security(a, h, retained_original=False).encode('ascii')
                marker = self.permission_marker(source, 'prepared')
                if self.files.exists(marker):
                    require(self.files.read(marker) == private_digest, 'managed-private-copy-changed')
                else:
                    self.files.create(marker, private_digest)
                a.rename(h, dest)  # ReplaceIfExists is false.
                require(self._effect_state(h, dest)['identity'][:2] == tuple(native[:2]), 'managed-target-changed')
                self.finish_permissions(h, source, recovery, expected)
            self.files.sync_directory(dest.parent)
            self.files.sync_directory(source.parent)

    def apply_descriptor(self, handle, sddl):
        # Only a fresh, still exclusively held replacement is given the
        # original DACL, and only after its name is the reviewed public name.
        a = self.api
        a.bind(a.adv,'SetKernelObjectSecurity',a.W.BOOL,(a.W.HANDLE,a.W.DWORD,C.c_void_p))
        descriptor = C.c_void_p()
        a.ok(a.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl,1,C.byref(descriptor),None))
        try:
            control, revision = a.W.WORD(), a.W.DWORD()
            a.ok(a.GetSecurityDescriptorControl(descriptor,C.byref(control),C.byref(revision)))
            if control.value & 0x0400:
                # Request automatic inheritance when the original descriptor
                # records it. The request is consumed by NTFS; the resulting
                # descriptor must still match the original byte for byte.
                a.bind(a.adv,'SetSecurityDescriptorControl',a.W.BOOL,
                       (C.c_void_p,a.W.WORD,a.W.WORD))
                a.ok(a.SetSecurityDescriptorControl(descriptor,0x0100,0x0100))
            dacl_control = 0x80000000 if control.value & 0x1000 else 0x20000000
            a.ok(a.SetKernelObjectSecurity(handle,4 | dacl_control,descriptor))
        finally:
            a.LocalFree(descriptor)

    @contextmanager
    def pin_final(self, manifest, recovery, expected, *, restoring):
        item = manifest['items'][0]
        with self._destination_with_parent(item['path'],manifest['ancestors']) as target, self.api.opened(target,access=0x80020080,share=1) as h:
            state = self.classify(manifest,recovery,expected)
            require(state in (('original','restored') if restoring else ('published',)), 'managed-target-changed')
            self._effect_state(h,target)
            yield
