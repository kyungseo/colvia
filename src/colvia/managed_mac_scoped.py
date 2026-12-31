"""Select a release-owned macOS adapter after managed admission."""
from contextlib import contextmanager

from .codec import require
from .platforms.darwin_scoped_git import DarwinScopedRunner
from .records import link
from .release_protected_tools import MAC_CODEX_PROFILE, mac_codex_copy_registered


# A signed qualification row does not confer native support without a port.
# Only release composition can add a constructor here.
NATIVE_PROFILE_PORTS = {}
PPTX_PROFILE = 'colvia-mac-claude-pptx'


def require_start_reservation(service, directory, reservation, plan, goal, *, execution_agent=None):
    error = 'scoped-git-mac-start-reservation-unproven'
    head, chain = service.get(plan['work'])
    require(head is chain.get('start') and head.ref == reservation, error)
    approved, original = chain['approval'], chain['plan']
    revised = chain.get('revision')
    require(original.ref.sha256 == goal.plan_sha256 and original.payload == plan
            and approved.ref.sha256 == goal.approval_sha256
            and (revised.ref.sha256 if revised is not None else None) == goal.revision_sha256, error)
    previous = revised if revised is not None else approved
    if execution_agent is not None:
        require(head.ref.version==(4 if revised is not None else 3) and
                head.payload.get('execution_agent')==execution_agent,error)
    else:
        require(head.ref.version in (1,2),error)
    require(link(head, 'previous') == previous.ref
            and service.edit_root(head) == directory, error)


def native_port_factory(agent, profile):
    if (agent, profile) == ('codex', MAC_CODEX_PROFILE):
        require(mac_codex_copy_registered(), 'scoped-git-release-unqualified')
        from .platforms.darwin_codex_copy import port

        return port
    if (agent, profile) == ('claude-code', PPTX_PROFILE):
        from .platforms.darwin_claude_pptx import port

        return port
    factory = NATIVE_PROFILE_PORTS.get((agent, profile))
    require(callable(factory), 'scoped-git-mac-native-port-unavailable')
    return factory


def create_runner(entry, authority, *, scope, admit, service=None, submit_plan=None):
    require((scope['os'], scope['architecture']) == ('macos', 'arm64'),
            'scoped-git-mac-profile-unqualified')
    provider = scope['agent']
    port_key = (provider, scope['profile'])
    factory = native_port_factory(*port_key)
    copy = scope['profile'] in (PPTX_PROFILE, MAC_CODEX_PROFILE)
    require(not copy or service is not None, 'scoped-git-mac-native-port-unavailable')
    entry.lease.check()
    scope = dict(scope)

    @contextmanager
    def gate(current, agent, tools, *, approved):
        require(native_port_factory(*port_key) is factory and current is entry
                and agent == provider and admit(tools) == approved == scope,
                'scoped-git-release-approval-changed')
        entry.lease.check()
        yield dict(scope)
        require(native_port_factory(*port_key) is factory
                and admit(tools) == approved == scope, 'scoped-git-release-approval-changed')
        entry.lease.check()

    # Keep the admitted release scope independent of backend preparation.
    port = factory(entry, service if copy else authority, dict(scope))
    require(native_port_factory(*port_key) is factory,'scoped-git-release-approval-changed')
    if submit_plan is not None:
        require(scope['profile']==PPTX_PROFILE and submit_plan.get('admission')==scope,'scoped-git-release-approval-changed')
    if entry.pointer['manifest_sha256'] != scope['runtime_manifest_sha256']:
        from .recorded_review import require_submit_release

        require(submit_plan is not None and require_submit_release(entry,submit_plan) is not None,
                'scoped-git-release-approval-changed')
    entry.lease.check()
    return DarwinScopedRunner(entry=entry, files=authority.files, provider=provider,
                              gate=gate, port=port, approved_scope=scope, submit_plan=submit_plan)
