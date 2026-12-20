"""Verified managed entry for approval-scoped Git Work."""
from contextlib import contextmanager
from functools import partial

from .codec import require
from .execution import schema
from .managed_entry import current_platform
from .release_protected_tools import CLAUDE_STREAM_IMAGE_SHA256, WINDOWS_CLAUDE_MINIMUM, WINDOWS_CLAUDE_SIGNER
from .scoped_git import ScopedGitWork
from .scoped_git_records import (WINDOWS_CLAUDE_INSTALLED, WINDOWS_EXPANDED_AUDITED_PROFILES,
                                editable_names, filename, installed_claude_tool, uses_expanded_paths)


# The signed payload owns this table. A product entry is added after native
# qualification of the exact adapter, policy and binaries for the environment.
# Neither project data nor a user-supplied path can add an entry.
from .platforms.windows_codex_x64_qualification import qualified_codex_x64
from .platforms.windows_claude_qualification import windows_claude_qualifications

QUALIFIED = {**windows_claude_qualifications(), ('windows', 'x64', 'codex'): qualified_codex_x64}
# Separate physical Windows callback and Job-closure reports for the two profiles.
# These authorize the adapter for this candidate. Every Work still proves its own
# launch, scope, termination and seal using the installed native tools.
QUALIFIED_ARM64_FILE = {
    ('windows', 'arm64', 'codex'): '7688fe9217dee5f8e3e2f5b666562f75439b7d276ff066c7a4c7b353ec1ca333',
}
QUALIFIED_ARM64_PSEUDONYM = {
    ('windows', 'arm64', 'codex'): '9834673e1322dfd9b101a4eb33b548a6c73e46fbcd8aa922d0701fff4ed15536',
}
WINDOWS_CODEX = {('windows', architecture, 'codex') for architecture in ('x64', 'arm64')}
_UNQUALIFIED = 'scoped-git-release-unqualified'
_SEALED_CHECK = 'sealed-inputs/no-network/scratch-only/v1'
DARWIN_PROVIDERS = frozenset(('codex', 'claude-code'))
# Exact Apple silicon PPTX qualification pins for this release candidate.
QUALIFIED_MAC_PPTX = {
    'agent': CLAUDE_STREAM_IMAGE_SHA256,
    'checker': '28a0affbf239e6bdb31d5cc441461db96185879e8e557820f8ed29073bd052fb',
    'mxc': '10cf4a46a575e4747d2419cf343800db0d11ae6e6e9b8415998d3d8f336b2a92',
}


def profile_key(agent):
    system, architecture = current_platform()
    return system, architecture, agent


def _qualified_codex(*, pseudonym=False):
    from .platforms.windows_architecture import native_windows_architecture
    from .platforms.windows_codex_managed_runner import QualifiedCodex

    key = profile_key('codex')
    require(key in WINDOWS_CODEX and native_windows_architecture() == key[1], _UNQUALIFIED)
    require(type(pseudonym) is bool, _UNQUALIFIED)
    if key[1] == 'arm64':
        from .platforms.windows_codex_arm64_qualification import qualified_codex_arm64_file

        table = QUALIFIED_ARM64_PSEUDONYM if pseudonym else QUALIFIED_ARM64_FILE
        evidence = table.get(key)
        require(type(evidence) is str, _UNQUALIFIED)
        value = qualified_codex_arm64_file(evidence, pseudonym=True) if pseudonym else qualified_codex_arm64_file(evidence)
    else:
        value = QUALIFIED.get(key)
        if value is qualified_codex_x64:
            value = value(pseudonym=True) if pseudonym else value()
    require(type(value) is QualifiedCodex and value.architecture == key[1], _UNQUALIFIED)
    value.validate()
    require((value.pseudonym_provider is not None) is pseudonym, _UNQUALIFIED)
    return value


