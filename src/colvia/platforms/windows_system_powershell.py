"""Hold the OS-owned Windows x64 PowerShell through an approved invocation."""
from contextlib import ExitStack, contextmanager
import ctypes as C
from ctypes import wintypes as W
from pathlib import PureWindowsPath
from uuid import UUID

from ..codec import require
from .windows_codex_native_inputs import check_machine

ERROR = "scoped-git-codex-system-powershell-unproven"
_SYSTEM32 = PureWindowsPath(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
_TRUSTED_INSTALLER = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
_TRUSTED = frozenset((_TRUSTED_INSTALLER, "S-1-5-18", "S-1-5-32-544"))
_WRITE_OR_REPLACE = 0x520D0156
_CATALOG_ROOT = PureWindowsPath(r"C:\Windows\System32\CatRoot")


def _bind(dll,name,restype,*argtypes):
    fn=getattr(dll,name)
    fn.restype,fn.argtypes=restype,argtypes
    return fn


def _windows_error():
    raise C.WinError(C.get_last_error())


class _CatalogInfo(C.Structure):
    _fields_=[("size",W.DWORD),("version",W.DWORD),("catalog",W.LPCWSTR),("tag",W.LPCWSTR),
              ("member",W.LPCWSTR),("file",W.HANDLE),("digest",C.c_void_p),("digest_size",W.DWORD),
              ("context",C.c_void_p),("admin",W.HANDLE)]


class _TrustData(C.Structure):
    _fields_=[("size",W.DWORD),("callback",C.c_void_p),("client",C.c_void_p),("ui",W.DWORD),
              ("revocation",W.DWORD),("choice",W.DWORD),("catalog_info",C.c_void_p),("action",W.DWORD),
              ("state",W.HANDLE),("url",W.LPCWSTR),("flags",W.DWORD),("ui_context",W.DWORD),
              ("signature_settings",C.c_void_p)]


class _CatalogPath(C.Structure):
    _fields_=[("size",W.DWORD),("path",W.WCHAR*260)]


class _ProviderCertificate(C.Structure):
    _fields_=[("size", W.DWORD),("cert",C.c_void_p)]


def _validate_acl(owner, entries, *, system_image):
    require(owner==_TRUSTED_INSTALLER if system_image else owner in _TRUSTED,ERROR)
    require(0<len(entries)<=64,ERROR)
    for kind, flags, mask, sid in entries:
        require(kind in (0,1),ERROR)
        # Inherit-only ACEs are checked where they become effective.
        if kind==0 and not flags & 8 and mask & _WRITE_OR_REPLACE:
            require(sid in _TRUSTED,ERROR)
    return owner,tuple(entries)


class NativeShellTrust:
    def __init__(self, api):
        self.api=api

    def acl(self, handle, *, system_image=False):
        a=self.api
        owner,acl,descriptor=C.c_void_p(),C.c_void_p(),C.c_void_p()
        error=a.GetSecurityInfo(handle,1,5,C.byref(owner),None,C.byref(acl),None,C.byref(descriptor))
        if error:
            raise C.WinError(error)
        try:
            require(owner.value and acl.value,ERROR)
            who=a.sid_text(owner)
            count=C.cast(acl,C.POINTER(a.ACL)).contents.count
            require(0<count<=64,ERROR)
            properties=[]
            for index in range(count):
                item=C.c_void_p()
                a.ok(a.GetAce(acl,index,C.byref(item)))
                kind,flags,*size_bytes=C.string_at(item,4)
                size=int.from_bytes(bytes(size_bytes),"little")
                require(kind in (0,1) and 12<=size<=256,ERROR)
                mask=C.cast(item.value+4,C.POINTER(a.W.DWORD)).contents.value
                holder=a.sid_text(item.value+8)
                properties.append((kind,flags,int(mask),holder))
            return _validate_acl(who,properties,system_image=system_image)
        finally:
            a.LocalFree(descriptor)

    def microsoft_catalog(self, handle, path):
        trust=C.WinDLL("wintrust.dll",use_last_error=True)
        lib=C.WinDLL("crypt32.dll",use_last_error=True)
        acquire=_bind(trust,"CryptCATAdminAcquireContext2",W.BOOL,C.POINTER(W.HANDLE),
                      C.c_void_p,W.LPCWSTR,C.c_void_p,W.DWORD)
        release=_bind(trust,"CryptCATAdminReleaseContext",W.BOOL,W.HANDLE,W.DWORD)
        member_hash=_bind(trust,"CryptCATAdminCalcHashFromFileHandle2",W.BOOL,W.HANDLE,W.HANDLE,
                          C.POINTER(W.DWORD),C.c_void_p,W.DWORD)
        find=_bind(trust,"CryptCATAdminEnumCatalogFromHash",W.HANDLE,W.HANDLE,C.c_void_p,W.DWORD,
                   W.DWORD,C.POINTER(W.HANDLE))
        details=_bind(trust,"CryptCATCatalogInfoFromContext",W.BOOL,W.HANDLE,C.POINTER(_CatalogPath),W.DWORD)
        drop_catalog=_bind(trust,"CryptCATAdminReleaseCatalogContext",W.BOOL,W.HANDLE,W.HANDLE,W.DWORD)
        validate=_bind(trust,"WinVerifyTrust",C.c_long,W.HANDLE,C.c_void_p,C.POINTER(_TrustData))
        provider=_bind(trust,"WTHelperProvDataFromStateData",C.c_void_p,W.HANDLE)
        signer=_bind(trust,"WTHelperGetProvSignerFromChain",C.c_void_p,C.c_void_p,W.DWORD,W.BOOL,W.DWORD)
        certificate=_bind(trust,"WTHelperGetProvCertFromChain",C.POINTER(_ProviderCertificate),C.c_void_p,W.DWORD)
        name=_bind(lib,"CertGetNameStringW",W.DWORD,C.c_void_p,W.DWORD,W.DWORD,C.c_void_p,W.LPWSTR,W.DWORD)
        context=W.HANDLE()
        subsystem=C.create_string_buffer(UUID("F750E6C3-38EE-11D1-85E5-00C04FC295EE").bytes_le)
        action=C.create_string_buffer(UUID("00AAC56B-CD44-11D0-8CC2-00C04FC295EE").bytes_le)
        self.api.ok(acquire(C.byref(context),subsystem,"SHA256",None,0))
        try:
            length=W.DWORD(0)
            self.api.ok(member_hash(context,handle,C.byref(length),None,0))
            require(length.value==32,ERROR)
            digest=C.create_string_buffer(length.value)
            self.api.ok(member_hash(context,handle,C.byref(length),digest,0))
            require(length.value==32,ERROR)
            catalog=find(context,digest,length.value,0,None)
            require(bool(catalog),ERROR)
            try:
                location=_CatalogPath()
                location.size=C.sizeof(location)
                self.api.ok(details(catalog,C.byref(location),0))
                cat=PureWindowsPath(location.path)
                require(cat.is_relative_to(_CATALOG_ROOT) and cat.suffix.casefold()==".cat",ERROR)
                with self.api.ancestors(str(cat)), self.api.opened(str(cat),share=1) as cat_handle:
                    initial=self.api.state(cat_handle,str(cat))
                    require(not initial["directory"] and not initial["symlink"],ERROR)
                    before=self.acl(cat_handle)
                    tagged=_CatalogInfo(C.sizeof(_CatalogInfo),0,str(cat),digest.raw.hex().upper(),
                                        str(path),handle,C.cast(digest,C.c_void_p),length.value,None,context)
                    # Use the OS trust provider and cached trust information. No network is opened.
                    verification=_TrustData(size=C.sizeof(_TrustData),ui=2,revocation=1,choice=2,
                        catalog_info=C.cast(C.pointer(tagged),C.c_void_p),action=1,flags=0x1080)
                    try:
                        require(validate(None,action,C.byref(verification))==0 and verification.state,ERROR)
                        state=provider(verification.state)
                        require(state,ERROR)
                        verified=signer(state,0,False,0)
                        require(verified,ERROR)
                        cert=certificate(verified,0)
                        require(bool(cert) and cert.contents.cert,ERROR)
                        org=C.create_unicode_buffer(128)
                        oid=C.c_char_p(b"2.5.4.10")
                        require(1<name(cert.contents.cert,3,0,oid,org,len(org))<=len(org)
                                and org.value=="Microsoft Corporation",ERROR)
                    finally:
                        if verification.state:
                            verification.action=2
                            require(validate(None,action,C.byref(verification))==0,ERROR)
                    require(self.api.state(cat_handle,str(cat))==initial and self.acl(cat_handle)==before,ERROR)
                return True
            finally:
                self.api.ok(drop_catalog(context,catalog,0))
        finally:
            self.api.ok(release(context,0))


@contextmanager
def hold_verified_system_powershell(files, path, *, trust=None):
    """Verify the System32 file by handle and bind its pathname until exit."""
    require(type(path) is str and path == str(_SYSTEM32), ERROR)
    api = files.api
    trust = NativeShellTrust(api) if trust is None else trust
    with ExitStack() as stack:
        held = []
        for directory in reversed(_SYSTEM32.parents):
            if len(directory.parts) == 1:
                continue
            name = str(directory)
            handle = stack.enter_context(api.opened(name, access=0x20080, share=1))
            state = api.state(handle, name)
            require(state["directory"] and not state["symlink"], ERROR)
            api.check_final_path(handle, name, exact=True)
            held.append((handle, name, state, trust.acl(handle)))

        image = stack.enter_context(api.opened(path, access=0x80020000, share=1))
        state = api.state(image, path)
        require(not state["directory"] and not state["symlink"], ERROR)
        api.check_final_path(image, path, exact=True)
        security = trust.acl(image, system_image=True)
        with files._stream_handle(image) as stream:
            check_machine(stream, state["size"], "x64", error=ERROR)
        require(trust.microsoft_catalog(image, _SYSTEM32) is True, ERROR)

        def confirm_image():
            for handle, name, expected, acl in held:
                require(api.state(handle, name) == expected and trust.acl(handle) == acl, ERROR)
                api.check_final_path(handle, name, exact=True)
            require(api.state(image, path) == state and trust.acl(image, system_image=True) == security, ERROR)
            api.check_final_path(image, path, exact=True)
            with api.opened(path, share=1) as current:
                require(api.state(current, path) == state, ERROR)
                api.check_final_path(current, path, exact=True)

        try:
            confirm_image()
            yield confirm_image
        finally:
            confirm_image()
