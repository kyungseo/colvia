"""Native Windows Codex runner selected only by the installed qualification table."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from hashlib import sha256

from ..codec import RecordError, require
from ..effects import guard
from ..execution import schema
from ..records import link
from ..scoped_git_records import validate_codex_launch
from .windows_codex_first_work import has_pre_resume_observer
from .windows_codex_managed_start import start_reserved_codex
from .windows_codex_native_inputs import PORTABLE_DIGEST, WindowsCodexNativeStartup
from .windows_codex_scoped_startup import PROFILE, compatible_installation_family, local, recorded_installation
from .windows_codex_versions import FIXED_VERSION, build, installed_version_tuple
from .windows_codex_sealed_check import (CodexCheckBinding, RecordedCodexCheckBinding, _CodexChecker,
                                         check_codex, sealed_input_digest)
from .windows_scoped_git import _host_env, _ARM64_MXC, _MXC

_UNQUALIFIED = 'scoped-git-release-unqualified'


@dataclass(frozen=True)
class QualifiedCodex:
    """Release-authored evidence and the reviewed native observer implementation."""

    evidence_sha256: str
    checker_sha256: str
    observe: object
    architecture: str = 'x64'
    protected_code_mode: bool = False
    colvia_file_worker: bool = False
    pseudonym_provider: object = None
    owned_check_factory: object = None
    runtime_version: str = FIXED_VERSION

    def validate(self):
        schema.sha(self.evidence_sha256)
        schema.sha(self.checker_sha256)
        build(self.architecture,self.runtime_version)
        require(has_pre_resume_observer(self.observe) and type(self.protected_code_mode) is bool, _UNQUALIFIED)
        require(type(self.colvia_file_worker) is bool and
                (not self.colvia_file_worker or self.protected_code_mode),_UNQUALIFIED)
        if self.protected_code_mode:
            from .windows_codex_native_observer import NativeToolObserver

            require(type(self.observe) is NativeToolObserver, _UNQUALIFIED)
        if self.architecture == 'arm64':
            require(self.protected_code_mode and self.colvia_file_worker, _UNQUALIFIED)
        if self.pseudonym_provider is not None:
            require(self.protected_code_mode and self.colvia_file_worker and
                    (self.architecture == 'arm64' or
                     (self.architecture == 'x64' and callable(self.owned_check_factory))), _UNQUALIFIED)
            try:
                from .windows_pptx_pseudonym_provider import open_pptx_provider
            except ImportError as error:
                raise RecordError(_UNQUALIFIED) from error
            require(self.pseudonym_provider is open_pptx_provider, _UNQUALIFIED)

        if self.owned_check_factory is not None:
            require(self.architecture == 'x64' and self.protected_code_mode and self.colvia_file_worker and
                    callable(self.owned_check_factory), _UNQUALIFIED)

    def tools(self):
        return {'agent':build(self.architecture,self.runtime_version).engine_sha256,
                'mxc':_ARM64_MXC if self.architecture=='arm64' else _MXC,
                'checker':self.checker_sha256}


class ManagedCodexRunner:
    supports_expanded_plan = True  # A single existing file is recorded as managed v4.
    expands_multiple_edits = True

    def __init__(self, entry, service, qualification, scope):
        self.entry, self.service, self.qualification, self.scope = entry, service, qualification, scope
        self.home = Path(entry.home.root) / 'codex-home'

    @contextmanager
    def _verified_runtime(self, tools):
        fixed = build(self.qualification.architecture,self.qualification.runtime_version)
        from ..protected_tools import ProtectedTools

        fixed_image = tools['agent']['sha256'] == fixed.engine_sha256
        native_install = getattr(self.entry.home,'os_name',None) == 'windows'
        if fixed_image and not native_install:
            yield None, None
            return
        supplied = ProtectedTools(self.entry,'codex',self.qualification.pseudonym_provider is not None)
        if fixed_image and not supplied.uses_installed_codex(tools):
            yield None, None
            return
        require(supplied.uses_installed_codex(tools),_UNQUALIFIED)
        with supplied.hold_verified_codex(tools['agent']) as verified:
            yield verified

    def inspect_tools(self, tools):
        from ..protected_tools import ProtectedTools

        if getattr(self.entry.home,'os_name',None) is not None:
            pseudonym = self.qualification.pseudonym_provider is not None
            ProtectedTools(self.entry,'codex',pseudonym).verify_selected(tools)
        files = self.service.authority.files
        native = WindowsCodexNativeStartup(files, qualified_boundary=None,
                                           architecture=self.qualification.architecture)
        with native.hold_home(self.home), self._verified_runtime(tools) as (runtime, _):
            options = {'verified_runtime':runtime} if runtime is not None else {}
            checker = _CodexChecker(files, self.qualification.checker_sha256, self.home,
                                    architecture=self.qualification.architecture, **options)
            return checker.inspect_tools(tools)

    def inspect_start_tools(self, tools, *, previous_session=None, installed_selection=False):
        """Select and inspect a concrete installed version for this reservation."""
        if getattr(self.entry.home,'os_name',None) != 'windows':
            return None
        from ..protected_tools import ProtectedTools
        from ..scoped_git import tool_identity
        from .windows_protected_tool_sources import installed_codex_version

        supplied = ProtectedTools(self.entry,'codex',self.qualification.pseudonym_provider is not None)
        if not supplied.uses_installed_codex(tools):
            return None
        arch = self.qualification.architecture
        original = tools['agent']
        family, minimum = recorded_installation(original['path'],arch)
        require(installed_codex_version(Path(original['path']).parent.parent,arch) is not None,
                'scoped-git-codex-runtime-version-unqualified')
        previous_family = family
        if previous_session is not None:
            previous = previous_session.get('codex_launch')
            validate_codex_launch(previous)
            previous_family, previous_version = recorded_installation(previous['path'],arch)
            require(compatible_installation_family(family,previous_family,installed_selection=installed_selection) and
                    previous_version == installed_version_tuple(previous['version']) and
                    previous_session.get('agent_version') == previous['version'] and
                    previous_session.get('protected') is True and previous_session.get('closed') is True and
                    previous_session.get('child') == 'closed',
                    'scoped-git-codex-runtime-image-unproven')
            minimum = max(minimum,previous_version)
        selected = supplied.current_verified_codex()
        require(selected is not None,'scoped-git-codex-runtime-changed')
        selected_family, version = recorded_installation(selected['path'],arch)
        require(compatible_installation_family(family,selected_family,installed_selection=installed_selection,live=True)
                and (previous_family == family or compatible_installation_family(
                    previous_family,selected_family,installed_selection=installed_selection,live=True))
                and version == installed_version_tuple(selected['version']) and version >= minimum,
                'scoped-git-codex-runtime-version-unqualified')
        agent = tool_identity(selected['path'],role='agent')
        require(local(agent['path']) == local(selected['path']) and agent['sha256'] == selected['sha256'],
                'scoped-git-codex-runtime-changed')
        tools = dict(tools,agent=agent)
        self.inspect_tools(tools)
        return tools

    def start(self, directory, plan, *, run_tools=None):
        tools = plan['tools'] if run_tools is None else run_tools
        if run_tools is None:
            self.inspect_tools(tools)
        else:
            require(tools.keys() == plan['tools'].keys() and
                    all(tools[role] == plan['tools'][role] for role in ('checker','mxc')),
                    _UNQUALIFIED)
        pseudonym = plan.get('pseudonym_grant') is not None
        with self.scope(self.entry,'codex',tools,pseudonym=pseudonym) as approved:
            return start_reserved_codex(self.entry, self.service, directory, plan, tools, approved,
                                        home=str(self.home), host_environment=_host_env(),
                                        observe=self.qualification.observe,
                                        pseudonym_provider=self.qualification.pseudonym_provider,
                                        owned_check_factory=self.qualification.owned_check_factory)

    def check(self, sealed, scratch, plan, inputs):
        pseudonym = plan.get('pseudonym_grant') is not None
        head, chain = self.service.get(plan['work'])
        current, start = chain.get('session'), chain.get('start')
        if (getattr(self.entry.home,'os_name',None) == 'windows' and current is head and
                (getattr(getattr(start,'ref',None),'version',0) in (3,4) or
                 'codex_launch' in current.payload['session'])):
            return self._check_recorded(sealed,scratch,plan,inputs,head,chain)

        @contextmanager
        def qualify(admission, tools):
            with (self.scope(self.entry,'codex',tools,pseudonym=pseudonym) as release,
                  self._verified_runtime(tools) as (verified_runtime, search_member)):
                require(admission['runtime_manifest_sha256'] == release['runtime_manifest_sha256'] and
                        admission['architecture'] == release['architecture'] == self.qualification.architecture,
                        _UNQUALIFIED)
                head, chain = self.service.get(plan['work'])
                current, start, recorded = chain.get('session'), chain.get('start'), chain.get('plan')
                require(current is head and start is not None and recorded is not None and
                        link(current,'previous') == start.ref and recorded.payload == plan,_UNQUALIFIED)
                session = current.payload['session']
                require(session.get('protected') is True and session.get('closed') is True and
                        session.get('child') == 'closed' and session.get('profile') == PROFILE,_UNQUALIFIED)
                for name in ('probe_sha256','binding_sha256','turn_sha256'):
                    schema.sha(session.get(name))
                runtime = verified_runtime or build(
                    release['architecture'],self.qualification.runtime_version)
                run = session.get('codex_launch')
                if verified_runtime is not None:
                    require(run is not None, 'scoped-git-codex-runtime-image-unproven')
                if run is not None:
                    validate_codex_launch(run)
                    require(local(run['path']) == local(tools['agent']['path']) and
                            run['sha256'] == tools['agent']['sha256'] == runtime.engine_sha256 and
                            run['version'] == session.get('agent_version') == runtime.version and
                            run['portable_sha256'] == runtime.inventory_sha256(),
                            'scoped-git-codex-runtime-image-unproven')
                require(('pseudonym' in session) is pseudonym, _UNQUALIFIED)
                if pseudonym:
                    if release['architecture'] == 'x64':
                        require(release.get('owned_scope_check') is True and verified_runtime is not None and
                                search_member is not None and run is not None and 'search_identity_sha256' in run,
                                _UNQUALIFIED)
                    from ..scoped_git_records import pseudonym_receipt, pseudonym_target

                    target, = pseudonym_target(plan['preimages'])
                    proof = session.get('pseudonym')
                    pseudonym_receipt(proof)
                    require(proof['grant_sha256'] == plan['pseudonym_grant'] and
                            proof['edit_sha256'] == sha256(inputs[target]).hexdigest(),_UNQUALIFIED)
                require(session.get('sealed_input_sha256') == sealed_input_digest(inputs),
                        'scoped-git-check-input-changed')

                def verify():
                    self.entry.lease.check()
                    guard(self.service.store)
                    require(self.service.get(plan['work'])[0].ref == head.ref,_UNQUALIFIED)

                verify()
                if verified_runtime is None and getattr(self.entry.home,'os_name',None) == 'windows':
                    from ..protected_tools import ProtectedTools

                    supplied = ProtectedTools(self.entry,'codex',pseudonym)
                    if supplied.uses_installed_codex(tools):
                        search_member = supplied.codex_search_member(tools['agent']['sha256'])
                native_options = {'search_member':search_member} if search_member is not None else {}
                native = WindowsCodexNativeStartup(self.service.authority.files, qualified_boundary=None,
                                                   architecture=self.qualification.architecture,**native_options)
                with ExitStack() as held:
                    try:
                        options = {'version':runtime.version} if runtime.version!=FIXED_VERSION else {}
                        if verified_runtime is not None:
                            options['verified_runtime'] = verified_runtime
                        search_identity = held.enter_context(native.hold_runtime(
                            tools['agent']['path'],str(self.home),**options))
                        recorded_search = session.get('codex_launch',{}).get('search_identity_sha256')
                        require(search_identity == recorded_search, 'scoped-git-codex-runtime-image-unproven')
                    except (FileNotFoundError,NotADirectoryError) as error:
                        raise RecordError('scoped-git-codex-runtime-changed') from error
                    except RecordError as error:
                        if error.code == 'scoped-git-codex-native-inputs-unproven':
                            raise RecordError('scoped-git-codex-runtime-changed') from error
                        raise
                    yield CodexCheckBinding(release['runtime_manifest_sha256'],
                                           runtime.inventory_sha256(),self.qualification.checker_sha256,
                                           str(self.home),runtime.version,verified_runtime)
                    verify()

        return check_codex(self.service.authority.files, sealed, scratch, plan, inputs, qualify=qualify)

    def _check_recorded(self, sealed, scratch, plan, inputs, head, chain):
        from ..protected_tools import ProtectedTools
        from ..recorded_review import _policy, _release, require_submit_release
        from ..scoped_git_records import pseudonym_receipt, pseudonym_target
        from .windows_codex_recorded_review import verify_closed_session

        recorded = chain['plan']
        require(recorded.payload == plan,_UNQUALIFIED)
        admission = plan['admission']
        key = ('windows',self.qualification.architecture,'codex')
        manifest = admission['runtime_manifest_sha256']
        pseudonym = 'pseudonym_grant' in plan

        with self.entry.lease.hold():
            slot = require_submit_release(self.entry,plan)
            profile, pins = _policy(_release(self.entry,manifest),key)
            session = verify_closed_session(self.entry,self.service,chain,key=key,profile=profile,pins=pins)
            require(session.get('sealed_input_sha256') == sealed_input_digest(inputs),
                    'scoped-git-check-input-changed')
            if pseudonym:
                target, = pseudonym_target(plan['preimages'])
                proof = session['pseudonym']
                pseudonym_receipt(proof)
                require(proof['grant_sha256'] == plan['pseudonym_grant'] and
                        proof['edit_sha256'] == sha256(inputs[target]).hexdigest(),_UNQUALIFIED)
            options = {'slot_override':slot} if slot is not None else {}
            supplied = ProtectedTools(self.entry,'codex',pseudonym,**options)
            native = WindowsCodexNativeStartup(self.service.authority.files,qualified_boundary=None,
                                               architecture=key[1])

            def verify():
                self.entry.lease.check()
                guard(self.service.store)
                require(self.service.get(plan['work'])[0].ref == head.ref,_UNQUALIFIED)

            @contextmanager
            def qualify(admitted, tools):
                require(admitted == admission and tools == plan['tools'],_UNQUALIFIED)
                with native.hold_home(self.home):
                    verify()
                    supplied.verify_foundation(tools)
                    yield RecordedCodexCheckBinding(manifest,pins['checker'],pins['mxc'],str(self.home))
                    supplied.verify_foundation(tools)
                    verify()
                    require(require_submit_release(self.entry,plan) == slot,_UNQUALIFIED)

            return check_codex(self.service.authority.files,sealed,scratch,plan,inputs,qualify=qualify)