def qualified_profile(key, *, pseudonym=False):
    if key[:2] == ('macos','arm64') and pseudonym:
        from .managed_mac_scoped import PPTX_PROFILE

        pins = QUALIFIED_MAC_PPTX
        require(key[2]=='claude-code' and type(pins) is dict and set(pins)=={'agent','mxc','checker'},
                _UNQUALIFIED)
        for pin in pins.values():
            schema.sha(pin)
        return PPTX_PROFILE, pins
    if key in WINDOWS_CODEX:
        from .platforms.windows_codex_scoped_startup import PROFILE

        require(key == profile_key('codex'), _UNQUALIFIED)
        return PROFILE, _qualified_codex(pseudonym=pseudonym).tools()
    row = QUALIFIED.get(key)
    require(row is not None, 'scoped-git-release-unqualified')
    profile, _ = row
    windows_claude = key[0] == 'windows' and key[2] == 'claude-code' and key[1] in WINDOWS_EXPANDED_AUDITED_PROFILES
    require((windows_claude and not pseudonym and profile == WINDOWS_EXPANDED_AUDITED_PROFILES[key[1]]) or
            (key[:2] == ('macos', 'arm64') and key[2] in DARWIN_PROVIDERS),
            'scoped-git-release-unqualified')
    return row


def qualified_codex_engines(key, pinned_agent):
    require(key in WINDOWS_CODEX, _UNQUALIFIED)
    return (pinned_agent,)


def managed_plan_tools(entry,args):
    roles = ('agent','checker','mxc')
    given = {role:getattr(args,role) for role in roles}
    explicit = any(given.values())
    if explicit:
        require(all(given.values()),'protected-tool-complete-selection-required')
    key = profile_key(args.agent_kind)
    if explicit and key[0] != 'windows':
        return given
    from .protected_tools import ProtectedTools

    pseudonym = bool(getattr(args,'pseudonym_grant',None))
    _, pins = qualified_profile(key,pseudonym=pseudonym)
    if key == ('macos','arm64','claude-code') and pseudonym:
        from .platforms.darwin_pptx_in_place import InPlaceSetup

        return InPlaceSetup(entry).plan_paths()
    provisioned = ProtectedTools(entry,args.agent_kind,pseudonym)
    if key in WINDOWS_CODEX:
        selected = provisioned.select(pins,codex_engines=qualified_codex_engines(key,pins['agent']))
        if explicit:
            require(given == selected, 'group-worker-executable-unqualified')
        return selected
    if explicit:
        require(provisioned.is_live_claude(given['agent']),'protected-tool-agent-choice-required')
        return given
    return provisioned.select(pins)


def admission_scope(entry, key, profile):
    system, architecture, agent = key
    return {'agent': agent, 'os': system, 'architecture': architecture, 'profile': profile,
            'runtime_manifest_sha256': entry.pointer['manifest_sha256']}


def claude_installed_policy():
    return {'policy':WINDOWS_CLAUDE_INSTALLED,'minimum_version':'.'.join(map(str,WINDOWS_CLAUDE_MINIMUM)),
            'authenticode_signer_sha256':WINDOWS_CLAUDE_SIGNER}


