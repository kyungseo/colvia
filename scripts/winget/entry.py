"""Compose the existing signed Colvia lifecycle for a WinGet setup.

The build embeds a release identity and a separate seed manifest digest.
The setup accepts only the exact signed target used to build it.
"""
from pathlib import Path
import json
import subprocess
import sys
import uuid
import hashlib

STAGE = Path(__file__).resolve().parent
SEED = STAGE / 'payload'
sys.path.insert(0, str(SEED / 'lib'))

from colvia.codec import RecordError, canonical_bytes, require
from colvia.managed_entry import current_platform
from colvia.manager_entry import space_message, trust_failure
from colvia.presentation import failure
from colvia.storage.sqlite import _token
from colvia.management import ManagerHome
from colvia.platforms.owned_install_files import present
from colvia.storage.files import platform_files
from colvia.updates.initial_home import require_initial_completion
from colvia.updates.installation import bootstrap, existing_manager
from colvia.updates.winget_target import pinned_trust, require_target
from colvia.updates.release import ReleaseUpdate, require_release_completion
from colvia.updates.release_cleanup import ReleaseCleanup
from colvia.updates.space import SpaceError
from colvia.updates.trust import Trust
from colvia.updates.uninstall import MARKER, Uninstall
from colvia.updates.windows_package import require_uninstall_version, synchronize

# build.py substitutes the SHA-256 of the reduced seed manifest.
SEED_MANIFEST = '@SEED_MANIFEST@'
# Only the separately built removal helper substitutes this marker.
REMOVAL_ARCH = '@REMOVAL_ARCH@'
DISK_ERRORS = frozenset(('update-space-insufficient', 'update-disk-full', 'package-space-unavailable'))


def release_key(release):
    parts = release.split('.')
    require(len(parts) == 3 and all(part.isascii() and part.isdecimal() for part in parts),
            'winget-unsupported-installed-version')
    return tuple(map(int, parts))


def manager_command(*args):
    launcher = ("& (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) "
                r"'Colvia\bin\colvia-manage.exe')")
    quoted = ('\'' + arg.replace("'", "''") + '\'' for arg in args)
    return launcher + ' ' + ' '.join(quoted)


def report_cleanup(result):
    cleanup = result.get('cleanup', {})
    if cleanup.get('state') == 'release-cleanup-resume-required':
        print('Colvia finished. Resume installation cleanup. / Colvia 작업은 완료됐습니다. 설치 파일 정리를 재개하세요.',
              manager_command('update-cleanup', '--receipt', cleanup['receipt']), sep='\n', file=sys.stderr)
    elif cleanup.get('state') == 'release-cleanup-deferred':
        print('Colvia finished. Check deferred installation cleanup. / Colvia 작업은 완료됐습니다. 보류된 정리 상태를 확인하세요.',
              manager_command('update-cleanup-preview'), sep='\n', file=sys.stderr)


def report_powershell(action):
    if action != 'pending':
        print('A newer Colvia version may be available. / 이 설치 파일보다 최신 버전의 Colvia가 공개됐을 수 있습니다.',
              file=sys.stderr)
    if action == 'upgrade':
        print('To update Colvia, run the official install command in a regular PowerShell window.',
              '일반 PowerShell 창에서 공식 설치 명령을 실행해 Colvia를 업데이트하세요.', sep='\n', file=sys.stderr)
    elif action == 'initial':
        print('Check the first install with the official PowerShell script and -InstallStatus.',
              '공식 PowerShell 설치 스크립트에 -InstallStatus를 붙여 첫 설치 상태를 확인하세요.', sep='\n', file=sys.stderr)
    elif action in ('reinstall', 'pending'):
        print('To resume reinstalling, run the official PowerShell install script with -ResumeReinstall.',
              '공식 PowerShell 설치 스크립트에 -ResumeReinstall을 붙여 재설치를 이어가세요.', sep='\n', file=sys.stderr)
    print('https://colvia.github.io/downloads/#en', 'https://colvia.github.io/downloads/#ko', sep='\n', file=sys.stderr)


