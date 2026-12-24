"""Two independent local decisions for two registered native Codex Works."""
from pathlib import Path
import json
from uuid import uuid4

from .codec import require
from .group_records import digest
from .group_view import content
from .group_worker_dispatch import Dispatch, dispatch_plan
from .project_status import project_status
from .ui_language import ui_text


def rendered(value):
    raw = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    return ''.join(c if c.isprintable() or c == '\n' else ascii(c)[1:-1] for c in raw)


def confirmed(console, action, record):
    if action in ('APPLY','RESUME','CHECK','START'):
        console.show(ui_text('검사는 별도 사본에서 진행합니다. Git이 무시하는 파일과 링크 대상은 제외됩니다.',
                             'Checks run on a separate copy without Git-ignored files or link targets.'))
    code = action + '-' + digest(record)[:8]
    if action == 'START' and 'members' in record:
        console.show('Approve two Work scopes and start two Codex sessions')
        console.show('Group  ' + rendered(record['group']) + '\nDestination  ' + rendered(record['target']))
        for member in record['members']:
            title = record['titles'][member['work']]
            console.show('Work  ' + rendered(member['work']) + '  ' + rendered(title))
            console.show('Goal  ' + rendered(member['goal']) + '\nFolder  ' + rendered(member['source_path']))
            console.show('Allowed files  ' + rendered(member['scope']))
            console.show('Plan  ' + rendered(member['plan']))
        console.show('Workers  ' + rendered(record['executables']) + '\n' + record['profile'])
        console.show('Account  ' + record['subscription'])
        console.show('Required integration checks  ' + rendered(record['required_checks']))
    elif action == 'APPLY' and 'members' in record:
        console.show('Review both submissions before applying them together')
        console.show('Group  ' + rendered(record['group']) + '\nDestination  ' + rendered(record['target']))
        for member in record['members']:
            console.show('Work  ' + rendered(member['work']) + '  revision ' + str(member['revision']))
            console.show('Submission  ' + rendered(member['submission']))
            for item in member['files']:
                console.show('File  ' + rendered(item['change']['path']))
                for side in ('before', 'after'):
                    console.show(side + '  ' + rendered(item['change'][side]))
                    body = item['content'][side]
                    if body is not None and 'text' in body:
                        console.show(rendered({key: value for key, value in body.items() if key != 'text'}))
                        for line in body['text'].split('\n'):
                            console.show('  | ' + rendered(line))
                    else:
                        console.show(rendered(body))
            console.show('Work checks  ' + rendered(member['reported_checks']))
        console.show('Check definitions  ' + rendered(record['definitions']))
        console.show('Required integration checks  ' + rendered(record['checks']))
    else:
        console.show(rendered(record))
    answer = console.ask(ui_text(
        f'확인 코드 {code} 입력 후 Enter를 누르세요. Enter만 누르면 결정을 보류합니다.',
        f'Type {code} to confirm. Enter alone leaves the decision open.'))
    if answer and answer != code:
        console.show(ui_text(
            '확인 코드가 일치하지 않습니다. 병렬 화면을 다시 열고 표시된 범위와 코드를 확인하세요.',
            'The confirmation code did not match. Reopen the parallel console and review the displayed scope and code.'))
    return answer == code


def select_group(store, workspace, console):
    cursor = None
    while True:
        page = project_status(store, workspace, cursor=cursor)
        groups = [row for row in page['items'] if row.get('kind') == 'work-group'
                  and row.get('destination') == workspace and row.get('member_count') == 2]
        for index, row in enumerate(groups, 1):
            console.show(str(index) + '. ' + rendered([row['work_group'], row['title'], row['state']]))
        if not groups and not page['next']:
            console.show(ui_text(
                '이 페이지에 선택할 작업 쌍이 없습니다. 이 프로젝트에 Work 두 개를 등록하고 묶음 계획을 준비하세요.',
                'No eligible pair on this page. Prepare two registered Works and a group plan in this project.'))
            return None
        prompt = ui_text('이 페이지의 번호를 선택하세요. 다음 페이지는 N, 닫으려면 Enter를 누르세요.',
                         'Choose a number on this page, N for the next page, or Enter to close.')
        while True:
            reply = console.ask(prompt)
            if not reply:
                return None
            if reply.upper() == 'N' and page['next']:
                cursor = page['next']
                break
            if reply.upper() == 'N':
                console.show(ui_text('마지막 페이지입니다.', 'This is the last page.'))
            elif (reply.isascii() and reply.isdigit() and len(reply) <= 2
                    and 1 <= int(reply) <= len(groups)):
                return groups[int(reply) - 1]['work_group']
            else:
                console.show(ui_text(
                    '이 페이지에 표시된 번호를 영문 키보드로 입력하세요. 닫으려면 Enter를 누르세요.',
                    'Enter a number shown on this page using an English keyboard. Press Enter to close.'))