def active_admission(entry, agent, tools, *, preview=False, pseudonym=False):
    key = profile_key(agent)
    profile, qualified_tools = (qualified_profile(key,pseudonym=True) if pseudonym
                                else qualified_profile(key))
    if key == ('macos','arm64','claude-code') and pseudonym:
        from .release_protected_tools import mac_pptx_in_place

        if mac_pptx_in_place(tools):
            from .platforms.darwin_pptx_in_place import verify_tools
            from .protected_tools import ProtectedTools

            ProtectedTools(entry, agent, pseudonym)._release_catalog()
            verify_tools(tools)
            entry.lease.check()
            return admission_scope(entry, key, profile)
    if installed_claude_tool(tools.get('agent')):
        require(key[0] == 'windows' and agent == 'claude-code' and not pseudonym and
                tools['agent'] == claude_installed_policy() and set(tools) == set(qualified_tools) and
                all(tools[role]['sha256'] == qualified_tools[role] for role in ('mxc','checker')),
                'scoped-git-release-tools-changed')
        from .protected_tools import ProtectedTools

        ProtectedTools(entry,agent,pseudonym).verify_foundation(tools)
        entry.lease.check()
        return admission_scope(entry, key, profile)
    pinned = {role: identity['sha256'] for role, identity in tools.items()}
    candidate = tools.get('agent',{}).get('path')
    if key in WINDOWS_CODEX and (pinned.get('agent')!=qualified_tools.get('agent') or
            getattr(getattr(entry,'home',None),'os_name',None) == 'windows'):
        require('agent' in pinned, 'scoped-git-release-tools-changed')
        from .protected_tools import ProtectedTools

        supplied = ProtectedTools(entry,agent,pseudonym)
        if supplied.uses_installed_codex(tools):
            with supplied.hold_verified_codex(tools['agent']):
                qualified_tools = dict(qualified_tools,agent=pinned['agent'])
    if (candidate and key[0] == 'windows' and agent == 'claude-code' and
            getattr(getattr(entry,'home',None),'os_name',None) == 'windows' and
            pinned != qualified_tools and set(pinned) == set(qualified_tools) and
            all(pinned[role] == qualified_tools[role] for role in ('mxc','checker'))):
        from .protected_tools import ProtectedTools

        service = ProtectedTools(entry,agent,pseudonym)
        if service.claude_version(candidate) is not None:
            service.verify_selected(tools)
            qualified_tools = dict(qualified_tools,agent=pinned['agent'])
    if preview:
        require(pinned.get('agent') == qualified_tools.get('agent'),
                'scoped-git-agent-cli-unverified')
    require(pinned == qualified_tools, 'scoped-git-release-tools-changed')
    entry.lease.check()
    return admission_scope(entry, key, profile)


@contextmanager
def qualified_codex_scope(entry, agent, tools, *, approved=None, pseudonym=False):
    require(agent == 'codex',_UNQUALIFIED)
    with entry.lease.hold():
        registered = _qualified_codex(pseudonym=pseudonym)
        admission = active_admission(entry,agent,tools,pseudonym=pseudonym)
        schema.sha(admission['runtime_manifest_sha256'])
        scope = {'agent':agent,'platform':admission['os'],'architecture':admission['architecture'],
                 'profile':admission['profile'],'qualification_sha256':registered.evidence_sha256,
                 'runtime_manifest_sha256':admission['runtime_manifest_sha256'],
                 'tool_sha256':{role:value['sha256'] for role,value in tools.items()}}
        if registered.protected_code_mode:
            scope['protected_code_mode'] = True
        if registered.colvia_file_worker:
            scope['colvia_file_worker'] = True
        if registered.pseudonym_provider is not None:
            scope['pseudonym_documents'] = True
        if registered.owned_check_factory is not None:
            scope['owned_scope_check'] = True
        require(approved is None or approved == scope,'scoped-git-release-approval-changed')
        yield scope
        require(_qualified_codex(pseudonym=pseudonym) is registered and
                active_admission(entry,agent,tools,pseudonym=pseudonym) == admission,
                'scoped-git-release-approval-changed')


def require_codex_plan_scope(args):
    key = profile_key(args.agent_kind)
    if key not in WINDOWS_CODEX:
        return
    require(not getattr(args, 'reuse_prettier', False), _UNQUALIFIED)
    grant = getattr(args,'pseudonym_grant',None)
    if grant is not None or key[1] == 'arm64':
        _qualified_codex(pseudonym=grant is not None)
    if grant is not None:
        from .scoped_git_records import digest, pseudonym_target

        require(len(args.target)==1 and not (args.add or args.delete or args.rename) and
                all('/' not in path for path in (*args.target,*args.input)), _UNQUALIFIED)
        digest(grant)
        pseudonym_target(args.target)
    elif uses_expanded_paths(args.target,args.input,args.add,args.delete,args.rename,expand_multiple=True):
        from .scoped_git_records import change_intent, scoped_paths

        changes, _ = change_intent(args.target,args.add,args.delete,args.rename)
        scoped_paths([*changes,*args.input])
        return
    else:
        editable_names(args.target)
    for path in args.input:
        filename(path)


