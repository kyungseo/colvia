"""Review and optionally save a single local, versioned support observation."""
from contextlib import contextmanager
from hashlib import sha256
import io
import json
import os
import stat
import sys

from .codec import require
from .platforms.owned_install_files import present
from .support_diagnostics import UNKNOWN, _READ_ERRORS, diagnose, unavailable
from .ui_language import ui_language, ui_scope


_FILE = 'colvia-support.json'
_REFUSED = 'support-report-save-unconfirmed'


def _summary(data, ko):
    checks = data['checks']
    labels = {
        'installation': ('설치', 'Installation'), 'recovery': ('복구용 설치본', 'Recovery runtime'),
        'update': ('갱신', 'Update'), 'tool_catalog': ('보호 도구 지원 목록', 'Protected tool catalog'),
        'staging_space': ('준비용 16 MiB 여유 공간', '16 MiB staging allowance'),
        'connection': ('프로젝트 연결', 'Project connection'), 'work': ('보호 Work 기록', 'Protected Work record'),
    }
    def text(korean, english):
        return korean if ko else english

    def display(value):
        return text('미확인', 'unknown') if value == UNKNOWN else value

    status = {'pass': text('정상', 'pass'), 'blocked': text('막힘', 'blocked'), UNKNOWN: display(UNKNOWN)}
    current = data['current']
    values = ' · '.join(display(current[k]) for k in ('release', 'os', 'architecture'))
    lines = [text('현재 Colvia ', 'Current Colvia ') + values]
    for key, names in labels.items():
        if key not in checks:
            continue
        row = checks[key]
        parts = [text(*names), status[row['status']]]
        parts.extend(display(row[k]) for k in ('state', 'code') if k in row)
        parts.extend(row.get('profiles', ()))
        lines.append(' · '.join(parts))
    work = checks.get('work')
    if work is not None:
        applied = {'applied': text('반영', 'applied'), 'not-applied': text('미반영', 'not applied')}
        reviews = {'available': text('있음', 'available'), 'none': text('없음', 'none')}
        lines.append(text('원본 반영 기록 · ', 'Recorded application · ') +
                     applied.get(work.get('project_application'), display(UNKNOWN)))
        lines.append(text('해당 판 제출 기록 · ', 'Submission for this revision · ') +
                     reviews.get(work.get('review'), display(UNKNOWN)))
    failure = data['failure']
    lines.append(text('첫 실패 단계와 코드 · ', 'First failure stage and code · ') +
                 ' · '.join(display(failure[k]) for k in ('stage', 'code')))
    installation = checks['installation']
    update = checks.get('update', {}).get('status', UNKNOWN)
    if installation.get('code') == 'initial-install-recovery-required':
        hint = text('다시 설치하기 전에 최초 설치 상태와 복구 안내를 확인하세요.',
                    'Check the initial installation status and recovery instructions before reinstalling.')
    elif installation['status'] == 'blocked':
        hint = text('설치 상태와 공식 복구 안내를 확인하세요. 복구는 실행하지 않았습니다.',
                    'Check installation status and the recovery guide. No recovery was run.')
    elif update == 'blocked':
        hint = text('같은 갱신 실행 번호로 update-status를 확인하세요.',
                    'Check update-status with the same update operation ID.')
    elif installation['status'] == UNKNOWN:
        hint = text('설치 상태를 확인하지 못했습니다. 잠시 후 doctor로 상태만 다시 확인하세요.',
                    'Could not verify the installation. Run doctor again later to check its status.')
    elif update == UNKNOWN:
        hint = text('갱신 상태를 확인하지 못했습니다. 갱신을 다시 시작하기 전에 상태를 확인하세요.',
                    'Update status is unknown. Check the status before starting another update.')
    elif checks.get('connection', {}).get('status') == UNKNOWN:
        hint = text('폴더 연결을 확인하지 못했습니다. 같은 폴더에서 연결 상태만 다시 확인하세요.',
                    'Could not verify the folder connection. Check the connection again for the same folder.')
    elif checks.get('connection', {}).get('status') == 'blocked':
        hint = text('폴더 위치와 연결 상태를 확인하세요. 새 연결을 만들지 마세요.',
                    'Check the folder location and connection before making a new connection.')
    elif work is not None:
        hint = text('다시 실행하기 전에 같은 Work의 scoped-git view에서 중단 상태와 검토판을 확인하세요.',
                    'Check the same Work with scoped-git view for interruptions and reviews before retrying.')
    else:
        hint = text('도구 설치·로그인과 실제 갱신에 필요한 전체 공간은 별도로 확인하세요.',
                    'Check tool installation, sign-in and total space for the update separately.')
    lines.append(hint)
    return lines