def report_upgrade(done):
    try:
        result = json.loads(done.stdout)
    except ValueError:
        result = {}
    if not isinstance(result, dict):
        result = {}
    if done.returncode:
        print(result.get('message') or done.stdout, file=sys.stderr)
        if done.stderr:
            print(done.stderr, file=sys.stderr)
        code = result.get('error')
        diagnostic = result.get('diagnostic')
        disk_full = code in DISK_ERRORS or (isinstance(diagnostic, dict) and diagnostic.get('winerror') in (39, 112, 1295))
        if not disk_full and code in ('release-update-approval-changed', 'winget-exact-signed-target-unavailable'):
            report_powershell('upgrade')
        if disk_full and code not in DISK_ERRORS:
            print('Free space on the installation volume, then check the same operation. / '
                  '설치 볼륨의 여유를 확보한 뒤 같은 작업의 상태를 확인하세요.', file=sys.stderr)
        if disk_full or code in ('release-update-recovery-required', 'manager-update-followup-required'):
            operation = result.get('operation')
            if operation:
                _token(operation)
                print(manager_command('update-status', operation), file=sys.stderr)
        return (112 if disk_full else 1603), result
    return 0, result


def existing(root, expected, files):
    arch = expected['architecture']
    home = ManagerHome(root, os_name='windows', architecture=arch, files=files)
    _, selection = home.slots.selection()
    installed = home.slots.verify(selection['selected'])
    require_initial_completion(home, selection['selected'])
    require_release_completion(home, selection['selected'])
    installed_key = release_key(installed.release)
    packaged_key = release_key(expected['descriptor']['release'])
    if installed_key > packaged_key:
        return 1638
    if installed_key == packaged_key:
        require((installed.sequence, installed.manifest_sha256) ==
                (expected['descriptor']['sequence'], expected['descriptor']['manifest_sha256']),
                'winget-installed-build-differs')
        report_cleanup({'cleanup': ReleaseCleanup(home).after_install(selection['selected']['slot'])})
        return 0
    if installed_key < (0, 7, 0):
        print('Use the official Colvia update first. If it cannot complete, use the documented '
              'record-preserving uninstall and reinstall Colvia. '
              '먼저 기존 공식 설치 명령으로 갱신하세요. 갱신이 완료되지 않으면 공식 안내에서 '
              '기록 보존 제거를 완료한 뒤 Colvia를 다시 설치하세요.', file=sys.stderr)
        return 1603

    if installed_key < (0, 7, 2) < packaged_key:
        # A rollback can leave the floor above the bridge release. Refresh
        # trust from this home and require the exact current signed package.
        from colvia.updates.bridge import upgrade_existing
        try:
            result = upgrade_existing(home, expected)
        except RecordError as error:
            if error.code in ('release-update-approval-changed', 'winget-exact-signed-target-unavailable'):
                report_powershell('upgrade')
            raise
    else:
        from colvia.updates.release_targets import latest_name
        name = latest_name(expected['name']) if installed_key >= (0, 7, 2) else expected['name']
        target = {'path': name, 'length': expected['length'],
                  'sha256': expected['sha256'], 'custom': {'colvia': expected['descriptor']}}
        approval = ReleaseUpdate(home, None, channel=expected['channel'])._expectation(selection, target)
        if installed_key < (0, 7, 2) and packaged_key == (0, 7, 2):
            # Older managers skip the registration check when the helper folder is absent.
            from colvia.updates.windows_package import paths, registration_snapshot, verify_helper
            registration = registration_snapshot(root)
            if present(paths(root)[0]):
                verify_helper(home)
            else:
                require(registration is None, 'winget-uninstaller-replacement-required')
        command = existing_manager(root, os_name='windows', architecture=arch, files=files)
        done = subprocess.run([*command[:-1], '--json', 'update', '--expected', approval],
                              check=False, cwd=SEED, capture_output=True, encoding='utf-8')
        status, result = report_upgrade(done)
        if status:
            return status
    _, state = home.slots.selection()
    slot = home.slots.verify(state['selected'])
    require(slot.manifest_sha256 == expected['descriptor']['manifest_sha256'],
            'winget-installed-build-differs')
    report_cleanup(result)
    return 0