def _codex_runner(entry, service, plan, *, pseudonym):
    from .platforms.windows_codex_managed_runner import ManagedCodexRunner
    from .scoped_git_records import PSEUDONYM_PLANS

    if plan is not None:
        require(plan.ref.version in (4,5,*PSEUDONYM_PLANS) and
                plan.payload['check_environment'] == _SEALED_CHECK, _UNQUALIFIED)
        require((plan.ref.version in PSEUDONYM_PLANS) is pseudonym,_UNQUALIFIED)
        if plan.ref.version == 5:
            from .scoped_git_records import new_parents, scoped_paths

            changes = plan.payload['changes']
            require(not new_parents(plan.payload['ancestors']), _UNQUALIFIED)
            scoped_paths([*changes,*plan.payload['inputs']])
        else:
            require(len(plan.payload['preimages']) == 1, _UNQUALIFIED)
            if pseudonym:
                from .scoped_git_records import pseudonym_target

                pseudonym_target(plan.payload['preimages'])
            else:
                editable_names(plan.payload['preimages'])
            for path in plan.payload['inputs']:
                filename(path)
    qualification = _qualified_codex(pseudonym=pseudonym)
    return ManagedCodexRunner(entry, service, qualification, qualified_codex_scope)


def managed_service(entry, authority, store, workspace, action, work, agent, *, preview=False, pseudonym=False,
                    service=None):
    if service is None:
        service = ScopedGitWork(store,workspace,authority)
    # A dispatcher may reuse a service, including after an unsuccessful call.
    service.verify_sealed_review = None
    service.admit = None
    if action in ('view','recovery-preview','resolve-effect','resolve-start'):
        # The installed reader and keep-current recovery do not launch a
        # runner or publish accepted file bytes.
        return service
    plan = None
    if action != 'plan':
        head, chain = service.get(work)
        if action in ('start','submit','accept'):
            service.begin_action(action, work, head)
        plan = chain['plan']
        approved = plan.payload.get('admission')
        require(approved is not None, 'scoped-git-release-unqualified')
        agent = approved['agent']
        pseudonym = 'pseudonym_grant' in plan.payload
        service.requires_pseudonym_owner_review = action == 'start' and pseudonym
    key = profile_key(agent)
    service.admit = lambda tools: active_admission(entry,agent,tools,preview=preview,pseudonym=pseudonym)
    if action == 'accept' and 'submission' in chain:
        from .recorded_review import bind_recorded_review

        service.verify_sealed_review = bind_recorded_review(entry, service, chain, key, pseudonym)
        if service.verify_sealed_review is not None:
            return service
    profile, _ = qualified_profile(key,pseudonym=True) if pseudonym else qualified_profile(key)
    if plan is not None:
        service.require_managed_admission(plan)
    if key in WINDOWS_CODEX:
        service.runner = _codex_runner(entry, service, plan, pseudonym=pseudonym)
    elif key[0] == 'windows' and agent == 'claude-code':
        from .platforms.windows_scoped_git import ScopedRunner

        service.runner = ScopedRunner(authority.files, managed_entry=entry)
        if action == 'plan':
            def approved_agent(tool):
                version = service.runner.installed_claude_preview(tool)
                return (claude_installed_policy(), version) if version is not None else None
            service.approved_agent_policy = approved_agent
    elif key[:2] == ('macos', 'arm64'):
        from .managed_mac_scoped import create_runner, require_start_reservation

        scope = admission_scope(entry, key, profile)
        arguments = {'service': service} if pseudonym else {}
        service.runner = create_runner(entry, authority, scope=scope, admit=service.admit, **arguments)
        service.tool_inspector = service.runner.inspect
        require(callable(getattr(service.runner.port,'start_approved',None)),
                'scoped-git-mac-native-port-unavailable')
        service.prepare_approved_start = partial(
            service.runner.prepare_approved_start,
            verify_reservation=partial(require_start_reservation, service))
        if plan is not None and action in ('start','submit'):
            require(service.runner.supports_plan(plan.payload), 'scoped-git-mac-profile-unqualified')
    return service
