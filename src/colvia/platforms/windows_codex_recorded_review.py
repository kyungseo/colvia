"""Revalidate a persisted Windows Codex seal for acceptance without running Codex."""

from hashlib import sha256

from ..codec import decode_canonical, require
from ..records import link
from ..scoped_git_records import (CODEX_PROVIDER_POLICY_STATES, PSEUDONYM_PLANS, digest,
                                  validate_codex_launch)
from .windows_codex_scoped_startup import local
from .windows_codex_sealed_check import sealed_input_digest
from .windows_codex_versions import MINIMUM_INSTALLED_VERSION

_ERROR = 'scoped-git-codex-recorded-seal-unproven'


def _require_activation(entry, manifest):
    digest(manifest)
    if manifest == entry.pointer['manifest_sha256']:
        return
    _, selection = entry.home.slots.selection()
    if (recovery := selection['recovery']) is not None and recovery['manifest_sha256'] == manifest:
        entry.home.slots.verify(recovery)
        return
    from ..updates.release_cleanup import completed_release_manifest

    require(completed_release_manifest(entry.home, manifest), _ERROR)


def verify_recorded_review(entry, service, chain, *, key, profile, pins):
    plan, approval = chain['plan'], chain['approval']
    start, sealed, submission = (chain[name] for name in ('start','session','submission'))
    admitted = plan.payload['admission']
    tools = plan.payload['tools']
    require(plan.ref.version in (4,5,*PSEUDONYM_PLANS) and
            (admitted['os'],admitted['architecture'],admitted['agent']) == key and
            admitted['profile'] == profile and
            plan.payload['check_environment'] == 'sealed-inputs/no-network/scratch-only/v1' and
            set(tools) == {'agent','checker','mxc'} and
            all(tools[role]['sha256'] == pins[role] for role in ('checker','mxc')),
            _ERROR)
    decision = chain.get('revision',approval)
    require(link(approval,'previous') == plan.ref and link(start,'previous') == decision.ref and
            link(sealed,'previous') == start.ref and link(submission,'previous') == sealed.ref, _ERROR)
    if decision is not approval:
        require(link(decision,'approval') == approval.ref, _ERROR)

    entry.lease.check()
    _require_activation(entry, admitted['runtime_manifest_sha256'])
    session = sealed.payload['session']
    require(session.get('protected') is True and session.get('closed') is True and
            session.get('child') == 'closed' and session.get('profile') == profile and
            session.get('provider_policy_status') in CODEX_PROVIDER_POLICY_STATES, _ERROR)
    for name in ('probe_sha256','binding_sha256','turn_sha256','scope_sha256','policy_sha256'):
        digest(session.get(name))
    launch = session.get('codex_launch')
    validate_codex_launch(launch)
    job = session.get('codex_job', {})
    require(local(launch['path']) == local(tools['agent']['path']) and
            launch['sha256'] == tools['agent']['sha256'] and
            launch['version'] == session.get('agent_version') and
            tuple(map(int,launch['version'].split('.'))) >= MINIMUM_INSTALLED_VERSION and
            'search_identity_sha256' in launch and 'bin/codex.exe' in job.get('observed_package_executables', ()) and
            job.get('unobserved_children') == 0, _ERROR)

    # Rebuild the complete sealed input map from the approved projection, immutable
    # Git inputs, and the exact reviewed objects. The live editing copy is irrelevant.
    reviewed = service.reviewed_refs(plan,submission)
    edited = service.projection_bytes(plan)
    edited.update({name:service.raw(ref) for name,ref in reviewed.items()})
    check = submission.payload['check']
    output = service.raw(link(submission,'output'))
    streams = decode_canonical(output)
    require(type(streams) is dict and set(streams) == {'stdout','stderr'} and
            all(type(value) is str for value in streams.values()) and
            type(check['exit']) is int and check['exit'] == 0 and
            check['output'] == sha256(output).hexdigest() and
            check['input'] == session.get('sealed_input_sha256') ==
            sealed_input_digest(dict(service.input_bytes(plan),**edited)), _ERROR)
    entry.lease.check()
