"""Dedicated-runtime manager entry; mutations are explicit commands.

User installation authorization covers update preparation and activation. Project
connection and detach retain their own concrete review receipts. This module
never edits host grants, searches PATH, requests OS privileges or creates keys.
"""
import argparse,json,uuid,sys
from contextlib import ExitStack, nullcontext
from pathlib import Path
from .codec import canonical_bytes,decode_canonical,require,RecordError
from .managed_entry import ManagedEntry,RuntimeOptionOnce
from .project_setup import ProjectSetup
from .connection_boundary import ConnectionBoundaryError
from .connect_plan import LIMIT as CONNECT_PLAN_LIMIT, save_plan
from .updates.release import ReleaseUpdate
from .updates.release_targets import latest_name
from .updates.trust import Trust,_url,_target
from .updates.fetch import https_fetcher
from .updates.space import SpaceError
from .presentation import failure
from .ui_language import CHOICES, language_status, set_ui_preference, ui_language, ui_scope, ui_text


class ConnectPlanPrivacyError(RecordError):
    """The plan read was refused before any connection reservation."""


class PreviewSaveDenied(PermissionError):
    """Access denied while saving a review, before any connection intent."""


def _decode_connection_plan(raw):
    value = decode_canonical(raw)
    if type(value) is dict and value.get('kind') == 'colvia.connection-summary':
        raise RecordError('connection-summary-not-plan')
    return value


def _save_connection_plan(setup, home, preview):
    try:
        with setup.management():
            return str(save_plan(home, preview))
    except PermissionError as exc:
        raise PreviewSaveDenied(exc.errno, 'Preview storage denied') from exc


def space_message(error, message):
    detail = error.diagnostic if isinstance(error, SpaceError) else getattr(error, 'staging_diagnostic', None)
    if not detail:
        return message
    if not isinstance(error, SpaceError):
        return ' · '.join((message, update_staging_note(detail)))
    reason = {
        'update-space-insufficient': 'Free up space on the download volume.',
        'package-space-unavailable': 'Free up space on the installation volume.',
        'update-disk-full': 'The volume ran out of space during a write.',
        'update-space-query-unavailable': 'Check access to the installation or download volume.',
    }.get(error.code)
    if detail.get('quota_exceeded'):
        message = ui_text('현재 계정의 저장 공간 한도를 초과했습니다. 계정의 사용 가능 공간을 확인하세요.',
                          'This account exceeded its storage quota. Check the space available to your account.')
    elif reason:
        if error.code == 'update-space-insufficient' and detail['phase'] != 'target-download':
            reason = 'Free up space on the installation volume.'
        message = ui_text(message, reason)
    phase = ui_text(*{'target-download': ('배포 파일 다운로드', 'Download release files'),
                       'slot-expand': ('배포 파일 풀기', 'Expand release files'),
                       'preparation-record': ('설치 준비 기록', 'Record preparation'),
                       'project-backup': ('프로젝트 기록 백업', 'Back up project records'),
                       'runtime-activation': ('실행판 전환', 'Switch runtime'),
                       'activation-record': ('완료 기록 저장', 'Record completion')}[detail['phase']])
    parts = [message, ui_text(f"단계 {phase}", f"Stage {phase}")]
    if detail['volume']:
        parts.append(ui_text(f"볼륨 {detail['volume']}", f"Volume {detail['volume']}"))
    if 'available_bytes' in detail:
        parts.append(ui_text(f"사용 가능 {detail['available_bytes']:,}바이트",
                             f"Available {detail['available_bytes']:,} bytes"))
    if 'required_bytes' in detail:
        required = detail['required_bytes']
        if detail['phase'] == 'slot-expand':
            parts.append(ui_text(f"남은 압축 해제에 약 {required:,}바이트 필요",
                                 f"Estimated space for remaining extraction: {required:,} bytes"))
        else:
            parts.append(ui_text(f"필요 {required:,}바이트", f"Required {required:,} bytes"))
    if detail['phase'] == 'slot-expand':
        parts.append(ui_text(
            '이번 작업에서 새 버전으로 전환하지 않았습니다. 재시도하기 전에 이 작업의 상태를 확인하세요.',
            'This operation did not activate the new version. Check its status before retrying.'))
    if detail['phase'] in ('project-backup', 'runtime-activation', 'activation-record', 'preparation-record'):
        parts.append(ui_text(
            '여유 공간을 확보하고 같은 작업의 상태를 확인하세요. 실행판과 복구 자료는 그대로 두세요.',
            'Free space and check the same operation. Keep the installed runtimes and recovery files in place.'))
    if detail.get('leftovers_need_review'):
        parts.append(update_staging_note(detail, show_space=False))
    return ' · '.join(parts)


def update_staging_note(detail, *, show_space=True):
    note = ui_text(
        '이전 설치 시도의 남은 파일을 확인할 수 없어 보존했습니다. 사용 중인 설치판과 복구판은 그대로 두고, 저장 공간을 확인한 뒤 설치 상태를 점검하세요.',
        'Some files from an earlier installation attempt could not be verified and were kept. Keep the installed and recovery versions in place, check available space, then check the installation status.')
    if show_space and 'available_bytes' in detail:
        left = detail['available_bytes']
        note += ' ' + ui_text(f'사용 가능 {left:,}바이트.', f'{left:,} bytes available.')
    return note


def trust_failure(error):
    # The dependency is optional for source-only Work tests, mandatory in a
    # release. Preserve unexpected programming failures instead of disguising
    # every exception as an ordinary update refusal.
    try:from tuf.api.exceptions import RepositoryError,DownloadError
    except ImportError:return None
    if isinstance(error,RepositoryError):return 'update-trust-verification-failed'
    if isinstance(error,DownloadError):return 'update-download-failed'
    return None


def update_configuration(home):
    value=decode_canonical(home.files.read(home.root/'updates.json'))
    require(type(value) is dict and set(value)=={'version','channel','metadata_url','target_url','target'} and
            type(value['version']) is int and value['version']==1,'managed-update-configuration-invalid')
    from .storage.sqlite import _token
    _token(value['channel']);_target(value['target'])
    require(_url(value['metadata_url'])==value['metadata_url'] and _url(value['target_url'])==value['target_url'],
            'managed-update-configuration-invalid')
    return value


