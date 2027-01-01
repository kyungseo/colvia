"""Acceptance reads authenticated submission records. It never reopens the old CLI."""
from hashlib import sha256

from .codec import canonical_bytes, decode_canonical, require
from .records import link
from .scoped_git_records import (NODE_INPUT_ENV, PSEUDONYM_PLANS, WINDOWS_CLAUDE_COPY_PROFILES,
                                 WINDOWS_CLAUDE_EXPANDED_PLAN, WINDOWS_CLAUDE_FLAT_PLAN, check_plan,
                                 digest, installed_claude_tool, pseudonym_target, require_execution_agent,
                                 windows_claude_copy)

_ERROR = 'scoped-git-recorded-review-unproven'

# Historical readers, separate from launch qualification. Resolve only after
# authenticating the exact manifest. Never use a path supplied by a project.
_MAC = ('macos', 'arm64', 'claude-code')
_MAC_070 = {
    'checker': '894ae01870116658d6b7e55b0af48100b27f2929cd42a9da3b75be23efa7197e',
    'sandbox_path': '/usr/bin/sandbox-exec', 'minimum': (2, 1, 340),
    'result_limit': 524288, 'goal_template': 'mac-pseudonym-goal-v1',
    'policy_sha256': 'ea67747fd707d7a08ad2fb1a54150f6940aab405b8d67f3e3b8277e10643b309',
}
_WINDOWS_070 = {
    'arm64': {
        'checker': 'c7225670c3f477778e18c43a55867f7a0d76468221245e5981ab80eb953c8102',
        'mxc': 'e4e5039cd660ac50169dba7eff286dde77f0cac79e93b880679f3a6cee743865',
    },
    'x64': {
        'checker': '86fc4785327db5f5c7558dc6156c543b433c313e813a222e088086222ab4afa6',
        'mxc': 'cb8f9253a2288bbb5e980d63216068ea3b640ebaf845ba3fccc0d3fe822f7a0d',
    },
}
_FIXED_070 = {
    'arm64': '5cf3682f8c44019dcd419ff0a46e997135b4bcbbb2363805529b4922f37a928d',
    'x64': '6d4de3f08b06ffd0170c6104500fb70d432dad62316f641cf1fb523c99ac9b17',
}
_CLAUDE_070 = {
    'policy': 'windows-claude-installed-v1', 'minimum_version': '2.1.333',
    'authenticode_signer_sha256': '2cdf778dedb1386ae824af40644a2e0a914c3c3c185079487072536771c843ef',
}


def _release(entry, manifest):
    digest(manifest)
    if manifest == entry.pointer['manifest_sha256']:
        verified = entry.lease.verified
    else:
        _, selection = entry.home.slots.selection()
        recovery = selection['recovery']
        if recovery is None or recovery['manifest_sha256'] != manifest:
            from .updates.release_cleanup import completed_release_version

            return completed_release_version(entry.home, manifest)
        verified = entry.home.slots.verify(recovery)
    require(verified.manifest_sha256 == manifest, _ERROR)
    return verified.release


def _policy(release, key, *, pseudonym=False):
    # Existing combinations share the same sealed evidence format and pins.
    # A future release must explicitly qualify its own recorded reader.
    require(release in ('0.7.0', '0.7.1', '0.7.2'), _ERROR)
    if key == _MAC:
        return 'colvia-mac-claude-pptx', dict(_MAC_070)
    system, arch, agent = key
    require(system == 'windows' and arch in _WINDOWS_070, _ERROR)
    if agent == 'codex':
        return 'colvia-scoped-windows', dict(_WINDOWS_070[arch], minimum=(0, 172, 0))
    require(agent == 'claude-code', _ERROR)
    if pseudonym:
        require(release in ('0.7.1', '0.7.2'), _ERROR)
        return WINDOWS_CLAUDE_COPY_PROFILES[arch], dict(_WINDOWS_070[arch])
    return f'windows-{arch}-direct-mxc-1.1.0-node-fixed-env-v3-expanded', dict(_WINDOWS_070[arch])


# Only the reviewed transition from the earlier Windows checker entry
# points is equivalent. The sandbox request and sealed execution are unchanged.
# Compare signed inventory entries, never the installed agent or its rg.
_WINDOWS_CHECK_COMPAT = {
    'windows_scoped_git.py': (
        '7f5446f0e352b73d1a3157d8f4216a9eb8eac86dd97de884af3088fb78f2f4f2',
        '2f48554551b989bc7073c10a32cf3684c0369b3dd4f9631a65997c9c34bb2402'),
    'windows_codex_sealed_check.py': (
        '6d4890e9dbb7c0a08a4021f364ad1e89062c0ed033c2405f90eca3ea50974f36',
        '09aad24b337c91c7d74700435a7738497ab3253348efa542acf96fee21cb05f9'),
}


