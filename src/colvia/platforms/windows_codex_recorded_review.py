"""Revalidate a persisted Windows Codex seal for acceptance without running Codex."""

from hashlib import sha256

from ..codec import decode_canonical, require
from ..records import link
from ..scoped_git_records import (CODEX_PROVIDER_POLICY_STATES, PSEUDONYM_PLANS, digest,
                                  pseudonym_receipt, tool, validate_codex_launch)
from .windows_codex_scoped_startup import compatible_installation_family, local, recorded_installation
from .windows_codex_sealed_check import sealed_input_digest
from .windows_codex_versions import installed_version_tuple

_ERROR = 'scoped-git-codex-recorded-seal-unproven'


def _closed_launch(plan, start, session, *, key, profile, pins):
    require(session.get('protected') is True and session.get('closed') is True and
            session.get('child') == 'closed' and session.get('profile') == profile and
            session.get('provider_policy_status') in CODEX_PROVIDER_POLICY_STATES, _ERROR)
    for name in ('probe_sha256','binding_sha256','turn_sha256','scope_sha256','policy_sha256','sealed_input_sha256'):
        digest(session.get(name))
    launch = session.get('codex_launch')
    validate_codex_launch(launch)
    original = plan.payload['tools']['agent']
    actual = original
    if start.ref.version in (3,4):
        proof = session.get('codex_execution')
        require('fixed_agent' not in plan.payload and type(proof) is dict and set(proof) == {'admission','agent'} and
                proof['admission'] == plan.payload['admission'] and
                proof['agent'] == start.payload.get('execution_agent'),_ERROR)
        actual = proof['agent']
        tool(actual)
        require(plan.payload.get('agent_selection') == 'installed' or actual == original,_ERROR)
        family, minimum = recorded_installation(original['path'],key[1])
        chosen_family, chosen_version = recorded_installation(actual['path'],key[1])
        require(compatible_installation_family(family,chosen_family,
                    installed_selection=plan.payload.get('agent_selection') == 'installed')
                and chosen_version >= minimum and chosen_version == installed_version_tuple(launch['version']),_ERROR)
    else:
        require(start.ref.version in (1,2) and plan.payload.get('agent_selection') != 'installed' and
                'codex_execution' not in session and 'execution_agent' not in start.payload,_ERROR)
    version = installed_version_tuple(launch['version'])
    from .windows_protected_tool_sources import _CODEX_EXECUTABLES, _CODEX_VOICE

    job = session.get('codex_job')
    require(type(job) is dict and set(job) ==
            {'observed_package_executables','other_observed_children','unobserved_children'} and
            type(job['observed_package_executables']) is list and
            all(type(name) is str for name in job['observed_package_executables']) and
            job['observed_package_executables'] == sorted(set(job['observed_package_executables'])) and
            set(job['observed_package_executables']) <= {*_CODEX_EXECUTABLES,_CODEX_VOICE} and
            type(job['other_observed_children']) is int and 0 <= job['other_observed_children'] <= 0xffffffff and
            type(job['unobserved_children']) is int and job['unobserved_children'] == 0,_ERROR)
    require(local(launch['path']) == local(actual['path']) and launch['sha256'] == actual['sha256'] and
            launch['version'] == session.get('agent_version') and
            version is not None and version >= pins['minimum'] and
            'search_identity_sha256' in launch and 'bin/codex.exe' in job['observed_package_executables'],_ERROR)
    return version


def verify_closed_session(entry, service, chain, *, key, profile, pins):
    """Check stored launch and closure before a submission or recorded review."""
    plan, approval, start, sealed = (chain[name] for name in ('plan','approval','start','session'))
    revision = chain.get('revision')
    decision = approval if revision is None else revision
    require(link(approval,'previous') == plan.ref and
            link(start,'previous') == decision.ref and link(sealed,'previous') == start.ref and
            (revision is None or link(revision,'approval') == approval.ref) and
            start.ref.version in ((1,3) if revision is None else (2,4)),_ERROR)
    admitted = plan.payload['admission']
    tools = plan.payload['tools']
    from ..pseudonym_builtin_check import is_builtin_check, require_builtin_check

    builtin = is_builtin_check(plan.payload)
    if builtin:
        require(plan.ref.version in PSEUDONYM_PLANS,_ERROR)
        require_builtin_check(plan.payload)
    require(plan.ref.version in (4,5,*PSEUDONYM_PLANS) and
            (admitted['os'],admitted['architecture'],admitted['agent']) == key and
            admitted['profile'] == profile and
            (plan.payload['check_environment'] == 'sealed-inputs/no-network/scratch-only/v1' or builtin) and
            set(tools) == {'agent','checker','mxc'} and
            all(tools[role]['sha256'] == pins[role] for role in ('checker','mxc')),
            _ERROR)
    session = sealed.payload['session']
    version = _closed_launch(plan,start,session,key=key,profile=profile,pins=pins)
    if start.ref.version == 4:
        submitted, _ = service.revision_predecessor(revision,approval)
        previous = service.obj(link(submitted,'previous'))
        previous_start = service.obj(link(previous,'previous'))
        previous_version = _closed_launch(plan,previous_start,previous.payload['session'],
                                          key=key,profile=profile,pins=pins)
        require(version >= previous_version,_ERROR)

    pseudonym = plan.ref.version in PSEUDONYM_PLANS
    require(('pseudonym' in session) is pseudonym,_ERROR)
    if pseudonym:
        pseudonym_receipt(session['pseudonym'])
        require(session['pseudonym']['grant_sha256'] == plan.payload['pseudonym_grant'],_ERROR)
    from ..scoped_git import _require_codex_namespace_proof

    _require_codex_namespace_proof(plan,session)
    return session


def verify_recorded_review(entry, service, chain, *, key, profile, pins):
    plan, sealed, submission = (chain[name] for name in ('plan','session','submission'))
    session = verify_closed_session(entry,service,chain,key=key,profile=profile,pins=pins)
    require(link(submission,'previous') == sealed.ref,_ERROR)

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