def journal_location(home, project):
    from .platforms.windows_paths import local_appdata
    return Path(local_appdata()) / ('ColviaWorkerState-' + digest(dict(home=str(home), project=project))[:24])


def review_record(grouped, name, view):
    require(view['state'] == 'review' and not view['stale'] and view['checks']
            and all(check['status'] == 'passed' for check in view['checks']), 'group-tested-review-required')
    root = grouped.store.root().ref
    members = []
    for member in view['members']:
        inspected = []
        for item in member['files']:
            result = content(grouped, name, member['work'], item['path'])
            require(result['submission'] == member['submission']
                    and result['revision'] == member['revision'], 'group-submission-changed')
            inspected.append(dict(change=item, content=result))
        require(len(inspected) == member['submitted_file_count'], 'group-submission-changed')
        members.append(dict(work=member['work'], revision=member['revision'], submission=member['submission'],
                            scope=member['scope'], files=inspected, reported_checks=member['reported_checks']))
    require(grouped.store.root().ref == root and grouped._selected(name).ref.sha256 == view['head'],
            'group-view-changed')
    return dict(action='Accept both submissions and apply them to the destination', group=name,
                target=view['destination_path'], head=view['head'], receipt=view['receipt'], members=members,
                checks=view['checks'], definitions=view['required_checks'])


def report_copies(console, result):
    if isinstance(result,dict) and result.get('retained_check_copies'):
        from .group_check_cleanup import message
        console.show(message(result['retained_check_copies']))
    return result


def finish(grouped, name, view, console):
    record = review_record(grouped, name, view)
    if not confirmed(console, 'APPLY', record):
        return dict(state='review', accepted=0)
    # execute verifies the receipt and source state again under the application lock.
    key = digest(dict(group=name, review=view['receipt']))[:32]
    result = grouped.execute(operation='op-'+uuid4().hex, group=name, application='group-local-'+key,
                           request='local-'+key, receipt=view['receipt'],
                           statement='Accept both displayed revisions and apply them to the displayed destination.')

    report_copies(console, result)
    if result.get('rechecked'):
        console.show(ui_text('반영 전에 폴더가 바뀌어 다시 검사했습니다. 새 결과를 검토하세요.',
                             'The destination changed. Review the new check results before applying.'))
        console.show(rendered(result['checks']))
    return result


def prepare_plan(grouped, name, paths, journal):
    view = grouped.view(name)
    require(view['state'] == 'planned' and len(view['members']) == 2, 'group-workers-require-windows-plan')
    plan = dispatch_plan(grouped, name, 'codex', {m['work']:'codex' for m in view['members']}, paths, journal)
    require(view['head'] == plan['group_head'], 'group-view-changed')
    titles = {member['work']: member['title'] for member in view['members']}
    require(len(titles) == 2 and len(plan['members']) == 2
            and titles.keys() == {member['work'] for member in plan['members']}, 'group-worker-members-changed')
    record = dict(action='Approve both scopes, start both Codex workers, collect and check their submissions',
                  subscription='Current local Codex CLI login', profile='Windows MXC / colvia_worker; tool approvals disabled; web search and MCP disabled',
                  group=name, target=plan['target'], executables=paths, members=plan['members'],
                  titles=titles, required_checks=view['required_checks'],
                  dispatch_receipt=plan['dispatch_receipt'])
    return plan, record