def refuse_state_change(*_):
    raise RecordError('winget-installation-state-changed')


def offer_agent_skills(home, target):
    # Even a WinGet invocation from a terminal cannot supply consent.
    files = home.files
    release = home.slots.root / 'slots' / target['slot']
    launcher = home.root / 'bin' / 'colvia-manage.exe'
    try:
        raw = files.read(release / 'manifest.json', 4 * 1024 * 1024)
        require(hashlib.sha256(raw).hexdigest() == target['manifest_sha256'],
                'winget-installed-build-differs')
        members = {item['path']: item for item in json.loads(raw)['inventory']}
        config = files.read(release / 'installation.json', 16384)
        require(hashlib.sha256(config).hexdigest() == members['installation.json']['sha256'],
                'winget-installed-build-differs')
        native = members[json.loads(config)['native_entry']]
        require(native['mode'] == '100755', 'winget-installed-manager-changed')
        files.private_directory(launcher.parent)
        with files.read_stream(launcher, native['size']) as stream:
            require(hashlib.file_digest(stream, 'sha256').hexdigest() == native['sha256'],
                    'winget-installed-manager-changed')
            # Windows NUL can report isatty(). Use a read-only action even
            # when a console is attached, leaving the interactive offer to the user.
            done = subprocess.run([str(launcher), 'agent-skills', 'status'],
                                  stdin=subprocess.DEVNULL, check=False)
        if done.returncode == 0:
            return
    except (OSError, ValueError, TypeError, KeyError):
        pass
    print('Choose the optional first-connection Skill for Codex and Claude Code later. / '
          'Codex와 Claude Code의 첫 연결 Skill은 나중에 선택할 수 있습니다.',
          manager_command('agent-skills', 'offer'), sep='\n')


def registered(root, expected, exe, *, offer=False):
    home = ManagerHome(root, os_name='windows', architecture=expected['architecture'])
    with home.files.exclusion(root / 'management.lock'), home.files.exclusion(home.slots.root / 'runtime.lock', shared=True):
        require(not present(root / MARKER), 'uninstall-transition-pending')
        target = home.slots.selection()[1]['selected']
        slot = home.slots.verify(target)
        require_initial_completion(home, target)
        require_release_completion(home, target)
        require(slot.manifest_sha256 == expected['descriptor']['manifest_sha256'],
                'winget-installed-build-differs')
        synchronize(home, register_from=exe)
    try:
        from colvia.platforms.windows_notices import WindowsNotices
        WindowsNotices(home).prepare_installed(target)
    except Exception:
        print('Colvia is installed. To finish notification setup, open standard PowerShell from Start and run '
              + manager_command('notice-register'), file=sys.stderr)
    if offer:
        offer_agent_skills(home, target)
    return 0


def remove(root, expected):
    home = ManagerHome(root, os_name='windows', architecture=expected['architecture'])
    operation = 'winget-remove-' + uuid.uuid4().hex
    transition = Uninstall(home)
    resume = present(root / MARKER)
    if resume:
        _, area, value = transition._record()
        operation = value['plan']['operation']
        if present(area / 'uninstall-complete.json'):
            transition.check_reinstall()
            with home.files.exclusion(root / 'management.lock'):
                transition.check_reinstall()
                synchronize(home, removed=True)
            return 0
        require(operation.startswith('winget-remove-'), 'uninstall-resume-owner-required')
        receipt = hashlib.sha256(canonical_bytes(value['plan'])).hexdigest()
    else:
        require_uninstall_version(home.slots.verify(home.slots.selection()[1]['selected']))
        receipt = transition.preview(operation)['receipt']
    result = transition.apply(operation, receipt, resume=resume)
    require(result['state'] == 'removed', 'winget-uninstall-incomplete')
    return 0


