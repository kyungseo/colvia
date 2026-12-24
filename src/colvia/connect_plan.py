"""Save an optional connection preview in the verified management home."""
from hashlib import sha256
import re

from .codec import RecordError, canonical_bytes, decode_canonical, require


LIMIT = 8 * 1024 * 1024
_PREFIX = 'connect-plan-'


def saved_plan_directory(name):
    return re.fullmatch(_PREFIX + '[0-9a-f]{32}', name) is not None


def check_saved_plan(directory, raw):
    value = decode_canonical(raw)
    require(type(value) is dict and type(value.get('plan')) is dict, 'connect-plan-save-unconfirmed')
    receipt = sha256(canonical_bytes(value['plan'])).hexdigest()
    require(value.get('receipt') == receipt and directory == _PREFIX + receipt[:32],
            'connect-plan-save-unconfirmed')


def save_plan(home, preview):
    raw = canonical_bytes(preview)
    operations = home.root / 'operations'
    home.files.private_directory(operations)
    area = operations / (_PREFIX + preview['receipt'][:32])
    check_saved_plan(area.name, raw)
    from .platforms.owned_install_files import capture, remove_empty
    home.files.create_directory(area)
    expected = capture(home.files, area)
    path = area / 'plan.json'
    try:
        home.files.create(path, raw)
    except (OSError, RecordError):
        # Only our own, still-empty directory. Never erase a possible
        # published plan, an interrupted write, or another caller's files.
        try:
            remove_empty(home.files, area, expected)
        except (OSError, RecordError):
            pass
        raise
    require(home.files.read(path, LIMIT) == raw, 'connect-plan-save-unconfirmed')
    return path


def forget_preview(home, receipt, *, consumed=None):
    """Under management exclusion, delete only one exact disposable preview, never a journal."""
    from .platforms.owned_install_files import capture, remove_empty
    require(type(receipt) is str and re.fullmatch('[0-9a-f]{64}', receipt), 'connect-review-changed')
    files = home.files
    area = home.root / 'operations' / (_PREFIX + receipt[:32])
    path = area / 'plan.json'
    folder = capture(files, area)
    parent = files.directory_identity(area)
    require(folder['kind'] == 'directory' and list(area.iterdir()) == [path], 'connect-review-changed')
    node = capture(files, path)
    raw = files.read(path, LIMIT)
    check_saved_plan(area.name, raw)
    require(decode_canonical(raw)['receipt'] == receipt and
            (consumed is None or raw == consumed) and capture(files, area) == folder and
            node['kind'] == 'file' and node['sha256'] == sha256(raw).hexdigest(), 'connect-review-changed')
    files.remove_failed_check_input(path, raw, node['identity'], parent)
    remove_empty(files, area, folder)


def cleanup_consumed(setup, home, path, receipt, raw, result):
    if result.get('state') != 'connected' or path != home.root/'operations'/(_PREFIX + receipt[:32])/'plan.json':
        return
    try:
        with setup.management():
            forget_preview(home, receipt, consumed=raw)
    except (OSError, RecordError):
        # Never retry connection or delete a different file after success.
        result['preview_cleanup_pending'] = True


def preview_summary(result):
    """Only the private plan may carry instruction bodies, including nested Git changes."""
    from .ui_language import ui_text

    plan = result['plan']
    init = plan.get('action') == 'first-connect-git'
    basis = plan['basis'] if init else plan
    summary = dict(kind='colvia.connection-summary', schema=1,
                   root=basis['root'], locator_root=basis['locator_root'],
                   repository='initialize' if init else basis['topology']['kind'],
                   files=result['files'], question=result['question'])
    from pathlib import Path
    from .guide_blocks import notices
    shared = basis.get('shared', {})
    extra = notices(Path(basis['root']), shared, basis.get('long_guide', False),
                    init or basis['topology']['kind']=='git')
    if extra:
        summary['question'] += ' ' + extra
    if init:
        summary.update(branch=plan['branch'], register_git=plan.get('registration') is not None,
                       git={'path':plan['git']['path'], 'sha256':plan['git']['sha256']})
    # Built by preview_connection_readiness from tool status, independently of file changes.
    if 'readiness' in result:
        summary['readiness'] = result['readiness']
    if 'plan_path' in result:
        summary.update(plan_path=result['plan_path'], receipt=result['receipt'])
    else:
        summary['next_step'] = ui_text(
            '계획이 저장되지 않았습니다. 연결하려면 --save-plan을 붙여 다시 미리 보세요.',
            'No plan was saved. To connect, preview again with --save-plan.')
    return summary


def preview_lines(result):
    from .presentation import display_path
    from .ui_language import ui_text

    result = preview_summary(result)
    yield ui_text('연결할 폴더 · ', 'Folder to connect · ') + display_path(result['root'])
    if result['repository'] == 'initialize':
        git = result['git']
        yield ui_text('새 Git 브랜치 · ', 'New Git branch · ') + display_path(result['branch'])
        yield 'Git · ' + display_path(git['path']) + ' · SHA-256 ' + git['sha256']
    else:
        git = result['repository'] == 'git'
        yield (ui_text('기존 Git 저장소를 사용합니다.', 'Uses the existing Git repository.') if git else
               ui_text('일반 폴더로 연결합니다. Git 저장소를 만들지 않습니다.',
                       'Connects as a plain folder without creating a Git repository.'))
        if result['locator_root'] != result['root']:
            yield ui_text('연결 정보 위치 · ', 'Connection metadata location · ') + display_path(result['locator_root'])
    yield ui_text('변경할 파일 · ', 'Files to change · ') + ', '.join(map(display_path, result['files']))
    yield ui_text('작업 기록은 이 계정의 Colvia 관리 폴더에 저장합니다.',
                  'Work records are stored in this account’s Colvia management home.')
    if 'plan_path' in result:
        yield ui_text('저장한 계획 · ', 'Saved plan · ') + display_path(result['plan_path'])
        yield ui_text('계획 확인값 · ', 'Plan receipt · ') + result['receipt']
    else:
        yield result['next_step']
    yield ui_text('AGENTS.md와 CLAUDE.md에서 팀 규칙은 Colvia 안내 블록 밖에 작성하세요.',
                  'Keep team rules outside the Colvia blocks in AGENTS.md and CLAUDE.md.')
    yield result['question']