def _report(data, ko):
    work = data['checks'].get('work', {})
    # A current refusal, release or environment is not evidence of the first failure.
    data['failure'] = dict(stage=work.get('stage', UNKNOWN), code=work.get('first_failure', UNKNOWN),
                           step=work.get('step', UNKNOWN), release=UNKNOWN, os=UNKNOWN,
                           architecture=UNKNOWN, agent_version=UNKNOWN)
    data['summary'] = _summary(data, ko)
    return data


def _json(value, *, ascii_only=False):
    return json.dumps(value, sort_keys=True, ensure_ascii=ascii_only, indent=2) + '\n'


def _validate_folder(folder, home, project):
    # A failed connection may have no marker yet. Exclude that explicit
    # project as well as any already connected project or managed tree.
    managed = home.root.stat()
    excluded = {(managed.st_dev, managed.st_ino)}
    if project is not None:
        require(project.is_absolute() and '..' not in project.parts and not folder.is_relative_to(project),
                _REFUSED)
        if project.drive:
            from .storage.windows import local_path
            local_path(project)
        try:
            selected = project.lstat()
        except FileNotFoundError:
            pass
        else:
            require(not project.is_symlink() and not project.is_junction(), _REFUSED)
            excluded.add((selected.st_dev, selected.st_ino))
    for parent in (folder, *folder.parents):
        info = parent.lstat()
        require((info.st_dev, info.st_ino) not in excluded and
                not parent.is_symlink() and not parent.is_junction(), _REFUSED)
        require(not any(present(parent / marker) for marker in ('.git', '.colvia-link.json')) and
                not all(present(parent / marker) for marker in ('HEAD', 'objects', 'refs')), _REFUSED)


@contextmanager
def _destination(folder, home, project, *, require_empty=True):
    """Pin a local parent for exclusive creation. Reports require an empty folder."""
    require(folder.is_absolute() and '..' not in folder.parts and folder != folder.parent, _REFUSED)
    if os.name == 'nt':
        from .platforms.windows_backup import Destination
        with Destination(folder, files=home.files) as port:
            _validate_folder(folder, home, project)
            if require_empty:
                require(not any(folder.iterdir()), _REFUSED)
            yield port.original['identity'], port.create
            port.check()
        return

    from .platforms.posix import open_directory
    fd = open_directory(folder)
    try:
        if sys.platform == 'darwin':
            from .platforms.darwin_effects import local_apfs
            local_apfs(fd)
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and info.st_mode & 0o022 == 0, _REFUSED)
        _validate_folder(folder, home, project)
        def check_location():
            current = open_directory(folder)
            try:
                require(os.path.samestat(info, os.fstat(current)), _REFUSED)
            finally:
                os.close(current)

        check_location()
        if require_empty:
            with os.scandir(fd) as entries:
                require(next(entries, None) is None, _REFUSED)

        @contextmanager
        def create(name):
            check_location()
            flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            with os.fdopen(os.open(name, flags, 0o600, dir_fd=fd), 'r+b') as stream:
                yield stream
                stream.flush()
                home.files.flush_file(stream.fileno())
                saved = os.fstat(stream.fileno())
                target = os.stat(name, dir_fd=fd, follow_symlinks=False)
                require(saved.st_nlink == 1 and os.path.samestat(saved, target), _REFUSED)
            os.fsync(fd)

        yield (info.st_dev, info.st_ino, getattr(info, 'st_birthtime_ns', 0)), create
        check_location()
    finally:
        os.close(fd)


def _export(args, entry, report, result):
    folder = args.output_dir
    result['report'] = report
    if folder is None:
        require(args.save is None, _REFUSED)
        return result
    require(entry is not None, _REFUSED)
    with _destination(folder, entry.home, args.project_root) as (identity, create):
        content = _json(report).encode('utf-8')
        # Bind the exact destination and observation. The binding and raw selectors
        # stay out of the shared file, as do all file names and record identifiers.
        binding = [str(folder), identity, _FILE, str(args.project_root), args.work, args.update,
                   entry.home.files.directory_identity(entry.home.root), entry.lease.selection['selected']]
        receipt = sha256(json.dumps(binding).encode('ascii') + b'\0' + content).hexdigest()
        result.update(receipt=receipt)
        if args.save is not None:
            require(args.save == receipt, _REFUSED)
            entry.lease.check()
            # An exception during creation, flush or directory revalidation can
            # leave a file. Never claim absence or remove an unconfirmed result.
            result['saved'] = None
            with create(_FILE) as stream:
                require(stream.write(content) == len(content), _REFUSED)
                stream.flush()
                stream.seek(0)
                require(stream.read(len(content) + 1) == content, _REFUSED)
    if args.save is not None:
        entry.lease.check()
        result['saved'] = True
    return result


