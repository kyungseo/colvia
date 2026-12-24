"""Startup-only bridge from a verified scoped Work reservation to Codex r3.

This module has no CLI route or qualified release entry. Its result deliberately
has no Work session payload. For native observation the release must supply a
qualified boundary and a separately provisioned managed Codex home.
"""
from contextlib import contextmanager
from pathlib import Path

from ..codec import RecordError, require
from ..effects import guard
from ..execution import schema
from ..managed_entry import current_platform
from ..records import link
from ..scoped_git import ScopedGitWork
from ..scoped_git_records import PSEUDONYM_PLANS, filename, namespace_only, new_parents, scoped_paths
from ..scoped_git_release import qualified_scope
from ..worker_records import native_identity_kind
from .windows_codex_native_inputs import PORTABLE_DIGEST, WindowsCodexNativeStartup
from .windows_codex_versions import CodexBuild, build_for_engine
from .windows_codex_scoped_startup import (ENGINE_SHA_BY_ARCHITECTURE, PROFILE, local, prepare_scope,
                                          compatible_installation_family, recorded_installation, scoped_startup)

_ERROR = 'scoped-git-codex-approved-start-unproven'


def _ref(obj, kind, *, version=None):
    ref = obj.ref
    require(ref.kind == 'scoped-git.'+kind and (version is None or ref.version==version),_ERROR)
    return ref


def _protected_roots(topology, authority):
    # Exclude the live project, Git metadata, and records. The enclosing
    # authority directory can contain the separate, already-pinned edit root.
    paths = [local(str(location.path)) for location in (topology.root,topology.common,topology.gitdir)]
    paths += [authority/name for name in ('active.json','stores','lifecycle','effects','effect.lock','pseudonym-work')]
    return tuple(dict.fromkeys(paths))


@contextmanager
def _hold_reservation_directory(files, directory, expected):
    require(native_identity_kind(expected)=='windows',_ERROR)
    api = files.api
    path = str(directory)
    with api.ancestors(path), api.opened(path,access=0x20080,share=3) as handle:
        facts = api.state(handle,path)
        require(facts['directory'] and list(facts['identity'])==expected,_ERROR)
        api.private(handle,directory=True)
        api.check_final_path(handle,path,exact=True)
        try:
            yield
        finally:
            current = api.state(handle,path)
            require(current['directory'] and current['identity']==facts['identity'],_ERROR)
            api.check_final_path(handle,path,exact=True)


class _TrackedStartup:
    def __init__(self,native):
        self.native = native
        self.requested = False
        self.channel = None

    def hold(self,launch):
        return self.native.hold(launch)

    @contextmanager
    def open_owned(self,*args):
        self.requested = True
        with self.native.open_owned(*args) as channel:
            self.channel = channel
            yield channel

    def child_status(self):
        if not self.requested:
            return 'not-launched'
        if self.channel is not None and self.channel.owned_closure_proven is True:
            return 'closed'
        return 'unknown'