def check_results(grouped, name, expected_checks, console, *, build):
    if build:
        grouped.candidate(operation='op-'+uuid4().hex, group=name)
    view = grouped.check(operation='op-'+uuid4().hex, group=name)
    report_copies(console, view)
    require(view['required_checks'] == expected_checks, 'group-view-changed')
    if getattr(grouped, 'notice_entry', None) is not None:
        from .auto_notice import group_result
        group_result(grouped.notice_entry, grouped.store, grouped.destination, view)
    if view['state'] != 'review':
        console.show(rendered(view['checks']))
        return dict(state=view['state'], accepted=0)
    return finish(grouped, name, view, console)


def inspect_or_run(entry, grouped, name, console):
    from .platforms.windows_group_workers import bind_worker_logins, check_instruction_inputs, open_workers
    observed_root = grouped.store.root().ref
    view = grouped.view(name)
    require(view['member_count'] == 2, 'group-worker-members-changed')
    state = view['state']
    if state == 'review':
        return finish(grouped, name, view, console)
    journal = journal_location(entry.home.root, grouped.store.project)
    dispatch = Dispatch(grouped, name, journal, files=entry.home.files)
    if state != 'planned' or dispatch.path.exists():
        # Merely opening a partial group must not collect, check, rerun or publish.
        console.show(rendered(dict(group=name, state=state, accepted=view['accepted'],
                                   members=[(m['work'],m['state']) for m in view['members']])))
        if state == 'pending' and view.get('paths') and not view.get('blocked'):
            record = dict(action='Resume the same request after verifying the files and any required checks',
                          group=name, target=view['destination_path'], head=view['head'], paths=view['paths'],
                          checks=view['required_checks'], request=view['request'], statement=view['statement'])
            if confirmed(console,'RESUME',record):
                require(grouped.store.root().ref == observed_root and grouped.view(name) == view, 'group-view-changed')
                return report_copies(console, grouped.execute(operation='op-'+uuid4().hex,group=name,
                    **{k:view[k] for k in ('application','request','receipt','statement','actor')}))
            return dict(state=state,accepted=0)
        resumable = (state == 'approved' and all(m['state'] == 'review' for m in view['members'])
                     or state == 'checks-required' and not view.get('blocked')
                     and (view.get('recheck_required') or not view['stale']))
        if resumable:
            record = dict(action='Prepare and check the two submitted revisions', group=name,
                          target=view['destination_path'], head=view['head'], checks=view['required_checks'],
                          members=[dict(work=m['work'], submission=m['submission']) for m in view['members']])
            if confirmed(console, 'CHECK', record):
                require(grouped.store.root().ref == observed_root and grouped.view(name) == view, 'group-view-changed')
                return check_results(grouped, name, view['required_checks'], console, build=state == 'approved')
        console.show('Existing group state retained. Inspect its recorded operation before explicit recovery.')
        return dict(state=state, accepted=view['accepted'])
    from .group_records import require_plan_host

    selected = grouped._selected(name)
    require(selected.ref.kind == 'group.plan' and selected.ref.sha256 == view['head'], 'group-view-changed')
    require_plan_host(selected)
    with open_workers(entry, {'codex'}) as workers:
        paths = workers.executables
        plan, proposal = prepare_plan(grouped, name, paths, journal)
        check_instruction_inputs(plan['members'])
        bind_worker_logins(plan, entry, proposal)
        if not confirmed(console, 'START', proposal):
            return dict(state='planned', accepted=0)
        try:
            entry.home.files.create_directory(journal)
        except FileExistsError:
            pass
        entry.home.files.private_directory(journal)

        def validate():
            current, displayed = prepare_plan(grouped, name, paths, journal)
            check_instruction_inputs(current['members'])
            bind_worker_logins(current, entry, displayed)
            require(current == plan and displayed == proposal, 'group-worker-dispatch-stale')

        result = dispatch.run(plan, receipt=plan['dispatch_receipt'],
                              statement='Approve both displayed Work scopes and launch their Codex workers.',
                              native=workers, first_dispatch_check=validate)
    if not result['ready_for_group_candidate']:
        from .presentation import human_group_workers

        console.show(human_group_workers(result))
        return dict(state='incomplete', submitted=result['submitted'], accepted=0)
    require(result['submitted'] == 2, 'group-worker-members-changed')
    return check_results(grouped, name, proposal['required_checks'], console, build=True)
