"""Explicit source-development entry; does not replace an installed launcher."""
import argparse,json,sys,uuid,time
from pathlib import Path

from .adapters.git import Git,read_file
from .guide_topics import LOCAL_REMOVAL_GUIDE, TOPIC_NAMES
from .codec import RecordError,require
from .maps import command_map_reads
from .planning import Planning,page_heads
from .presentation import human,failure, interruption_message
from .records import head_summary
from .storage.authority import Authority
from .work import WorkService
from .ui_language import ui_language
from .workspace import LocalWorkspace, read_locator


class ExactParser(argparse.ArgumentParser):
    def __init__(self,*args,**kwargs):
        kwargs['allow_abbrev']=False;super().__init__(*args,**kwargs)

class _PreviewOption(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        # Never let a later flag silently override a request for protection.
        marker = self.dest + '_explicit'
        if getattr(namespace, marker, False):
            raise argparse.ArgumentError(self, 'Specify this option only once.')
        setattr(namespace, marker, True)
        setattr(namespace, self.dest, values)


def _protected_plan_options(plan, *, managed, required):
    plan.add_argument('work')
    if managed:
        plan.add_argument('--agent-kind', choices=('claude-code','codex'),
                          default='claude-code' if required else None)
        selected = plan.add_mutually_exclusive_group()
        selected.add_argument('--pseudonym', action='store_true', help='Use the locally approved document for this Work')
        selected.add_argument('--pseudonym-grant', metavar='SHA256', help=argparse.SUPPRESS)
        plan.add_argument('--reuse-prettier', action='store_true',
                          help='Project an approved tracked colvia-node-inputs.json file list read-only')
    else:
        plan.add_argument('--synthetic-opt-in',action='store_true',required=True,
                          help='Enable only on a prepared synthetic Git project.')
    plan.add_argument('--target',action='append',default=[],metavar='PATH',
                      help='Modify an existing approved file')
    plan.add_argument('--add',action='append',default=[],metavar='PATH',
                      help='Create an approved new path')
    plan.add_argument('--delete',action='append',default=[],metavar='PATH',
                      help='Remove an approved existing path')
    plan.add_argument('--rename',action='append',nargs=2,default=[],metavar=('FROM','TO'),
                      help='Move an approved existing file to an approved absent path')
    for name in ('title','mxc','agent','checker'):
        plan.add_argument('--'+name,required=required and (name=='title' or not managed))
    for name in ('input','arg'):
        plan.add_argument('--'+name,action='append',default=[],required=required and not managed)


def parser(*,managed=False):
    p=ExactParser(prog='colvia' if managed else 'colvia-source',description='Work and project records.' if managed else 'Unactivated source foundation; installed launcher remains separate.')
    if managed:
        p.add_argument('--finish-plain-work', action='store_true', help='Finish existing ordinary Work after running git init')
        p.add_argument('--root',default=None,help='Project workspace; authority is resolved from its verified connection')
    else:
        p.add_argument('--source-development',action='store_true',required=True)
        for option in ('authority','project','workspace','root'):p.add_argument('--'+option,required=True)
        p.add_argument('--git',help='Qualified absolute Git executable; no PATH fallback')
    p.add_argument('--json',action='store_true');p.add_argument('--operation',default=None)
    sub=p.add_subparsers(dest='group',required=True)
    if managed:
        if sys.platform == 'win32':
            sub.add_parser('parallel', help='Review and run two registered Codex Works from a local console')
        guide = sub.add_parser('guide', help='Read the startup guide or one verified topic without opening project records')
        guide.add_argument('topics', nargs='*', metavar='TOPIC', help='One of: ' + ', '.join(TOPIC_NAMES))
        manager=sub.add_parser('manage',add_help=False,help='Use this verified installation manager')
        manager.add_argument('--help',action='store_true',dest='manager_help');manager.add_argument('--json',action='store_true',dest='manager_json')
        manager.add_argument('arguments',nargs=argparse.REMAINDER)
        from .notice_origin import CLIENTS as notice_clients
        p.add_argument('--notice-client', choices=notice_clients)
        copies = sub.add_parser('pseudonym', help='Review a local copy or restore a chat reply').add_subparsers(
            dest='action', required=True)
        copies.add_parser('review', help='Choose an original in a private desktop window')
        copies.add_parser('recent', help='Choose a recent local copy in this project')
        reopen = copies.add_parser('reopen', help='Reopen approved text in this project without sending it')
        reopen.add_argument('copy_id')
        work_modes=sub.add_parser('work').add_subparsers(dest='action',required=True)
        handoff=work_modes.add_parser('handoff',help='Read or save a requested protected Work note')
        handoff.add_argument('work')
        handoff.add_argument('--message')
        handoff.add_argument('--receipt')
        attention = work_modes.add_parser('attention', help='Flag a Work waiting for a human decision')
        attention.add_argument('work')
        attention.add_argument('--kind', choices=('ordinary', 'protected'), required=True, dest='work_kind')
        preview=work_modes.add_parser('preview',help='Review how to start a new Work without recording it')
        _protected_plan_options(preview,managed=True,required=False)
        preview.add_argument('--kind', dest='work_kind', action=_PreviewOption, choices=('ordinary','protected'),
                             help='Default to direct edits. For protected edits use --kind protected and --agent-kind. '
                                  'Legacy provider options still request a protected preview.')
        preview.add_argument('--network',action=_PreviewOption,choices=('work-only','external'),default='work-only')
        report = work_modes.add_parser('report-draft', help='Read existing Work status and prepare a private local draft')
        report.add_argument('work', metavar='WORK_ID')
        report.add_argument('--kind', choices=('ordinary', 'protected'), required=True, dest='work_kind')
        report.add_argument('--channel', choices=('bug', 'security'), required=True)
        report.add_argument('--language', choices=('ko', 'en'))
    project = sub.add_parser('project').add_subparsers(dest='action', required=True)
    if managed:
        if sys.platform == 'darwin':
            registration = project.add_parser('status-setup', help='Preview or change status lookup for Codex on Mac')
            registration.add_argument('--receipt')
            registration.add_argument('--remove', action='store_true')
            project.add_parser('status-mcp', help='Project-only read-only status tool').add_argument('binding')
        recorded = project.add_parser('recorded', help='Show saved revision numbers only, without current Git or file status')
        recorded.add_argument('work', metavar='WORK_ID')
    status = project.add_parser('status', help='Show the next action for current Work, read-only')
    status.add_argument('--limit', type=int, default=20)
    status.add_argument('--accepted', action='store_true', help='List exact accepted submissions')
    status.add_argument('--cursor')
    status.add_argument('--resume', action='store_true',
                        help='Read current and accepted Work together from one project revision')
    knowledge = sub.add_parser('knowledge', help='Search explicitly linked project records locally')
    operations = knowledge.add_subparsers(dest='action', required=True)
    search = operations.add_parser('search', help='Search linked documents and Work')
    search.add_argument('query', nargs='?', default='')
    search.add_argument('--accepted-after', metavar='CURSOR')
    search.add_argument('--page', type=int, default=1)
    search.add_argument('--scope', default="", help='Search only the selected registered scope')
    search.add_argument('--scan-from', type=int, default=0, help='Continue at the position reported by the previous search')
    source = operations.add_parser('source', help='Open a source ID from a search result')
    source.add_argument('source', nargs='?')
    source.add_argument('--query', help='Open from this search without copying a source ID')
    source.add_argument('--result', type=int, default=1, help='Result number')
    source.add_argument('--item', type=int, default=1, help='Source number within the result')
    source.add_argument('--page', type=int, default=1)
    source.add_argument('--scope', default="")
    source.add_argument('--scan-from', type=int, default=0)
    source.add_argument('--accepted-after', metavar='CURSOR')
    portal = operations.add_parser('open', help='Open the local portal in the default browser')
    if managed:
        search.add_argument('--agent',action='store_true',help='Return only explicitly approved excerpts for a chat')
        operations.add_parser('link', help='Register an Owner-designated JSON catalog').add_argument('catalog', type=Path)
        selection = operations.add_parser('select', help='Preview or register chosen documents')
        selection.add_argument('--folder', action='append', default=[], type=Path, help='Folder inside this project')
        selection.add_argument('--external-folder',action='append',default=[],type=Path,
                               help='Preview an absolute folder outside this project for local search')
        selection.add_argument('--folder-format',action='append',default=[],choices=('markdown','text','json'),
                               help='Folder formats include Markdown by default, with text and JSON optional')
        selection.add_argument('--file', action='append', default=[], type=Path, help='Chosen project or external file')
        selection.add_argument('--agent',action='store_true',help='Approve the selected individual file versions for chat excerpts')
        selection.add_argument('--agent-work',action='store_true',help='Approve this project’s Work evidence for chat excerpts')
        selection.add_argument('--agent-clear',action='store_true',help='Revoke this project’s chat evidence approvals')
        selection.add_argument('--preview-from',type=int,default=0,help='Continue the folder preview at the reported position')
        selection.add_argument('--receipt', help='Apply this exact preview after approval')
        scope = operations.add_parser('scope', help='Check if one project file is included in local search')
        scope.add_argument('--file',required=True,help='Path relative to the connected project')
        config = operations.add_parser('chat-config', help='Print the project-scoped MCP registration')
        config.add_argument('--client', choices=('codex', 'claude'), default='codex')
        setup = operations.add_parser('chat-setup', help='Preview or register the local portal in this project')
        setup.add_argument('--client', choices=('codex', 'claude', 'both'), default='both')
        setup.add_argument('--receipt', help='Apply the exact preview after approval')
        operations.add_parser('mcp', help='Expose the connected project portal to a local chat host').add_argument('binding')
    else:
        for command in (search, source, portal):
            command.add_argument('--catalog', required=True, type=Path)
    dependency = sub.add_parser('dependency').add_subparsers(dest='action', required=True)
    for action in ('show','history'):
        details = dependency.add_parser(action)
        details.add_argument('work')
        details.add_argument('--cursor')
    for action in ('preview', 'apply'):
        change = dependency.add_parser(action)
        change.add_argument('work', help='Work that needs the result')
        change.add_argument('--remove', metavar='PREVIOUS_PREREQUISITE')
        change.add_argument('--add', metavar='NEW_PREREQUISITE')
        if action == 'apply':
            change.add_argument('--basis', required=True)
            change.add_argument('--request', required=True)
            change.add_argument('--recorder', required=True, choices=('agent','operator'))
    operation=sub.add_parser('operation');operation.add_argument('identifier')
    configuration=sub.add_parser('configuration').add_subparsers(dest='action',required=True)
    configuration.add_parser('show')
    for action in ('preview','apply'):
        command=configuration.add_parser(action);command.add_argument('--enable',action='append',default=[])
        if action=='apply':
            command.add_argument('--receipt',required=True);command.add_argument('--statement',required=True)
    backup=sub.add_parser('backup').add_subparsers(dest='action',required=True)
    backup.add_parser('status')
    exported=backup.add_parser('export');exported.add_argument('--destination',required=True);exported.add_argument('--scratch',required=True)

    integration=sub.add_parser('git-integration').add_subparsers(dest='action',required=True)
    for action in ('prepare','show','apply','recover'):
        command=integration.add_parser(action);command.add_argument('integration');command.add_argument('--scratch',required=True)
        if action=='prepare':
            command.add_argument('--work',action='append',required=True);command.add_argument('--message',required=True)
            for name in ('author-name','author-email','author-date'):command.add_argument('--'+name,required=True)
        if action=='apply':command.add_argument('--receipt',required=True)
        if action in ('apply','recover'):command.add_argument('--statement',required=True)

    ordinary=sub.add_parser('ordinary').add_subparsers(dest='action',required=True)
    history = ordinary.add_parser('history', help='Read decisions and context for one Work, newest first')
    history.add_argument('work')
    history.add_argument('--limit', type=int, default=20)
    history.add_argument('--cursor')
    accepted = ordinary.add_parser('accepted', help='Open a currently accepted result by Work ID or exact title')
    selector = accepted.add_mutually_exclusive_group(required=True)
    selector.add_argument('work', nargs='?')
    selector.add_argument('--title')
    accepted.add_argument('--revision', type=int)
    accepted.add_argument('--submission')
    accepted.add_argument('--path')
    accepted.add_argument('--cursor', help='Continue the same reviewed file from its returned cursor')
    plan=ordinary.add_parser('plan');plan.add_argument('work')
    for name in ('title','goal'):plan.add_argument('--'+name,required=True)
    for name in ('path','check'):plan.add_argument('--'+name,action='append',required=True)
    plan.add_argument('--exclude',action='append',default=[]);plan.add_argument('--replace-receipt')
    for name in ('approve','accept','revise'):
        command=ordinary.add_parser(name);command.add_argument('work');command.add_argument('--receipt',required=True);command.add_argument('--statement',required=True)
        if name == 'accept':
            command.add_argument('--confirm-excluded',action='store_true')
            command.add_argument('--confirm-instructions',action='store_true')
        if name == 'approve':
            command.add_argument('--start', action='store_true',
                                 help='Start only when the user also approved carrying out this exact plan.')
    for name in ('start','review','view','plan-review'):
        ordinary.add_parser(name).add_argument('work')
    for action in ('scope-preview','scope-apply'):
        command = ordinary.add_parser(action)
        command.add_argument('work')
        for field in ('edit','create','check'):
            command.add_argument('--'+field, action='append', default=[])
        command.add_argument('--reason', required=True)
        if action == 'scope-apply':
            command.add_argument('--receipt', required=True)
            command.add_argument('--statement', required=True)
    for name in ('lifecycle-preview','lifecycle-apply'):
        change=ordinary.add_parser(name)
        change.add_argument('work')
        change.add_argument('decision',choices=('pause','resume','discard','replace'))
        change.add_argument('--reason',required=True)
        change.add_argument('--next-action',default='')
        change.add_argument('--target',default='')
        if name=='lifecycle-apply':
            change.add_argument('--receipt',required=True)
    progress=ordinary.add_parser('progress', help='Save a progress note before first submission')
    progress.add_argument('work')
    for name in ('receipt','done','checked','remaining','next-action'):
        progress.add_argument('--'+name, required=True)
    submit=ordinary.add_parser('submit');submit.add_argument('work');submit.add_argument('--summary',required=True)
    for name in ('passed','failed','unavailable'):submit.add_argument('--'+name,action='append',default=[],metavar='CHECK::DETAIL')
    content=ordinary.add_parser('content');content.add_argument('work');content.add_argument('path');content.add_argument('--revision',type=int)
    content.add_argument('--cursor', help='Continue the same reviewed file from its returned cursor')
    archive=ordinary.add_parser('archive',help='Archive or restore a completed Work and keep its history.');archive.add_argument('work');archive.add_argument('--restore',action='store_true')
    listed=ordinary.add_parser('list');listed.add_argument('--limit',type=int,default=20);listed.add_argument('--cursor')
    listed.add_argument('--list-mode',choices=('current','archived','all'))
    composition=sub.add_parser('composition').add_subparsers(dest='action',required=True)
    declare=composition.add_parser('declare');declare.add_argument('work')
    declare.add_argument('--child',action='append',required=True);declare.add_argument('--document',required=True)
    declare.add_argument('--check',action='append',required=True);declare.add_argument('--statement',required=True)
    preview=composition.add_parser('rebind-preview');preview.add_argument('work');preview.add_argument('--child',action='append')
    rebind=composition.add_parser('rebind');rebind.add_argument('work');rebind.add_argument('--receipt',required=True);rebind.add_argument('--statement',required=True);rebind.add_argument('--child',action='append')
    delivery=sub.add_parser('delivery').add_subparsers(dest='action',required=True)
    request=delivery.add_parser('prepare');request.add_argument('delivery');request.add_argument('--work',required=True)
    request.add_argument('--step',choices=('inspect','submit','execute') if managed else ('inspect','submit'),required=True);request.add_argument('--seconds',type=int,required=True)
    if managed:request.add_argument('--run')
    request.add_argument('--summary');request.add_argument('--receiver');request.add_argument('--receiver-version',type=int)
    for name in ('passed','failed','unavailable'):request.add_argument('--'+name,action='append',default=[],metavar='CHECK::DETAIL')
    for name in ('preview','view','run','details'):delivery.add_parser(name).add_argument('delivery')
    if managed:
        delivery.add_parser('notify').add_argument('delivery')
        delivery.add_parser('finish-execution').add_argument('delivery')
    start_delivery=delivery.add_parser('start');start_delivery.add_argument('delivery');start_delivery.add_argument('--receipt',required=True);start_delivery.add_argument('--statement',required=True)
    if managed:
        from .managed_entry import RuntimeOptionOnce
        from .notice_origin import CLIENTS
        start_delivery.add_argument('--return-client', choices=CLIENTS, action=RuntimeOptionOnce)
    stop_delivery=delivery.add_parser('cancel');stop_delivery.add_argument('delivery');stop_delivery.add_argument('--statement',required=True)
    execution=sub.add_parser('execution').add_subparsers(dest='action',required=True)
    if managed:
        execution.add_parser('resolve-preview').add_argument('run')
        resolve_execution=execution.add_parser('resolve');resolve_execution.add_argument('run');resolve_execution.add_argument('--receipt',required=True);resolve_execution.add_argument('--statement',required=True)
        execution.add_parser('readiness',help='Inspect document assets without opening project records or starting execution')
        prepared=execution.add_parser('prepare');prepared.add_argument('run');prepared.add_argument('--request',required=True)
        start=execution.add_parser('start');start.add_argument('run');start.add_argument('--receipt',required=True);start.add_argument('--statement',required=True)
    execution.add_parser('view').add_argument('run')
    cancel_execution=execution.add_parser('cancel');cancel_execution.add_argument('run')
    scoped = sub.add_parser('scoped-git').add_subparsers(dest='action',required=True)
    plan = scoped.add_parser('plan')
    _protected_plan_options(plan, managed=managed, required=True)
    if managed:
        local_copy = scoped.add_parser('request-copy', help='Ask the local owner to select or reuse a source for a pseudonym Work')
        local_copy.add_argument('work')
        local_copy.add_argument('--target', required=True)
        source = local_copy.add_mutually_exclusive_group()
        source.add_argument('--reuse', metavar=('APPROVED_WORK', 'APPROVED_TARGET'), nargs=2)
        source.add_argument('--from-directory', metavar='DIRECTORY',
                            help='Open the local source picker in this folder')
        restore_review = scoped.add_parser('restore-review', help='Ask the local owner to restore one submitted pseudonym review')
        restore_review.add_argument('work')
        restore_review.add_argument('--revision', type=int, required=True, metavar='NUMBER')
        restore_review.add_argument('--submission', required=True, metavar='SHA256')
        open_saved = scoped.add_parser('open-restored', help='Ask to view a saved revision only on this device')
        open_saved.add_argument('work')
        open_saved.add_argument('--revision', type=int, required=True, metavar='NUMBER', action=_PreviewOption)
        open_saved.add_argument('--submission', required=True, metavar='SHA256', action=_PreviewOption)
        open_saved.add_argument('--result-id', required=True, action=_PreviewOption)
    for name in ('approve','accept','revise','start','resolve-start','submit','view','recovery-preview','resolve-effect'):
        command=scoped.add_parser(name)
        command.add_argument('work')
        if name in ('approve','accept','revise','resolve-effect'):
            command.add_argument('--receipt',required=True)
            command.add_argument('--statement',required=True)
        if name=='view':
            command.add_argument('--revision',type=int,metavar='NUMBER')
            command.add_argument('--path', help='Read only the selected submitted file')
            command.add_argument('--submission', help='Require the exact selected submission')
            command.add_argument('--cursor', help='Continue the same reviewed file from its returned cursor')
    managed_work=sub.add_parser('managed').add_subparsers(dest='action',required=True)
    managed_work.add_parser('notice')
    for name in ('enable','approve','apply','restore'):
        action=managed_work.add_parser(name)
        if name!='enable':action.add_argument('work')
        action.add_argument('--receipt',required=True)
        action.add_argument('--statement',required=True)
    mp=managed_work.add_parser('plan')
    mp.add_argument('work')
    for field in ('target','dependency','title','check'):
        mp.add_argument('--'+field,required=True)
    managed_work.add_parser('permission-preview').add_argument('work')
    resolve=managed_work.add_parser('permission-choose')
    resolve.add_argument('work')
    resolve.add_argument('--choice',choices=('keep','restore'),required=True)
    resolve.add_argument('--receipt',required=True)
    ms=managed_work.add_parser('submit')
    ms.add_argument('work')
    ms.add_argument('--reported',required=True)
    managed_work.add_parser('view').add_argument('work')
    worker=sub.add_parser('worker');worker.add_argument('--destination',required=True)
    workers=worker.add_subparsers(dest='action',required=True)
    prepare=workers.add_parser('prepare');prepare.add_argument('application');prepare.add_argument('--work',required=True)
    for name in ('preview','view','resume','cancel'):workers.add_parser(name).add_argument('application')
    for name in ('execute', 'recover'):
        action = workers.add_parser(name)
        action.add_argument('application')
        action.add_argument('--receipt', required=True)
        action.add_argument('--statement', required=True)
        action.add_argument('--actor', default='owner')
        action.add_argument('--authority-kind', choices=('human','delegated'), default='human')
    grant=workers.add_parser('grant');grant.add_argument('work');grant.add_argument('--owner',required=True);grant.add_argument('--delegate',required=True)
    grant.add_argument('--statement',required=True);grant.add_argument('--revoke',action='store_true')
    grouped=sub.add_parser('group');grouped.add_argument('--destination',required=True)
    # Worker automation remains an engineering entry until Windows qualification.
    public_group_actions = '{view,candidate,check,cancel,create,approve,dissolve,accept,content}'
    actions=grouped.add_subparsers(dest='action',required=True,metavar=public_group_actions)
    for name in ('view','candidate','check','cancel'):
        actions.add_parser(name).add_argument('group_name')
    create=actions.add_parser('create');create.add_argument('group_name');create.add_argument('--work',action='append',required=True)
    create.add_argument('--checks',required=True,help='JSON file containing approved integration check definitions')
    create.add_argument('--acknowledgement',required=True)
    for name in ('approve','dissolve'):
        decision=actions.add_parser(name);decision.add_argument('group_name');decision.add_argument('--receipt',required=True);decision.add_argument('--statement',required=True)
    accept=actions.add_parser('accept');accept.add_argument('group_name');accept.add_argument('--application',required=True)
    accept.add_argument('--request',required=True);accept.add_argument('--receipt',required=True);accept.add_argument('--statement',required=True);accept.add_argument('--actor',default='owner')
    content=actions.add_parser('content');content.add_argument('group_name');content.add_argument('--work',required=True);content.add_argument('--path',required=True)
    if managed:
        for action in ('workers-plan','workers-run'):
            worker_dispatch=actions.add_parser(action)
            worker_dispatch.add_argument('group_name')
            worker_dispatch.add_argument('--journal-root',required=True)
            worker_dispatch.add_argument('--coordinator',choices=('claude','codex'),required=True)
            worker_dispatch.add_argument('--worker',action='append',required=True,metavar='WORK=PROVIDER')
            worker_dispatch.add_argument('--claude-exe')
            worker_dispatch.add_argument('--codex-exe')
            if action=='workers-run':
                worker_dispatch.add_argument('--receipt',required=True)
                worker_dispatch.add_argument('--statement',required=True)
        worker_resume=actions.add_parser('workers-resume',
            description='Recover recorded results using the same journal. Does not restart provider sessions.')
        worker_resume.add_argument('group_name')
        worker_resume.add_argument('--journal-root',required=True)
    candidate=sub.add_parser('candidate').add_subparsers(dest='action',required=True)
    save=candidate.add_parser('save');save.add_argument('candidate');save.add_argument('--title',required=True);save.add_argument('--reason',required=True);save.add_argument('--work');save.add_argument('--dismiss',action='store_true')
    listed=candidate.add_parser('list');listed.add_argument('--limit',type=int,default=20);listed.add_argument('--cursor')
    from .candidate_priority import LEVELS
    for name in ('priority-preview', 'priority-set'):
        change = candidate.add_parser(name)
        change.add_argument('candidate')
        change.add_argument('level', choices=LEVELS)
        if name == 'priority-set':
            change.add_argument('--basis', required=True)
            change.add_argument('--request', required=True)
            change.add_argument('--recorder', required=True, choices=('agent', 'operator'))
            change.add_argument('--reason')
    for name in ('priority-history', 'ranked'):
        query = candidate.add_parser(name)
        if name == 'priority-history':
            query.add_argument('candidate')
        query.add_argument('--limit', type=int, default=20)
        query.add_argument('--cursor')
    follow=sub.add_parser('followup');follow.add_argument('work');follow.add_argument('--choice',choices=('candidate','work','none','undecided'));follow.add_argument('--target');follow.add_argument('--statement')
    return p


def effect_authority(args,authority):
    if authority is not None:return authority.root
    # Source-only direct-dispatch fixtures retain their explicit authority. A
    # managed parser never supplies this option and must use its resolved object.
    require(getattr(args,'source_development',False),'effects-authority-required')
    return Path(args.authority)


def dispatch(args,store,workspace,authority=None,*,available_features=None,display=False,entry=None):
    if entry is not None and args.group=='scoped-git' and args.action=='open-restored':
        from .pseudonym_review_restore import open_managed_restored

        return open_managed_restored(entry,Path(args.root),args.work,args.revision,args.submission,args.result_id)
    if args.group == 'project' and args.action == 'status':
        from .project_status import project_status, resume_status
        if args.resume:
            require(not args.accepted and args.cursor is None, 'invalid-command-input')
            return resume_status(store, workspace, limit=args.limit)
        return project_status(store, workspace.workspace, limit=args.limit, cursor=args.cursor, accepted=args.accepted)
    if args.group=='work' and args.action=='preview':
        from .work_start_preview import preview_work_start

        return preview_work_start(entry,authority,store,workspace,args)
    if args.group=='operation':
        value=store.operation_result(args.identifier)
        return dict(operation=args.identifier,recorded=value is not None,
                    message='기록에 반영된 실행입니다. 작업 상태를 확인해 주세요.' if value is not None else '기록된 완료를 찾지 못했습니다. 외부 효과 여부를 확인하기 전에는 재시도하지 마세요.')
    service=WorkService(store,workspace);planning=Planning(store)
    operation=args.operation or 'op-'+uuid.uuid4().hex
    if args.group=='work' and args.action=='handoff':
        from .planning import handoff
        return handoff(service,args.work,operation=operation,message=args.message,receipt=args.receipt)
    if args.group == 'dependency':
        from . import work_dependencies
        if args.action == 'history':
            return work_dependencies.history(store,args.work,parse_cursor(args.cursor))
        if args.action == 'show':
            return work_dependencies.show(store,args.work,parse_cursor(args.cursor))
        if args.action == 'preview':
            return work_dependencies.preview(store,args.work,args.remove,args.add)
        return work_dependencies.apply(store,args.work,args.remove,args.add,basis=args.basis,
                                       request=args.request,recorder=args.recorder,operation=operation)
    if args.group=='git-integration':
        from .git_integration import GitIntegration
        from .platforms.git_port import integration_port
        require(workspace.git is not None,'git-prerequisite-required')
        port=integration_port(workspace.root,Path(args.scratch),workspace.git,create=args.action=='prepare')
        integration=GitIntegration(store,workspace,port)
        if args.action=='prepare':return integration.prepare(operation=args.integration,works=args.work,message=args.message,
            identity=dict(name=args.author_name,email=args.author_email,date=args.author_date))
        if args.action=='show':return integration.preview(args.integration)
        if args.action=='apply':return integration.apply(args.integration,receipt=args.receipt,statement=args.statement)
        return integration.recover(args.integration,statement=args.statement)
    if args.group=='configuration':
        from .configuration import Configuration,enabled,OPTIONAL
        config=Configuration(store,available=OPTIONAL if available_features is None else available_features)
        if args.action=='show':return dict(enabled=sorted(enabled(store)),history_preserved=True)
        features=sorted(set(args.enable))
        if args.action=='preview':return config.preview(features)
        return config.apply(operation=operation,features=features,receipt=args.receipt,statement=args.statement)
    if args.group=='backup':
        from .backup_service import backup_status, check_user_export, export_backup
        from .graph import BACKUP_GRAPH
        from .records import application_registry
        require(authority is not None,'backup-authority-required')
        if args.action=='status':return backup_status(authority)
        destination, scratch = Path(args.destination), Path(args.scratch)
        check_user_export(authority, workspace, destination, scratch)
        def recheck(phase):
            if phase == 'verified':
                check_user_export(authority, workspace, destination, scratch)
        return export_backup(authority, destination=destination, scratch=scratch, operation=operation,
                             graph_budget=BACKUP_GRAPH, registry=application_registry(),
                             checkpoint=recheck, retire_audit=True)
    if args.group=='ordinary':
        action=args.action
        if action in ('start','submit','accept'):
            args.ordinary_service, args.ordinary_authority = service, authority
        if action == 'accepted':
            from .project_status import accepted_result
            return accepted_result(service, work=args.work, title=args.title, path=args.path,
                                   revision=args.revision, submission=args.submission, cursor=args.cursor, include_previous=True)
        if action == 'history':
            from .work_history import history
            return history(store, args.work, limit=args.limit, cursor=parse_cursor(args.cursor))
        if action=='plan':
            return service.plan(operation=operation,work=args.work,title=args.title,goal=args.goal,
                                scope=args.path,checks=args.check,excludes=args.exclude,
                                replace_receipt=args.replace_receipt,allow_fast_plan_recheck=True)
        if action == 'approve':
            return service.approve(operation=operation, work=args.work, receipt=args.receipt,
                                   statement=args.statement, start=args.start)
        if action == 'accept':
            return service.accept(operation=operation,work=args.work,receipt=args.receipt,
                                  statement=args.statement,confirm_excluded=args.confirm_excluded,
                                  confirm_instructions=args.confirm_instructions)
        if action == 'revise':return service.revise(operation=operation,work=args.work,receipt=args.receipt,statement=args.statement)
        if action in ('scope-preview','scope-apply'):
            from . import scope_addition
            delta = dict(edit=args.edit, create=args.create, checks=args.check, reason=args.reason)
            if action == 'scope-preview':
                return scope_addition.review(service, args.work, **delta)[0]
            return scope_addition.apply(service, args.work, operation, **delta,
                                       receipt=args.receipt, statement=args.statement)
        if action in ('lifecycle-preview','lifecycle-apply'):
            from . import work_lifecycle
            inputs=(service,args.work,args.decision,args.reason,args.next_action,args.target)
            if action=='lifecycle-preview':
                return work_lifecycle.proposal(*inputs)[0]
            return work_lifecycle.apply(*inputs,args.receipt,operation)
        if action=='progress':
            from .progress import NOTE_FIELDS, save
            return save(service, args.work, operation, args.receipt, {key:getattr(args,key) for key in NOTE_FIELDS})
        if action=='start':return service.start(operation=operation,work=args.work,use_plan_inventory=True)
        if action=='view' and display:
            root=store.root().ref
            value=service.view(args.work)
            include_ordinary_status(service,authority,value)
            detail=planning.followup(args.work,display=True)
            require(store.root().ref==root,'followup-view-changed')
            return dict(work_view=value,followup_detail=detail)
        if action in ('review','view'):
            value = getattr(service,action)(args.work)
            include_ordinary_status(service,authority,value)
            return value
        if action=='plan-review':return service.plan_review(args.work)
        if action=='content':
            return service.result_content(args.work,args.path,revision=args.revision,paged=True,cursor=args.cursor)
        if action=='archive':return service.archive(operation=operation,work=args.work,archived=not args.restore)
        if action=='submit':
            checks=[]
            for status in ('passed','failed','unavailable'):
                for item in getattr(args,status):
                    parts=item.split('::',1);require(len(parts)==2 and all(parts),'invalid-check-report')
                    checks.append(dict(name=parts[0],status=status,detail=parts[1]))
            return service.submit(operation=operation,work=args.work,summary=args.summary,checks=checks)
        root=store.root().ref
        mode=args.list_mode or ('current' if display else 'all')
        values,cursor=page_heads(store,'work:',limit=args.limit,cursor=parse_cursor(args.cursor),mode=mode)
        items=[]
        for key,ref in values:
            head,_,_,_=head_summary(ref,store.load)
            work=head.payload['work']
            item=dict(work=work,title=head.payload['title'],state=head.payload['phase'],workspace=head.payload['workspace'],archived=head.payload['archived'])
            if display:
                detail=planning.followup(work,display=True,source_head=ref)
                if detail['recorded']:item['followup_detail']=detail
            items.append(item)
        require(store.root().ref==root,'list-changed')
        return dict(items=items,next=cursor,**({'list_mode':mode} if mode!='all' else {}))
    if args.group=='execution':
        from .execution.journal import ExecutionJournal
        journal=ExecutionJournal(service)
        if args.action=='view':return journal.status(args.run)
        return journal.cancel(operation=operation,run=args.run,reason='cancelled')
    if args.group=='delivery':
        from .delivery.service import DeliveryService,notice_key
        from .delivery.notices import Notices
        delivery=DeliveryService(service)
        if args.action=='prepare':
            require(0<args.seconds<=86400,'delivery-request-bound')
            require((args.receiver is None)==(args.receiver_version is None),'delivery-receiver-shape')
            checks=[]
            for status in ('passed','failed','unavailable'):
                for item in getattr(args,status):
                    parts=item.split('::',1);require(len(parts)==2 and all(parts),'invalid-check-report')
                    checks.append(dict(name=parts[0],status=status,detail=parts[1]))
            require(args.step=='submit' or not checks,'delivery-unexpected-input')
            grant=None
            if args.step=='execute':
                from .execution.journal import prepared_key
                require(getattr(args,'run',None) is not None,'execution-grant-required')
                grant=store.head(prepared_key(args.run));require(grant is not None,'execution-grant-required')
            else:require(getattr(args,'run',None) is None,'delivery-unexpected-input')
            return delivery.prepare(operation=operation,delivery=args.delivery,work=args.work,action=args.step,
                deadline_ns=time.time_ns()+args.seconds*10**9,grant=grant,summary=args.summary,checks=checks if args.step=='submit' else None,
                receiver=None if args.receiver is None else dict(id=args.receiver,version=args.receiver_version))
        if args.action == 'start':
            result = delivery.start(operation=operation, delivery=args.delivery,
                                    receipt=args.receipt, statement=args.statement)
            if entry is not None and getattr(args, 'return_client', None):
                from .notice_origin import remember
                remember(entry.home, delivery, args.delivery, args.receipt, args.return_client)
            return result
        if args.action=='cancel':return delivery.cancel(operation=operation,delivery=args.delivery,statement=args.statement)
        if args.action=='preview':return delivery.preview(args.delivery)
        if args.action=='view':return delivery.status(args.delivery)
        if args.action=='details':return Notices(delivery).details(args.delivery,project=store.project,instance=store.instance,event_ref=store.head(notice_key(args.delivery)))
        state,request=delivery.read(args.delivery)
        if state.payload['phase'] in ('finished','cancelled','failed'):return delivery.status(args.delivery)
        if request.payload['action']=='inspect':return delivery.inspect(operation=operation,delivery=args.delivery)
        require(request.payload['action']=='submit','execution-qualified-runtime-required')
        from .platforms.effects_port import effects as native_effects
        effects=native_effects(workspace.root,effect_authority(args,authority))
        with effects.exclusion():
            if state.payload['phase']=='queued':delivery.claim(operation=operation+'-claim',delivery=args.delivery,effects=effects)
            if delivery.status(args.delivery)['cancel_requested']:return delivery.cancel_unstarted(operation=operation,delivery=args.delivery,effects=effects)
            return delivery.submit(operation=operation,delivery=args.delivery,effects=effects)
    if args.group=='composition':
        from .composition import CompositionService
        composition=CompositionService(service)
        if args.action=='declare':return composition.declare(operation=operation,parent=args.work,children=args.child,document=args.document,checks=args.check,statement=args.statement)
        if args.action=='rebind-preview':return composition.rebind_preview(args.work,args.child)
        return composition.rebind(operation=operation,parent=args.work,receipt=args.receipt,statement=args.statement,children=args.child)
    if args.group=='group':
        from .group import GroupService
        retained_path=False
        if args.action in ('view','content','dissolve'):
            from .group_records import get,plan_for,key
            from .records import link
            selected=store.head(key(args.group_name));require(selected is not None,'group-not-found')
            plan=plan_for(selected,store.load);require(plan.payload['destination']==args.destination,'group-wrong-destination')
            try:
                _,registration,_=workspace.connections.workspace(args.destination)
                target_root=Path(registration.root.path)
            except RecordError:
                target_root=Path(get(link(plan,'destination_registration'),store.load).payload['root']['path'])
                retained_path=True
        else:
            _,registration,_=workspace.connections.workspace(args.destination)
            target_root=Path(registration.root.path)
        target=LocalWorkspace(store,target_root,args.destination,git=workspace.git,
            locator_reader=lambda:read_locator(target_root,workspace.git))
        runner=None
        if sys.platform=='win32' and entry is not None and args.action in ('create','check','accept'):
            from .group_windows_runner import ManagedFileCheck
            candidate_runner=ManagedFileCheck(entry)
            if candidate_runner.available():
                runner=candidate_runner
        grouped=GroupService(store,target,authority=effect_authority(args,authority),lifecycle_authority=authority,windows_runner=runner)
        if args.action in ('workers-plan','workers-run','workers-resume'):
            from .group_worker_dispatch import Dispatch, dispatch_plan, route
            from .platforms.windows_group_workers import bind_worker_logins, check_instruction_inputs, native_required, open_workers
            native_required()
            require(entry is not None,'managed-entry-required')
            dispatch=Dispatch(grouped,args.group_name,args.journal_root)
            if args.action=='workers-resume':
                return dispatch.resume()
            from .group_records import WINDOWS_GROUP_ARCHITECTURES, require_plan_host

            selected = grouped._selected(args.group_name)
            require(selected.ref.kind == 'group.plan' and selected.ref.version in WINDOWS_GROUP_ARCHITECTURES,
                    'group-workers-require-windows-plan')
            require_plan_host(selected)
            pairs=[value.partition('=') for value in args.worker]
            assignments={work:provider for work,_,provider in pairs}
            require(len(pairs)==len(assignments)==2 and all(separator for _,separator,_ in pairs),
                    'group-worker-route-invalid')
            route(args.coordinator,assignments)
            requested = {key:path for key,path in
                         (('claude',args.claude_exe),('codex',args.codex_exe)) if path is not None}
            with open_workers(entry,set(assignments.values()),requested) as workers:
                plan=dispatch_plan(grouped,args.group_name,args.coordinator,assignments,
                                   workers.executables,args.journal_root)
                check_instruction_inputs(plan['members'])
                bind_worker_logins(plan, entry)
                if args.action=='workers-plan':
                    return plan
                require(args.receipt == plan['dispatch_receipt'], 'group-worker-dispatch-stale')
                return dispatch.run(plan,receipt=args.receipt,statement=args.statement,native=workers)
        if args.action=='view':
            value=grouped.view(args.group_name);value['destination_path_retained']=retained_path
            return value
        if args.action=='content':
            from .group_view import content
            return content(grouped,args.group_name,args.work,args.path)
        if args.action=='create':
            try: definitions=json.loads(read_file(Path(args.checks),262144))
            except (ValueError,UnicodeError): raise RecordError('group-invalid-check-definitions') from None
            return grouped.create(operation=operation,group=args.group_name,works=args.work,checks=definitions,acknowledgement=args.acknowledgement)
        if args.action=='accept':return grouped.execute(operation=operation,group=args.group_name,application=args.application,request=args.request,receipt=args.receipt,statement=args.statement,actor=args.actor)
        if args.action in ('approve','dissolve'):return getattr(grouped,args.action)(operation=operation,group=args.group_name,receipt=args.receipt,statement=args.statement)
        return getattr(grouped,args.action)(operation=operation,group=args.group_name)
    if args.group=='scoped-git':
        from .scoped_git import ScopedGitWork
        require(authority is not None,'effects-authority-required')
        scoped=ScopedGitWork(store,workspace,authority)
        if args.action in ('start','submit','accept'):
            args.scoped_service = scoped
        if entry is not None and args.action == 'request-copy':
            from .scoped_git_records import PSEUDONYM_HOSTS

            require((entry.home.os_name,entry.home.architecture) in PSEUDONYM_HOSTS,
                    'scoped-git-release-unqualified')

            from .pseudonym_intake import request_copy
            from .pseudonym_owner_selection import choose_work_source, explain_mask_limit
            from .pseudonym_review_session import review_new_copy

            result = request_copy(scoped,args.work,args.target,
                                  select=lambda *values:choose_work_source(
                                      scoped.current_binding()[1].root.path, *values,
                                      initial_directory=args.from_directory),
                                  reuse=args.reuse,review=lambda *values:review_new_copy(*values,reused=args.reuse is not None))
            if result['status'] == 'limit':
                explain_mask_limit(None,None,result['reason'],pages=result.get('pages'))
            return result
        if entry is not None and args.action == 'restore-review':
            from .scoped_git_records import PSEUDONYM_HOSTS

            if (entry.home.os_name,entry.home.architecture) not in PSEUDONYM_HOSTS:
                return {'status':'denied','result_id':None}
            from .pseudonym_owner_selection import confirm_restore, review_restore_names
            from .pseudonym_review_restore import restore_review

            return restore_review(scoped,args.work,args.revision,args.submission,
                                  confirm=confirm_restore,review_names=review_restore_names)
        if entry is None:
            require(getattr(args,'source_development',False),'scoped-git-source-candidate-required')
        else:
            from .managed_scoped_git import managed_service, require_codex_plan_scope
            if args.action=='plan':
                from .pseudonym_builtin_check import default_requested

                builtin=default_requested(args.input,args.arg,
                    pseudonym=bool(args.pseudonym or args.pseudonym_grant))
                require(builtin or bool(args.input) and bool(args.arg),'scoped-git-invalid-check')
                if args.pseudonym:
                    from .pseudonym_intake import commitment_for
                    from .scoped_git_records import pseudonym_target

                    target, = pseudonym_target(args.target)
                    args.pseudonym_grant = commitment_for(scoped, args.work, target)
                require_codex_plan_scope(args)
            scoped=managed_service(entry,authority,store,workspace,args.action,args.work,getattr(args,'agent_kind',None),
                                   service=scoped,
                                   **({'pseudonym':True} if getattr(args,'pseudonym_grant',None) else {}))
        if entry is not None and args.action == 'start':
            _, chain = scoped.get(args.work)
            if 'pseudonym_grant' in chain['plan'].payload:
                from .pseudonym_owner_review import start_after_owner_review

                from .pseudonym_review_session import review_existing_copy

                return start_after_owner_review(scoped,operation,args.work,resume=entry.lease.hold,
                                                current_review=review_existing_copy)
            with entry.lease.hold():
                return scoped.start(operation,args.work)
        if args.action=='plan':
            if entry is not None:
                from .managed_scoped_git import managed_plan_tools

                tools = managed_plan_tools(entry,args)
            else:
                tools = {role:getattr(args,role) for role in ('agent','checker','mxc')}
            return scoped.plan(operation,args.work,args.target,args.title,args.input,args.arg,
                               **tools,
                               add=args.add,delete=args.delete,rename=args.rename,
                               reuse_prettier=getattr(args,'reuse_prettier',False),
                               pseudonym_grant=getattr(args,'pseudonym_grant',None),
                               automatic_agent=not any(getattr(args,role) for role in ('agent','checker','mxc')))
        if args.action=='view':
            path = getattr(args,'path',None)
            submission = getattr(args,'submission',None)
            cursor = getattr(args,'cursor',None)
            if path is not None:
                return scoped.view_content(args.work,path,revision=args.revision,
                                           submission=submission,cursor=cursor)
            require(cursor is None and submission is None,'reviewed-text-selection-changed')
            return scoped.view(args.work,args.revision)
        if args.action=='resolve-start':
            return scoped.resolve_start(operation,args.work)
        if args.action=='recovery-preview':
            return scoped.recovery_preview(args.work)
        if args.action=='resolve-effect':
            return scoped.resolve_effect(operation,args.work,args.receipt,args.statement)
        if args.action=='accept':
            return scoped.apply(operation,args.work,args.receipt,args.statement)
        if args.action in ('approve','revise'):
            return getattr(scoped,args.action)(operation,args.work,args.receipt,args.statement)
        return getattr(scoped,args.action)(operation,args.work)
    if args.group=='managed':
        from .managed_work import ManagedWork
        require(authority is not None,'effects-authority-required')
        service=ManagedWork(store,workspace,authority)
        if args.action=='permission-preview':return service.permission_choice(operation,args.work)
        if args.action=='permission-choose':return service.permission_choice(operation,args.work,args.choice,args.receipt)
        if args.action=='notice':return service.notice()
        if args.action=='view':return service.view(args.work)
        if args.action=='plan':return service.plan(operation,args.work,args.target,args.dependency,args.title,args.check)
        if args.action=='submit':return service.submit(operation,args.work,args.reported)
        if args.action=='enable':return service.enable(operation,args.receipt,args.statement)
        return getattr(service,args.action)(operation,args.work,args.receipt,args.statement)
    if args.group=='worker':
        from .worker import WorkerService
        _,registration,_=workspace.connections.workspace(args.destination)
        target=LocalWorkspace(store,Path(registration.root.path),args.destination,git=workspace.git,
            locator_reader=lambda:read_locator(registration.root.path,workspace.git))
        if args.action in ('recover', 'view') and workspace.workspace == args.destination:
            # Recovery can start in the original project after the editor exits.
            # Resolve the source from the reserved application in this authority.
            from .worker import application_key
            from .records import link
            ref = store.head(application_key(args.application))
            require(ref is not None, 'worker-application-not-found')
            if ref.kind == 'worker.effect':
                binding = service._object(link(service._object(ref), 'binding'))
            else:
                require(args.action == 'view' and ref.kind == 'worker.binding', 'worker-reservation-required')
                binding = service._object(ref)
            require(binding.payload['destination'] == workspace.workspace, 'worker-wrong-workspace')
            source_id = binding.payload['source']
            _, source_registration, _ = workspace.connections.workspace(source_id)
            source_root = Path(source_registration.root.path)
            source = LocalWorkspace(store, source_root, source_id, git=workspace.git,
                                    locator_reader=lambda:read_locator(source_root,workspace.git))
            service = WorkService(store, source)
        worker=WorkerService(service,target,authority=effect_authority(args,authority))
        if args.action=='grant':return worker.grant(operation=operation,work=args.work,owner=args.owner,delegate=args.delegate,statement=args.statement,revoke=args.revoke)
        if args.action=='prepare':return worker.prepare(operation=operation,application=args.application,work=args.work)
        if args.action in ('preview','view'):return getattr(worker,args.action)(args.application)
        if args.action in ('execute','recover'):
            return getattr(worker,args.action)(operation=operation,application=args.application,receipt=args.receipt,statement=args.statement,actor=args.actor,authority=args.authority_kind)
        return getattr(worker,args.action)(operation=operation,application=args.application)
    if args.group=='candidate':
        if args.action=='list':return planning.candidates(limit=args.limit,cursor=parse_cursor(args.cursor),display=display)
        from . import candidate_priority
        if args.action == 'priority-preview':
            return candidate_priority.preview(store, args.candidate, args.level)[0]
        if args.action == 'priority-set':
            return candidate_priority.apply(store, args.candidate, args.level, basis=args.basis,
                                            request=args.request, reason=args.reason,
                                            recorder=args.recorder, operation=operation)
        if args.action == 'priority-history':
            return candidate_priority.history(store, args.candidate, limit=args.limit, cursor=parse_cursor(args.cursor))
        if args.action == 'ranked':
            return candidate_priority.ranked(planning, limit=args.limit, cursor=parse_cursor(args.cursor), display=display)
        from .planning import candidate_key
        return planning.save_candidate(operation=operation,candidate=args.candidate,title=args.title,reason=args.reason,
            work=args.work,state='dismissed' if args.dismiss else 'open',expected=store.head(candidate_key(args.candidate)))
    if args.choice is None:
        if not display:return planning.followup(args.work)
        root=store.root().ref
        detail=planning.followup(args.work,display=True)
        require(store.root().ref==root,'followup-view-changed')
        return dict(followup_detail=detail)
    require(args.statement is not None,'followup-statement-required')
    from .planning import followup_key
    return planning.choose_followup(operation=operation,work=args.work,choice=args.choice,target=args.target,statement=args.statement,expected=store.head(followup_key(args.work)))


def parse_cursor(value):
    if value is None:return None
    try:return json.loads(value)
    except (ValueError,TypeError):raise RecordError('list-changed-or-invalid-cursor')


def command_readonly(args):
    if args.group=='work' and args.action=='handoff':return args.message is None
    if args.group=='work':return args.action in ('preview', 'report-draft', 'attention')
    if args.group == 'knowledge':
        return args.action != 'link'
    if args.group=='managed':return args.action in ('notice','view')
    if args.group == 'dependency':
        return args.action in ('show','history','preview')
    if args.group=='scoped-git':return args.action in ('view','recovery-preview','open-restored')
    if args.group=='project' and args.action in ('status','view'):
        return True
    return (args.group=='group' and args.action in ('view','content','workers-plan')) or (args.group=='git-integration' and args.action=='show') or args.group in ('operation','backup') or (args.group=='configuration' and args.action in ('show','preview')) or (args.group=='delivery' and args.action in ('view','preview','details')) or (args.group=='execution' and args.action in ('view','resolve-preview')) or (args.group=='composition' and args.action=='rebind-preview') or (args.group=='worker' and args.action in ('view','preview')) or (args.group=='ordinary' and args.action in ('view','review','plan-review','list','content','history','accepted','scope-preview','lifecycle-preview')) or (args.group=='candidate' and args.action in ('list','ranked','priority-preview','priority-history')) or (args.group=='followup' and args.choice is None)


def knowledge_sources(result):
    sources = [item for row in result['rows'] for item in row['sources']]
    sources.extend(result.get('related', []))
    for link in result.get("work_links",[]):
        if link["state"]=="verified" and link.get("source"):
            sources.append({"id":link["source"],"title":f'{link["accepted"]["revision"]}판 수락본 열기'})
    if result['match'] != 'accepted-work' and (source := result['work'].get('source')):
        sources.append(source)
    sources.extend(fact["source"] for fact in result.get("journey",{}).get("facts",[]))
    return sources


def human_knowledge(value):
    from .knowledge_ui import human_knowledge as render_knowledge

    return render_knowledge(value, knowledge_sources)


def include_ordinary_status(service, authority, value):
    from .work_interruption import view_status

    if authority is not None and (stopped := view_status(authority,service,value)):
        value['interruption'] = stopped


def work_error(args, value, *, error=None):
    if args.group == 'ordinary' and args.action in ('start','submit','accept'):
        from .work_interruption import error_status, ordinary_status

        stopped = None
        service = getattr(args,'ordinary_service',None)
        if service is not None and args.ordinary_authority is not None:
            try:
                stopped = error_status(args.ordinary_authority,service,args.work,args.action,
                                       value['error'],value.get('details'))
            except Exception:
                pass
        value['interruption'] = stopped or ordinary_status(args.work,action=args.action,code=value['error'])
        value['message'] = interruption_message(value['interruption'])
        return
    if args.group != 'scoped-git' or args.action not in ('start','submit','accept'):
        return
    from .scoped_git_interruption import unconfirmed

    stopped = None
    scoped = getattr(args,'scoped_service',None)
    if scoped is not None:
        try:
            stopped = scoped.failure_status(args.work,args.action,value['error'],error=error)
        except Exception:
            # Reporting cannot replace the command's original exit or error.
            pass
    value['interruption'] = stopped or unconfirmed(args.work,args.action,value['error'])
    value.update(work=args.work,action=args.action)
    value['message'] = interruption_message(value['interruption'])
    if 'blocking_work' in value:
        value['message'] += '\n먼저 반영 상태를 확인할 Work · '+value['blocking_work']

def _emit_open_saved(args, value=None):
    from .ui_language import ui_text

    # Neither provider details nor private document metadata belong in chat.
    status = value.get('status') if type(value) is dict else None
    if type(status) is not str or status not in ('opened','closed'):
        status = 'unavailable'
    if args.json:
        print(json.dumps({'status':status}))
    elif status == 'opened':
        print(ui_text('이 기기에서 원복본을 열었습니다.', 'Opened the saved copy on this device.'))
    elif status == 'closed':
        print(ui_text('원복본을 열지 않고 창을 닫았습니다.', 'Closed without opening the saved copy.'))
    else:
        print(ui_text('저장한 원복본을 열 수 없습니다.', 'The saved copy could not be opened.'))
    return 2 if status == 'unavailable' else 0


def _emit_work_report(args, entry, view=None):
    from .work_support import render, report

    home = getattr(entry, 'home', None)
    slot = getattr(getattr(entry, 'lease', None), 'verified', None)
    value = report(view, mode=args.work_kind, channel=args.channel, language=args.language or ui_language(),
                   os_name=getattr(home, 'os_name', None), architecture=getattr(home, 'architecture', None),
                   release=getattr(slot, 'release', None), sequence=getattr(slot, 'sequence', None))
    print(json.dumps(value, ensure_ascii=False, sort_keys=True) if args.json else render(value))
    return 2 if view is None else 0


def _notify_after(entry, store, workspace, args, value):
    if entry is None or args.group not in ('ordinary', 'scoped-git', 'managed', 'group'):
        return
    try:
        from .auto_notice import after
        after(entry, store, workspace, args, value)
    except Exception:
        pass


@command_map_reads()
def main(argv=None,*,entry=None):
    command_parser = parser(managed=entry is not None)
    args, extras = command_parser.parse_known_args(argv)
    ascii_guide = args.group == 'guide' and args.topics == [LOCAL_REMOVAL_GUIDE]
    open_saved = (args.group, getattr(args, 'action', None)) == ('scoped-git', 'open-restored')
    if open_saved and (extras or args.operation is not None or args.finish_plain_work):
        return _emit_open_saved(args)
    if entry is not None and args.group == 'pseudonym':
        from .pseudonym_chat import run
        from .ui_language import ui_scope, ui_text as tr

        try:
            with ui_scope(entry.home):
                try:
                    require(not extras and args.operation is None and not args.finish_plain_work, 'invalid-copy-options')
                    value = run(entry, Path(args.root or Path.cwd()), getattr(args, 'copy_id', None),
                                recent=args.action == 'recent')
                except (OSError, ValueError, RuntimeError, LookupError, TypeError, RecursionError) as error:
                    # Never echo a selected path, a pasted result or the caller's invalid arguments.
                    code = getattr(error, 'code', '')
                    if code == 'scoped-git-pseudonym-source-changed':
                        message = tr('원본이 바뀌었습니다. 새 사본을 검토하세요.',
                                     'The original has changed. Review a new copy.')
                    elif code == 'copy-document-too-large':
                        message = tr('본문을 확인하세요. 비어 있거나 처리 한도를 넘었습니다.',
                                     'Check for missing text or an oversized document.')
                    elif code == 'copy-reading-changed':
                        message = tr('가렸던 위치를 다시 확인할 수 없습니다. 새 사본을 검토하세요.',
                                     'The masked locations could not be checked again. Review a new copy.')
                    elif code.startswith('copy-clipboard-'):
                        message = tr('클립보드에서 같은 내용을 확인할 수 없습니다. 붙여 넣기 전에 확인하세요.',
                                     'The clipboard could not be verified. Check before pasting.')
                    elif code == 'copy-window-unavailable':
                        message = tr('검토 창을 열 수 없습니다. 이 기기의 일반 터미널에서 다시 시도하세요.',
                                     'The review window is unavailable. Try a local terminal.')
                    else:
                        message = tr('사본을 확인할 수 없습니다. 연결한 프로젝트와 프로젝트 밖의 원본을 확인하세요.',
                                     'Cannot verify the copy. Check the connection and the original outside the project.')
                    value = {'status':'unavailable', 'message':message}
                message = value.get('message') or tr('가명 사본 창을 닫았습니다.', 'Closed the copy window.')
                if 'copy_id' in value:
                    message += tr(' 다시 열기', ' Reopen') + ' · pseudonym reopen ' + value['copy_id']
                print(json.dumps(value, ensure_ascii=False) if args.json else message)
                return 2 if value['status']=='unavailable' else 0
        finally:
            getattr(entry, '_close_inventory', lambda: None)()
    if extras and args.group != 'guide':
        command_parser.error('unrecognized arguments: ' + ' '.join(extras))
    store = workspace = None
    notice_scope = None
    close_inventory = getattr(entry, '_close_inventory', lambda: None)
    report_work = (args.group, getattr(args, 'action', None)) == ('work', 'report-draft')
    auto_plan = args.operation is None and args.group == 'ordinary' and args.action == 'plan'
    explicit_operation = args.operation is not None
    if not auto_plan:
        args.operation=args.operation or 'op-'+uuid.uuid4().hex
    try:
        # The first connected workspace open consumes the startup proof.
        # Release it before handing control to a different entry flow.
        if entry is not None and args.group == 'project' and args.action in ('status-mcp', 'status-setup'):
            close_inventory()
            if entry.home.os_name != 'macos' or explicit_operation or getattr(args, 'finish_plain_work', False):
                return 2
            from . import status_chat
            if args.action == 'status-mcp':
                if list(argv or []) != ['project', 'status-mcp', args.binding]:
                    return 2
                return status_chat.serve(entry, args.binding)
            return status_chat.register(entry, Path(args.root) if args.root else Path.cwd(), args)
        if getattr(args, 'finish_plain_work', False):
            close_inventory()
            from .external_init import finish
            value = finish(entry, args)
            print(json.dumps(value, ensure_ascii=False, sort_keys=True) if args.json else human(value))
            return 0
        if entry is not None and (args.group, getattr(args, 'action', None)) == ('project', 'recorded'):
            from .project_status import recorded_work, show_recorded
            try:
                require(not explicit_operation, 'recorded-work-unavailable')
                value = recorded_work(entry, Path(args.root), args.work)
                rendered = json.dumps(value, ensure_ascii=False, sort_keys=True) if args.json else show_recorded(value)
            except Exception:
                # Never expose which identity, Work or protection check failed.
                from .ui_language import ui_text as recorded_text
                message = recorded_text('이 위치에서 저장된 판을 확인할 수 없습니다. 프로젝트와 Work ID를 확인하세요.',
                                  'Cannot verify a saved revision here. Check the project and Work ID.')
                print(json.dumps(dict(error='recorded-work-unavailable', message=message),
                                 ensure_ascii=False) if args.json else message)
                return 2
            print(rendered)
            return 0
        if args.group=='guide':
            require(not extras and len(args.topics) <= 1, 'invalid-guide-topic')
            topic = args.topics[0] if args.topics else None
            value = entry.guide(topic)
            print(json.dumps(dict(guide=value), ensure_ascii=ascii_guide) if args.json else value)
            return 0
        if entry is not None and args.group=='execution' and args.action=='readiness':
            value=entry.document_execution_readiness()
            print(json.dumps(value,ensure_ascii=False,sort_keys=True) if args.json else human(value))
            return 0
        if args.group=='manage':
            close_inventory()
            from .manager_entry import main as manager
            return manager((['--help'] if args.manager_help else [])+(['--json'] if args.json or args.manager_json else [])+args.arguments,entry=entry)
        if entry is not None and args.group=='execution' and args.action in ('prepare','start'):
            entry.require_document_execution()
        if entry is not None and args.group=='delivery' and args.action=='prepare' and args.step=='execute':
            entry.require_document_execution()
        if entry is not None and sys.platform=='darwin' and args.group=='scoped-git' and args.action=='plan':
            from .managed_mac_scoped import native_port_factory
            from .managed_scoped_git import profile_key, qualified_profile

            extra={'pseudonym':True} if args.pseudonym or args.pseudonym_grant else {}
            profile, _ = qualified_profile(profile_key(args.agent_kind), **extra)
            native_port_factory(args.agent_kind, profile)
        available_features=None
        if entry is not None and args.group == 'knowledge' and args.action == 'mcp':
            close_inventory()
            if args.root is not None:
                print('The local chat tool requires the host project directory.', file=sys.stderr)
                return 2
            from .knowledge_chat import main as chat
            return chat(entry, args.binding)
        if entry is not None and args.root is None:args.root=str(Path.cwd())
        if entry is not None and args.group == 'knowledge' and args.action == 'chat-config':
            from .knowledge_chat import configure
            config = configure(entry, Path(args.root), args.client)
            print(json.dumps({'config': config}) if args.json else config, end='\n' if args.json else '')
            return 0
        if entry is not None and args.group == 'knowledge' and args.action == 'chat-setup':
            from .ui_language import ui_scope
            from .knowledge_chat import ChatSetupBlocked, setup, setup_guidance

            try:
                value = setup(entry,Path(args.root),args.client,receipt=args.receipt)
            except ChatSetupBlocked as error:
                value = error.report
            with ui_scope(entry.home):
                value,listing = setup_guidance(value,entry.home.os_name)
            print(json.dumps(value,ensure_ascii=False) if args.json else listing)
            return 2 if value["state"] in ("blocked","unconfirmed") else 0
        if entry is not None and args.group == 'knowledge' and args.action == 'scope':
            from .knowledge_scope import ScopeManager
            value = ScopeManager.file_scope(entry, Path(args.root), args.file)
            print(json.dumps(value,ensure_ascii=False) if args.json else human_knowledge(value))
            return 0
        if entry is not None and args.group == 'knowledge' and args.action == 'select':
            from .knowledge_select import select
            value = select(entry,Path(args.root),args.folder,args.file,receipt=args.receipt,
                           agent=args.agent,agent_work=args.agent_work,agent_clear=args.agent_clear,
                           external_folders=args.external_folder,folder_choices=args.folder_format,preview_from=args.preview_from)
            print(json.dumps(value, ensure_ascii=False) if args.json else human_knowledge(value))
            return 0
        if entry is not None and args.group == 'knowledge' and args.action == 'open':
            from .knowledge import managed_lookup
            from .knowledge_portal import serve
            from .knowledge_scope import ScopeManager
            from .ui_language import ui_text
            root = Path(args.root)
            _, workspace, binding = managed_lookup(entry, root, _portal_open=True)
            def snapshot():
                return managed_lookup(entry, root, expected=binding)[0].snapshot()
            def notify(origin):
                value = {'kind': 'knowledge-portal-open', 'origin': origin, 'project': binding[0]}
                print(json.dumps(value, ensure_ascii=True) if args.json else
                      ui_text('프로젝트 지식 포털을 기본 브라우저에서 열었습니다. 종료는 브라우저에서 할 수 있습니다.',
                              'The project knowledge portal opened in your default browser. You can close it there.'),
                      flush=True)
            reason = serve(snapshot,workspace.name,notify=notify,scope_manager=ScopeManager(entry,root,binding),ui_home=entry.home)
            value = {'kind': 'knowledge-portal-closed', 'reason': reason}
            print(json.dumps(value, ensure_ascii=False) if args.json else human_knowledge(value))
            return 0
        if args.group == 'parallel':
            from .platforms.windows_architecture import require_group_architecture
            from .platforms.windows_owner_console import OwnerConsole
            architecture = require_group_architecture(error='group-worker-platform-unavailable')
            require(entry is not None and not args.json, 'parallel-interactive-console-required')
            if architecture == 'arm64':
                from .group_windows_runner import ManagedFileCheck

                require(ManagedFileCheck(entry).available(), 'group-windows-arm64-unavailable')
            console = OwnerConsole()
        if open_saved:
            # Each verification owns a fresh read-only workspace. A local
            # window must not pin the outer store or lease between decisions.
            return _emit_open_saved(args,dispatch(args,None,None,entry=entry))
        readonly=command_readonly(args)
        if entry is None:
            authority=Authority(Path(args.authority),project=args.project)
            store=authority.store(readonly=readonly)
            git=Git(Path(args.git)) if args.git else None
            workspace=LocalWorkspace(store,Path(args.root),args.workspace,git=git)
        else:
            if (args.group == 'delivery' and args.action == 'notify'
                    and getattr(entry, '_inventory', None) is not None):
                from .notice_manager import NoticeScope
                notice_scope = NoticeScope()
                authority, store, workspace = entry.workspace(
                    Path(args.root), readonly=False, _notice_scope=notice_scope)
            elif args.group == 'knowledge' and args.action == 'link':
                # Linking writes the local profile, not the Work authority.
                authority,store,workspace=entry.workspace(Path(args.root), readonly=True, allow_registration=False,
                                                          observe_git=True)
            elif ((args.group in ('scoped-git', 'ordinary') and args.action == 'plan') or
                  (args.group == 'work' and args.action == 'preview')):
                authority,store,workspace=entry.workspace(Path(args.root),readonly=readonly,
                                                          allow_registration=False,revalidate_git=True)
            else:
                options = {}
                if (args.group in ('scoped-git', 'work') or
                    (args.group == 'worker' and args.action == 'recover') or
                    (args.group == 'managed' and not readonly)):
                    options['allow_registration'] = False
                if (args.group == 'knowledge' or
                    (args.group in ('project', 'work') and readonly) or
                    (args.group == 'delivery' and (readonly or args.action == 'notify')) or
                    (args.group == 'ordinary' and
                     (readonly or args.action in ('approve', 'start', 'submit', 'accept', 'revise'))) or
                    (args.group in ('scoped-git', 'managed') and args.action in ('view', 'submit', 'accept', 'notice')) or
                    (args.group == 'group' and args.action in ('view', 'content'))):
                    options['observe_git'] = True
                authority,store,workspace=entry.workspace(Path(args.root),readonly=readonly,**options)
        if args.group == 'knowledge':
            from .knowledge import Lookup, register
            binding = store.project, store.instance
            if args.action == 'link':
                value = register(entry.home.root, *binding, args.catalog.absolute(), entry.home.files)
            else:
                lookup = Lookup(project=binding[0], instance=binding[1], authority=authority, workspace=workspace,
                                home=entry.home.root if entry else None,
                                source_catalog=None if entry else args.catalog.absolute())
                if args.action == 'open':
                    from .knowledge_portal import serve
                    from .ui_language import ui_text
                    store.close()
                    store = None

                    def opened(origin):
                        value = {'kind': 'knowledge-portal-open', 'origin': origin, 'project': binding[0]}
                        print(json.dumps(value, ensure_ascii=True) if args.json else
                              ui_text('프로젝트 지식 포털을 기본 브라우저에서 열었습니다. 종료는 브라우저에서 할 수 있습니다.',
                              'The project knowledge portal opened in your default browser. You can close it there.'),
                              flush=True)

                    reason = serve(lookup.snapshot, workspace.root.name, notify=opened)
                    value = {'kind': 'knowledge-portal-closed', 'reason': reason}
                else:
                    from contextlib import nullcontext
                    from .knowledge import knowledge_read
                    # Keep agent projection and its independent access checks separate.
                    agent = getattr(args, "agent", False)
                    with nullcontext() if agent else knowledge_read(authority, store):
                        from .knowledge_folders import FolderIndex
                        folder_index = FolderIndex()
                        scope, scan_from = args.scope, args.scan_from
                        require(not agent or (not scope and not scan_from),"knowledge-agent-query-required")
                        snapshot = lookup.snapshot(agent=agent,scope=scope,search_window=bool(args.query) and not agent,
                                                   scan_from=scan_from,folder_index=folder_index,
                                                   source=getattr(args,"source",None) if args.action=="source" and args.query is None else None)
                        def local_search():
                            nonlocal snapshot
                            value = snapshot.lookup(args.query, accepted_cursor=args.accepted_after, page=args.page)
                            work_position = value.get("work_scan_next") if not scope else None
                            work_incomplete = {reason for reason in value.get("incomplete",())
                                               if reason.startswith(("work-","accepted-"))}
                            current_scope = scope
                            while args.page == 1 and not scan_from and not value["results"]:
                                next_position = value.get("work_scan_next") if current_scope == "work" else value.get("scan_next")
                                if not next_position and work_position:
                                    current_scope,next_position,work_position = "work",work_position,None
                                if not next_position:
                                    break
                                snapshot = lookup.snapshot(scope=current_scope,search_window=True,
                                                           scan_from=next_position,folder_index=folder_index)
                                value = snapshot.lookup(args.query, accepted_cursor=args.accepted_after)
                            if work_position:
                                value["work_scan_next"] = work_position
                                if work_incomplete:
                                    value["incomplete"] = sorted(work_incomplete | set(value.get("incomplete",())))
                            return value
                        if args.action == 'search':
                            if agent:
                                from .knowledge import agent_projection
                                require(bool(args.query.strip()) and args.accepted_after is None and args.page==1,
                                        'knowledge-agent-query-required')
                                value = agent_projection(snapshot,args.query)
                            else:
                                value = local_search()
                        elif args.query is not None:
                            require(args.source is None, 'knowledge-source-ambiguous')
                            result = local_search()
                            require(1 <= args.result <= len(result['results']), 'knowledge-source-not-found')
                            hit = result['results'][args.result - 1]
                            options = knowledge_sources(hit)
                            require(1 <= args.item <= len(options), 'knowledge-source-not-found')
                            value = snapshot.open(options[args.item - 1]['id'])
                        else:
                            value = snapshot.open(args.source)
            print(json.dumps(value, ensure_ascii=False) if args.json else human_knowledge(value))
            return 0
        if report_work:
            # View the Work once using the same read paths as the local CLI.
            group = 'ordinary' if args.work_kind == 'ordinary' else 'scoped-git'
            query = argparse.Namespace(group=group, action='view', work=args.work,
                                       revision=None, operation=args.operation)
            with entry.lease.hold():
                view = dispatch(query, store, workspace, authority, entry=entry)
            return _emit_work_report(args, entry, view)
        if auto_plan:
            from .plan_preparation import digest, plan_payload
            scope = sorted(args.path)
            base = 'plan-' + digest([store.project,store.instance,store.generation,workspace.workspace,
                args.work,args.title,args.goal,scope,args.check,args.exclude,args.replace_receipt])
            payload = plan_payload(args.work,workspace.workspace,args.title,args.goal,scope,args.check,args.exclude)
            args.operation = store.automatic_plan_operation(base, digest([payload,args.replace_receipt]))
        if entry is not None and args.group=='configuration':
            from .configuration import enabled
            current=enabled(store)
            # Reading or removing retained choices must not depend on a healthy
            # optional runtime. New choices still require verified availability.
            available_features=current
            if args.action!='show' and set(args.enable)-current:
                available_features=current|entry.optional_features()
        if args.group == 'parallel':
            from .group import GroupService
            from .group_owner_console import inspect_or_run, select_group
            from .group_windows_runner import ManagedFileCheck
            name = select_group(store, workspace.workspace, console)
            if name is None:
                return 0
            runner = ManagedFileCheck(entry)
            require(runner.available(), 'group-check-environment-unavailable')
            grouped = GroupService(store, workspace, authority=authority.root, lifecycle_authority=authority,
                                   windows_runner=runner)
            grouped.notice_entry = entry
            value = inspect_or_run(entry, grouped, name, console)
        elif entry is not None and args.group == 'work' and args.action == 'attention':
            from .auto_notice import after
            status = after(entry, store, workspace, args, {})
            messages = {'queued': ('기기 알림 전송을 요청했습니다.', 'Requested delivery of a device notification.'),
                        'emitted': ('알림을 보냈습니다.', 'Notification sent.'),
                        'skipped': ('알림 설정 또는 작업 상태에 따라 보내지 않았습니다.',
                                    'Skipped because of the notification setting or Work state.'),
                        'already-attempted': ('이미 발송을 시도한 알림입니다.', 'Notification already attempted.')}
            print(json.dumps(dict(notification=status)) if args.json else
                  ui_text(*messages.get(status, ('알림 전송을 확인하지 못했습니다. 작업 기록을 확인하세요.',
                                                'Delivery is unconfirmed. Check the Work record.'))))
            return 0
        elif entry is not None and args.group=='execution' and args.action in ('resolve-preview','resolve'):
            value=entry.document_resolution(args,store,workspace,authority)
        elif entry is not None and args.group=='delivery' and args.action=='finish-execution':
            value=entry.finish_document_delivery(args,store,workspace,authority)
        elif args.group=='delivery' and args.action=='notify':
            from .notice_manager import send
            if notice_scope is not None and notice_scope.active:
                value = send(entry, store.project, args.delivery, scope=notice_scope, store=store)
            else:
                project=store.project;store.close();store=None
                value=send(entry,project,args.delivery)
        elif entry is not None and args.group=='execution' and args.action in ('prepare','start'):
            value=entry.document_execution(args,store,workspace,authority)
        elif entry is not None and args.group=='delivery' and args.action=='run':
            from .delivery.service import DeliveryService
            request=DeliveryService(WorkService(store,workspace)).read(args.delivery)[1]
            if request.payload['action']=='execute':value=entry.run_document_delivery(args,store,workspace,authority)
            else:value=dispatch(args,store,workspace,authority,available_features=available_features)
        elif entry is not None and args.group in ('scoped-git','work') and (
                args.group,args.action) != ('scoped-git','start'):
            with entry.lease.hold():
                value=dispatch(args,store,workspace,authority,display=not args.json,entry=entry)
        else:value=dispatch(args,store,workspace,authority,available_features=available_features,display=not args.json,entry=entry)
        if (isinstance(value,dict) and value.get('status')=='limit'
                and value.get('kind') in ('pseudonym-request','pseudonym-local-review')):
            value['message'] = human(value)
        if entry is not None and args.group=='scoped-git' and args.action=='restore-review':
            from .presentation import pseudonym_restore_message

            message = pseudonym_restore_message(value)
            if not args.json:
                print(message)
                return 0
            if value.get('reason'):
                value['message'] = message
        if isinstance(value, dict) and value.get('kind') == 'accepted-work-history' and not args.json:
            from .presentation import _printable
            from .project_status import previous_acceptance_label

            revision = value['last_accepted']['revision']
            print(_printable(value['title']) + ' · ' + previous_acceptance_label(revision, value['current_state']))
            if 'content' in value:
                print(human(value['content']))
            else:
                print(f"  ordinary accepted {value['work']} --revision {revision} --path PATH")
            return 0
        print(json.dumps(value,ensure_ascii=False,sort_keys=True) if args.json else human(value))
        _notify_after(entry, store, workspace, args, value)
        return 0
    except (RecordError,OSError,ValueError,TypeError) as exc:
        if open_saved:
            return _emit_open_saved(args)
        if report_work:
            return _emit_work_report(args, entry)
        code=exc.code if isinstance(exc,RecordError) else ('invalid-command-input' if isinstance(exc,(ValueError,TypeError)) else 'access-denied' if isinstance(exc,PermissionError) else 'workspace-access-unavailable')
        if entry is not None and args.group=='execution' and args.action=='readiness' and isinstance(exc,OSError) and not isinstance(exc,PermissionError):code='document-assets-inspection-failed'
        outcome_sensitive = (
            (args.group == 'execution' and args.action in ('start', 'resolve'))
            or (args.group == 'delivery' and args.action in ('run', 'finish-execution'))
        )
        if outcome_sensitive and not isinstance(exc, (RecordError, PermissionError)):
            code = args.group+'-outcome-unknown'
        from .presentation import credential_finding_detail, display_path
        from .storage.windows import WINDOWS_SYNC_PLACEHOLDER

        file_locked = isinstance(exc, OSError) and getattr(exc, 'winerror', None) in (32, 33)
        # Buffered Windows reads can lose the native lock code. Never infer
        # a lock from EACCES alone or recommend retrying a possible write.
        import errno
        from .ui_language import ui_text
        ambiguous_access = (sys.platform == 'win32' and isinstance(exc, PermissionError)
                            and exc.errno == errno.EACCES and getattr(exc, 'winerror', None) is None)
        recover_outcome = outcome_sensitive and (file_locked or ambiguous_access or code == WINDOWS_SYNC_PLACEHOLDER)
        if ambiguous_access:
            guidance = ui_text(
                '파일이나 폴더에 접근할 수 없습니다. 다른 앱에서 파일을 열어 두었다면 편집 내용을 저장하고 닫아 주세요. 필요한 접근 권한도 확인해 주세요.',
                'Colvia could not access the file or folder. If it is open in another app, save your edits and close it. Also check your access permissions.',
            )
        else:
            guidance = failure('file-in-use' if file_locked else code)
        if recover_outcome:
            guidance = ui_text(
                '처리 결과를 확인하지 못했습니다. 같은 명령을 반복하기 전에 현재 상태를 확인해 주세요.',
                'The outcome is unconfirmed. Check the current status before repeating the command.',
            ) + ' ' + guidance
        if entry is not None and args.group == 'scoped-git' and args.action in ('request-copy', 'plan'):
            from .scoped_git_records import PseudonymTargetRefused

            if isinstance(exc, PseudonymTargetRefused):
                from .presentation import pseudonym_target_message

                guidance = pseudonym_target_message()
        if entry is not None and args.group == 'scoped-git' and args.action == 'request-copy':
            from .pseudonym_intake import PseudonymSourcePathRefused

            if isinstance(exc, PseudonymSourcePathRefused):
                from .presentation import pseudonym_source_path_message
                from .pseudonym_owner_selection import explain_source_path_refusal
                from .ui_language import ui_scope

                # The source review lock and dispatch lease have exited.
                with ui_scope(entry.home):
                    guidance = pseudonym_source_path_message(code)
                    try:
                        explain_source_path_refusal(guidance)
                    except (OSError, ValueError):
                        pass  # Keep the original error and its CLI guidance.
        if code == "knowledge-protection-unavailable":
            from .knowledge_protection import protection_message
            from .ui_language import ui_scope, ui_text
            if entry is None:
                guidance = protection_message(ui_text)
            else:
                with ui_scope(entry.home):
                    guidance = protection_message(ui_text)
        value=dict(error=code,message=guidance)
        from .scope_addition import PathRefusal
        if isinstance(exc, PathRefusal):
            value['path'] = exc.path
            value['message'] += ' · ' + display_path(exc.path)
        from .scoped_git_attributes import AttributeRefusal
        if isinstance(exc, AttributeRefusal):
            value['path'] = exc.path
            value['attribute'] = exc.attribute
            detail = exc.attribute
            if exc.expected_eol is not None:
                value['expected_eol'] = exc.expected_eol
                detail += '=' + exc.expected_eol
            value['message'] += ' · ' + display_path(exc.path) + ' · ' + detail
        from .credentials import GitContentRefusal
        if isinstance(exc, GitContentRefusal):
            value['finding'] = exc.finding
            value['message'] += f" ({credential_finding_detail(exc.finding)})"
        for name in ('directory','workspace','preparation_state'):
            if getattr(exc,name,None) is not None:value[name]=getattr(exc,name)
        if value.get('directory') is not None:
            value['message']+=' 확인할 폴더: '+display_path(value['directory'])
        if value.get('workspace') is not None:
            value['message']+=' 실행한 폴더: '+display_path(value['workspace'])
        if value.get('preparation_state')=='published':
            value['message']+=' 이 요청의 저장은 확인됐습니다. 같은 요청을 반복하지 말고 현재 작업 상태를 확인해 주세요.'
        if value.get('preparation_state')=='unconfirmed':
            value['message']+=' 준비 기록의 종료 상태는 확인되지 않았습니다. 기록을 보존하고 진단해 주세요.'
        from .storage.sqlite import StorageError
        if isinstance(exc,StorageError):value['storage_diagnostic']=dict(exc.diagnostic)
        from .rework import SubmissionBlocked
        if isinstance(exc,SubmissionBlocked):value["details"]=exc.details
        if args.group=='ordinary' and args.action=='plan':
            if args.operation is not None:
                value['operation']=args.operation
            if code=='plan-auto-attempt-limit':
                value['message']='이 계획의 자동 시도 16회가 모두 종료됐습니다. 원인을 확인하고 새 --operation 값으로 요청하세요.'
            elif code in ('plan-preparation-closed','plan-baseline-changed') or getattr(exc,'preparation_state',None)=='abandoned':
                if auto_plan:
                    value['message']+=' 원인을 확인한 뒤 같은 계획 명령으로 다시 시도하세요.'
                else:
                    value['message']+=' 현재 파일과 요청을 확인한 뒤 새 --operation 값으로 계획을 다시 요청하세요.'
            elif code=='plan-request-busy':
                value['message']+=' 같은 계획 요청의 기존 실행이 종료된 뒤 다시 확인하세요.'
        if args.group=='scoped-git' and args.action in ('start','submit') and code=='external-effect-pending':
            from .scoped_git import blocking_scoped_work
            value.update(work=args.work,action=args.action)
            attempted = '시작' if args.action=='start' else '제출'
            value['message'] = f"작업 {args.work}의 {attempted}을 멈췄습니다. " + value['message']
            try:
                blocker = blocking_scoped_work(store,exc)
            except (RecordError,OSError):
                blocker = None
            if blocker is not None:
                value['blocking_work'] = blocker
                value['message'] += f" 먼저 반영을 확인할 작업은 {blocker}입니다."
        if args.group=='group':
            value['work_group']=args.group_name
            value['recovery_command']='group --destination '+args.destination+' view '+args.group_name
            value['message']='묶음 현황을 확인하세요. 반영이 예약돼 있다면 원래 요청·제출본·수락 내용 그대로 재개합니다. 파일을 덮어써서 맞추지 마세요.'
            if args.action in ('workers-run','workers-resume'):
                from shlex import join
                from .ui_language import ui_text

                value['recovery_command'] = join(['group','--destination',args.destination,'workers-resume',
                                                  args.group_name,'--journal-root',args.journal_root])
                value['message'] = failure(code) + ' ' + ui_text(
                    '원래 작업이 끝났는지 확인한 뒤 같은 기록 경로에서 확인된 결과를 회수하세요.',
                    'Confirm that the original worker command ended, then recover recorded results from the same journal.')
            elif code=='group-unreserved-staging-exists':
                value['message']='이 요청은 반영이 예약되지 않았고 준비 폴더만 남았습니다. 기존 준비 폴더를 보존하고 새 반영·요청 ID로 다시 준비하세요. 예약된 요청이 있으면 원래 요청으로 재개합니다.'
        if args.group=='worker' and getattr(args,'application',None):
            value['application']=args.application
            if store is not None:
                try:
                    from .worker import application_key
                    from .codec import decode_envelope
                    selected=store.head(application_key(args.application))
                    value['pending']=selected is not None and selected.kind=='worker.effect' and decode_envelope(selected,store.load(selected)).payload['state']=='pending'
                except (RecordError,OSError):value['pending']=None
                if value['pending']:value['message']='이 적용 요청이 아직 끝나지 않았습니다. '+value['message']
            value['recovery_command']='worker --destination '+args.destination+' view '+args.application
            value['recovery_context']=('Use the same connected project folder and managed launcher.' if entry is not None else 'Use the same authority, project, source workspace, source root and Git options.')
            value['message']+=' 재실행 전에 적용 현황을 확인하세요: '+value['recovery_command']
        elif args.group=='execution' and getattr(args,'run',None):
            value['recovery_command']='execution view '+args.run
            if recover_outcome:
                value['message'] += ' ' + value['recovery_command']
            else:
                value['message']+=' 같은 실행을 반복하지 말고 상태를 확인하세요: '+value['recovery_command']
        elif args.group=='delivery' and args.action in ('run','finish-execution'):
            value['recovery_command']='delivery view '+args.delivery
            if recover_outcome:
                value['message'] += ' ' + value['recovery_command']
            else:
                value['message']+=' 전달 상태를 확인하세요: '+value['recovery_command']+'; 아직 진행 중인 전달의 시작 전 종료 또는 닫힌 실행은 delivery finish-execution '+args.delivery+'로 정리할 수 있습니다.'
        elif 'unknown' in code and args.operation is not None:
            value['operation']=args.operation;value['message']+=' 확인할 실행: '+args.operation
        if getattr(exc, 'retained_check_copies', None):
            value['retained_check_copies'] = exc.retained_check_copies
        work_error(args,value,error=exc)
        if code == 'access-denied' and not value['message'].startswith(guidance):
            value['message'] = guidance + '\n' + value['message']
        print(json.dumps(value, ensure_ascii=ascii_guide) if args.json else human(value))
        _notify_after(entry, store, workspace, args, value)
        return 2
    except Exception as exc:
        if open_saved:
            return _emit_open_saved(args)
        if report_work:
            return _emit_work_report(args, entry)
        # An unexpected failure may occur after publication. Never report rollback
        # or repeat the writer automatically, and do not dump internals by default.
        if entry is not None and args.group=='execution' and args.action=='readiness':
            value=dict(error='document-assets-inspection-failed',message=failure('document-assets-inspection-failed'))
        elif args.group=='worker' and getattr(args,'application',None):
            value=dict(error='command-outcome-unknown',application=args.application,recovery_command='worker --destination '+args.destination+' view '+args.application,
                message='적용 결과를 확정하지 못했습니다. 같은 요청을 반복하지 말고 적용 현황을 확인하세요: worker --destination '+args.destination+' view '+args.application)
        elif auto_plan and args.operation is None:
            value=dict(error='command-outcome-unknown',message='요청 식별을 완료하지 못했습니다. 같은 계획 명령으로 기록을 확인하세요.')
        else:
            value=dict(error='command-outcome-unknown',operation=args.operation,
                       message='요청이 어디까지 처리됐는지 확인하지 못했습니다. 다시 실행하기 전에 현재 상태와 실행 기록을 확인해 주세요.')
            if args.operation is not None:
                value['message']+=' 확인할 실행 · '+args.operation
        if getattr(exc, 'retained_check_copies', None):
            value['retained_check_copies'] = exc.retained_check_copies
        work_error(args,value,error=exc)
        print(json.dumps(value, ensure_ascii=ascii_guide) if args.json else human(value))
        _notify_after(entry, store, workspace, args, value)
        return 2
    finally:
        try:
            close_inventory()
            if notice_scope is not None:
                notice_scope.close()
        finally:
            if store is not None:store.close()