def _report_text(value, ko, *, ascii_only=False):
    text = _json(value['report'], ascii_only=ascii_only).rstrip('\n')
    if value['saved']:
        return text + '\n' + ('저장 완료 · ' if ko else 'Saved ') + _FILE
    if 'receipt' in value:
        hint = '내용을 확인한 뒤 같은 명령 끝에 추가하세요 · ' if ko else 'Review this report, then append '
        return text + '\n' + hint + '--save ' + value['receipt']
    return text


def _emit(args, value, ko):
    if args.json:
        print(json.dumps(value, ensure_ascii=True, sort_keys=True))
        return
    # Check the entire response, including the save hint, before printing
    # anything. The approved report, language and receipt stay identical.
    doctor = args.command == 'doctor'
    text = '\n'.join(value['summary']) if doctor else _report_text(value, ko)
    try:
        text.encode(getattr(sys.stdout, 'encoding', None) or 'utf-8')
    except UnicodeEncodeError:
        if doctor:
            text = '\n'.join(_summary(value, False)).replace(' · ', ' / ')
        else:
            text = _report_text(value, False, ascii_only=True)
    print(text)


def _emit_failure(args, saved, ko):
    if saved is True:
        error = 'support-report-output-failed'
        korean = f'저장 완료 · {_FILE}. 결과 표시가 중단됐습니다. 저장한 파일을 확인하세요.'
        english = f'Saved {_FILE}. Output was interrupted. Check the saved file.'
    elif saved is None:
        error = _REFUSED
        korean = '저장을 확인하지 못했습니다. 다시 시도하기 전에 폴더에 파일이 남았는지 확인하세요.'
        english = 'Save unconfirmed. Check the folder for a remaining file before retrying.'
    else:
        error = 'support-request-unconfirmed'
        korean = '요청을 확인하지 못했습니다. 선택한 항목과 인자를 확인하세요.'
        english = 'Request unconfirmed. Check the selection and arguments.'
    if args.json:
        print(json.dumps(dict(error=error, saved=saved)), flush=True)
    elif ko:
        try:
            print(korean, flush=True)
        except UnicodeEncodeError:
            print(english, flush=True)
    else:
        print(english, flush=True)


def support_command(args, entry, entry_type):
    """Never route a failed diagnostic through generic exception or path output."""
    ko = False
    export = dict(saved=False)
    try:
        require(args.work is None or args.project_root is not None, 'support-work-requires-project')
        if entry is None:
            pointer = dict(slot=args.runtime_slot, manifest_sha256=args.runtime_manifest_sha256)
            try:
                entry = entry_type(args.management_root, pointer=pointer)
            except Exception as error:
                # Do not load preferences from another installation on this path.
                from .ui_language import _automatic_language
                ko = _automatic_language() == 'ko'
                data = unavailable(error)
        if entry is not None:
            with ui_scope(entry.home):
                ko = ui_language() == 'ko'
                try:
                    data = diagnose(args, entry)
                except _READ_ERRORS as error:
                    entry = None
                    data = unavailable(error)
        result = _report(data, ko)
        if args.command == 'failure-report':
            result = _export(args, entry, result, export)
        _emit(args, result, ko)
        sys.stdout.flush()
        return 0 if entry is not None else 2
    except (Exception, KeyboardInterrupt):
        # Last-resort CLI boundary: a backend exception can contain paths,
        # credentials or command arguments. Do not forward it or its traceback.
        output = sys.stdout
        try:
            _emit_failure(args, export['saved'], ko)
        except BrokenPipeError:
            # A final flush of the same broken pipe at CPython shutdown can
            # replace exit 2 with 120. Never close a caller's substituted stream.
            try:
                if (output is sys.stdout is sys.__stdout__ and type(output) is io.TextIOWrapper
                        and output.fileno() == 1 and stat.S_ISFIFO(os.fstat(1).st_mode)):
                    output.close()
            except (Exception, KeyboardInterrupt):
                pass
        except (Exception, KeyboardInterrupt):
            # A closed stream cannot report its own failure. Do not replay a
            # save, redirect sensitive output or expose a chained exception.
            pass
        return 2
