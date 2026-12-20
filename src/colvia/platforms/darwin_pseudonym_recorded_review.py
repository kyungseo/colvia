"""Verify a recorded Mac pseudonym V4 under its original release policy."""

from hashlib import sha256
from pathlib import Path
import re
import stat
from uuid import UUID

from ..binding import NativeLocation, legacy_darwin, persistent
from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..records import link
from ..scoped_git_records import pseudonym_receipt, pseudonym_target, tool
from .darwin_claude_pptx import approved_pseudonym_goal_v1
from .darwin_pptx_in_place import _installed_claude_layout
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
    version,_ = _installed_claude_layout(Path.home(),Path(tools['agent']['path']))
    require(re.fullmatch(r'[0-9]{1,4}(?:\.[0-9]{1,4}){2}',version) is not None and
            tuple(map(int,version.split('.')))>=pins['minimum'],ERROR)


def _check_chain(chain, key, profile, pins):
    require(key==_KEY and profile==_PROFILE and pins['goal_template']=='mac-pseudonym-goal-v1',ERROR)
    plan,approval,start,session,submission=(chain[name] for name in ('plan','approval','start','session','submission'))
    require(plan.ref.kind=='scoped-git.plan' and plan.ref.version in (6,9) and
            approval.ref.kind=='scoped-git.approval' and start.ref.kind=='scoped-git.start' and
            session.ref.kind=='scoped-git.session' and session.ref.version==1 and
            submission.ref.kind=='scoped-git.submission' and submission.ref.version==4,ERROR)
    p=plan.payload
    admission=p['admission']
    require(tuple(admission[k] for k in ('os','architecture','agent'))==key and admission['profile']==profile and
            p['check_environment']=='sealed-inputs/no-network/scratch-only/v1' and p['argv']==['check.cjs'],ERROR)
    _sha(admission['runtime_manifest_sha256'])
    target,=pseudonym_target(p['preimages'])
    require(submission.payload['paths']==[target],ERROR)
    if plan.ref.version==9:
        require(p['changes'] in ({target:'add'},{target:'modify'}) and p['renames']=={} and p['ancestors']=={},ERROR)
    _check_tools(p['tools'],pins)
    revision=chain.get('revision')
    decision=revision if revision is not None else approval
    require(link(approval,'previous')==plan.ref and link(start,'previous')==decision.ref and
            link(session,'previous')==start.ref and link(submission,'previous')==session.ref,ERROR)
    if revision is not None:
        require(revision.ref.kind=='scoped-git.revision' and start.ref.version==2 and
                link(revision,'approval')==approval.ref,ERROR)
    else:
        require(start.ref.version==1,ERROR)
    return plan,approval,revision,session,submission,target


def _check_session(plan, approval, revision, session, submission, target, pins):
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
    proof=observed['pseudonym']
    pseudonym_receipt(proof)
    require(proof==submission.payload['pseudonym'] and proof['grant_sha256']==plan.payload['pseudonym_grant'],ERROR)
    return proof


def _check_review(service,plan,revision,submission,target,proof):
    _,grant=inspect_grant(service,proof['grant_sha256'],plan.payload['work'],target)
    # A revision may have received a different, newly confirmed mask selection.
    _sha(grant.get('preview_sha256'))
    require(grant.get('manual_review') is True and
            (revision is not None or proof['copy_sha256']==grant['preview_sha256']),ERROR)
    reviewed=service.reviewed_refs(plan,submission)
    require(set(reviewed)=={target},ERROR)
    body=service.raw(reviewed[target])
    require(_digest(body)==proof['edit_sha256'],ERROR)
    edited=service.projection_bytes(plan)
    require(set(edited)=={target},ERROR)
    edited.update({target:body})
    inputs=service.input_bytes(plan)
    require('check.cjs' in inputs and not inputs.keys() & edited.keys(),ERROR)
    check=submission.payload['check']
    output=service.raw(link(submission,'output'))
    streams=decode_canonical(output)
    require(type(streams) is dict and set(streams)=={'stdout','stderr'} and
            all(type(value) is str for value in streams.values()) and
            type(check['exit']) is int and check['exit']==0 and
            check['meaning']=='observed-exit-and-output-for-bound-inputs' and
            check['output']==_digest(output) and check['input']==_digest(canonical_bytes(
                {name:_digest(raw) for name,raw in dict(inputs,**edited).items()})),ERROR)


def verify_recorded_review(entry, service, chain, *, key, profile, pins):
    """Revalidate a submitted V4 after the caller proves its release activation.

    The historical release minted the protected session and successful check
    attestation. Initial live file stamps and native closure/probe transcripts
    are not retained, so only their recorded digests can be checked here.
    """
    entry.lease.check()
    try:
        plan,approval,revision,session,submission,target=_check_chain(chain,key,profile,pins)
        if revision is not None:
            earlier,_=service.revision_predecessor(revision,approval)
            service.reviewed_refs(plan,earlier)
        proof=_check_session(plan,approval,revision,session,submission,target,pins)
        _check_review(service,plan,revision,submission,target,proof)
    except RecordError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError, OSError):
        raise RecordError(ERROR) from None
    entry.lease.check()