def parser(*,bound=False):
    p=argparse.ArgumentParser(prog='colvia manage',allow_abbrev=False)
    if not bound:
        p.add_argument('--management-root',required=True,action=RuntimeOptionOnce)
        p.add_argument('--runtime-slot',required=True,action=RuntimeOptionOnce)
        p.add_argument('--runtime-manifest-sha256',required=True,action=RuntimeOptionOnce)
        p.add_argument('--repair',nargs=0,action=RuntimeOptionOnce)
        p.add_argument('--receiver-source',type=Path,action=RuntimeOptionOnce)
    else:p.set_defaults(receiver_source=None,repair=False)
    p.add_argument('--json',action='store_true')
    commands=p.add_subparsers(dest='command',required=True)
    commands.add_parser('status')
    for name in ('doctor', 'failure-report'):
        description = ('Read-only checks. No repair or retry.' if name == 'doctor' else
                       'Preview a local report. Saving requires the preview receipt.')
        support = commands.add_parser(name, allow_abbrev=False, help=description, description=description)
        source = support.add_mutually_exclusive_group()
        source.add_argument('--project-root', type=Path, action=RuntimeOptionOnce, help='Absolute project folder')
        source.add_argument('--update', action=RuntimeOptionOnce, help='Existing update operation ID')
        support.add_argument('--work', action=RuntimeOptionOnce, help='Protected Work ID. Requires --project-root.')
        if name == 'failure-report':
            support.add_argument('--output-dir', type=Path, action=RuntimeOptionOnce,
                                 help='Preview for an empty local folder outside projects and the Colvia home.')
            support.add_argument('--save', action=RuntimeOptionOnce, metavar='RECEIPT',
                                 help='Save one new file in the same --output-dir after reviewing the preview.')
    skills = commands.add_parser('agent-skills', help='Choose the account-local Colvia connection Skill')
    skills.add_argument('action', nargs='?', default='status', choices=('status', 'offer', 'enable', 'disable'))
    for name in ('preview-local-removal', 'prepare-local-removal'):
        local = commands.add_parser(name, allow_abbrev=False)
        local.add_argument('--action', required=True, action=RuntimeOptionOnce)
        local.add_argument('--operation', required=True, action=RuntimeOptionOnce)
        if name == 'preview-local-removal':
            local.add_argument('--exclude-unavailable', action='store_true')
    language = commands.add_parser('language', help='Show or choose the Colvia display language')
    language.add_argument('choice', choices=CHOICES, nargs='?')
    for name in ('preview','prepare','login'):
        tools = commands.add_parser('protected-tools-'+name)
        tools.add_argument('agent_kind',choices=('codex','claude-code'))
        tools.add_argument('--pseudonym',action='store_true')
        if sys.platform=='darwin':
            tools.add_argument('--in-place-node',type=Path,help='Select the verified existing Mac PPTX Node executable')
        if name=='prepare':
            tools.add_argument('--receipt',required=True)
    git_preview = commands.add_parser('git-register-preview')
    git_preview.add_argument('executable')
    git_register = commands.add_parser('git-register')
    git_register.add_argument('--plan', type=Path, required=True)
    git_register.add_argument('--receipt', required=True)
    git_register.add_argument('--replace', action='store_true')
    for command in ('notice-detail','notice-original'):
        detail=commands.add_parser(command)
        detail.add_argument('--event',required=True)
        detail.add_argument('--route-sha256',required=command=='notice-original')
        output = detail.add_mutually_exclusive_group()
        output.add_argument('--view-model', action='store_true')
        if command == 'notice-detail':
            output.add_argument('--chat-view', action='store_true')
    if not bound:
        commands.add_parser('notice-register', help='Prepare the Windows receiver from standard PowerShell').add_argument(
            '--automatic', action='store_true')
    commands.add_parser('notice-mode').add_argument('mode', nargs='?', choices=('auto', 'requested'))
    commands.add_parser('notice-enable').add_argument('--mode', choices=('auto', 'requested'))
    for name in ('notice-disable','notice-check','notice-registration-status'):commands.add_parser(name)
    commands.add_parser('notice-registration-resume').set_defaults(standalone_notice=not bound)
    commands.add_parser('notice-identity').add_argument('--ui-context', action='store_true')
    notice=commands.add_parser('notice-send');notice.add_argument('project');notice.add_argument('delivery')
    automatic = commands.add_parser('notice-auto-deliver')
    automatic.add_argument('event')
    automatic.add_argument('nonce')
    restore=commands.add_parser('restore-prepare');restore.add_argument('archive',type=Path);restore.add_argument('--operation',required=True)
    restore=commands.add_parser('restore-apply');restore.add_argument('operation');restore.add_argument('--receipt',required=True)
    restore=commands.add_parser('restore-status');restore.add_argument('operation')
    restore=commands.add_parser('restore-resume');restore.add_argument('operation');restore.add_argument('--receipt',required=True)
    restored=commands.add_parser('rebind-preview');restored.add_argument('project');restored.add_argument('root',type=Path)
    restored.add_argument('--save-plan', action='store_true',
                          help='Save the exact reconnection preview in the private Colvia management folder')
    restored=commands.add_parser('rebind');restored.add_argument('--plan',type=Path,required=True);restored.add_argument('--receipt',required=True)
    restored.add_argument('--statement',required=True);restored.add_argument('--operation',required=True)
    restored=commands.add_parser('rebind-resume');restored.add_argument('operation')
    identity=commands.add_parser('identity-preview');identity.add_argument('projects',nargs='+')
    identity=commands.add_parser('identity-apply');identity.add_argument('--plan',type=Path,required=True)
    identity.add_argument('--receipt',required=True);identity.add_argument('--statement',required=True)
    identity.add_argument('--operation',required=True)
    for name in ('identity-status','identity-resume'):
        commands.add_parser(name).add_argument('operation')
    preview = commands.add_parser('git-transition-preview')
    preview.add_argument('root', type=Path)
    apply = commands.add_parser('git-transition-apply')
    apply.add_argument('--plan', type=Path, required=True)
    apply.add_argument('--receipt', required=True)
    apply.add_argument('--statement', required=True)
    apply.add_argument('--operation', required=True)
    commands.add_parser('git-transition-cancel').add_argument('operation')
    commands.add_parser('git-transition-resume-preview').add_argument('operation')
    resume = commands.add_parser('git-transition-resume')
    resume.add_argument('operation')
    resume.add_argument('--receipt')
    resume.add_argument('--statement')
    preview=commands.add_parser('move-preview');preview.add_argument('project');preview.add_argument('root',type=Path)
    apply=commands.add_parser('move-apply');apply.add_argument('--plan',type=Path,required=True)
    apply.add_argument('--receipt',required=True);apply.add_argument('--statement',required=True)
    apply.add_argument('--operation',required=True)
    for name in ('move-status','move-resume'):
        commands.add_parser(name).add_argument('operation')
    commands.add_parser('repair-preview')
    repair=commands.add_parser('repair-apply');repair.add_argument('--receipt',required=True);repair.add_argument('--operation',required=True)
    connect=commands.add_parser('connect-preview');connect.add_argument('root',type=Path);connect.add_argument('--init-git',action='store_true',help='Preview creating a local Git repository for a first connection')
    connect.add_argument('--git-executable',help='Also preview registering this absolute Git executable for the account')
    connect.add_argument('--save-plan', action='store_true',
                         help='Save the reviewed plan in the current private Colvia management folder')
    apply=commands.add_parser('connect');apply.add_argument('--plan',type=Path,required=True)
    apply.add_argument('--receipt',required=True);apply.add_argument('--statement',required=True);apply.add_argument('--operation',required=True)
    discard=commands.add_parser('connect-discard',help='Discard one saved connection preview, keeping any pending operation')
    discard.add_argument('--receipt',required=True)
    resume=commands.add_parser('connect-resume');resume.add_argument('operation')
    cancel=commands.add_parser('connect-cancel',help='Cancel first Git setup before connection files are applied');cancel.add_argument('operation')
    detach=commands.add_parser('detach-preview');detach.add_argument('project');detach.add_argument('root',type=Path)
    detach=commands.add_parser('detach');detach.add_argument('project');detach.add_argument('root',type=Path)
    detach.add_argument('--receipt',required=True);detach.add_argument('--statement',required=True);detach.add_argument('--operation',required=True)
    resume=commands.add_parser('detach-resume');resume.add_argument('operation')
    # A single command can prepare and activate the signed update when the user
    # has requested an update. An interrupted operation is inspected, not rerun.
    commands.add_parser('update-check')
    update=commands.add_parser('update');update.add_argument('--operation',default=None)
    update.add_argument('--expected',help='Use the exact signed target from update-check')
    inspect=commands.add_parser('update-status');inspect.add_argument('operation')
    finish = commands.add_parser('update-finish-registration', help='Finish an existing Windows app registration after an update')
    finish.add_argument('operation')
    finish.add_argument('--receipt', required=True, action=RuntimeOptionOnce)
    commands.add_parser('update-cleanup-preview', help='Review completed release payloads eligible for removal')
    cleanup=commands.add_parser('update-cleanup', help='Apply or resume reviewed release payload cleanup')
    cleanup_mode = cleanup.add_mutually_exclusive_group(required=True)
    cleanup_mode.add_argument('--receipt')
    cleanup_mode.add_argument('--completed-archive', nargs=2, metavar=('OPERATION', 'UPDATE_RECEIPT'),
                              help='Clean the archive of the confirmed active Windows update.')
    resume=commands.add_parser('update-resume');resume.add_argument('operation');resume.add_argument('--receipt',required=True);resume.add_argument('--renewal')
    refresh=commands.add_parser('update-refresh');refresh.add_argument('operation');refresh.add_argument('--receipt',required=True);refresh.add_argument('--renewal',required=True)
    rollback=commands.add_parser('update-rollback-preview');rollback.add_argument('operation');rollback.add_argument('--receipt',required=True)
    rollback=commands.add_parser('update-rollback');rollback.add_argument('operation');rollback.add_argument('--receipt',required=True);rollback.add_argument('--rollback-receipt',required=True)
    return p


def finish(advance,operation):
    # Advance distinct recorded steps; this loop never catches/retries failure.
    for _ in range(128):
        result=advance(operation)
        if result['state']!='pending':return result
    raise RecordError('manager-step-limit')


def _requires_project_git(entry, *, plain):
    if plain and isinstance(entry, ManagedEntry):
        from .connection_boundary import needs_boundary_git
        # Another registered worktree may overlap even a new plain folder.
        # If a binding appears later the actual check refuses without Git.
        try:
            with entry.lease.hold():
                return needs_boundary_git(entry.home)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ConnectionBoundaryError('connect-boundary-unavailable') from exc
    return True


def _project_git(entry, *, plain=False):
    if not _requires_project_git(entry, plain=plain):
        return None
    # Installed entries revalidate the registered provider without publishing.
    # Source-only callers can also supply a fixed, preverified Git.
    try:
        return getattr(entry, 'observation_git', entry.git)()
    except RecordError as error:
        if error.code == 'managed-git-source-unverified':
            raise RecordError('managed-git-changed') from error
        raise


