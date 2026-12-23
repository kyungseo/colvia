"""Verify a recorded Mac pseudonym V4 under its original release policy."""

from hashlib import sha256
from pathlib import Path
import re
import stat
from uuid import UUID

from ..binding import NativeLocation, legacy_darwin, persistent
from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..records import link
from ..pseudonym_builtin_check import CHECK_FILE, CHECK_BYTES, is_builtin_check, require_builtin_check
from ..scoped_git_records import pseudonym_receipt, pseudonym_target, tool
from .darwin_claude_pptx import approved_pseudonym_goal_v1
from .darwin_pptx_in_place import recorded_claude_version
from .darwin_scoped_git import mac_agent_binding
from .darwin_scoped_goal import approved_work_goal_v1
from .windows_pseudonym_work import inspect_grant

ERROR = 'scoped-git-mac-pseudonym-recorded-seal-unproven'
_PROFILE = 'colvia-mac-claude-pptx'
_KEY = ('macos','arm64','claude-code')


def _digest(raw):
    return sha256(raw).hexdigest()


def _sha(value):
    require(type(value) is str and re.fullmatch('[0-9a-f]{64}',value),ERROR)


def _check_tools(tools, pins):
    require(type(tools) is dict and set(tools)=={'agent','checker','mxc'},ERROR)
    for record in tools.values():
        tool(record)
        path=Path(record['path'])
        require(path.is_absolute() and str(path)==record['path'] and '..' not in path.parts,ERROR)
        identity=record['identity']
        require(type(identity) is dict and set(identity)=={
            'native_path','volume','file_id','mode','size','mtime_ns','ctime_ns'},ERROR)
        require(identity['native_path']=='' and all(type(identity[field]) is int for field in
                ('mode','size','mtime_ns','ctime_ns')) and stat.S_ISREG(identity['mode']) and
                identity['mode']&0o111 and identity['size']>0,ERROR)
        location=NativeLocation(record['path'],identity['volume'],identity['file_id'])
        require(persistent(location) or legacy_darwin(location) and int(location.file_id)>0,ERROR)
    require(tools['checker']['sha256']==pins['checker'] and tools['mxc']['path']==pins['sandbox_path'],ERROR)
    # Validate the recorded version lexically. The live image may be absent.
    require(recorded_claude_version(tools['agent'])>=pins['minimum'],ERROR)


def _check_chain(chain, key, profile, pins):
    require(key==_KEY and profile==_PROFILE and pins['goal_template']=='mac-pseudonym-goal-v1',ERROR)
    plan,approval,start,session=(chain[name] for name in ('plan','approval','start','session'))
    submission=chain.get('submission')
    require(plan.ref.kind=='scoped-git.plan' and plan.ref.version in (6,9) and
            approval.ref.kind=='scoped-git.approval' and start.ref.kind=='scoped-git.start' and
            session.ref.kind=='scoped-git.session' and session.ref.version==1,ERROR)
    if submission is not None:
        require(submission.ref.kind=='scoped-git.submission' and submission.ref.version==4,ERROR)
    p=plan.payload
    admission=p['admission']
    require(tuple(admission[k] for k in ('os','architecture','agent'))==key and admission['profile']==profile,ERROR)
    if is_builtin_check(p):
        require_builtin_check(p)
    else:
        require(p['check_environment']=='sealed-inputs/no-network/scratch-only/v1' and p['argv']==['check.cjs'],ERROR)
    _sha(admission['runtime_manifest_sha256'])
    target,=pseudonym_target(p['preimages'])
    if submission is not None:
        require(submission.payload['paths']==[target] and link(submission,'previous')==session.ref,ERROR)
    if plan.ref.version==9:
        require(p['changes'] in ({target:'add'},{target:'modify'}) and p['renames']=={} and p['ancestors']=={},ERROR)
    _check_tools(p['tools'],pins)
    revision=chain.get('revision')
    decision=revision if revision is not None else approval
    require(link(approval,'previous')==plan.ref and link(start,'previous')==decision.ref and
            link(session,'previous')==start.ref,ERROR)
    if revision is not None:
        require(revision.ref.kind=='scoped-git.revision' and start.ref.version in (2,4) and
                link(revision,'approval')==approval.ref,ERROR)
    else:
        require(start.ref.version in (1,3),ERROR)
    return plan,approval,revision,start,session,submission,target