def _approved_reservation(service, work, expected_sha256, *, inspection_manifest_sha256=None, verified_runtime=None,
                          architecture='x64', allow_revision=False, execution_tools=None):
    head, chain = service.get(work)
    plan, decision = chain.get('plan'), chain.get('approval')
    require(head is chain.get('start') and head.ref.sha256==expected_sha256
            and plan is not None and decision is not None,_ERROR)
    require(architecture in ENGINE_SHA_BY_ARCHITECTURE,_ERROR)
    revision = chain.get('revision')
    predecessor = None
    plan_ref = _ref(plan,'plan')
    if revision is not None:
        require(allow_revision and plan_ref.version in (4,5,*PSEUDONYM_PLANS),_ERROR)
        _ref(revision,'revision',version=1)
        require(link(revision,'approval') == decision.ref,_ERROR)
        predecessor, _ = service.revision_predecessor(revision,decision)
    start_version = (4 if revision is not None else 3) if head.ref.version in (3,4) else (
        2 if revision is not None else 1)
    _ref(head,'start',version=start_version)
    _ref(decision,'approval')
    if plan_ref.version != 1:
        # Version 4 can be read against an already verified slot. The actual
        # startup observation stays on the previously reviewed version 1 path.
        require(plan_ref.version in (4,5,*PSEUDONYM_PLANS) and inspection_manifest_sha256 is not None,_ERROR)
        require(plan_ref.version not in PSEUDONYM_PLANS or architecture == 'arm64' or
                (architecture == 'x64' and verified_runtime is not None), _ERROR)
        require(plan.payload.get('admission') == {
            'agent':'codex','os':'windows','architecture':architecture,'profile':PROFILE,
            'runtime_manifest_sha256':inspection_manifest_sha256,
        },_ERROR)
        preimages = plan.payload.get('preimages')
        require(type(preimages) is dict and (len(preimages) == 1 or plan_ref.version == 5),_ERROR)
        if plan_ref.version == 5:
            require(not new_parents(plan.payload['ancestors']) and
                    set(preimages) == set(plan.payload['changes']), _ERROR)
            scoped_paths([*preimages,*plan.payload['inputs']])
    previous = revision if revision is not None else decision
    require(link(head,'previous')==previous.ref and link(decision,'previous')==plan.ref
            and plan.payload['work']==work,_ERROR)
    original = plan.payload['tools']
    actual = original if execution_tools is None else execution_tools
    require(actual.keys() == original.keys() and
            all(actual[role] == original[role] for role in ('checker','mxc') if role in original),_ERROR)
    if start_version in (3,4):
        from ..scoped_git_records import tool, validate_codex_launch

        tool(head.payload.get('execution_agent'))
        require('fixed_agent' not in plan.payload and type(verified_runtime) is CodexBuild and
                head.payload['execution_agent'] == actual['agent'] and
                (plan.payload.get('agent_selection') == 'installed' or actual == original),_ERROR)
        installed_selection = plan.payload.get('agent_selection') == 'installed'
        previous_family, minimum = recorded_installation(original['agent']['path'],architecture)
        prior_family = previous_family
        actual_family, version = recorded_installation(actual['agent']['path'],architecture)
        if predecessor is not None:
            prior = service.obj(link(predecessor,'previous')).payload['session']
            previous_launch = prior.get('codex_launch')
            validate_codex_launch(previous_launch)
            prior_family, prior_version = recorded_installation(previous_launch['path'],architecture)
            require(compatible_installation_family(previous_family,prior_family,installed_selection=installed_selection) and
                    previous_launch['version'] == prior.get('agent_version') == '.'.join(map(str,prior_version))
                    and prior.get('closed') is True and prior.get('protected') is True and
                    prior.get('child') == 'closed',_ERROR)
            minimum = max(minimum,prior_version)
        require(compatible_installation_family(previous_family,actual_family,
                    installed_selection=installed_selection,live=True)
                and (prior_family == previous_family or compatible_installation_family(
                    prior_family,actual_family,installed_selection=installed_selection,live=True))
                and version >= minimum and verified_runtime.version == '.'.join(map(str,version)),_ERROR)
    else:
        require(plan.payload.get('agent_selection') != 'installed' and
                actual == original and 'execution_agent' not in head.payload,_ERROR)
    agent_hash = actual['agent']['sha256']
    if verified_runtime is None:
        build_for_engine(architecture,agent_hash)
    else:
        require(verified_runtime.architecture == architecture and verified_runtime.engine_sha256 == agent_hash,_ERROR)
    return head,plan,decision


@contextmanager
def _prepared_scope(service, work, head, plan, decision, binding_inputs, *, home, host_environment,
                    architecture='x64', verified_runtime=None, execution_tools=None):
    registration, topology = service.current_binding()
    current, _ = service.get(work)
    require(current.ref==head.ref,_ERROR)
    authority = local(str(service.authority.root))
    directory = local(str(service.edit_root(head)))
    require(directory==authority/head.payload['folder'],_ERROR)
    if plan.ref.version == 5:
        targets = scoped_paths([name for name,action in sorted(plan.payload['changes'].items())
                                if action != 'delete'])
    else:
        name = plan.payload['target'] if plan.ref.version == 1 else next(iter(plan.payload['preimages']))
        targets = [filename(name)]
    edit, scratch = directory/'editing', directory/'scratch'
    binding = schema.digest(dict(binding_inputs,plan=plan.ref.sha256,approval=decision.ref.sha256,
                                 start=head.ref.sha256,workspace_registration=registration.sha256))
    namespace_options = {}
    if plan.ref.version == 5 and namespace_only(plan.payload['changes'],plan.payload['renames']):
        namespace_options = {'namespace_plan_sha256':plan.ref.sha256,
                             'namespace_probe':str(edit/min(plan.payload['inputs']))}
    agent = (plan.payload['tools'] if execution_tools is None else execution_tools)['agent']
    runtime = verified_runtime or build_for_engine(architecture,agent['sha256'])
    require(runtime.architecture == architecture and runtime.engine_sha256 == agent['sha256'],_ERROR)
    launch = prepare_scope(work_sha256=binding,executable=agent['path'],
        edit=str(edit),scratch=str(scratch),home=home,writes=[str(edit/name) for name in targets],
        protected=list(map(str,_protected_roots(topology,authority))),
        native_inventory_sha256=runtime.inventory_sha256(),host_environment=host_environment,
        architecture=architecture,runtime_version=runtime.version,verified_runtime=verified_runtime,**namespace_options)
    with _hold_reservation_directory(service.authority.files,directory,head.payload['identity']):
        yield launch,binding,registration.sha256


