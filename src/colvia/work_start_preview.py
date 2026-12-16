"""Read-only default recommendation for a new managed Work."""

from .codec import RecordError, require
from .connect_readiness import readiness_reason
from .effects import guard
from .managed_scoped_git import managed_plan_tools, managed_service, profile_key, qualified_profile, require_codex_plan_scope
from .scoped_git_attributes import AttributeRefusal
from .scoped_git_records import PREFIX
from .work import work_key


def _windows_git_preview_reason(workspace, code):
    if code != 'git-observation-unavailable':
        return code
    try:
        status = workspace.git._run(workspace.root,
            ('status','--porcelain=v2','--branch','--untracked-files=no','--no-ahead-behind','-z'),
            limit=65536)
    except (RecordError, OSError):
        return code
    header = status.stdout.split(b'\x00', 2)
    if len(header) < 2:
        return code
    oid, branch = header[:2]
    prefix = b'# branch.head '
    if (oid == b'# branch.oid (initial)' and branch.startswith(prefix)
            and branch[len(prefix):] not in (b'', b'(unknown)', b'(detached)')):
        return 'scoped-git-first-commit-required'
    return code


def preview_work_start(entry, authority, store, workspace, args):
    require(entry is not None and store.readonly and authority is not None,
            'scoped-git-start-preview-unavailable')
    root = store.root().ref
    ordinary_key = work_key(args.work)
    existing = {mode:command for mode,command,key in (
        ('ordinary','ordinary view',ordinary_key),
        ('protected','scoped-git view',PREFIX+args.work),
    ) if store.head(key) is not None}
    result = {'kind':'work-start-preview','work':args.work,'writes_records':False,
              'requested_network':args.network}
    if existing:
        return dict(result,state='existing-work',existing=existing)
    # Pending effects can prevent either kind of new Work.
    guard(store)
    qualifiable_codex = None
    request_copy = bool(getattr(args,'pseudonym',False))
    pseudonym = request_copy or bool(getattr(args,'pseudonym_grant',None))
    key = None
    try:
        key = profile_key(args.agent_kind)
        if key[0] == 'windows':
            from .platforms.windows_architecture import require_windows_protection_build

            require_windows_protection_build()
        require(workspace.git is not None,'scoped-git-worktree-required')
        require(args.network == 'work-only','scoped-git-external-network-unavailable')
        if args.agent_kind is None:
            return dict(result,state='protected-inputs-required',missing=['--agent-kind'],
                        ordinary_command='ordinary plan')
        if key[0]=='windows' and key[2]=='codex' and (key[1]=='arm64' or pseudonym):
            qualifiable_codex = 'ARM64' if key[1]=='arm64' else 'x64'
        qualified_profile(key, **({'pseudonym':True} if pseudonym else {}))
        if request_copy:
            from .pseudonym_intake import commitment_for
            from .scoped_git import ScopedGitWork
            from .scoped_git_records import pseudonym_target

            target, = pseudonym_target(args.target)
            args.pseudonym_grant = commitment_for(ScopedGitWork(store, workspace, authority), args.work, target)
        extra={'pseudonym':True} if getattr(args,'pseudonym_grant',None) else {}
        missing = ['--'+name for name in ('title','input','arg') if not getattr(args,name)]
        roles = ('mxc','agent','checker')
        if any(getattr(args,name) for name in roles):
            missing.extend('--'+name for name in roles if not getattr(args,name))
        if not (args.target or args.add or args.delete or args.rename):
            missing.append('--target / --add / --delete / --rename')
        if missing:
            return dict(result,state='protected-inputs-required',missing=missing,
                        ordinary_command='ordinary plan')
        try:
            require_codex_plan_scope(args)
        except RecordError as error:
            if error.code != 'scoped-git-release-unqualified':
                raise
            raise RecordError('scoped-git-codex-plan-scope-unsupported') from error
        tools = managed_plan_tools(entry,args)
        scoped = managed_service(entry,authority,store,workspace,'plan',args.work,args.agent_kind,preview=True,**extra)
        proposal = scoped.plan(None,args.work,args.target,args.title,args.input,args.arg,
                               **tools,add=args.add,
                               delete=args.delete,rename=args.rename,reuse_prettier=args.reuse_prettier,
                               preview=True,pseudonym_grant=getattr(args,'pseudonym_grant',None),
                               automatic_agent=not any(getattr(args,role) for role in ('agent','checker','mxc')))
    except (RecordError,OSError) as error:
        code = (error.code if isinstance(error,RecordError) else
                'access-denied' if isinstance(error,PermissionError) else 'workspace-access-unavailable')
        if key is not None and key[0] == 'windows' and workspace.git is not None:
            code = _windows_git_preview_reason(workspace, code)
        reason = readiness_reason(code)
        if code in ('scoped-git-first-commit-required','git-observation-unavailable'):
            return dict(result,state='protected-unavailable',reason=reason)
        if code == 'scoped-git-pseudonym-owner-selection-required' and getattr(args, 'pseudonym', False):
            from .presentation import failure

            return dict(result,state='pseudonym-owner-selection-required',
                        reason={'code':code, 'message':failure(code)})
        if qualifiable_codex is not None and code == 'scoped-git-release-unqualified':
            protection = '가명 사본 보호' if pseudonym else '일반 파일 보호'
            reason['message'] = (f'이 설치판의 Windows {qualifiable_codex} Codex {protection} 검증이 필요합니다. '
                                 '이 조합을 확인한 설치판에서 Work 미리보기를 다시 실행하세요.')
            return dict(result,state='protected-unavailable',reason=reason)
        if isinstance(error,AttributeRefusal):
            reason.update(path=error.path,attribute=error.attribute)
            if error.expected_eol is not None:
                reason['expected_eol']=error.expected_eol
        if key == ('macos','arm64','claude-code') and pseudonym:
            from .platforms.darwin_pptx_in_place import InPlaceSetup, InPlaceSetupRequired

            if isinstance(error, InPlaceSetupRequired):
                return dict(result,state='protected-tools-setup-required',setup=error.setup,reason=reason)
            if code.startswith('protected-tool-'):
                return dict(result,state='protected-tools-setup-required',setup=InPlaceSetup(entry).preview(),reason=reason)
        elif code.startswith('protected-tool-'):
            from .protected_tools import ProtectedTools

            setup = ProtectedTools(entry,args.agent_kind,bool(getattr(args,'pseudonym_grant',None))).preview()
            return dict(result,state='protected-tools-setup-required',setup=setup,reason=reason)
        if code in ('scoped-git-agent-cli-missing','scoped-git-agent-cli-unverified',
                    'access-denied','workspace-access-unavailable','workspace-location-changed',
                    'wrong-workspace','workspace-registration-required',
                    'scoped-git-windows-build-unqualified','scoped-git-mxc-capability-unproven'):
            return dict(result,state='protected-unavailable',reason=reason)
        return dict(result,state='ordinary-choice-required',reason=reason,ordinary_command='ordinary plan')
    require(store.root().ref==root,'scoped-git-start-preview-changed')
    network={'tools':'work-only','checker':'blocked'}
    return dict(result,state='protected-proposed',recommended='protected',proposal=proposal,network=network,
                compatibility_notice='first-protected-record-blocks-older-writers',
                protected_command='scoped-git plan',ordinary_command='ordinary plan')