def run(args,entry):
    entry.lease.check();home=entry.home
    if args.command in ('prepare-local-removal', 'preview-local-removal'):
        from .updates.local_removal import prepare
        require(args.json, 'local-removal-json-required')
        if home.os_name == 'windows':
            from .updates.initial_home import require_initial_completion
            require_initial_completion(home, entry.lease.selection['selected'])
        if args.command == 'preview-local-removal':
            from .updates.local_removal import preview
            return preview(entry, args.action, args.operation, exclude=args.exclude_unavailable)
        return prepare(entry, args.action, args.operation)
    if args.command in ('status', 'agent-skills', 'update', 'update-resume') and home.os_name == 'windows':
        from .updates.initial_home import require_initial_completion

        require_initial_completion(home, home.slots.selection()[1]['selected'])
    if args.command == 'agent-skills':
        from .agent_skills import manage

        return manage(entry, args)
    if args.command == 'language':
        return language_status() if args.choice is None else set_ui_preference(args.choice)
    if args.command.startswith('protected-tools-'):
        from .protected_tools import setup_service

        service = setup_service(entry, args.agent_kind, args.pseudonym,
                                node=getattr(args,'in_place_node',None))
        action = args.command.removeprefix('protected-tools-')
        return service.prepare(args.receipt) if action=='prepare' else getattr(service,action)()
    if args.command == 'notice-auto-deliver':
        from .notice_dispatch import deliver
        return dict(state=deliver(entry, args.event, args.nonce))
    if args.command.startswith('notice-') and args.command not in ('notice-original','notice-detail'):
        from .notice_manager import receiver,send
        if args.command=='notice-send':return send(entry,args.project,args.delivery)
        port=receiver(home)
        if args.command in ('notice-mode', 'notice-enable', 'notice-disable'):
            from .auto_notice import configure
            return configure(home, port, args)
        if args.command == 'notice-register':
            require(home.os_name == 'windows', 'notice-platform-not-prepared')
            return port.prepare_installed(entry.lease.selection['selected'], automatic=args.automatic)
        if args.command == 'notice-registration-resume':
            if home.os_name == 'windows':
                require(args.standalone_notice, 'notice-standard-terminal-required')
                port.require_standard_context()
            return port.resume()
        if args.command=='notice-registration-status':return port.inspect()
        if args.command=='notice-identity':
            require(args.receiver_source is not None,'notice-receiver-source-required')
            identity = port.identity(args.receiver_source)
            return dict(identity, language=ui_language()) if args.ui_context else identity
        return port.check(port.receiver_identity)
    if args.command in ('notice-original','notice-detail'):
        chat_view = getattr(args, 'chat_view', False)
        if chat_view:
            require(not args.json, 'notice-view-format-conflict')
            if home.os_name == 'windows':
                require(args.receiver_source is not None and args.route_sha256 is not None,
                        'notice-receiver-source-required')
        if args.command=='notice-original':
            require(args.receiver_source is not None,'notice-receiver-source-required')
        if args.receiver_source is not None:
            from .notice_manager import receiver
            receiver(home).identity(args.receiver_source)
        from .notice_routes import NoticeRoutes
        return NoticeRoutes(home).details(args.event,entry,original_only=args.command=='notice-original',
                                          route_digest=args.route_sha256,chat_view=chat_view)
    if args.command=='status':
        _,selected=home.slots.selection()
        return dict(state='ready',release=entry.lease.verified.release,projects=len(home.projects()),
                    recovery_available=selected['recovery'] is not None)
    if args.command in ('git-register-preview', 'git-register'):
        from .git_registration import preview_registration, register_git
        if args.command == 'git-register-preview':
            return preview_registration(home, entry.lease, args.executable)
        envelope = decode_canonical(home.files.read(args.plan, 32 * 1024))
        require(type(envelope) is dict and envelope.get('receipt') == args.receipt and
                'plan' in envelope, 'git-registration-review-changed')
        return register_git(home, entry.lease, envelope['plan'], args.receipt, replace=args.replace)
    if args.command.startswith('restore-'):
        from .restore_manager import RestoreManager
        service=RestoreManager(home,lease=entry.lease)
        if args.command=='restore-prepare':return service.prepare(operation=args.operation,archive=args.archive)
        if args.command=='restore-apply':return service.apply(operation=args.operation,receipt=args.receipt)
        if args.command=='restore-resume':return service.resume(operation=args.operation,receipt=args.receipt)
        return service.inspect(args.operation)
    if args.command.startswith('identity-'):
        from .identity_setup import IdentitySetup
        setup=IdentitySetup(home,_project_git(entry),runtime_lease=entry.lease)
        if args.command=='identity-preview':return setup.preview(args.projects)
        if args.command=='identity-apply':
            value=decode_canonical(home.files.read(args.plan,8*1024*1024))
            require(type(value) is dict and 'plan' in value and value.get('receipt')==args.receipt,
                    'identity-review-changed')
            return setup.start(operation=args.operation,plan=value['plan'],receipt=args.receipt,statement=args.statement)
        return setup.status(args.operation) if args.command=='identity-status' else setup.resume(args.operation)
    if args.command.startswith('git-transition-'):
        from .git_transition import GitTransition
        setup = GitTransition(home, _project_git(entry), runtime_lease=entry.lease)
        if args.command == 'git-transition-preview':
            from .adapters.git import read_file
            from .binding import Locator
            from .git_transition import MARKER
            owner = Locator.parse(read_file(args.root/MARKER, 16384), kind='plain')
            return setup.preview(owner.project, args.root)
        if args.command == 'git-transition-cancel':
            return setup.resume(args.operation, cancel=True)
        if args.command == 'git-transition-resume-preview':
            return setup.resume(args.operation, preview=True)
        if args.command == 'git-transition-resume':
            require(bool(args.receipt) == bool(args.statement), 'git-transition-review-changed')
            return setup.resume(args.operation, receipt=args.receipt, statement=args.statement)
        value = decode_canonical(home.files.read(args.plan, 8 * 1024 * 1024))
        require(value['receipt'] == args.receipt, 'git-transition-review-changed')
        return setup.start(operation=args.operation, plan=value['plan'], receipt=args.receipt, statement=args.statement)
    if args.command.startswith('move-'):
        from .move_setup import MoveSetup
        setup=MoveSetup(home,_project_git(entry),runtime_lease=entry.lease)
        if args.command=='move-preview':return setup.preview(args.project,args.root)
        if args.command=='move-apply':
            value=decode_canonical(home.files.read(args.plan,8*1024*1024))
            require(type(value) is dict and value.get('receipt')==args.receipt and 'plan' in value,
                    'connection-move-review-changed')
            return setup.start(operation=args.operation,plan=value['plan'],receipt=args.receipt,statement=args.statement)
        return setup.status(args.operation) if args.command=='move-status' else setup.resume(args.operation)
    if args.command == 'connect-discard':
        from .connect_plan import forget_preview
        with ProjectSetup(home,runtime_lease=entry.lease).management():
            forget_preview(home, args.receipt)
        return dict(state='preview-discarded')
    if args.command.startswith('rebind'):
        from .restored_setup import RestoredSetup
        setup=RestoredSetup(home,_project_git(entry),runtime_lease=entry.lease)
        if args.command=='rebind-preview':
            preview = setup.preview(args.project, args.root)
            if args.save_plan:
                return dict(preview, plan_path=_save_connection_plan(setup, home, preview))
            return preview
        if args.command=='rebind':
            try:
                raw = home.files.read(args.plan, CONNECT_PLAN_LIMIT)
            except FileNotFoundError as error:
                raise RecordError('connection-preview-missing') from error
            except RecordError as error:
                if error.code not in ('windows-store-not-private', 'windows-private-dacl-not-protected'):
                    raise
                raise ConnectPlanPrivacyError(error.code) from error
            value=_decode_connection_plan(raw)
            require(type(value) is dict and 'plan' in value and value.get('receipt')==args.receipt,'restore-rebind-review-changed')
            args.connection_stage = 'starting'
            setup.start(operation=args.operation,plan=value['plan'],receipt=args.receipt,statement=args.statement)
            args.connection_stage = 'reserved'
        result = finish(setup.resume,args.operation)
        if args.command == 'rebind':
            from .connect_plan import cleanup_consumed
            cleanup_consumed(setup, home, args.plan, args.receipt, raw, result)
        return result
    if args.command=='update-check':
        from .updates.reauthentication import metadata_only
        config=update_configuration(home)
        fetcher=https_fetcher(metadata_url=config['metadata_url'],target_url=config['target_url'],seconds=15)
        try:
            trust=Trust(home.root/'trust',metadata_url=config['metadata_url'],target_url=config['target_url'],
                        fetcher=metadata_only(fetcher,config['metadata_url']),files=home.files)
            return ReleaseUpdate(home,trust,channel=config['channel']).check(latest_name(config['target']))
        finally:
            fetcher.close()
    if args.command == 'update-finish-registration':
        from .updates.windows_package import finish_registration
        require(home.os_name == 'windows', 'bootstrap-platform-unavailable')
        return finish_registration(home, args.operation, args.receipt, entry.lease.selection['selected'])
    if args.command in ('update-cleanup-preview','update-cleanup'):
        from .updates.release_cleanup import ReleaseCleanup

        cleanup = ReleaseCleanup(home)
        if args.command == 'update-cleanup-preview':
            return cleanup.preview()
        if args.completed_archive is None:
            return cleanup.apply(args.receipt)
        from .updates.release import inspect_release

        operation, receipt = args.completed_archive
        require(home.os_name == 'windows', 'release-cleanup-update-not-confirmed')
        proof = inspect_release(home, operation)
        require(proof['state'] == 'updated' and proof.get('selected') is True
                and proof['receipt'] == receipt, 'release-cleanup-update-not-confirmed')
        return cleanup.after_install(operation)
    if args.command=='update-status':
        from .updates.release import inspect_release
        return inspect_release(home,args.operation)
    if args.command == 'connect-cancel':
        from .first_git import cancel
        return cancel(ProjectSetup(home, runtime_lease=entry.lease), args.operation)
    if args.command == 'connect-preview':
        from .connect_readiness import ConnectionReadinessRefused, GIT_ERRORS, preview_connection_readiness

        from .adapters.git import needs_git
        required = _requires_project_git(entry, plain=not args.init_git and not needs_git(args.root))
        try:
            git = _project_git(entry) if required else None
        except (RecordError, OSError) as error:
            code = error.code if isinstance(error, RecordError) else 'manager-access-unavailable'
            raise ConnectionReadinessRefused(code, preview_connection_readiness(entry, None, None, git_error=code)) from error
        with entry.lease.hold():
            setup = ProjectSetup(home, git, runtime_lease=entry.lease)
            try:
                preview = setup.preview(args.root, init_git=args.init_git, git_executable=args.git_executable)
            except RecordError as error:
                if error.code not in GIT_ERRORS:
                    raise
                raise ConnectionReadinessRefused(error.code, preview_connection_readiness(
                    entry, None, git, git_error=error.code)) from error
            readiness = preview_connection_readiness(entry, preview, git)
        if args.save_plan:
            return dict(preview, plan_path=_save_connection_plan(setup, home, preview), readiness=readiness)
        return dict(preview, readiness=readiness)
    if args.command in ('detach-preview', 'detach', 'detach-resume'):
        setup = ProjectSetup(home, _project_git(entry), runtime_lease=entry.lease)
    if args.command=='connect':
        try:
            raw = home.files.read(args.plan, CONNECT_PLAN_LIMIT)
        except FileNotFoundError as error:
            raise RecordError('connection-preview-missing') from error
        except RecordError as error:
            if error.code not in ('windows-store-not-private', 'windows-private-dacl-not-protected'):
                raise
            raise ConnectPlanPrivacyError(error.code) from error
        value = _decode_connection_plan(raw)
        # Accept the exact preview envelope, never an executable command file.
        require(type(value) is dict and 'plan' in value and value.get('receipt')==args.receipt,'connect-review-changed')
        plan = value['plan']
        plain = (isinstance(plan, dict) and plan.get('action') != 'first-connect-git'
                 and isinstance(plan.get('topology'), dict) and plan['topology'].get('kind') == 'plain')
        setup = ProjectSetup(home, _project_git(entry, plain=plain), runtime_lease=entry.lease)
        args.connection_stage = 'starting'
        setup.start(operation=args.operation,plan=value['plan'],receipt=args.receipt,statement=args.statement)
        args.connection_stage = 'reserved'
        result = finish(setup.resume,args.operation)
        if result.get("state")=="connected":
            from .connect_plan import cleanup_consumed
            cleanup_consumed(setup, home, args.plan, args.receipt, raw, result)
            from .knowledge_scope import initial_source_suggestions

            plan = value["plan"]
            basis = plan["basis"] if plan.get("action")=="first-connect-git" else plan
            try:
                if names := initial_source_suggestions(home,Path(basis["root"])):
                    result["knowledge_scope_suggestions"] = names
            except (RecordError,OSError):
                pass
        return result
    if args.command=='connect-resume':
        from .project_setup import plain_resume
        setup = ProjectSetup(home, _project_git(entry, plain=plain_resume(home, args.operation)),
                             runtime_lease=entry.lease)
        return finish(setup.resume,args.operation)
    if args.command=='detach-preview':
        with setup.management():
            authority,store,service,changes=setup.detach_context(args.project,args.root)
            try:return service.preview(changes)
            finally:store.close()
    if args.command=='detach':
        setup.detach_begin(operation=args.operation,project=args.project,root=args.root,receipt=args.receipt,statement=args.statement)
        return finish(setup.detach_resume,args.operation)
    if args.command=='detach-resume':return finish(setup.detach_resume,args.operation)
    require(args.command in ('update','update-resume','update-refresh','update-rollback-preview','update-rollback'),'manager-command-unavailable')
    config=update_configuration(home)
    if args.command in ('update-rollback-preview','update-rollback'):
        release=ReleaseUpdate(home,None,channel=config['channel'])
        if args.command=='update-rollback-preview':return release.rollback_preview(operation=args.operation,receipt=args.receipt)
        return release.rollback(operation=args.operation,receipt=args.receipt,rollback_receipt=args.rollback_receipt)
    fetcher=https_fetcher(metadata_url=config['metadata_url'],target_url=config['target_url'])
    try:
        from .updates.reauthentication import metadata_only
        verifier_fetcher=metadata_only(fetcher,config['metadata_url']) if args.command=='update-refresh' else fetcher
        trust=Trust(home.root/'trust',metadata_url=config['metadata_url'],target_url=config['target_url'],fetcher=verifier_fetcher,files=home.files)
        release=ReleaseUpdate(home,trust,channel=config['channel'])
        operation=args.operation or 'update-'+uuid.uuid4().hex
        if args.command=='update-refresh':return release.refresh(operation=operation,receipt=args.receipt,renewal=args.renewal)
        with ExitStack() as package_update:
            if sys.platform == 'win32':
                from .platforms.owned_install_files import present
                from .updates.windows_package import paths
                package = paths(home.root)[0]
                if present(package):
                    home.files.private_directory(package)
                    package_update.enter_context(home.files.empty_lock(package/'update.lock'))
            if args.command=='update-resume':
                renewal = {} if args.renewal is None else {'renewal': args.renewal}
                result = release.resume(operation=operation, receipt=args.receipt, **renewal)
            else:
                expected = args.expected
                if expected is not None:
                    import re
                    require(re.fullmatch('[0-9a-f]{64}',expected) is not None,'release-update-approval-invalid')
                preview = release.prepare(operation=operation,target=latest_name(config['target']),expected=expected)
                result = release.apply(operation=operation,receipt=preview['receipt'])
                if detail := preview.get('staging'):
                    result['staging'] = detail
        if result['state'] == 'updated':
            from .updates.completion import read_completion
            from .updates.release_cleanup import ReleaseCleanup

            ReleaseCleanup(home).finish_update(operation, result)
            try:
                plan, _ = release._read(operation)
                completion = read_completion(home, plan)
            except (OSError, RecordError):
                # The committed update remains successful if only the display fails.
                completion = None
            if completion is not None:
                result['completion'] = completion
            if home.os_name == 'windows':
                from .notice_defaults import windows_update_hint
                if hint := windows_update_hint(home):
                    result['notice_hint'] = hint
        return result
    finally:fetcher.close()


