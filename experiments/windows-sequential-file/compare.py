"""Isolated, sequential regular-file microbenchmark. Run with an already verified x64 runtime."""
import argparse
import ctypes as C
from ctypes import wintypes as W
from contextlib import ExitStack, contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import platform
import sys
from time import perf_counter
from zipfile import ZipFile

LIMIT = 2 * 1024**3
BODY = b'export const synthetic = "colvia ordinary Work";\n'
HERE = Path(__file__).resolve().parent
ERRORS = {-1:'windows-local-ntfs-required', -2:'windows-reparse-or-changing-file',
          -3:'windows-final-path-mismatch', -4:'windows-parent-not-directory',
          -5:'file-observation-changed', -6:'observation-byte-limit', -8:'unsupported-input'}

class Name(C.Structure):
    _fields_ = [('p', C.c_void_p), ('length', C.c_size_t)]

class NativeState(C.Structure):
    _fields_ = [('volume', C.c_uint64), ('identifier', C.c_ubyte*16), ('creation', C.c_int64),
                ('write', C.c_int64), ('change', C.c_int64), ('size', C.c_int64),
                ('links', C.c_uint32), ('directory', C.c_ubyte), ('symlink', C.c_ubyte)]

def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream,'sha256').hexdigest()

def run(args):
    pins=json.loads((HERE/'probe-inputs.json').read_bytes())
    if (sys.platform!='win32' or platform.machine().upper()!='AMD64' or
        os.getenv('USERNAME','').casefold()!=pins['standard_account'].casefold() or C.windll.shell32.IsUserAnAdmin() or
        not sys.flags.isolated or not sys.dont_write_bytecode or digest(Path(sys.executable))!=pins['python_sha256']):
        raise RuntimeError('Designated x64 standard account and isolated runtime required')
    verified_at=perf_counter()
    dll_digest=digest(args.dll)
    verify_seconds=perf_counter()-verified_at
    if digest(args.package)!=pins['package_sha256'] or dll_digest!=pins['dll_sha256']:
        raise RuntimeError('Input pin mismatch')
    with ZipFile(args.package) as z:
        if json.loads(z.read('manifest.json'))['release']!=pins['release']:
            raise RuntimeError('Unexpected release')
    import_at=perf_counter()
    sys.path.insert(0, str(args.package.resolve())+'/lib')
    from colvia.platforms.windows_observation import Observer
    from colvia.codec import RecordError, require
    obs=Observer()
    api=obs.api
    import_seconds=perf_counter()-import_at
    read_fn=C.CFUNCTYPE(C.c_int64,W.HANDLE,C.c_int64,C.POINTER(C.c_int64))
    eq_fn=C.CFUNCTYPE(C.c_int32,C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t)

    @eq_fn
    def equal(a,n,b,m):
        try:
            return int(C.wstring_at(a,n).casefold()==C.wstring_at(b,m).casefold())
        except Exception:
            return 0

    def contents(handle):
        h=sha256()
        used=0
        with obs.files._stream_handle(handle) as stream:
            while block:=stream.read(1024*1024):
                used+=len(block)
                require(used<=LIMIT,'observation-byte-limit')
                h.update(block)
        return used,h.hexdigest()

    def product(path,spell):
        with obs.opened(path,opaque=True,spellings=spell) as (_,info):
            entry,_=obs.regular(path,info,limit=LIMIT,cancelled=lambda:False,spellings=spell)
        return info['identity'],entry['sha256']

    # This baseline uses the same OS queries, with direct ctypes and explicit cleanup.
    # Prepared Python strings below and FFI marshaling in the Rust leg are timed.
    def minimum(path,spell):
        ancestors=[spell(p) for p in reversed(path.parents)]
        name=spell(path)
        drive=ancestors[0]
        @contextmanager
        def opened(p,access,share):
            h=api.CreateFileW(p,access,share,None,3,0x02200000,None)
            if h==api.invalid:
                raise C.WinError(C.get_last_error())
            try:
                yield h
            finally:
                api.close(h)
        def state(h,p,opaque=False):
            fs=C.create_unicode_buffer(32)
            api.ok(api.GetVolumeInformationByHandleW(h,None,0,None,None,None,fs,len(fs)))
            require(fs.value=='NTFS' and api.GetDriveTypeW(drive)==3,'windows-local-ntfs-required')
            tag,idx,st,basic=api.Tag(),api.Id(),api.Standard(),api.Basic()
            for k,obj in ((9,tag),(18,idx),(1,st),(0,basic)):
                api.ok(api.GetFileInformationByHandleEx(h,k,C.byref(obj),C.sizeof(obj)))
            link=bool(tag.attributes&0x400)
            require(not st.deleted and tag.attributes==basic.attributes and
                    ((not link and not tag.tag) or (link and opaque and tag.tag==0xa000000c)),
                    'windows-reparse-or-changing-file')
            buf=C.create_unicode_buffer(260)
            n=api.GetFinalPathNameByHandleW(h,buf,len(buf),0)
            if n>=len(buf):
                buf=C.create_unicode_buffer(32768)
                n=api.GetFinalPathNameByHandleW(h,buf,len(buf),0)
            v=buf.value
            require(0<n<len(buf) and v.startswith('\\\\?\\') and v[4:].casefold()==p.casefold(),
                    'windows-final-path-mismatch')
            return ((idx.volume,bytes(idx.identifier).hex(),basic.creation),bool(st.directory),
                    link,st.size,st.links,basic.write,basic.change)
        @contextmanager
        def leaf(read):
            with ExitStack() as stack:
                for p in ancestors:
                    h=stack.enter_context(opened(p,0x20080,3))
                    require(state(h,p)[1],'windows-parent-not-directory')
                h=stack.enter_context(opened(name,0x80000080 if read else 0x80,1))
                before=state(h,name,not read)
                yield h,before
                require(state(h,name,not read)==before,'file-observation-changed')
        with leaf(False) as (_,outer):
            require(not outer[1] and not outer[2] and outer[3]<=LIMIT,'observation-byte-limit')
            with leaf(True) as (h,inner):
                require(inner==outer,'file-observation-changed')
                used,sha=contents(h)
            require(used==outer[3],'file-observation-changed')
        return outer[0],sha

    started=perf_counter()
    dll=C.CDLL(str(args.dll.resolve()),winmode=0x800)
    dll.probe.argtypes=(C.POINTER(Name),C.c_size_t,C.c_int64,read_fn,eq_fn,C.POINTER(NativeState))
    dll.probe.restype=C.c_int64
    load_seconds=perf_counter()-started
    outcome=[]
    @read_fn
    def read_body(handle,size,used):
        try:
            n,sha=contents(handle)
            used[0]=n
            outcome.append(sha)
            return 0
        except BaseException as exc:
            outcome.append(exc)
            return -9
    def native(path,spell):
        texts=[spell(p) for p in (*reversed(path.parents),path)]
        buffers=[C.create_unicode_buffer(t) for t in texts]
        names=(Name*len(texts))(*(Name(C.addressof(b),C.sizeof(b)//2-1) for b in buffers))
        state=NativeState()
        outcome.clear()
        rc=dll.probe(names,len(names),LIMIT,read_body,equal,C.byref(state))
        if rc==-9:
            raise outcome[0]
        if rc>0: raise C.WinError(rc)
        if rc<0: raise RecordError(ERRORS[rc])
        return (state.volume,bytes(state.identifier).hex(),state.creation),outcome[0]

    root=args.root.resolve()
    if root.parent!=Path(os.environ['LOCALAPPDATA']).resolve() or root.name!='cv064-seq-fixture' or root.exists():
        raise RuntimeError('Fresh isolated synthetic LOCALAPPDATA root required')
    deadline=perf_counter()+args.max_seconds
    def check_time():
        if perf_counter() >= deadline:
            raise TimeoutError('Synthetic file comparison time limit reached')
    root.mkdir()
    created=[]
    made_dirs=set()
    def create_dir(p):
        if p in made_dirs or p==root: return
        create_dir(p.parent)
        p.mkdir()
        made_dirs.add(p)
    def outcome_code(fn,path):
        try: fn(path,api.observation_spellings())
        except OSError as err: return ['os',err.winerror]
        except RecordError as err: return ['check',err.code]
        return ['ok']
    methods={'python':product,'ctypes':minimum,'rust':native}
    try:
        for i in range(10000):
            check_time()
            path=root/f'g{i//500:04d}'/f'd{i//5:04d}'/f'f{i:06d}.ts'
            create_dir(path.parent)
            with path.open('xb') as f:
                created.append(path)
                f.write(BODY)
        with args.output.open('x',encoding='utf8') as output:
            def record(x):
                output.write(json.dumps(x)+'\n')
                output.flush()
            record({'environment':'isolated synthetic Windows x64','expected_body_sha256':sha256(BODY).hexdigest()})
            for kind in ('missing','sharing'):
                with ExitStack() as stack:
                    path=created[0]
                    if kind=='missing': path=path.with_name('absent.ts')
                    else: stack.enter_context(api.opened(path,access=0x80000000,share=0))
                    outcomes={k:outcome_code(f,path) for k,f in methods.items()}
                    record({kind:outcomes})
                    if any(v!=['os',2 if kind=='missing' else 32] for v in outcomes.values()):
                        raise RuntimeError('Refusal mismatch')
            for f in methods.values():
                spell=api.observation_spellings()
                for path in created[:320]: f(path,spell)
            expected=None
            expected_body=sha256(BODY).hexdigest()
            for order in (('python','ctypes','rust'),('ctypes','rust','python'),('rust','python','ctypes')):
                for k in order:
                    f=methods[k]; spell=api.observation_spellings(); combined=sha256()
                    started=perf_counter()
                    for path in created:
                        check_time()
                        identity,body=f(path,spell)
                        if body!=expected_body:
                            raise RuntimeError('Unexpected synthetic file contents')
                        combined.update(repr((identity,body)).encode('ascii'))
                    value=combined.hexdigest()
                    record({'method':k,'files':len(created),'seconds':perf_counter()-started,
                            'identity_body_sha256':value,'dll_load_s':load_seconds,'dll_sha256_s':verify_seconds,'product_import_s':import_seconds})
                    if expected is not None and expected!=value: raise RuntimeError('Different file results')
                    expected=value
    finally:
        for path in reversed(created): path.unlink()
        for path in sorted(made_dirs,key=lambda p:-len(p.parts)): path.rmdir()
        root.rmdir()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for option in ('root','package','dll','output'): parser.add_argument('--'+option,type=Path,required=True)
    parser.add_argument('--max-seconds',type=int,default=1800)
    run(parser.parse_args())