def require_submit_release(entry, plan):
    """A completed execution may check with its exact, verified recovery slot only."""
    from .release_protected_tools import (BUNDLED_MXC_PATH, BUNDLED_NODE_PATH,
                                          INVENTORY_PATH, MAC_PPTX_NODE_PATH)
    from .updates.slots import pointer

    error = 'scoped-git-release-approval-changed'
    approved = plan['admission']
    expected = approved['runtime_manifest_sha256']
    entry.lease.check()
    if windows_claude_copy(plan):
        # This SDK verifier and checker have no qualified cross-release transition.
        key = approved['os'], approved['architecture'], approved['agent']
        profile, _ = _policy(entry.lease.verified.release, key, pseudonym=True)
        require(expected == entry.pointer['manifest_sha256'] == entry.lease.verified.manifest_sha256 and
                approved['profile'] == profile, error)
    if entry.pointer['manifest_sha256']==expected:
        return None
    slots = entry.home.slots
    _, state = slots.selection()
    active = entry.lease.verified
    prior = state['recovery']
    require(state['selected']==entry.pointer==pointer(active) and prior is not None
            and prior.get('manifest_sha256')==expected,error)
    previous = slots.verify(prior)
    require(pointer(previous)==prior and previous.sequence < active.sequence,error)
    key = approved['os'],approved['architecture'],approved['agent']
    profile, pins = _policy(previous.release,key)
    require(key[:2]==(entry.home.os_name,entry.home.architecture) and
            (profile,pins)==_policy(active.release,key) and approved['profile']==profile,error)

    def inventory(slot):
        root = slots.root/'slots'/slot.slot
        raw = entry.home.files.read(root/'manifest.json',4*1024*1024)
        require(sha256(raw).hexdigest()==slot.manifest_sha256,error)
        return {item['path']:item['sha256'] for item in decode_canonical(raw)['inventory']}

    old, current = inventory(previous), inventory(active)
    root = slots.root/'slots'/previous.slot
    tools = plan['tools']
    policy_files = [INVENTORY_PATH]
    if key==_MAC:
        require(tools['mxc']['path']==pins['sandbox_path'],error)
        policy_files.append('lib/colvia/platforms/darwin_pptx_sealed.py')
        roles = {'checker':MAC_PPTX_NODE_PATH}
    else:
        roles = {'checker':BUNDLED_NODE_PATH, 'mxc':BUNDLED_MXC_PATH}
        modules = ['windows_scoped_git.py']
        if key[2] == 'codex':
            modules.extend(('windows_codex_sealed_check.py', 'windows_codex_mxc_check.py',
                            'windows_codex_seal_observation.py'))
        for module in modules:
            path = 'lib/colvia/platforms/' + module
            require(path in old and path in current and
                    (old[path] == current[path] or
                     (old[path], current[path]) == _WINDOWS_CHECK_COMPAT.get(module)), error)
    for path in policy_files:
        require(path in old and old[path]==current.get(path),error)
    for name, path in roles.items():
        require(str(root/path)==tools[name]['path'] and
                old.get(path)==current.get(path)==pins[name]==tools[name]['sha256'],error)
    entry.lease.check()
    return root


def _windows_claude_closed(entry, service, chain, *, key, profile, pins):
    plan, sealed = chain['plan'], chain['session']
    session = sealed.payload['session']
    tools = plan.payload['tools']
    dynamic = installed_claude_tool(tools['agent'])
    require(plan.ref.version in ((WINDOWS_CLAUDE_FLAT_PLAN, WINDOWS_CLAUDE_EXPANDED_PLAN)
                                 if dynamic else (4, 5)) and
            set(tools) == {'agent', 'checker', 'mxc'} and
            all(tools[role]['sha256'] == pins[role] for role in ('checker', 'mxc')) and
            plan.payload['check_environment'] in ('sealed-inputs/no-network/scratch-only/v1', NODE_INPUT_ENV)
            and 'pseudonym' not in session and 'codex_launch' not in session and
            session.get('mxc_sha256') == pins['mxc'] and session.get('profile') == profile, _ERROR)
    service.require_claude_launch(plan, session)
    if dynamic:
        require(tools['agent'] == _CLAUDE_070, _ERROR)
    else:
        # Fixed agents have no separately sealed launch identity. Do not
        # infer an unrecorded identity from the CLI now on disk.
        require(tools['agent']['sha256'] == _FIXED_070[key[1]] and
                session.get('agent_version') == '2.1.333 (Claude Code)', _ERROR)
    proof = session.get('claude_headless')
    require(type(proof) is dict and set(proof) == {'result_sha256', 'file_hooks_sha256'}, _ERROR)
    calls = session.get('shell_calls')
    require(type(calls) is dict and type(calls.get('count')) is int and calls['count'] >= 0, _ERROR)
    for value in (session.get('probe_sha256'), session.get('policy_sha256'),
                  calls.get('sha256'), *proof.values()):
        digest(value)