def inspect_installed_start(entry, root, work, *, expected_start_sha256, expected_manifest_sha256,
                            home, host_environment):
    """Read-only qualification input check. This cannot register, launch or qualify."""
    schema.sha(expected_start_sha256)
    schema.sha(expected_manifest_sha256)
    with entry.lease.hold():
        system, architecture = current_platform()
        require(system=='windows' and architecture in PORTABLE_DIGEST and
                entry.pointer['manifest_sha256']==expected_manifest_sha256,_ERROR)
        authority,store,workspace = entry.workspace(Path(root),readonly=True,allow_registration=False,observe_git=True)
        try:
            guard(store)
            service = ScopedGitWork(store,workspace,authority,runner=object())
            head,plan,decision = _approved_reservation(
                service,work,expected_start_sha256,inspection_manifest_sha256=expected_manifest_sha256,
                architecture=architecture)
            with _prepared_scope(service,work,head,plan,decision,
                                 {'inspection_manifest_sha256':expected_manifest_sha256},
                                 home=home,host_environment=host_environment,
                                 architecture=architecture) as (launch,binding,registration):
                native = WindowsCodexNativeStartup(authority.files,qualified_boundary=None,
                                                   architecture=architecture)
                with native.hold_inputs(launch):
                    current, _ = service.get(work)
                    require(current.ref==head.ref,_ERROR)
                    guard(store)
                    entry.lease.check()
                current_registration, _ = service.current_binding()
                require(current_registration.sha256==registration,_ERROR)
                entry.lease.check()
            require(service.get(work)[0].ref==head.ref,_ERROR)
            guard(store)
            entry.lease.check()
            return {'inspection':'installed-start-inputs-read','manifest_sha256':expected_manifest_sha256,
                    'registration_sha256':registration,'start_sha256':head.ref.sha256,
                    'binding_sha256':binding,'launch_inputs_sha256':launch.digest(),
                    'portable_inventory_sha256':launch.native_inventory_sha256}
        finally:
            store.close()


def observe_approved_start(entry,service,work,started_ref,inspected_tools,
                           approved_release,native,*,home,host_environment):
    """Qualify startup only for the exact stored single-file reservation."""
    attempt = _TrackedStartup(native)
    try:
        head,plan,decision = _approved_reservation(service,work,started_ref.sha256)
        require(head.ref==started_ref and inspected_tools==plan.payload['tools'] and approved_release is not None,_ERROR)
        with qualified_scope(entry,'codex',inspected_tools,approved=approved_release) as release:
            require(release['platform']=='windows' and release['architecture']=='x64' and
                    release['profile']==PROFILE,_ERROR)
            with _prepared_scope(service,work,head,plan,decision,{'release':release},
                                 home=home,host_environment=host_environment) as (launch,binding,_):
                with scoped_startup(launch,attempt) as (_,_,receipt):
                    pass
            require(attempt.child_status()=='closed',_ERROR)
            entry.lease.check()
            current, _ = service.get(work)
            require(current.ref==head.ref,_ERROR)
            return {'startup':'initialized-and-closed','child':'closed',
                    'observed_start_sha256':head.ref.sha256,'binding_sha256':binding,
                    'startup_receipt_sha256':schema.digest(receipt)}
    except (OSError,RecordError,KeyError,ValueError,KeyboardInterrupt) as failure:
        return {'startup':'declined','child':attempt.child_status(),
                'error':failure.code if isinstance(failure,RecordError) else _ERROR}