def _report_retention(result):
    if result.get('backup_retention', {}).get('deferred'):
        print(ui_text('업데이트가 끝났습니다. 확인하지 못한 자동 백업은 보존했습니다. 다음 업데이트 때 다시 확인합니다.',
                      'Update complete. Unconfirmed automatic backups were kept. Colvia will check again on the next update.'))


def _manager_command(home, *args):
    """Render the installed manager invocation for the user's ordinary shell."""
    from shlex import join

    if home is None:
        if sys.platform == 'win32':
            base = "& (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Colvia\\bin\\colvia-manage.exe')"
            return base + ' ' + ' '.join("'" + part.replace("'", "''") + "'" for part in args)
        return join(['colvia-manage', *args])
    rooted = ('--management-root', str(home.root), *args)
    if home.os_name == 'windows':
        executable = str(home.root / 'bin' / 'colvia-manage.exe')
        return '& ' + ' '.join("'" + part.replace("'", "''") + "'" for part in (executable, *rooted))
    return join([str(home.root / 'bin' / 'colvia-manage'), *rooted])


def _mac_preparation_binding(args):
    bundle_sha, _ = args.cleanup_preparation
    stage = args.bootstrap_stage.parent
    return (sys.platform == 'darwin' and len(bundle_sha) == 64
            and all(c in '0123456789abcdef' for c in bundle_sha)
            and args.bootstrap_stage.name == 'runtime' and stage.parent == args.management_root.parent
            and stage.name.startswith('Colvia-bootstrap-' + bundle_sha[:16] + '-'))


def _removal_message(exc, message):
    location = getattr(exc, 'removal_location', None)
    if not location:
        return message
    if getattr(exc,'code',None) == 'purge-read-only-file' and location in ('claude-home','codex-home'):
        message = ui_text('전용 로그인 폴더 안에 잠겨 있거나 변경할 수 없는 항목이 있습니다. 해당 도구를 종료한 뒤 폴더를 확인하세요.',
                          'A dedicated sign-in folder contains a locked or unwritable item. Close the tool and check the folder.')
    if getattr(exc, 'removal_beside_home', False):
        return message + ui_text(' 관리 폴더 옆에서 확인할 위치 · ', ' Check beside the management folder · ') + location
    return message + ui_text(' 관리 폴더에서 확인할 위치 · ', ' Check this location in the management folder · ') + location


def _bootstrap_args(parser, argv):
    parser.add_argument('--windows-result-token', action=RuntimeOptionOnce)
    args = parser.parse_args(argv)
    token = args.windows_result_token
    if token is not None:
        from re import fullmatch
        if sys.platform != 'win32' or not fullmatch('[0-9a-f]{32}', token):
            parser.error('invalid Windows bootstrap result token')
    return args


def _bootstrap_complete(args):
    if args.windows_result_token is not None:
        print('colvia-bootstrap-result:' + args.windows_result_token, flush=True)
    return 0