def _windows_claude(entry, service, chain, *, key, profile, pins):
    _windows_claude_closed(entry, service, chain, key=key, profile=profile, pins=pins)
    plan, submission = chain['plan'], chain['submission']
    require(submission.ref.version == (3 if 'changes' in plan.payload else 2), _ERROR)
    _check_windows_submission(service, plan, submission)


def _check_windows_submission(service, plan, submission):
    # Reconstruct the submitted inputs, including unchanged
    # files and rename destinations, never reading the retired edit folder.
    edited = service.projection_bytes(plan)
    for name, action in plan.payload.get('changes', {}).items():
        if action == 'delete':
            edited.pop(name, None)
    edited.update({name: service.raw(ref) for name, ref in service.reviewed_refs(plan, submission).items()})
    inputs = service.input_bytes(plan)
    if windows_claude_copy(plan.payload):
        from .pseudonym_builtin_check import is_builtin_check, require_builtin_check

        require(set(edited) == set(plan.payload['preimages']) and not inputs.keys() & edited.keys(), _ERROR)
        if is_builtin_check(plan.payload):
            require_builtin_check(plan.payload, dict(inputs, **edited))
        else:
            require(inputs.keys() == plan.payload['inputs'].keys(), _ERROR)
    inputs = dict(inputs, **edited)
    output = service.raw(link(submission, 'output'))
    streams = decode_canonical(output)
    check = submission.payload['check']
    require(type(streams) is dict and set(streams) == {'stdout', 'stderr'} and
            all(type(value) is str for value in streams.values()) and
            check.get('meaning') == 'observed-exit-and-output-for-bound-inputs' and
            type(check['exit']) is int and check['exit'] == 0 and
            check['output'] == sha256(output).hexdigest() and
            check['input'] == sha256(canonical_bytes({
                name: sha256(body).hexdigest() for name, body in inputs.items()
            })).hexdigest(), _ERROR)


def _copy_session(service, chain, preview):
    # The SDK verifier binds the immutable goal and reservation, never the live CLI.
    from .platforms.windows_claude_copy import verify_recorded_session
    proof = {name: chain[name] for name in ('plan', 'approval', 'start', 'session')}
    plan, start, sealed = proof['plan'], proof['start'], proof['session']
    if 'revision' in chain:
        proof['revision'] = chain['revision']
    session = sealed.payload['session']
    require_execution_agent(plan, start, session)
    require(start.ref.version == (4 if 'revision' in proof else 3) and sealed.ref.version == 1 and
            ('revision' in proof or session['pseudonym']['copy_sha256'] == preview), _ERROR)
    service.require_claude_launch(plan, session)
    require(verify_recorded_session(proof) is True, _ERROR)
    return tuple(map(int, session['agent_version'].split(' ', 1)[0].split('.')))


def _windows_copy_closed(entry, service, chain, *, key, profile, pins):
    from .platforms.windows_architecture import native_windows_architecture
    from .platforms.windows_pseudonym_work import inspect_grant

    plan = chain['plan']
    p = plan.payload
    require(key == ('windows', native_windows_architecture(), 'claude-code') and
            plan.ref.version in PSEUDONYM_PLANS and windows_claude_copy(p) and
            profile == WINDOWS_CLAUDE_COPY_PROFILES[key[1]] and
            p['tools']['agent'] == _CLAUDE_070 and
            all(p['tools'][name]['sha256'] == pins[name] for name in ('checker', 'mxc')), _ERROR)
    check_plan(p)
    target, = pseudonym_target(p['preimages'])
    _, grant = inspect_grant(service, p['pseudonym_grant'], p['work'], target)
    require(grant.get('manual_review') is True, _ERROR)
    digest(grant.get('preview_sha256'))
    version = _copy_session(service, chain, grant['preview_sha256'])
    if 'revision' in chain:
        # The owner can confirm new masks on a revision. Bind the previous
        # execution separately and reject any downgrade or swapped result.
        earlier, revision = service.revision_predecessor(chain['revision'], chain['approval'])
        sealed = service.obj(link(earlier, 'previous'))
        prior = dict(plan=plan, approval=chain['approval'], session=sealed,
                     start=service.obj(link(sealed, 'previous')))
        if revision is not None:
            prior['revision'] = revision
        require(version >= _copy_session(service, prior, grant['preview_sha256']), _ERROR)
        service.reviewed_refs(plan, earlier)


