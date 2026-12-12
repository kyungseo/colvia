"""Hold signed portable image and private config inputs for native Windows Codex startup."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from hashlib import sha256

from ..codec import RecordError, require
from ..execution import schema
from .windows_codex_scoped_startup import WindowsCodexScope
from .windows_codex_scoped_startup import NativeStartupInputs, local
from .windows_codex_versions import FIXED_VERSION, build
from .windows_codex_startup_channel import _CLOSURE, open_windows_startup_job

_RECEIPT = '76cc2a865ce24b76a28a7c68ce9d4eaf2451a4e54f7f0129930abaa6f62da2e8'
PORTABLE = {architecture: build(architecture).core for architecture in ('x64','arm64')}
PORTABLE_DIGEST = {architecture: build(architecture).inventory_sha256() for architecture in PORTABLE}
PORTABLE_INVENTORY_SHA256 = PORTABLE_DIGEST['x64']
_MACHINE = {'x64': b'\x64\x86', 'arm64': b'\x64\xaa'}
_ERROR = 'scoped-git-codex-native-inputs-unproven'


@dataclass(frozen=True)
class StartupBoundaryObservation:
    """Produced by a separately qualified host observer under its live lease."""
    launch_sha256: str
    isolated_configuration_sha256: str
    scope_canary_sha256: str
    active_configuration_isolation: bool
    effective_file_scope_observed: bool
    spawned_processes_closed: bool

    def admit(self,launch):
        require(self.launch_sha256==launch.digest() and
                self.active_configuration_isolation is True and
                self.effective_file_scope_observed is True and
                self.spawned_processes_closed is True,_ERROR)
        schema.sha(self.isolated_configuration_sha256)
        schema.sha(self.scope_canary_sha256)


def check_machine(stream, amount, architecture, error=_ERROR):
    head=stream.read(64)
    offset=int.from_bytes(head[60:64],'little')
    require(len(head)==64 and head.startswith(b'MZ') and 64<=offset<=amount-24,error)
    stream.seek(offset)
    require(stream.read(6)==b'PE\0\0'+_MACHINE[architecture],error)
    stream.seek(0)


def checked_content(stream,amount,digest,*,image,architecture='x64'):
    if image:
        check_machine(stream,amount,architecture)
    hash_stream=sha256()
    remaining=amount
    while remaining:
        block=stream.read(min(remaining,1024*1024))
        require(0<len(block)<=remaining,_ERROR)
        hash_stream.update(block)
        remaining-=len(block)
    require(not stream.read(1) and hash_stream.hexdigest()==digest,_ERROR)


@contextmanager
def hold_native_file(files,path,amount,digest,*,image=False,private=False,architecture='x64'):
    api=files.api
    name=str(path)
    with api.ancestors(name),api.opened(name,access=0x80020000,share=1) as handle:
        initial=api.state(handle,name)
        api.check_final_path(handle,name,exact=True)
        require(not initial['directory'] and not initial['symlink'] and
                initial['links']==1 and initial['size']==amount,_ERROR)
        if private:
            api.private(handle)
        with files._stream_handle(handle) as raw:
            checked_content(raw,amount,digest,image=image,architecture=architecture)
        try:
            yield initial['identity']
        finally:
            require(api.state(handle,name)==initial,_ERROR)
            api.check_final_path(handle,name,exact=True)


@contextmanager
def hold_package_search_path(files, directory, *, search_member=None, architecture='x64'):
    if search_member is not None:
        from .windows_codex_search import hold_verified_search_member

        with hold_verified_search_member(files,directory,search_member,architecture=architecture) as exact:
            yield exact
        return
    # Codex prepends this package directory even with the sanitized launch PATH.
    # The current Windows qualification has no signed helper for this directory.
    # A fixed runtime can omit it; an installed package cannot silently add it.
    from .windows_observation import Observer

    if files.exists(directory):
        observer = Observer(files=files)
        with observer.opened(directory) as (_,state):
            require(state['directory'] and not observer.names(directory,2),
                    'scoped-git-codex-search-path-unverified')
            yield
            require(not observer.names(directory,2),'scoped-git-codex-search-path-unverified')
    else:
        yield
        require(not files.exists(directory),'scoped-git-codex-search-path-unverified')


class WindowsCodexNativeStartup:
    def __init__(self,files,qualified_boundary,*,architecture='x64',search_member=None):
        require(architecture in PORTABLE,_ERROR)
        self.architecture=architecture
        self.files=files
        self.qualified_boundary=qualified_boundary
        self.search_member=search_member

    def _pin_private_directory(self, pins, path):
        api = self.files.api
        canonical = str(path)
        pins.enter_context(api.ancestors(canonical))
        handle = pins.enter_context(api.opened(canonical,access=0x20080,share=3))
        require(api.state(handle,canonical)['directory'],_ERROR)
        api.private(handle,directory=True)
        api.check_final_path(handle,canonical,exact=True)

    @contextmanager
    def hold_home(self, home):
        home = local(str(home))
        with ExitStack() as pins:
            try:
                self._pin_private_directory(pins,home)
                pins.enter_context(hold_native_file(self.files,home/'config.toml',0,
                                                    sha256(b'').hexdigest(),private=True))
            except FileNotFoundError as error:
                raise RecordError('scoped-git-codex-managed-home-required') from error
            yield

    @contextmanager
    def hold_runtime(self, executable, home, *, version=FIXED_VERSION, verified_runtime=None):
        executable, home = local(str(executable)), local(str(home))
        root = executable.parent.parent
        require(executable==root/'bin'/'codex.exe',_ERROR)
        with ExitStack() as pins:
            row = verified_runtime or build(self.architecture,version)
            require(row.architecture == self.architecture and row.version == version, _ERROR)
            for relative,amount,digest in row.core:
                path=local(str(root.joinpath(*relative.split('/'))))
                pins.enter_context(hold_native_file(self.files,path,amount,digest,
                    image=path.suffix=='.exe',architecture=self.architecture))
            with self.hold_home(home), hold_package_search_path(
                    self.files,root/'codex-path',search_member=self.search_member,
                    architecture=self.architecture) as search_identity:
                yield search_identity

    @contextmanager
    def hold_inputs(self,launch):
        """Pin exact portable and private inputs without observing or starting Codex."""
        require(launch.architecture==self.architecture and
                launch.native_inventory_sha256==launch.runtime.inventory_sha256() and
                getattr(launch,'search_member',None)==self.search_member,_ERROR)
        options = {'version':launch.runtime.version} if launch.runtime.version!=FIXED_VERSION else {}
        if getattr(launch,'verified_runtime',None) is not None:
            options['verified_runtime'] = launch.verified_runtime
        with self.hold_runtime(launch.executable,launch.home,**options) as search_identity, ExitStack() as pins:
            for path in (launch.edit,launch.scratch):
                self._pin_private_directory(pins,path)
            yield search_identity

    @contextmanager
    def hold(self,launch):
        # The earlier startup-only signing receipt applies to its x64 inventory.
        require(self.architecture=='x64' and self.qualified_boundary is not None,_ERROR)
        with self.hold_inputs(launch), ExitStack() as pins:
            # Private file ACLs and handle pins prove path/byte continuity.
            # A separate observer proves actual settings discovery isolation and
            # same-profile effects. Do not infer either from the input files.
            observation=pins.enter_context(self.qualified_boundary(launch))
            require(type(observation) is StartupBoundaryObservation,_ERROR)
            observation.admit(launch)
            yield NativeStartupInputs(launch.digest(),launch.engine_sha256,launch.native_inventory_sha256,launch.runtime.version,
                _RECEIPT,observation.isolated_configuration_sha256,observation.scope_canary_sha256)

    @contextmanager
    def open_owned(self,argv,cwd,environment,*,seconds=30,before_resume=None,protected_scope=None):
        if protected_scope is None:
            with open_windows_startup_job(argv,cwd,environment,seconds=seconds,before_resume=before_resume,
                                          architecture=self.architecture) as channel:
                yield channel
            return
        from .windows_codex_protected_host import ProtectedHost
        require(type(protected_scope) is WindowsCodexScope and protected_scope.code_mode_host is True
                and protected_scope.architecture==self.architecture and callable(before_resume)
                and (self.architecture=='x64' or protected_scope.file_worker)
                and argv==protected_scope.argv() and cwd==str(protected_scope.edit)
                and environment==dict(protected_scope.environment),_ERROR)
        channel=None
        try:
            with ExitStack() as resources:
                broker=ProtectedHost(self.files,protected_scope,resources)
                with open_windows_startup_job((*argv,'--code-mode-host',broker.url),cwd,environment,
                                              seconds=seconds,before_resume=before_resume,architecture=self.architecture,
                                              protected_host=broker) as channel:
                    yield channel
        finally:
            # Retiring the AppContainer profile is part of closing this scope.
            if channel is not None and channel.owned_closure_proven:
                channel.owned_closure_proven=broker.report.get('appcontainer_profile_removed') is True
                require(channel.owned_closure_proven,_CLOSURE)
