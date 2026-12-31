"""Read-only default recommendation for a new managed Work."""

from .adapters.git import AttributeSyntaxWarning, HeadUnavailable
from .codec import RecordError, require
from .connect_readiness import readiness_reason
from .effects import guard
from .managed_scoped_git import managed_plan_tools, managed_service, profile_key, qualified_profile, require_codex_plan_scope
from .scoped_git_attributes import AttributeRefusal, UnsupportedAttribute, attribute_sources
from .tree import logical_path
from .platforms.owned_install_files import present
from .scoped_git_records import PREFIX, PseudonymTargetRefused
from .ui_language import ui_text
from .work import ordinary_scope, work_key


def mac_claude_sign_in_check():
    # The outer agent performs this check after consent. Preview and approval
    # never launch Claude or add a paid request to a direct CLI invocation.
    return {
        'by': 'agent', 'when': 'before-start', 'subscription_requests': 1,
        'notice': ui_text(
            '작업을 승인하면 시작 직전에 에이전트가 Claude Code에 짧은 요청을 한 번 보내 로그인을 확인합니다. 개인 구독 사용량에 포함됩니다.',
            'After approval, your agent sends Claude Code one short request just before starting to check your sign-in. It counts toward your personal subscription usage.'),
        'arguments': [
            '--print', '--safe-mode', '--output-format', 'json', '--max-turns', '1',
            '--no-session-persistence', '--setting-sources', '', '--permission-mode', 'dontAsk',
            '--tools', '', '--no-chrome', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
            '--disable-slash-commands', '--system-prompt', 'Reply with OK only.', 'OK',
        ],
    }