def _windows_copy(entry, service, chain, *, key, profile, pins):
    _windows_copy_closed(entry, service, chain, key=key, profile=profile, pins=pins)
    plan, submission = chain['plan'], chain['submission']
    require(submission.ref.version == 4 and
            submission.payload.get('pseudonym') == chain['session'].payload['session']['pseudonym'] and
            submission.payload['paths'] == list(plan.payload['preimages']) and
            set(submission.payload['check']) == {'exit', 'meaning', 'input', 'output'}, _ERROR)
    _check_windows_submission(service, plan, submission)


def _verify_round(entry, service, chain, key, verifier):
    entry.lease.check()
    plan, approval, start, sealed = (chain[name] for name in ('plan','approval','start','session'))
    decision = chain.get('revision',approval)
    require(link(sealed,'previous') == start.ref and link(start,'previous') == decision.ref and
            (decision is approval or link(decision,'approval') == approval.ref) and
            link(approval,'previous') == plan.ref, _ERROR)
    admitted = plan.payload['admission']
    require((admitted['os'],admitted['architecture'],admitted['agent']) == key, _ERROR)
    profile, pins = _policy(_release(entry,admitted['runtime_manifest_sha256']),key,
                            pseudonym='pseudonym_grant' in plan.payload)
    closed = sealed.payload['session']
    require(admitted['profile'] == closed.get('profile') == profile and
            closed.get('closed') is True and closed.get('child') == 'closed' and
            closed.get('protected') is True, _ERROR)
    require_execution_agent(plan,start,closed)
    verifier(entry,service,chain,key=key,profile=profile,pins=pins)
    entry.lease.check()


def verify_closed(entry, service, key, chain):
    if key == _MAC:
        from .platforms.darwin_pseudonym_recorded_review import verify_closed_session
    elif key[0]=='windows' and key[2]=='codex':
        from .platforms.windows_architecture import native_windows_architecture
        from .platforms.windows_codex_recorded_review import verify_closed_session
        require(native_windows_architecture()==key[1],_ERROR)
    elif windows_claude_copy(chain['plan'].payload):
        verify_closed_session = _windows_copy_closed
    else:
        verify_closed_session = _windows_claude_closed
    _verify_round(entry,service,chain,key,verify_closed_session)


def bind_recorded_review(entry, service, chain, key, pseudonym):
    """Return a check for just this submission, or keep the original live gate."""
    session = chain['session'].payload['session']
    if key == _MAC and pseudonym:
        tools = chain['plan'].payload['tools']
        if tools['checker']['sha256'] != _MAC_070['checker']:
            return None  # Legacy three-image profiles still require live admission.
        from .platforms.darwin_pseudonym_recorded_review import verify_recorded_review
    elif key[0] == 'windows' and key[2] == 'codex' and 'codex_launch' in session:
        from .platforms.windows_architecture import native_windows_architecture
        from .platforms.windows_codex_recorded_review import verify_recorded_review

        require(native_windows_architecture() == key[1], 'scoped-git-release-unqualified')
    elif key[0] == 'windows' and key[2] == 'claude-code' and pseudonym:
        verify_recorded_review = _windows_copy
    elif key[0] == 'windows' and key[2] == 'claude-code' and not pseudonym and 'claude_headless' in session:
        plan = chain['plan']
        if plan.ref.version in (4, 5) and plan.payload['tools']['agent']['sha256'] != _FIXED_070.get(key[1]):
            # Older retained tools have no separate signed launch receipt.
            # Only their original live qualification may validate them.
            return None
        verify_recorded_review = _windows_claude
    else:
        return None
    expected = chain['submission'].ref

    def verify(current):
        submission = current['submission']
        require(submission.ref == expected and link(submission,'previous') == current['session'].ref, _ERROR)
        _verify_round(entry,service,current,key,verify_recorded_review)

    return verify