def main(argv=None,*,entry=None):
    argv=list(sys.argv[1:] if argv is None else argv)
    if entry is None and argv and argv[0] in ('bootstrap-mac-legacy-update', 'bootstrap-update-after-recovery'):
        advancing = argv[0] == 'bootstrap-update-after-recovery'
        p=argparse.ArgumentParser(prog='colvia update after recovery' if advancing else 'colvia Mac update',
                                  allow_abbrev=False)
        if advancing:
            p.add_argument('--release', required=True, action=RuntimeOptionOnce)
        p.add_argument('--management-root',required=True,type=Path,action=RuntimeOptionOnce)
        p.add_argument('--bootstrap-stage',required=True,type=Path,action=RuntimeOptionOnce)
        p.add_argument('--bootstrap-manifest-sha256',required=True,action=RuntimeOptionOnce)
        p.add_argument('--operation',action=RuntimeOptionOnce)
        p.add_argument('--receipt',action=RuntimeOptionOnce)
        p.add_argument('--cleanup-preparation',nargs=2,action=RuntimeOptionOnce)
        a=_bootstrap_args(p, argv[1:]) if advancing else p.parse_args(argv[1:])
        if advancing and (a.operation is None) != (a.receipt is None):
            p.error('resume requires the operation and receipt together')
        from .management import ManagerHome
        if a.cleanup_preparation and not _mac_preparation_binding(a):
            p.error('invalid preparation cleanup binding')
        from .updates.installation import mac_legacy_update
        from .updates.completion import print_completion
        from .updates.purge_stage import clean_macos, remember_macos_preparation, retire_macos_preparation
        from shlex import join

        verified_home = None
        stage = a.bootstrap_stage.parent

        def cleanup_warning():
            print(ui_text('일부 설치 준비 파일을 보존했습니다. 공식 설치의 복구 안내를 확인해 주세요.',
                          'Some setup files were kept. See the recovery guide on the official installation page.'),
                  file=sys.stderr)

        def announce(home, operation, receipt):
            nonlocal verified_home
            verified_home = home
            with ui_scope(home):
                if receipt is None:
                    label = (ui_text('갱신 실행 ID · ', 'Update operation ID · ') if advancing else
                             ui_text('Mac 갱신 실행 ID · ', 'Mac update operation ID · '))
                    print(label + operation, flush=True)
                else:
                    print(ui_text('갱신 준비 완료. 중단되면 이 영수증을 사용하세요.',
                                  'Update prepared. Keep this receipt in case the update stops.'), flush=True)
                    print(receipt, flush=True)
                    if a.cleanup_preparation:
                        try:
                            remember_macos_preparation(home, operation, receipt, stage, *a.cleanup_preparation)
                        except (OSError, ValueError):
                            cleanup_warning()

        def clean_current_preparation():
            if a.cleanup_preparation:
                try:
                    clean_macos(stage, *a.cleanup_preparation)
                except (OSError, ValueError):
                    cleanup_warning()

        try:
            if advancing:
                from .updates.bridge import after_recovery
                result = after_recovery(a.management_root, a.bootstrap_stage, a.bootstrap_manifest_sha256,
                                        release=a.release, resume_operation=a.operation, receipt=a.receipt,
                                        announce=announce)
            else:
                result=mac_legacy_update(a.management_root,a.bootstrap_stage,a.bootstrap_manifest_sha256,
                                         resume_operation=a.operation,receipt=a.receipt,announce=announce)
        except Exception as exc:
            code=(exc.code if isinstance(exc,RecordError) else trust_failure(exc))
            if code is None and not isinstance(exc,OSError):raise
            with ui_scope(verified_home) if verified_home is not None else nullcontext():
                if code == 'release-review-changed':
                    print(ui_text('갱신 영수증이 일치하지 않습니다. 이번 재시도로 갱신을 적용하지 않았습니다.',
                                  'The update receipt did not match. This retry did not apply the update.'))
                else:
                    print(failure(code or 'update-unavailable'))
                if advancing:
                    if verified_home is not None and (op := getattr(exc, 'operation', None)):
                        print(ui_text('다시 실행하기 전에 갱신 상태를 확인하세요.',
                                      'Check update status before retrying.'))
                        print(_manager_command(verified_home, '--json', 'update-status', op))
                        if saved := getattr(exc, 'prepared_receipt', None):
                            print(ui_text('준비 완료 상태일 때만 같은 0.7.2 설치기로 재개하세요.',
                                          'Resume with the same 0.7.2 installer only if the status is prepared.'))
                            if verified_home.os_name == 'windows':
                                print('-UpdateAfterRecovery', a.release, '-ResumeUpdate', op, '-Receipt', saved)
                            else:
                                print(join(['--update-after-recovery', a.release, op, saved]))
                    return 2
                if operation:=getattr(exc,'operation',None):
                    print(ui_text('갱신 실행 ID · ', 'Update operation ID · ')+operation)
                    print(ui_text('아래 명령으로 상태를 확인하세요. 준비가 끝났으면 영수증을 사용해 같은 설치기로 재개하세요.',
                                  'Check the status below. If the update is prepared, resume using its receipt and the same installer.'))
                    print(join([str(a.management_root/'bin'/'colvia-manage'),'--json','update-status',operation]))
                    print(ui_text('같은 공식 설치 스크립트를 install.sh로 저장한 폴더에서 실행하세요.',
                                  'In the folder where you saved the same official installer as install.sh, run:'))
                    prepared = getattr(exc,'prepared_receipt',None) or 'RECEIPT'
                    resume = ['--resume-legacy-update',operation,prepared]
                    print(join(['/bin/sh','./install.sh',*resume]))
                    print(ui_text('기본 위치에 Homebrew 도우미를 설치했다면 아래 명령을 사용하세요.',
                                  'If you installed the Homebrew helper in its default location, use:'))
                    print(join(['/opt/homebrew/bin/colvia-setup',*resume]))
                clean_current_preparation()
            return 2
        home=verified_home if verified_home is not None else ManagerHome(a.management_root,os_name='macos',architecture='arm64')
        with ui_scope(home):
            if completion:=result.get('completion'):
                print_completion(completion)
            elif advancing:
                print(ui_text('업데이트를 완료했습니다.', 'The update finished.'), a.release)
            else:
                print(ui_text('Mac용 Colvia 업데이트를 완료했습니다.', 'Colvia for Mac was updated.'))
            if advancing and result.get('registration', {}).get('state') == 'winget-registration-deferred':
                print(ui_text('설치 앱 등록을 복구하려면 현재 판의 공식 WinGet 설치기를 다시 실행하세요.',
                              'Run the official WinGet installer for this version to repair its app registration.'),
                      file=sys.stderr)
            _report_retention(result)
            if a.operation and a.cleanup_preparation and result['state'] == 'updated':
                try:
                    retire_macos_preparation(home, a.operation, a.receipt, a.cleanup_preparation[0])
                except (OSError, ValueError, OverflowError):
                    cleanup_warning()
            clean_current_preparation()
        if advancing and a.windows_result_token is not None:
            print('colvia-bootstrap-result:' + a.windows_result_token + ':' + result['operation'] + ':'
                  + result['receipt'], flush=True)
        return 0
    if entry is None and argv and argv[0] in ('bootstrap-connect-repair-prepare','bootstrap-connect-repair-preview','bootstrap-connect-repair-apply','bootstrap-connect-repair-resume'):
        p=argparse.ArgumentParser(prog='colvia connection recovery',allow_abbrev=False)
        p.add_argument('--management-root',required=True,type=Path,action=RuntimeOptionOnce)
        p.add_argument('--bootstrap-stage',required=True,type=Path,action=RuntimeOptionOnce)
        p.add_argument('--bootstrap-manifest-sha256',required=True,action=RuntimeOptionOnce);p.add_argument('--connection',required=True)
        p.add_argument('--release-operation',required=True);p.add_argument('--renewal')
        applying=argv[0] in ('bootstrap-connect-repair-apply','bootstrap-connect-repair-resume')
        if applying:p.add_argument('--operation',required=True);p.add_argument('--receipt',required=True)
        a=p.parse_args(argv[1:])
        try:
            from .updates.connection_repair import bootstrap_connection_repair
            result=bootstrap_connection_repair(a.management_root,a.bootstrap_stage,a.bootstrap_manifest_sha256,
                connection=a.connection,release_operation=a.release_operation,operation=getattr(a,'operation',None),receipt=getattr(a,'receipt',None),
                resume=argv[0]=='bootstrap-connect-repair-resume',prepare=argv[0]=='bootstrap-connect-repair-prepare',renewal=a.renewal)
            print(json.dumps(result,ensure_ascii=False,sort_keys=True));return 0
        except (RecordError,OSError,ValueError,TypeError,KeyError) as exc:
            code=exc.code if isinstance(exc,RecordError) else 'connect-repair-unavailable'
            detail=dict(error=code,message='연결 복구를 완료하지 못했습니다. 기존 기록을 보존했습니다. 같은 명령을 반복하지 말고 복구 상태를 확인해 주세요.')
            if isinstance(exc, ConnectionBoundaryError):
                detail['message'] = failure(code)
                if exc.directory is not None:
                    detail['directory'] = exc.directory
            if isinstance(exc,OSError):detail.update(exception=type(exc).__name__,errno=exc.errno,winerror=getattr(exc,'winerror',None))
            print(json.dumps(detail,ensure_ascii=False));return 2
        except Exception as exc:
            code=trust_failure(exc)
            if code is None:raise
            print(json.dumps(dict(error=code,message='복구 후보의 신뢰를 확인하지 못했습니다. 기존 기록과 설치본은 보존됩니다.'),ensure_ascii=False));return 2
    if entry is None and argv and argv[0] in ('bootstrap-purge-preview','bootstrap-purge','bootstrap-purge-resume','bootstrap-uninstall-preview','bootstrap-uninstall',
                                               'bootstrap-uninstall-resume','bootstrap-uninstall-restore',
                                               'bootstrap-reinstall-resume'):
        command=argv[0].removeprefix('bootstrap-')
        p=argparse.ArgumentParser(prog='colvia installation maintenance',allow_abbrev=False)
        p.add_argument('--management-root',required=True,type=Path,action=RuntimeOptionOnce)
        p.add_argument('--bootstrap-stage',required=True,type=Path,action=RuntimeOptionOnce)
        p.add_argument('--bootstrap-manifest-sha256',required=True,action=RuntimeOptionOnce)
        if command!='reinstall-resume':p.add_argument('--operation',required=True,action=RuntimeOptionOnce)
        if command in ('purge', 'purge-preview'):
            p.add_argument('--exclude-unavailable',action='store_true')
        if command in ('purge','purge-resume','uninstall','uninstall-resume','uninstall-restore'):
            p.add_argument('--receipt',required=True,action=RuntimeOptionOnce)
        a=_bootstrap_args(p,argv[1:])
        try:
            from .updates.installation import bootstrap
            result=bootstrap(a.management_root,a.bootstrap_stage,a.bootstrap_manifest_sha256,
                             maintenance=(command,getattr(a,'operation',None),getattr(a,'receipt',None)),
                             exclude_unavailable=getattr(a,'exclude_unavailable',False))
            print(json.dumps(result,ensure_ascii=False,sort_keys=True))
            return _bootstrap_complete(a)
        except (RecordError,OSError,ValueError,TypeError,KeyError) as exc:
            message = failure(exc.code if isinstance(exc,RecordError) else 'installation-unavailable')
            print(_removal_message(exc,message))
            return 2
    if entry is None and argv and argv[0] in ('bootstrap-install-or-update','bootstrap-resume-install','bootstrap-repair-runtime','bootstrap-resume-repair','bootstrap-refresh-install','bootstrap-retry-install','bootstrap-rollback-preview','bootstrap-rollback','bootstrap-install-status','bootstrap-quarantine-preview','bootstrap-replace-install'):
        p=argparse.ArgumentParser(prog='colvia install',allow_abbrev=False)
        p.add_argument('--management-root',required=True,type=Path,action=RuntimeOptionOnce)
        p.add_argument('--bootstrap-stage',required=True,type=Path,action=RuntimeOptionOnce)
        p.add_argument('--bootstrap-manifest-sha256',required=True,action=RuntimeOptionOnce)
        p.add_argument('--cleanup-preparation',nargs=2,action=RuntimeOptionOnce)
        p.add_argument('--offer-agent-skills',nargs=0,action=RuntimeOptionOnce)
        resuming=argv[0]=='bootstrap-resume-install';repairing=argv[0] in ('bootstrap-repair-runtime','bootstrap-resume-repair')
        refreshing=argv[0]=='bootstrap-refresh-install';retrying=argv[0]=='bootstrap-retry-install';inspecting=argv[0]=='bootstrap-install-status'
        quarantining=argv[0] in ('bootstrap-quarantine-preview','bootstrap-replace-install')
        rolling=argv[0] in ('bootstrap-rollback-preview','bootstrap-rollback')
        if resuming or repairing or refreshing or retrying or rolling or quarantining:p.add_argument('--operation',required=True)
        if resuming or refreshing:p.add_argument('--renewal',required=refreshing)
        if refreshing or rolling or argv[0]=='bootstrap-replace-install':p.add_argument('--receipt',required=True)
        if argv[0]=='bootstrap-rollback':p.add_argument('--rollback-receipt',required=True)
        a=_bootstrap_args(p,argv[1:])
        if a.offer_agent_skills and (sys.platform != 'darwin' or argv[0] != 'bootstrap-install-or-update'):
            p.error('the first-connection offer requires a new Mac installation')
        if a.cleanup_preparation:
            if not (argv[0] == 'bootstrap-install-or-update' or resuming or retrying) or not _mac_preparation_binding(a):
                p.error('invalid preparation cleanup binding')
            from .updates.purge_stage import clean_macos
        finished = False
        try:
            from .updates.installation import bootstrap
            result=bootstrap(a.management_root,a.bootstrap_stage,a.bootstrap_manifest_sha256,
                             resume_operation=a.operation if resuming else None,repair_operation=a.operation if repairing else None,
                             **({'repair_resume':True} if argv[0]=='bootstrap-resume-repair' else {}),
                             **({'renewal':a.renewal} if (resuming or refreshing) and a.renewal is not None else {}),
                             **({'refresh_operation':a.operation,'refresh_receipt':a.receipt} if refreshing else {}),
                             **({'retry_operation':a.operation} if retrying else {}),
                             **({'rollback_operation':a.operation,'release_receipt':a.receipt,'rollback_receipt':getattr(a,'rollback_receipt',None)} if rolling else {}),
                             **({'inspect_initial':True} if inspecting else {}),
                             **({'quarantine_operation':a.operation,'quarantine_receipt':getattr(a,'receipt',None)} if quarantining else {}))
            finished = True
            if refreshing or rolling or inspecting or quarantining:
                print(json.dumps(result,ensure_ascii=False,sort_keys=True))
                return _bootstrap_complete(a)
            if isinstance(result, dict):
                cleanup = result.get('cleanup', {})
                if cleanup.get('state') == 'release-cleanup-resume-required':
                    print(ui_text('설치는 완료됐습니다. ZIP 정리를 재개하려면 다음 명령을 실행하세요.',
                                  'Installation finished. To resume archive cleanup, run this command.'),
                          _manager_command(None, 'update-cleanup', '--receipt', cleanup['receipt']), file=sys.stderr)
                elif cleanup.get('state') == 'release-cleanup-deferred':
                    print(ui_text('설치는 완료됐습니다. 설치 ZIP은 정리 확인을 위해 보존했습니다.',
                                  'Installation finished. The release archive was kept for cleanup.'),
                          file=sys.stderr)
            if isinstance(result, dict) and (detail := result.get('staging')):
                print(update_staging_note(detail))
            if repairing:
                print(ui_text('Colvia 실행환경을 복구했습니다. 기존 기록과 설정은 그대로 유지했습니다.',
                              'The Colvia runtime was restored. Existing records and settings were preserved.'))
            elif isinstance(result, dict) and result.get('state') == 'updated':
                print(ui_text('Colvia를 다시 설치했습니다. 이전에 연결한 폴더는 다시 연결할 필요가 없습니다. 기존 폴더를 열어 작업을 이어가세요.',
                              'Colvia was reinstalled. You do not need to reconnect linked folders. Resume work by opening the same folder.'))
            elif isinstance(result, dict) and result.get('state') == 'installed':
                print(ui_text('Colvia 실행환경을 준비했습니다. 사용할 프로젝트 폴더를 연결해 주세요.',
                              'Colvia is ready. Connect the project folder you want to use.'))
            else:
                print(ui_text('Colvia 설치 상태를 확인하세요.', 'Check the Colvia installation status.'))
            if a.offer_agent_skills and isinstance(result, dict) and result.get('state') == 'installed':
                # Finish the optional offer while its preparation modules still exist.
                try:
                    from .updates.bootstrap import offer_macos_agent_skills

                    print(ui_text('첫 프로젝트를 연결할 때 Mac에서 알림 권한을 물으면 ‘허용’을 권장합니다. 거절해도 프로젝트에서 결과를 확인할 수 있습니다.',
                                  'When your Mac asks about notifications on first connection, we recommend Allow. You can also check results in the project if you decline.'),
                          flush=True)
                    offer_macos_agent_skills(a.management_root)
                except (Exception, KeyboardInterrupt):
                    print(ui_text('설치는 완료됐습니다. 첫 연결 안내 설정을 마치지 못했습니다.',
                                  'Installation finished. Setup of the optional connection guide did not finish.'),
                          file=sys.stderr)
            return _bootstrap_complete(a)
        except (RecordError,OSError,ValueError,TypeError,KeyError) as exc:
            finished = True
            message=space_message(exc, failure(exc.code if isinstance(exc,RecordError) else 'installation-unavailable'))
            operation=getattr(exc,'operation',getattr(a,'operation',None))
            if operation:
                message += ui_text(' 확인할 실행: ', ' Operation ') + operation
                if sys.platform == 'win32' and (isinstance(exc, SpaceError)
                                                  or getattr(exc, 'code', None) == 'initial-install-recovery-required'):
                    message += '\n' + ui_text(
                        '같은 공식 PowerShell 설치기의 -InstallStatus로 확인하세요. 준비된 작업은 -ResumeInstall, 다운로드나 전개가 끝나지 않은 작업은 -RetryInstall에 같은 작업 ID를 전달하세요.',
                        'Run the same official PowerShell installer with -InstallStatus. Pass the same operation ID to -ResumeInstall for a prepared operation, or -RetryInstall if download or extraction never finished.')
            print(message);return 2
        except Exception as exc:
            code=trust_failure(exc)
            if code is None:raise
            finished = True
            message=failure(code);operation=getattr(exc,'operation',getattr(a,'operation',None))
            if operation:message+=ui_text(' 확인할 실행: ', ' Operation ')+operation
            print(message);return 2
        finally:
            if finished and a.cleanup_preparation:
                try:
                    clean_macos(a.bootstrap_stage.parent, *a.cleanup_preparation)
                except (OSError, ValueError):
                    print(ui_text('설치 준비 파일 정리를 완료하지 못했습니다. 남은 준비 폴더를 확인해 주세요.',
                                  'Colvia could not finish cleaning up its preparation files. Check the remaining preparation directory.'),
                          a.bootstrap_stage.parent, file=sys.stderr)
    args=parser(bound=entry is not None).parse_args(argv)
    with ExitStack() as resources:
        return _managed_command(args, entry, resources)