def main(root, exe, removing=False):
    if REMOVAL_ARCH in ('x64', 'arm64'):
        require(removing, 'winget-removal-only')
        require(current_platform() == ('windows', REMOVAL_ARCH), 'winget-windows-architecture-mismatch')
        return remove(root, {'architecture': REMOVAL_ARCH})
    expected = json.loads((STAGE / 'winget_target.json').read_text(encoding='utf-8'))
    require(current_platform() == ('windows', expected['architecture']),
            'winget-windows-architecture-mismatch')
    if removing:
        return remove(root, expected)
    files = platform_files()
    fresh = not present(root)
    if not fresh:
        files.private_directory(root)
        if not present(root / MARKER):
            if present(root / 'initial-install.json') and not present(root / 'runtime/runtime.json'):
                record = json.loads(files.read(root / 'initial-install.json', 8192))
                error = RecordError('initial-install-recovery-required')
                error.operation = record['operation']
                raise error
            code = existing(root, expected, files)
            return code if code else registered(root, expected, exe)
    try:
        result = bootstrap(root, SEED, SEED_MANIFEST, trust_type=pinned_trust(expected, initial=fresh),
                           launch=refuse_state_change, reuse_bootstrap_archive=False)
    except RecordError as error:
        if error.code == 'winget-exact-signed-target-unavailable':
            # A reinstall claims its operation before it checks the signed target.
            report_powershell('initial' if fresh else 'reinstall')
        elif error.code == 'uninstall-reinstall-resume-required':
            report_powershell('pending')
        raise
    require(result['state'] in ('installed', 'updated'), 'winget-installation-incomplete')
    report_cleanup(result)
    return registered(root, expected, exe, offer=fresh and result['state'] == 'installed')


def setup_status(args):
    try:
        status = main(Path(args[0]), Path(args[1]), args[2:] == ['--uninstall'])
    except SpaceError as error:
        print(space_message(error, failure(error.code)), file=sys.stderr)
        if operation := getattr(error, 'operation', None):
            print('Recovery operation / 복구 실행', operation, file=sys.stderr)
            print('Check the same official PowerShell installer with -InstallStatus, then use -ResumeInstall '
                  'for a prepared install or -RetryInstall for incomplete preparation. / '
                  '같은 공식 PowerShell 설치기의 -InstallStatus로 확인하세요. 준비가 끝났으면 -ResumeInstall, '
                  '준비가 끝나지 않았으면 -RetryInstall을 사용하세요.', file=sys.stderr)
        status = 112 if error.code in DISK_ERRORS else 1603
    except (KeyError, TypeError):
        print('Unexpected installation data. Check installation status before retrying. / '
              '설치 정보가 예상과 다릅니다. 재시도 전에 설치 상태를 확인하세요.', file=sys.stderr)
        status = 1603
    except (RecordError, OSError, ValueError, IndexError) as error:
        if isinstance(error, RecordError) and error.code in (
                'update-fetch-origin', 'update-fetch-redirect', 'invalid-update-delivery',
                'update-channel-inconsistent', 'installation-target-not-published'):
            print(failure(error.code), file=sys.stderr)
        else:
            print(error, file=sys.stderr)
        if operation := getattr(error, 'operation', None):
            print('Recovery operation / 복구 실행', operation, file=sys.stderr)
        if isinstance(error, RecordError) and error.code == 'initial-install-recovery-required':
            print('Run the official PowerShell installer with -InstallStatus. For an already prepared '
                  'installation, use -ResumeInstall with the operation it reports. / '
                  '공식 PowerShell 설치기의 -InstallStatus로 확인하세요. 준비가 끝났다면 표시된 실행 ID와 '
                  '-ResumeInstall로 이어가세요.', file=sys.stderr)
        if isinstance(error, RecordError) and error.code == 'release-update-recovery-required' and operation:
            print('Check the update, then use its resume command. / 갱신 상태를 확인한 뒤 표시된 명령으로 재개하세요.',
                  manager_command('update-status', operation), sep='\n', file=sys.stderr)
        status = 112 if getattr(error, 'winerror', None) in (39, 112, 1295) else 1603
    except Exception as error:
        code = trust_failure(error)
        if code is None:
            raise
        print(failure(code), file=sys.stderr)
        if operation := getattr(error, 'operation', None):
            print('Recovery operation / 복구 실행', operation, file=sys.stderr)
        status = 1603
    return status


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
    sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')
    raise SystemExit(setup_status(sys.argv[1:]))