def _check_session(plan, approval, revision, start, session, target, pins):
    observed=session.payload['session']
    require(observed.get('profile')==_PROFILE and observed.get('protected') is True and
            observed.get('closed') is True and observed.get('child')=='closed' and
            observed.get('policy_sha256')==pins['policy_sha256'],ERROR)
    if 'last_passed_step' in observed:
        require(observed['last_passed_step']=='claude-clean-exit',ERROR)
    require(type(observed.get('session')) is str and str(UUID(observed['session']))==observed['session'] and
            UUID(observed['session']).version==4,ERROR)
    for name in ('policy_sha256','probe_sha256','closure_sha256','launch_sha256',
                 'approved_goal_sha256','bound_launch_sha256'):
        _sha(observed.get(name))
    base=approved_work_goal_v1(plan.ref.sha256,approval.ref.sha256,
             revision.ref.sha256 if revision is not None else None,plan.payload['title'],
             revision.payload['statement'] if revision is not None else None)
    goal=approved_pseudonym_goal_v1(base,target,result_limit=pins['result_limit']).digest()
    require(observed['approved_goal_sha256']==goal and observed['bound_launch_sha256']==_digest(canonical_bytes(
            {'launch':observed['launch_sha256'],'goal':goal})),ERROR)
    agent_fields={'mac_agent','mac_agent_binding_sha256'}
    if start.ref.version in (3,4):
        require('fixed_agent' not in plan.payload,ERROR)
        require(agent_fields<=observed.keys() and start.payload.get('execution_agent')==observed['mac_agent'] and
                observed['mac_agent_binding_sha256']==mac_agent_binding(observed),ERROR)
        _check_tools(dict(plan.payload['tools'],agent=observed['mac_agent']),pins)
        if plan.payload.get('agent_selection')!='installed':
            require(observed['mac_agent']==plan.payload['tools']['agent'],ERROR)
        require(recorded_claude_version(observed['mac_agent'])>=
                recorded_claude_version(plan.payload['tools']['agent']),ERROR)
    else:
        require('agent_selection' not in plan.payload and not agent_fields.intersection(observed)
                and 'execution_agent' not in start.payload,ERROR)
    proof=observed['pseudonym']
    pseudonym_receipt(proof)
    require(proof['grant_sha256']==plan.payload['pseudonym_grant'],ERROR)
    return proof


def _check_grant(service,plan,revision,target,proof):
    _,grant=inspect_grant(service,proof['grant_sha256'],plan.payload['work'],target)
    # A revision may have received a different, newly confirmed mask selection.
    _sha(grant.get('preview_sha256'))
    require(grant.get('manual_review') is True and
            (revision is not None or proof['copy_sha256']==grant['preview_sha256']),ERROR)


def _check_review(service,plan,submission,target,proof):
    require(proof==submission.payload['pseudonym'],ERROR)
    reviewed=service.reviewed_refs(plan,submission)
    require(set(reviewed)=={target},ERROR)
    body=service.raw(reviewed[target])
    require(_digest(body)==proof['edit_sha256'],ERROR)
    edited=service.projection_bytes(plan)
    require(set(edited)=={target},ERROR)
    edited.update({target:body})
    inputs=service.input_bytes(plan)
    if is_builtin_check(plan.payload):
        require_builtin_check(plan.payload)
        require(inputs=={CHECK_FILE:CHECK_BYTES},ERROR)
    else:
        require('check.cjs' in inputs,ERROR)
    require(not inputs.keys() & edited.keys(),ERROR)
    check=submission.payload['check']
    output=service.raw(link(submission,'output'))
    streams=decode_canonical(output)
    require(type(streams) is dict and set(streams)=={'stdout','stderr'} and
            all(type(value) is str for value in streams.values()) and
            type(check['exit']) is int and check['exit']==0 and
            check['meaning']=='observed-exit-and-output-for-bound-inputs' and
            check['output']==_digest(output) and check['input']==_digest(canonical_bytes(
                {name:_digest(raw) for name,raw in dict(inputs,**edited).items()})),ERROR)


def _verified_closed_session(service,chain,key,profile,pins):
    plan,approval,revision,start,session,submission,target=_check_chain(chain,key,profile,pins)
    proof=_check_session(plan,approval,revision,start,session,target,pins)
    if revision is not None:
        earlier,previous_revision=service.revision_predecessor(revision,approval)
        service.reviewed_refs(plan,earlier)
        if start.ref.version==4:
            prior=service.obj(link(earlier,'previous'))
            prior_start=service.obj(link(prior,'previous'))
            prior_proof=_check_session(plan,approval,previous_revision,prior_start,prior,target,pins)
            require(prior_proof==earlier.payload['pseudonym'],ERROR)
            previous=prior.payload['session'].get('mac_agent',plan.payload['tools']['agent'])
            require(recorded_claude_version(session.payload['session']['mac_agent'])>=
                    recorded_claude_version(previous),ERROR)
    _check_grant(service,plan,revision,target,proof)
    return plan,submission,target,proof


def verify_closed_session(entry, service, chain, *, key, profile, pins):
    """Validate a historical closed edit before running the live sealed checker."""
    entry.lease.check()
    try:
        _verified_closed_session(service,chain,key,profile,pins)
    except RecordError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        raise RecordError(ERROR) from None
    entry.lease.check()


def verify_recorded_review(entry, service, chain, *, key, profile, pins):
    """Revalidate a submitted V4 after the caller proves its release activation.

    The historical release minted the protected session and successful check
    attestation. Initial live file stamps and native closure/probe transcripts
    are not retained, so only their recorded digests can be checked here.
    """
    entry.lease.check()
    try:
        plan,submission,target,proof=_verified_closed_session(service,chain,key,profile,pins)
        require(submission is not None,ERROR)
        _check_review(service,plan,submission,target,proof)
    except RecordError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        raise RecordError(ERROR) from None
    entry.lease.check()