def _managed_command(args, entry, resources):
    args.repair=args.repair is True
    if not args.repair and args.command in ('doctor', 'failure-report'):
        from .support_report import support_command
        return support_command(args, entry, ManagedEntry)
    if args.command=='update' and args.operation is None:args.operation='update-'+uuid.uuid4().hex
    try:
        pointer=None if entry is not None else dict(slot=args.runtime_slot,manifest_sha256=args.runtime_manifest_sha256)
        if args.repair:
            from .updates.repair import RecoveryManager
            require(args.command in ('repair-preview','repair-apply','update-status'),'recovery-manager-command-only')
            recovery=RecoveryManager(args.management_root,pointer=pointer)
            if args.command=='repair-preview':result=recovery.preview()
            elif args.command=='repair-apply':result=recovery.apply(operation=args.operation,receipt=args.receipt)
            else:result=recovery.home.inspect_update(args.operation)
        else:
            require(args.command not in ('repair-preview','repair-apply'),'explicit-recovery-entry-required')
            if entry is None:
                files=None
                native_notice = sys.platform == 'win32' and args.receiver_source is not None
                if native_notice and args.command == 'notice-identity':
                    from .storage.windows import NoticeReaderFiles
                    files = NoticeReaderFiles()
                retain = (args.command == 'notice-auto-deliver' or
                          native_notice and args.command in ('notice-detail', 'notice-original'))
                entry = ManagedEntry(args.management_root, pointer=pointer, files=files,
                                     _resources=resources if retain else None)
            resources.enter_context(ui_scope(entry.home))
            result=run(args,entry)
            if args.command in ('connect', 'connect-resume', 'rebind', 'rebind-resume') and result.get('state') == 'connected':
                from .notice_defaults import on_connection
                result = on_connection(entry.home, result)
        if args.command=='git-register-preview' or (args.json and args.command in ('connect-preview','move-preview','git-transition-preview','rebind-preview')):
            if args.command in ('connect-preview', 'rebind-preview'):
                from .connect_plan import preview_summary
                result = preview_summary(result)
            raw = canonical_bytes(result)
            if hasattr(sys.stdout, 'buffer'):
                sys.stdout.buffer.write(raw)
            else:
                sys.stdout.write(raw.decode('utf-8'))
        elif args.command in ('notice-original','notice-detail') and (args.view_model or getattr(args, 'chat_view', False)):
            from .notice_routes import notice_presentation

            view = (notice_presentation(result) if args.command=='notice-original' else
                    notice_presentation(result['original'],result['current'],connected=result['workspace_connected']))
            if getattr(args, 'chat_view', False):
                view = {'view': view, 'chat': result['chat']}
            print(json.dumps(view,ensure_ascii=False,sort_keys=True))
        elif args.command in ('prepare-local-removal', 'preview-local-removal'):
            print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        elif args.json:print(json.dumps(result,ensure_ascii=False,sort_keys=True))
        elif args.command == 'agent-skills':
            from .agent_skills import render_status

            for line in render_status(result, entry.home):
                print(line)
        elif args.command.startswith('protected-tools-'):
            from .protected_tools import tool_setup_message

            print(tool_setup_message(result))
        elif args.command=='notice-original':
            from .notice_routes import notice_presentation, notice_text

            print(notice_text(notice_presentation(result)))
        elif args.command=='notice-detail':
            from .notice_routes import detail_text
            print(detail_text(result))
        elif args.command=='notice-identity':
            if args.ui_context:
                print(json.dumps(result, ensure_ascii=True))
            else:
                print(result['app']+' '+result['cls'])
        elif args.command == 'language':
            preference = {'auto': ui_text('자동', 'System default'), 'ko': '한국어', 'en': 'English'}
            effective = {'ko': '한국어', 'en': 'English'}
            print(ui_text('Colvia 표시 언어', 'Colvia display language') + ' · ' + preference[result['preference']])
            print(ui_text('현재 표시', 'Currently shown') + ' · ' + effective[result['language']])
            print(ui_text('변경하려면 colvia manage language auto, ko 또는 en을 사용하세요.',
                          'To change it, run colvia manage language with auto, ko, or en.'))
        elif args.command=='notice-registration-status' and entry.home.os_name == 'windows' and result['state'] != 'recorded':
            from .notice_defaults import windows_setup_hint
            print(windows_setup_hint(result['state']))
        elif args.command=='notice-registration-status':
            print(result.get('notice_hint') or
                  ui_text('알림 등록 확인: ', 'Notification registration · ')+result['state']+
                  ui_text(' — 자동 변경하지 않았습니다. 자세한 값은 --json으로 확인할 수 있습니다.',
                          ' · Read-only. Use --json to view the details.'))
        elif args.command=='update-check':
            if result['state']=='available':
                current,candidate=result['installed'],result['candidate']
                print(ui_text(f"새 Colvia {candidate['release']} (순번 {candidate['sequence']})가 있습니다. "
                              f"현재는 {current['release']} (순번 {current['sequence']})입니다.",
                              f"Colvia {candidate['release']} (sequence {candidate['sequence']}) is available. "
                              f"Installed version {current['release']} (sequence {current['sequence']})."))
                print(ui_text('승인한 뒤 manage update --expected '+result['expected']+' 를 실행하세요.',
                              'After approving the update, run manage update --expected '+result['expected']+'.'))
            else:print(ui_text('이미 최신 Colvia입니다.', 'Colvia is up to date.'))
        elif args.command in ('update', 'update-resume', 'update-status') and 'completion' in result:
            from .updates.completion import print_completion
            print_completion(result['completion'])
        elif args.command in ('update-cleanup-preview', 'update-cleanup'):
            cleanup_state = result['state']
            print({'nothing-to-clean': ui_text('정리할 완료 갱신 파일이 없습니다.', 'There are no completed update files to clean up.'),
                   'release-cleanup-preview': ui_text('정리할 완료 갱신 파일을 확인했습니다.', 'Review the completed update files eligible for cleanup.'),
                   'release-cleanup-deferred': ui_text('업데이트가 끝났습니다. 갱신 파일의 정리를 보류했습니다.', 'Update complete. Cleanup of update files was deferred.'),
                   'release-cleanup-resume-required': ui_text('앞선 갱신 파일 정리를 같은 영수증으로 재개하세요.', 'Resume the earlier cleanup using the same receipt.'),
                   'release-cleanup-complete': ui_text('완료 갱신 파일을 정리했습니다.', 'Completed update files were cleaned up.')}[cleanup_state])
            if cleanup_state in ('release-cleanup-preview', 'release-cleanup-complete'):
                archives, slots = len(result['archives']), len(result['slots'])
                size = result['logical_bytes']
                print(ui_text(f'다운로드 ZIP {archives}개 · 이전 설치판 {slots}개',
                              f'Downloaded ZIPs: {archives} · Earlier runtimes: {slots}'))
                print(ui_text(f'정리 대상 크기 {size:,}바이트', f'Cleanup size: {size:,} bytes'))
                if slots:
                    print(ui_text('이전 설치판 · ', 'Earlier runtimes · ') + ', '.join(result['slots']))
            if cleanup_state in ('release-cleanup-preview', 'release-cleanup-resume-required'):
                print(_manager_command(entry.home, 'update-cleanup', '--receipt', result['receipt']))
            if cleanup_state == 'release-cleanup-deferred':
                print(_manager_command(entry.home, 'update-cleanup-preview'))
        elif args.command == 'update-status' and result['state'] in ('prepared', 'activated-unrecorded'):
            if result['state'] == 'activated-unrecorded':
                print(ui_text('새 실행판은 선택됐습니다. 같은 실행을 재개해 완료 기록과 정리를 마치세요.',
                              'The new runtime is selected. Resume the same operation to confirm completion and clean up.'))
            else:
                print(ui_text('갱신이 준비됐습니다. 같은 실행을 재개할 수 있습니다.',
                              'The update is prepared. You can resume the same operation.'))
            print(_manager_command(entry.home, 'update-resume', args.operation, '--receipt', result['receipt']))
        elif args.command == 'update-finish-registration':
            if result['state'] == 'finished':
                print(ui_text('기존 Windows 앱 등록과 제거 도우미를 확인했습니다.',
                              'Verified the existing Windows app registration and removal helper.'))
            else:
                print(ui_text('기존 Windows 앱 등록이 없어 변경하지 않았습니다.',
                              'No Windows app registration was present. No changes were made.'))
        elif args.command=='update-status':print(ui_text('갱신 상태: ', 'Update state · ')+result['state']+ui_text(' — 확인할 실행: ', ' · Operation ')+args.operation+ui_text('; 재개 정보는 --json으로 확인하세요.', ' · Use --json for details on resuming.'))
        elif args.command=='notice-send':
            if result['notification']!='emitted':
                print(ui_text('알림 전달을 확인하지 못했습니다. 결과는 프로젝트 채팅에서 확인할 수 있습니다.',
                              'Notification delivery is unconfirmed. Check the result in the project chat.'))
            elif entry.home.os_name=='macos':
                print(ui_text('macOS에 알림을 예약했습니다. 배너가 보이지 않으면 프로젝트 채팅에서 검토판을 열어 주세요.',
                              'macOS accepted the notification request. If you do not see a banner, open the review in the project chat.'))
            else:
                print(ui_text('Colvia 알림을 보냈습니다. 알림을 누르면 해당 작업의 결과를 볼 수 있습니다.',
                              'Colvia sent a notification. Open it to view the Work result.'))
        elif args.command == 'notice-mode':
            from .auto_notice import mode_text
            print(result.get('notice_hint') or mode_text(result['mode']))
        elif args.command == 'notice-register':
            if result['state'] == 'skipped':
                print(ui_text('기존 알림 설정을 유지했습니다. 수신기를 등록하지 않았습니다.',
                              'Kept the existing preference and skipped registration.'))
            else:
                print(ui_text('Windows 알림 수신기를 준비했습니다. 기존 알림 설정은 그대로입니다.',
                          'The Windows receiver is ready. Your notification preference is unchanged.'))
        elif args.command=='notice-enable':
            from .auto_notice import mode_text
            print(result.get('notice_hint') or ui_text('Colvia 알림 연결을 준비했습니다. 운영체제에서 알림을 허용해야 배너를 받을 수 있습니다.', 'Colvia prepared its notification receiver. Allow notifications in your operating system to get banners.'))
            if not result.get('notice_hint'):
                print(mode_text(result['mode']))
        elif args.command=='notice-disable':
            print(ui_text('새 Colvia 알림을 껐습니다. 기존 작업 기록과 알림은 그대로 남습니다.', 'Colvia notifications are off. Existing Work records and notifications remain available.'))
            if result.get('mode_saved') is False:
                print(ui_text('알림 방식을 저장할 수 없었습니다. 다시 켤 때 원하는 방식을 지정하세요.',
                              'Could not save the preference. Specify a mode when enabling notifications again.'))
        elif args.command=='notice-check':print(ui_text('현재 설치본의 알림 연결을 확인했습니다. 운영체제의 알림 허용 여부는 별도입니다.', 'The notification receiver is registered. Check your operating system’s notification settings for permission to show banners.'))
        elif args.command=='status':
            print(ui_text(f"Colvia {result['release']} 준비됨 · 기록이 남은 프로젝트 {result['projects']}개",
                          f"Colvia {result['release']} ready · Projects with records {result['projects']}"))
        elif args.command=='git-register':
            from .presentation import display_path

            print(ui_text('Colvia Git 등록 · ', 'Colvia Git registration · ')+result['version'])
            print(ui_text('실행 파일 · ', 'Executable · ')+display_path(result['path']))
            print('SHA-256 · '+result['sha256'])
        elif args.command == 'connect-discard':
            print(ui_text('저장된 미리보기만 지웠습니다. 연결과 진행 중인 작업은 그대로입니다.',
                          'Removed the saved preview only. Connections and pending operations are unchanged.'))
        elif args.command in ('connect-preview', 'rebind-preview'):
            from .connect_plan import preview_lines
            from .connect_readiness import connection_readiness_lines

            if args.command == 'connect-preview':
                for line in connection_readiness_lines(result['readiness']):
                    print(line)
            for line in preview_lines(result):
                print(line)
        elif args.command=='connect-cancel':print(ui_text('첫 연결 예약을 취소했습니다. 기존 자료와 이미 생성된 Git 저장소·계정 등록은 그대로입니다.', 'The first connection was cancelled. Existing data, the Git repository and account registrations were preserved.'))
        elif args.command=='detach-preview':print(ui_text('Colvia가 추가한 연결과 안내를 제거하고 작업 기록은 보존합니다. 해제할까요?', 'Disconnect this project? Colvia will remove its connection and guide files and keep the Work records.'))
        elif args.command=='identity-preview':
            for row in result['plan']['census']:
                if row['selected']:
                    for root in row['roots']:print(repr(root['path']))
            print(result['question'])
        elif args.command in ('identity-apply','identity-status','identity-resume'):
            completed, remaining = len(result['completed']), len(result['remaining'])
            print(ui_text(f'연결 재검증: 완료 {completed}개 · 남음 {remaining}개',
                          f'Connection recheck: {completed} completed · {remaining} remaining'))
        elif args.command == 'git-transition-preview':
            from .presentation import display_path
            print(display_path(result['plan']['root']['path']))
            print(result['question'])
        elif args.command == 'git-transition-cancel':
            print(ui_text('전환 예약을 취소했습니다. 현재 Git 저장소와 작업 파일은 그대로입니다.', 'The transition request was cancelled. The Git repository and working files were preserved.'))
        elif args.command == 'git-transition-resume-preview':
            from .presentation import display_path
            print(display_path(result['root']))
            changes = result['changes_since_first_review']
            print(ui_text('첫 확인 뒤 작업 파일 변경: ', 'Work files changed since first review: ')
                  + (ui_text('있음', 'Yes') if changes['working_files'] else ui_text('없음', 'No')))
            for path in changes['examples']:
                print('  ' + display_path(path))
            if changes['git_fields']:
                print(ui_text('Git 변경 항목: ', 'Changed Git fields: ') + ', '.join(changes['git_fields']))
            print(ui_text('현재 스테이징한 경로 수: ', 'Currently staged paths: ') + str(changes['staged_count']))
            for path in changes['staged_examples']:
                print('  ' + display_path(path))
            print(result['question'])
        elif args.command in ('git-transition-apply', 'git-transition-resume'):
            print(ui_text('기존 작업 기록을 보존하고 Git 연결로 전환했습니다.', 'Switched to the Git connection and preserved the existing Work records.'))
        elif args.command=='move-preview':
            from .presentation import display_path
            plan=result['plan']
            print(ui_text('기존 위치 ', 'Original location ')+display_path(plan['before']['root']['path']))
            print(ui_text('새 위치 ', 'New location ')+display_path(plan['after']['root']['path']))
            print(result['question'])
        elif args.command in ('move-apply','move-status','move-resume'):
            print({'moved':ui_text('프로젝트의 새 위치를 확인했습니다.', 'Verified the project’s new location.'), 'pending':ui_text('이동 승인이 기록됐습니다. 같은 실행을 재개할 수 있습니다.', 'The move approval was recorded. You can resume the same operation.'),
                   'subsequently-changed':ui_text('이동을 완료한 뒤 연결 상태가 달라졌습니다.', 'The connection changed after the move finished.')}[result['state']])
        elif args.command == 'restore-prepare':
            print(result['question'])
            if 'plan_path' in result:
                from .presentation import display_path
                print(ui_text('저장한 계획 ', 'Saved plan ')+display_path(result['plan_path']))
                print(ui_text('계획 확인값 ', 'Plan receipt ')+result['receipt'])
        elif args.command=='restore-apply':print(ui_text('기록을 복원했습니다. 작업 파일은 변경하지 않았습니다. 이어서 프로젝트 연결을 확인해 주세요.', 'The records were restored. Working files were preserved. Check the project connection next.'))
        elif args.command=='repair-preview':print(result['question'])
        elif args.command=='repair-apply':print(ui_text('호환되는 이전 실행기로 복구했습니다. 작업 기록과 설정은 그대로 유지했습니다.', 'Restored a compatible earlier runtime and preserved Work records and settings.'))
        elif args.command=='update-rollback-preview':print(json.dumps(result,ensure_ascii=False,sort_keys=True))
        elif args.command=='update-rollback':print(ui_text('중단된 갱신 파일을 이전 실행기와 일치하도록 복구했습니다. 기록과 설정은 그대로입니다.', 'Restored the interrupted update files to match the earlier runtime and preserved the records and settings.'))
        elif args.command=='update-refresh':print(json.dumps(result,ensure_ascii=False,sort_keys=True))
        elif args.command in ('update','update-resume'):print(ui_text('이미 최신 Colvia입니다. 기록과 설정을 그대로 유지했습니다.', 'Colvia is up to date. Your records and settings were preserved.') if result['state']=='current' else ui_text('Colvia를 갱신했습니다. 기록과 설정, 갱신 전 복구본을 보존했습니다.', 'Colvia was updated. Your records, settings and earlier recovery version are available.'))
        else:print(ui_text('관리 작업 상태: ', 'Management state · ')+result.get('state', ui_text('확인됨', 'Confirmed')))
        if not args.json and ((args.command in ('connect','connect-resume','rebind','rebind-resume')
                              and result['state'] == 'connected') or
                             (args.command in ('update','update-resume') and result['state'] == 'updated')):
            from .knowledge_chat import setup_hint

            print(setup_hint('windows' if sys.platform=='win32' else 'macos'))
        if not args.json and args.command in ('connect', 'rebind') and result.get('preview_cleanup_pending'):
            print(ui_text('연결은 완료됐습니다. 비공개 미리보기 정리를 확인하지 못했습니다. 다시 연결할 필요는 없습니다.',
                          'Connected. Cleanup of the private preview was not confirmed. Do not connect again.'))
        if not args.json and args.command in ('connect', 'connect-resume', 'rebind', 'rebind-resume') and result.get('notice_hint'):
            print(result['notice_hint'])
        if not args.json and result.get("knowledge_scope_suggestions"):
            from .knowledge import visible
            print(ui_text('지식 포털 · 검색에 함께 넣을 자료를 고르세요. 후보: ', 'Knowledge portal · Choose material to include in search. Suggestions ') +
                  ", ".join(visible(name) for name in result["knowledge_scope_suggestions"]))
        if not args.json and (detail := result.get('staging')):
            print(update_staging_note(detail))
        if (not args.json and isinstance(result.get('registration'), dict)
                and result['registration'].get('state') == 'winget-registration-deferred'):
            print(ui_text('실행환경은 갱신됐습니다. 설치 앱 등록을 복구하려면 현재 판의 공식 WinGet 설치기를 다시 실행하세요.',
                          'The runtime update finished. Run the official WinGet installer for the installed version to repair its app registration.'),
                  file=sys.stderr)
        if not args.json and args.command in ('update','update-resume') and result.get('notice_hint'):
            print(ui_text('설치기가 알림 등록을 확인했다면 이 단계는 건너뛰세요.',
                          'If the installer confirms notification registration, skip this step.'))
            print(result['notice_hint'])
        if not args.json and args.command in ('update','update-resume') and 'cleanup' in result:
            cleanup = result['cleanup']
            _report_retention(result)
            if cleanup['state'] == 'release-cleanup-complete':
                size = cleanup['logical_bytes']
                print(ui_text(f'이전 설치 파일 자동 정리 완료 · {size:,}바이트',
                              f'Automatic cleanup of earlier installation files complete · {size:,} bytes'))
            elif cleanup['state'] == 'release-cleanup-resume-required':
                print(ui_text('설치 파일 정리를 이어가려면 다음 명령을 실행하세요.', 'Run the command below to continue cleaning up installation files.'))
                print(_manager_command(entry.home, 'update-cleanup', '--receipt', cleanup['receipt']))
            elif cleanup['state'] == 'release-cleanup-deferred':
                print(ui_text('설치 파일 정리를 보류했습니다. 아래 명령에서 확인하세요.', 'Installation cleanup was deferred. Check it with the command below.'))
                print(_manager_command(entry.home, 'update-cleanup-preview'))
        return 0
    except (RecordError,OSError,ValueError,TypeError,KeyError) as exc:
        code=exc.code if isinstance(exc,RecordError) else 'manager-access-unavailable'
        operation = getattr(exc, 'operation', None) or getattr(args, 'operation', None)
        from .presentation import GUIDE_ERRORS
        if code == 'connection-preview-missing':
            message = ui_text(
                '저장한 미리보기가 없습니다. 연결에 성공하면 미리보기는 정리됩니다. 먼저 연결 상태를 확인하세요. 중단됐다면 같은 작업 번호로 재개하고 시작하지 않았다면 다시 미리 보세요.',
                'The saved preview is missing. Successful connections remove it. Check connection status first. Resume an interrupted operation with its original ID or preview again if it never started.')
            if not args.json:
                message += ' [' + code + ']'
        elif code in GUIDE_ERRORS:
            message = failure(code)
            if not args.json:
                message += ' [' + code + ']'
            if args.command in ('connect-preview', 'rebind-preview', 'detach-preview'):
                message = ui_text('미리보기에서 멈췄습니다. 프로젝트는 바뀌지 않았습니다. ',
                                  'Stopped during preview. No project files changed. ') + message
            elif operation:
                message += ui_text(' 변경된 파일이 있을 수 있습니다. 같은 작업의 진행 상태를 먼저 확인하세요.',
                                   'Some files may have changed. Check this operation before retrying.')
        elif code == 'connection-summary-not-plan':
            message = ui_text(
                '미리보기 요약으로는 연결할 수 없습니다. --save-plan으로 다시 미리 보고 승인한 뒤 plan_path의 파일과 receipt를 사용하세요.',
                'A preview summary cannot connect a folder. Preview again with --save-plan, review and approve it, then use the file at plan_path and its receipt.')
        elif isinstance(exc, PreviewSaveDenied):
            code = 'connection-preview-save-denied'
            message = ui_text(
                'Colvia 관리 폴더에 연결 미리보기를 저장할 권한이 없습니다. 연결을 적용하지 않았고 프로젝트 파일도 바꾸지 않았습니다. '
                '앱에서 이번 미리보기 저장만 허용한 뒤 새 미리보기를 확인하세요.',
                'Colvia could not access its management folder to save the preview. No connection was applied and no project files changed. '
                'Allow this preview to be saved in the app, then review a new preview.')
            if not args.json:
                message += ' [' + code + ']'
        elif isinstance(exc, PermissionError) and args.command in ('connect', 'rebind') and getattr(args, 'connection_stage', None) != 'reserved':
            # Both start methods validate the operation token before I/O.
            # All three connection paths reserve a private directory before
            # changing a project. Never infer absence from access denied.
            uncertain = getattr(args, 'connection_stage', None) == 'starting'
            if uncertain:
                try:
                    (entry.home.root / 'operations' / operation).lstat()
                except FileNotFoundError:
                    uncertain = False
                except OSError:
                    pass
            if uncertain:
                code = 'connection-reservation-unknown'
                message = ui_text(
                    '연결 진행 상태를 확인할 수 없습니다. 다시 연결하기 전에 접근 권한과 다음 실행의 기록을 확인하세요. ',
                    'Connection status is unknown. Check access and the following operation before trying again. ') + operation
            else:
                code = 'connection-start-access-denied'
                operation = None
                message = ui_text(
                    '접근 권한이 없어 연결을 시작하지 못했습니다. 앱의 폴더 접근 권한을 확인한 뒤 새 미리보기를 검토하세요.',
                    'Access was denied before the connection started. Check folder permissions in the app and review a new preview.')
        elif isinstance(exc, PermissionError) and args.command in ('connect', 'connect-resume', 'rebind', 'rebind-resume'):
            code = 'connection-apply-access-denied'
            message = ui_text(
                '연결을 적용하는 중 접근이 거부됐습니다. 일부 변경이 남아 있을 수 있습니다. 새 연결을 시작하지 말고 기존 실행의 상태를 확인하세요.',
                'Access was denied while applying the connection. Some changes may remain. Check the existing operation before starting another connection.')
            if operation:
                message += ui_text(' 확인할 실행 · ', ' Operation · ') + operation
        elif args.command == 'update-check' and code == 'update-version-rollback':
            message = ui_text(
                '이미 확인한 버전보다 오래된 업데이트 정보가 도착해 갱신을 건너뛰었습니다. 현재 설치판으로 계속 작업하고 나중에 다시 확인하세요.',
                'The update metadata is older than the version already verified. Keep working with the installed version and check again later.')
        elif isinstance(exc, ConnectPlanPrivacyError) and args.command == 'rebind':
            message = ui_text(
                '계획 파일에 현재 Windows 계정만 접근할 수 있는지 확인하지 못해 재연결 전에 멈췄습니다. '
                'rebind-preview에 --save-plan을 붙이고, 검토 후 저장한 계획 경로와 확인값을 사용하세요.',
                'Colvia stopped before reconnecting because it could not verify that only this Windows account can access the plan file. '
                'Run rebind-preview with --save-plan, then review and use the saved plan and receipt.')
        elif isinstance(exc, ConnectPlanPrivacyError):
            message = ui_text(
                '계획 파일의 접근 권한이 현재 Windows 계정 전용임을 확인하지 못해 첫 연결 전에 멈췄습니다. '
                '처음 사용한 connect-preview 명령에 --save-plan을 붙여 새 계획을 확인하세요. '
                '승인한 뒤 출력된 계획 경로와 확인값으로 connect를 다시 시작하세요.',
                'Colvia stopped before connecting because it could not verify that only this Windows account can access the plan file. '
                'Run connect-preview again with --save-plan. After approval, use the displayed path and receipt to connect.')
        elif args.command == 'agent-skills':
            message = ui_text(
                '연결 Skill을 확인하거나 변경할 수 없습니다. 설치한 표준 계정에서 경로와 권한을 확인한 뒤 다시 시도하세요.',
                'Colvia could not check or change the connection Skill. Check the paths and permissions from the standard account used to install Colvia.')
        elif args.command == 'move-preview' and code == 'connection-move-identity-changed':
            message = ui_text(
                '선택한 폴더가 연결된 프로젝트 원본과 다릅니다. 연결·원본·기존 검토판은 그대로입니다. 기존 위치를 열거나, 원본을 옮겼다면 실제로 옮긴 폴더를 선택해 주세요.',
                'The selected folder differs from the connected project folder. Its connection, original files, and existing reviews are unchanged. Open the previous location, or select the original folder at its new location.')
        else:
            if code == 'release-update-recovery-required':
                message = ui_text(
                    '이전 갱신이 완료 기록을 쓰기 전에 중단됐습니다. '
                    '같은 실행의 manage update-status를 확인하고 표시된 재개 명령을 사용하세요.',
                    'The previous update stopped before recording completion. '
                    'Run manage update-status for the same operation and use the displayed resume command.')
            elif code == 'manager-update-followup-required':
                message = ui_text(
                    '갱신을 완료했다고 확인할 수 없습니다. 기존 실행판과 기록을 보존했습니다. '
                    '같은 실행의 update-status 결과를 확인하세요.',
                    'The update could not be confirmed. The runtimes and records were kept. '
                    'Check update-status for the same operation.')
            else:
                message = space_message(exc, failure(code))
            if operation:
                message += ui_text(' 확인할 실행: ', ' Operation ')+operation
        if args.command in ('prepare-local-removal', 'preview-local-removal'):
            if isinstance(exc, SpaceError):
                message = ui_text('제거 준비 공간이 부족하거나 여유 공간을 확인할 수 없습니다. 공간을 확인한 뒤 다시 시도하세요.',
                                  'Check free space before preparing removal again.')
            elif code in ('local-removal-json-required', 'uninstall-maintenance-invalid',
                          'invalid-store-id', 'uninstall-operation-limit', 'purge-operation-id'):
                message = ui_text('요청 형식을 확인하고 새 제거 미리보기를 요청하세요.',
                                  'Check the request format and ask for a fresh removal preview.')
            elif args.command == 'preview-local-removal' and code == 'lifecycle-busy':
                message = ui_text('Colvia에서 다른 작업이 끝나면 제거 목록을 다시 확인하세요.',
                                  'Colvia is finishing another operation. Preview removal again when it finishes.')
            elif (args.command == 'preview-local-removal' and isinstance(exc, OSError)
                  and getattr(exc, 'winerror', None) in (32, 33)):
                message = ui_text('파일을 사용 중인 작업이 끝나면 제거 목록을 다시 확인하세요.',
                                  'A file is in use. Preview removal again after the operation finishes.')
            elif code == 'windows-final-path-mismatch':
                message = ui_text('Windows가 요청한 위치와 실제 경로가 다릅니다. 시작 메뉴에서 일반 PowerShell을 열어 상태와 제거 목록을 다시 확인하세요. 그 창에서 목록을 보여 주고 새로 승인받으세요.',
                                  'Windows resolved a different path. Open standard PowerShell from Start. Check status and preview removal there. Get approval again for that preview.')
            elif code in ('uninstall-standard-account-required', 'uninstall-default-home-required',
                          'purge-restore-unverified', 'purge-inventory-limit', 'purge-read-only-file',
                          'purge-unclaimed-account-item', 'windows-local-path-required', 'purge-review-changed'):
                message = failure(code)
            elif code in ('installation-channel-changed', 'local-removal-source-changed',
                          'local-removal-stage-changed', 'slot-inventory-mismatch', 'slot-manifest-mismatch'):
                message = ui_text('설치본을 확인할 수 없습니다. 공식 복구 안내를 확인하세요.',
                                  'The installation could not be verified. Check the official recovery guide.')
            elif getattr(exc, 'removal_location', None):
                message = ui_text('항목의 종류나 접근 권한, 변경 여부를 확인하세요.',
                                  'Check the item type, access permissions and any changes.')
            elif code == 'local-removal-preparation-retained':
                message = ui_text('임시 파일이 바뀌어 정리를 중단했습니다. 남은 파일을 확인한 뒤 공식 복구 안내를 따르세요.',
                                  'Cleanup stopped. Check the remaining temporary files and follow the official recovery guide.')
            else:
                message = ui_text('실행 중인 작업을 마치고 다시 시도하세요. 설치본이 손상됐다면 공식 복구 안내를 확인하세요.',
                                  'Finish active work and retry. If the installation is damaged, see the official recovery guide.')
            if getattr(exc, 'preparation', None):
                message += ui_text(' 관리 폴더 옆에서 확인할 폴더 · ', ' Check this folder beside the management folder · ') + exc.preparation
            message = ui_text('제거를 시작하지 않았습니다. ', 'Removal has not started. ') + _removal_message(exc,message)
        result=dict(error=code,message=message,operation=operation)
        from .connect_readiness import ConnectionReadinessRefused, connection_readiness_lines

        if isinstance(exc, ConnectionReadinessRefused):
            result['readiness'] = exc.readiness
            message = '\n'.join((message, *connection_readiness_lines(exc.readiness)))
        if isinstance(exc, SpaceError):
            result['diagnostic']=exc.diagnostic
        if isinstance(exc, ConnectionBoundaryError) and exc.directory is not None:
            result['directory'] = exc.directory
            message += ui_text(' 확인할 폴더: ', ' Folder to check ') + repr(exc.directory)
        if isinstance(exc,OSError):
            # Numeric OS diagnostics only; exception messages can expose paths.
            result['diagnostic']={k:v for k in ('errno','winerror')
                                  if type(v:=getattr(exc,k,None)) is int}
        if detail := getattr(exc, 'staging_diagnostic', None):
            result.setdefault('diagnostic', {}).update(detail)
        if (not args.json and operation and args.command in ('update','update-resume','update-status')
                and (isinstance(exc, SpaceError)
                     or code in ('release-update-recovery-required', 'manager-update-followup-required'))):
            message += '\n' + _manager_command(getattr(entry, 'home', None), '--json', 'update-status', operation)
        # Keep removal failures as readable as the successful JSON on legacy consoles.
        removal_json = args.command in ('prepare-local-removal', 'preview-local-removal')
        print(json.dumps(result,ensure_ascii=removal_json) if args.json else message);return 2

    except Exception as exc:
        code=trust_failure(exc)
        if code is None:raise
        message=failure(code);operation=getattr(args,'operation',None)
        if args.command == 'update-check' and code == 'update-download-failed':
            message = ui_text(
                '업데이트 정보를 받지 못했습니다. 현재 설치판으로 계속 작업할 수 있습니다. 네트워크 연결과 앱의 인터넷 접근 권한을 확인하세요.',
                'Colvia could not fetch update information. You can keep working with the installed version. Check your connection and the app’s network access.')
        elif args.command == 'update-check' and code == 'update-trust-verification-failed':
            from tuf.api.exceptions import ExpiredMetadataError
            if isinstance(exc, ExpiredMetadataError):
                code = 'update-metadata-expired'
                message = ui_text(
                    '업데이트 정보가 만료됐습니다. 현재 설치판을 유지합니다. 기기 날짜와 시간을 확인하고 나중에 다시 확인하세요.',
                    'The update metadata has expired. The installed version is unchanged. Check your device clock and try again later.')
        if operation:message+=ui_text(' 확인할 실행: ', ' Operation ')+operation
        print(json.dumps(dict(error=code,message=message,operation=operation),ensure_ascii=False) if args.json else message);return 2