def _require_file_paths(root, names, additions, *, require_new=False):
    # A directory is not a file selection. Do not traverse it as a Git pathspec.
    import stat

    for name in set(names):
        path = root
        parts = logical_path(name).split('/')
        for index, part in enumerate(parts):
            path = path/part
            try:
                info = path.lstat()
            except FileNotFoundError:
                require(name in additions,'scope-entry-not-regular')
                break  # A file to add may have new parent directories.
            require(not getattr(info,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    'scope-entry-not-regular')
            if index == len(parts)-1:
                require(stat.S_ISREG(info.st_mode),'scope-entry-not-regular')
                require(not require_new or name not in additions, 'scope-add-target-exists')
            else:
                require(stat.S_ISDIR(info.st_mode),'unsafe-scope-ancestor')


def _verify_ordinary(workspace, args, *, plain=False, require_new=False):
    """A route recommendation must not hide a broken Git baseline."""
    from .scoped_git import require_available_index

    _, topology, registrations = workspace.verify()
    changes = [*args.target,*args.add,*args.delete,*(name for pair in args.rename for name in pair)]
    names = [*changes,*(args.input or ())]
    if changes:
        ordinary_scope(changes)
    additions = set(args.add).union(pair[1] for pair in args.rename)
    _require_file_paths(workspace.root,names,additions.difference(args.input or ()),require_new=require_new)
    if topology.kind == 'plain':
        return changes, None
    git, root = workspace.git, workspace.root
    require(not plain and topology.kind == 'git' and git is not None,'git-observation-unavailable')
    require_available_index(topology,registrations,ordinary=True)
    git.policy(topology,())
    # Ordinary observation needs the entire index even for a single file.
    tracked = len(git.index(root))
    attribute_sources(topology,names)
    if names:
        from .work_impact import git_basis
        git_basis(workspace,names,new_plan=True,ordinary=True)
        return changes, tracked
    head, _ = git.review_ref(root).split(b'\0',1)
    # review_ref proves absence separately for an unborn branch.
    oid = head.removeprefix(b'HEAD ')
    if oid not in (b'0'*40,b'0'*64):
        observed = git._run(root, ('rev-parse','--verify','HEAD^{commit}'),limit=256)
        require(not observed.stderr and observed.stdout.strip() == oid,'git-observation-unavailable')
        # A valid commit ID does not prove that its tree can be read.
        tree = git._run(root,('cat-file','-e',oid.decode('ascii')+'^{tree}'),limit=4096)
        require(not tree.stderr,'git-observation-unavailable')
    return changes, tracked


def _reason_code(error):
    if isinstance(error,RecordError):
        return 'git-observation-unavailable' if error.code == 'git-topology-changed' else error.code
    return 'access-denied' if isinstance(error,PermissionError) else 'workspace-access-unavailable'


def _ordinary_preview(store, root, workspace, args, result):
    try:
        paths, tracked = _verify_ordinary(workspace, args, require_new=True)
        require(store.root().ref == root, 'scoped-git-start-preview-changed')
    except (RecordError, OSError) as error:
        reason = readiness_reason(_reason_code(error))
        if reason['code'] == 'scope-add-target-exists':
            reason['message'] = ui_text(
                '새로 만들 파일이 이미 있습니다. 편집할 파일과 새 파일을 다시 확인하세요.',
                'A file marked for creation already exists. Check which files to edit and which to add.')
        return dict(result, state='ordinary-unavailable', reason=reason)
    # This is a lower bound on project size. Do not scan untracked files or
    # run a workspace observation just to predict the cost of a future plan.
    notice = ui_text(
        '일반 Work는 프로젝트 파일을 직접 편집합니다. 수락 전에도 파일이 바뀌고 제출이 거절되거나 수락하지 않아도 변경이 남습니다.',
        'Ordinary Work edits project files directly before acceptance. Edits remain even if submission fails or you decline the result.')
    delay = ui_text(
        '파일이 1만 개를 넘으면 계획을 기록할 때 오래 걸릴 수 있습니다.',
        'Recording the plan can take a long time in projects with more than 10,000 files.')
    if tracked is not None and tracked > 10_000:
        delay = ui_text(
            f'Git이 추적하는 경로가 {tracked:,}개입니다. 프로젝트 규모와 기기 환경에 따라 계획 기록에 수분 이상 걸릴 수 있습니다.',
            f'Git tracks {tracked:,} paths. Recording the plan may take several minutes or longer, depending on your project and device.')
        if profile_key(None)[0] == 'windows':
            delay += ui_text(
                ' Windows x64에서 작은 파일 1만 개로 한 번 측정한 결과, 다섯 단계에 총 146.6초가 걸렸습니다.'
                ' 계획 기록 51.49초, 승인 2.555초, 시작 26.184초, 제출 57.179초, 수락 9.235초입니다.'
                ' 준비 시간과 사람이나 모델이 작업한 시간은 제외했습니다.'
                ' Git 보호 Work가 준비돼 있다면 별도 사본에서 편집하도록 요청할 수 있습니다.',
                ' In one Windows x64 run with 10,000 small files, five steps took 146.6 seconds in total.'
                ' Recording the plan took 51.49 seconds, approval 2.555, startup 26.184, submission 57.179 and acceptance 9.235.'
                ' This excludes setup and time spent by people or the model.'
                ' If protected Git Work is ready, you can ask to edit a separate copy.')
    # The ordinary route does not provide a protected network environment.
    result.pop('requested_network')
    changes = {path:action for action,names in (('modify',args.target),('add',args.add),('delete',args.delete))
               for path in names}
    return dict(result, state='ordinary-proposed', recommended='ordinary', ordinary_command='ordinary plan',
                proposal=dict(title=args.title, scope=paths, changes=changes, renames=dict(args.rename)),
                direct_edit_notice=notice, plan_wait_notice=delay, tracked_paths=tracked)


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
    request_copy = bool(getattr(args,'pseudonym',False))
    pseudonym = request_copy or getattr(args,'pseudonym_grant',None) is not None

    kind = getattr(args, 'work_kind', None)
    # Before --kind, callers supplied the provider and protected checker
    # arguments directly. Never reinterpret those requests as direct edits.
    protected_options = (pseudonym or args.agent_kind is not None or getattr(args,'network_explicit',False)
                         or args.network != 'work-only'
                         or args.input or args.arg or args.reuse_prettier
                         or any(getattr(args,role) is not None for role in ('mxc','agent','checker')))
    if kind == 'ordinary' and protected_options:
        return dict(result, state='protected-unavailable', reason=dict(
            code='work-preview-mode-conflict', message=ui_text(
                '요청한 작업 방식과 보호 옵션이 서로 다릅니다. 작업을 멈추고 필요한 보호 범위를 확인하세요.',
                'The requested mode conflicts with the protection options. Stop and confirm the protection required.')))
    if kind != 'protected' and not protected_options:
        return _ordinary_preview(store,root,workspace,args,result)
    explicit_protection = pseudonym or kind == 'protected'

    def refusal(reason, *, choice=False):
        if choice and not explicit_protection:
            try:
                _verify_ordinary(workspace, args, plain=reason['code']=='scoped-git-worktree-required')
                require(store.root().ref==root,'scoped-git-start-preview-changed')
            except (RecordError,OSError) as error:
                reason = readiness_reason(_reason_code(error))
            else:
                return dict(result,state='ordinary-choice-required',reason=reason,ordinary_command='ordinary plan')
        return dict(result,state='protected-unavailable',reason=reason)

    from .scoped_git import ProtectedLayoutLimit
    planning = False
    key = None
    try:
        key = profile_key(args.agent_kind)
        if key[0] == 'windows':
            from .platforms.windows_architecture import require_windows_protection_build

            require_windows_protection_build()
        # Only positively established limitations can offer a different mode.
        # The same codes from later identity/policy checks are not permission.
        # A registered Git executable is also available to plain folders.
        if workspace.git is None or present(workspace.root/'.colvia-link.json'):
            return refusal(readiness_reason('scoped-git-worktree-required'), choice=True)
        if args.network == 'external':
            return refusal(readiness_reason('scoped-git-external-network-unavailable'), choice=True)
        require(args.network == 'work-only','scoped-git-external-network-unavailable')
        if args.agent_kind is None:
            return dict(result,state='protected-inputs-required',missing=['--agent-kind'])
        try:
            qualified_profile(key, **({'pseudonym':True} if pseudonym else {}))
        except RecordError as error:
            if key[:2] == ('macos','arm64') and not pseudonym and error.code == 'scoped-git-release-unqualified':
                return refusal(readiness_reason(error.code), choice=True)
            raise
        if pseudonym and key[0] == 'windows' and key[2] == 'claude-code':
            from .release_protected_tools import supply_for

            require(supply_for((*key, True), entry=entry) is not None, 'scoped-git-release-unqualified')
        if request_copy:
            from .pseudonym_intake import commitment_for
            from .scoped_git import ScopedGitWork
            from .scoped_git_records import pseudonym_target

            target, = pseudonym_target(args.target)
            args.pseudonym_grant = commitment_for(ScopedGitWork(store, workspace, authority), args.work, target)
        if pseudonym:
            require(bool(args.pseudonym_grant),'scoped-git-pseudonym-owner-selection-required')
        extra={'pseudonym':True} if pseudonym else {}
        fields = ('title',) if pseudonym and not (args.input or args.arg) else ('title','input','arg')
        missing = ['--'+name for name in fields if not getattr(args,name)]
        roles = ('mxc','agent','checker')
        if any(getattr(args,name) for name in roles):
            missing.extend('--'+name for name in roles if not getattr(args,name))
        if not (args.target or args.add or args.delete or args.rename):
            missing.append('--target / --add / --delete / --rename')
        if missing:
            return dict(result,state='protected-inputs-required',missing=missing)
        try:
            require_codex_plan_scope(args)
        except RecordError as error:
            if error.code != 'scoped-git-release-unqualified':
                raise
            raise RecordError('scoped-git-codex-plan-scope-unsupported') from error
        tools = managed_plan_tools(entry,args)
        scoped = managed_service(entry,authority,store,workspace,'plan',args.work,args.agent_kind,preview=True,**extra)
        planning = True
        proposal = scoped.plan(None,args.work,args.target,args.title,args.input,args.arg,
                               **tools,add=args.add,
                               delete=args.delete,rename=args.rename,reuse_prettier=args.reuse_prettier,
                               preview=True,pseudonym_grant=getattr(args,'pseudonym_grant',None),
                               automatic_agent=not any(getattr(args,role) for role in ('agent','checker','mxc')))
    except (RecordError,OSError) as error:
        code = _reason_code(error)
        if isinstance(error, HeadUnavailable) and key and key[0] == 'windows':
            try:
                workspace.git.require_unborn(workspace.root)
            except (RecordError, OSError):
                pass  # Keep the original refusal if the diagnosis is uncertain.
            else:
                code = 'scoped-git-first-commit-required'
        reason = readiness_reason(code)
        if pseudonym and isinstance(error, PseudonymTargetRefused):
            from .presentation import pseudonym_target_message

            reason['message'] = pseudonym_target_message()
        if code == 'scoped-git-pseudonym-owner-selection-required' and getattr(args, 'pseudonym', False):
            from .presentation import failure

            return dict(result,state='pseudonym-owner-selection-required',
                        reason={'code':code, 'message':failure(code)})
        if key == ('macos','arm64','codex') and pseudonym and code=='scoped-git-release-unqualified':
            reason['message'] = ui_text(
                '이 설치판에서는 Mac용 Codex로 가명 Work를 실행할 수 없습니다. 원본은 보내지 마세요. Mac에서 가명 사본을 사용하려면 Claude Code를 직접 선택하세요.',
                'This release does not support pseudonymous Work with Codex on Mac. Keep the original local. To use a pseudonymous copy on Mac, select Claude Code yourself.')
        if key and key[0]=='windows' and key[2]=='claude-code' and pseudonym and code=='scoped-git-release-unqualified':
            arch = {'arm64':'ARM64', 'x64':'x64'}.get(key[1], key[1])
            reason['message'] = ui_text(
                f'이 설치판에서는 Windows {arch}의 Claude Code로 가명 Work를 실행할 수 없습니다. 원본은 보내지 마세요. 이 조합을 지원하는 버전에서 다시 미리보세요.',
                f'This release cannot run pseudonymous Work with Claude Code on Windows {arch}. Keep the original local. Preview again with a release that supports this combination.')
        if key and key[0]=='windows' and key[2]=='codex' and code=='scoped-git-release-unqualified':
            protection = '가명 사본 보호' if pseudonym else '일반 파일 보호'
            arch = 'ARM64' if key[1]=='arm64' else 'x64'
            reason['message'] = ui_text(
                f'이 설치판의 Windows {arch} Codex {protection} 검증이 필요합니다. 이 조합을 확인한 설치판에서 Work 미리보기를 다시 실행하세요.',
                f'Colvia could not verify Codex protection on Windows {arch}. Preview again with a release verified for this configuration.')
        if isinstance(error,AttributeSyntaxWarning):
            reason['message'] = ui_text(
                'Git이 일부 속성 규칙을 건너뛰었습니다. 보호 Work나 커밋 전에 .gitattributes와 .git/info/attributes의 문법을 확인하세요.',
                'Git skipped some rules. Check the syntax in .gitattributes and .git/info/attributes before using protected Work or committing.')
        if isinstance(error,ProtectedLayoutLimit):
            if code == 'scoped-git-unavailable-index':
                reason['message'] = ui_text('보호 Work는 워크트리별 Git 설정을 지원하지 않습니다.',
                                            'Protected Work does not support per-worktree Git settings.')
            else:
                reason['message'] = ui_text(
                    '보호 Work에서 기존 파일을 수정하거나 검사에 쓰려면 Git에 커밋된 일반 파일이어야 합니다. 실행 파일이나 무시된 파일은 지원하지 않습니다.',
                    'Protected Work needs committed regular files for edits and checks. Executable or ignored files are unsupported.')
        if isinstance(error,UnsupportedAttribute):
            reason['message'] = ui_text('이 Git 속성은 보호 Work에서 지원하지 않습니다.',
                                        'Protected Work does not support this Git attribute.')
        if isinstance(error,AttributeRefusal):
            reason.update(path=error.path,attribute=error.attribute)
            if error.expected_eol is not None:
                reason['expected_eol']=error.expected_eol
        if key == ('macos','arm64','codex') and pseudonym and code.startswith('protected-tool-'):
            from .platforms.darwin_codex_in_place import CodexSetup
            return dict(result,state='protected-tools-setup-required',setup=CodexSetup(entry).preview(),reason=reason)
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
        limit = (isinstance(error,(UnsupportedAttribute,ProtectedLayoutLimit,AttributeSyntaxWarning))
                 or isinstance(error,AttributeRefusal) and code in (
                     'scoped-git-eol-preimage-mismatch','scoped-git-eol-text-required')
                 or code in ('scoped-git-target-limit','scoped-git-file-bytes','scoped-git-total-bytes'))
        return refusal(reason, choice=planning and limit)
    if not explicit_protection:
        # A protected file proposal does not certify ordinary observation.
        # Keep a valid proposal if only the extra choice is unavailable.
        try:
            workspace.git.index(workspace.root)
        except (RecordError,OSError) as error:
            result['ordinary_unavailable'] = readiness_reason(_reason_code(error))
        else:
            result['ordinary_command'] = 'ordinary plan'
    require(store.root().ref==root,'scoped-git-start-preview-changed')
    if key[0] == 'windows' or (key==('macos','arm64','codex') and pseudonym):
        from .protected_tools import protected_tool_arguments

        # This preview checks the plan. It neither opens a login home nor starts a CLI.
        if key[0] == 'macos':
            result['login_launcher'] = './colvia'
        result.update(login='not-checked',
                      login_command='manage protected-tools-login '+protected_tool_arguments(key[2], pseudonym))
    if pseudonym and key == ('macos','arm64','claude-code'):
        result['sign_in_check'] = mac_claude_sign_in_check()
    network={'tools':'work-only','checker':'blocked'}
    return dict(result,state='protected-proposed',recommended='protected',proposal=proposal,network=network,
                compatibility_notice='first-protected-record-blocks-older-writers',
                protected_command='scoped-git plan')
