"""Explicit, account-scoped complete removal from the external verified installer."""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import re

from ..codec import METADATA_LIMIT, RecordError, canonical_bytes, decode_canonical, require
from ..management import ManagerHome
from ..ui_language import ui_text
from ..git_registration import _registered_git_locked
from ..platforms.owned_install_files import present
from ..project_setup import ProjectSetup
from ..storage.sqlite import _token
from .purge_inventory import DEDICATED_PROVIDER_HOMES, PROTECTED_TOOL_CACHE, check_tree, fingerprint, inventory
from .purge_inventory import RemovalVolume, live, removal_item, windows_provider_leaf
from .purge_progress import pending_path, publish, read_record
from .purge_projects import detach_approved, project_list
from .uninstall import MARKER, OTHER_PENDING, Uninstall, _recorder
from .windows_package import PACKAGE_LOCK, registration_snapshot, remove_registration

_WINDOWS_LOCKS = (PACKAGE_LOCK, "management.lock", "runtime/runtime.lock", "trust/update.lock")

# Reserve space for the file identity attached when publishing the record.
MAX_PLAN = METADATA_LIMIT - 512


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def standard_account(root, os_name):
    if os_name == 'windows':
        import ctypes
        from ..platforms.windows_paths import local_appdata
        expected = Path(local_appdata())/'Colvia'
        require(not ctypes.windll.shell32.IsUserAnAdmin(), 'uninstall-standard-account-required')
    else:
        from ..platforms.darwin_notices import standard_root
        expected = standard_root()
        require(os.getuid() != 0 and os.getuid() == os.geteuid(), 'uninstall-standard-account-required')
    require(root == expected, 'uninstall-default-home-required')


class _RemovalHome(ManagerHome):
    def _project_entries(self):
        for path in super()._project_entries():
            # Only project IDs are resolvable. The walk checks other entries
            # and refuses unbound authority records, including pending state.
            if re.fullmatch('[0-9a-fA-F-]{36}', path.name):
                yield path


class CompleteRemoval:
    def __init__(self, root, files, os_name, architecture, operation):
        _token(operation)
        require(re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', operation), 'purge-operation-id')
        standard_account(root, os_name)
        self.root, self.files = root, files
        self.os_name, self.architecture = os_name, architecture
        self.operation = operation
        self.journal = root.with_name('Colvia-removal-' + operation)
        self.held = root.with_name('Colvia-retired-' + operation)

    def _home(self):
        return _RemovalHome(self.root, files=self.files, os_name=self.os_name, architecture=self.architecture)

    def _locks(self, home, stack):
        paths = [home.root/'management.lock', home.slots.root/'runtime.lock']
        if self.os_name == 'windows' and present(home.root/PACKAGE_LOCK):
            paths.insert(0, home.root/PACKAGE_LOCK)
        if present(home.root/'trust/update.lock'):
            paths.append(home.root/'trust/update.lock')
        for path in paths:
            stack.enter_context(self.files.exclusion(path, timeout=1))

    def _claim_path(self, name):
        return self.journal/('entry-'+hashlib.sha256(name.encode()).hexdigest())

    def _park_windows_locks(self, nodes, stack, checkpoint):
        # NTFS refuses to rename a directory with open descendant handles. Move
        # the locked guard *files* out first. Old clients require the original
        # paths; there is no unlock/relock interval. Resume recognizes either
        # position by the previewed file identity.
        from ..storage.windows import local_path
        f = self.files
        for name in _WINDOWS_LOCKS:
            if name not in nodes:
                continue
            source, parked = self.root/name, self._claim_path(name)
            require(present(source) != present(parked), 'purge-lock-position-changed')
            actual = source if present(source) else parked
            stack.enter_context(f.exclusion(actual, timeout=1, allow_parent_move=True))
            require(fingerprint(f,actual) == nodes[name], 'purge-lock-replaced')
            if actual == source:
                with f.api.ancestors(source), f.api.ancestors(parked):
                    f.api.ok(f.api.MoveFileExW(local_path(source),local_path(parked),8))
                require(fingerprint(f, parked) == nodes[name], 'purge-lock-replaced')
                checkpoint('lock-parked')

    def _plan(self, home, exclude, *, startup=None):
        startup = {} if startup is None else startup
        require(not any(present(self.root/p) for p in (MARKER, *OTHER_PENDING) if p not in startup), 'purge-maintenance-pending')
        home.requirements()
        projects = project_list(home, ProjectSetup(home, _registered_git_locked(home)), exclude)
        nodes = inventory(home)
        reviewed = check_tree(self.root, self.files, nodes | startup, collect=True)
        nodes = {k:v for k,v in reviewed.items() if k not in startup}
        if hasattr(self.files, 'api'):
            from ..storage.windows import local_path
            # Moving the root lengthens every path before individual claims.
            for name in nodes:
                with removal_item(name):
                    local_path(self.held/name)
        recorder = _recorder(home)
        plan = dict(version=1, operation=self.operation, installation=fingerprint(self.files, self.root),
                    projects=projects, nodes=nodes, exclude_unavailable=exclude,
                    notice=recorder.current() if recorder else None)
        from ..agent_skills import removal_plan
        if (skills := removal_plan(home)) is not None:
            plan['agent_skills'] = skills
        if (registration := registration_snapshot(self.root)) is not None:
            require('winget/colvia-uninstall.exe' in nodes, 'winget-uninstaller-unverified')
            plan['winget_registration'] = registration
        return plan

    def _session(self, receipt=None):
        # Read the format only from a matching owner record. The normal
        # resume path still verifies its bytes, locks and complete receipt.
        import sys
        from copy import copy
        if self.os_name != 'macos' or sys.platform != 'darwin':
            return self
        if receipt is not None:
            for path in (self.journal.with_name(self.journal.name+'-'+receipt+'.done'),
                         self.journal/'approved.json', self.root/MARKER,
                         pending_path(self.root, receipt, 'fence')):
                if not present(path):
                    continue
                value = decode_canonical(self.files.read(path, METADATA_LIMIT))
                from .purge_progress import file_owner
                if isinstance(value,dict) and value.get('_purge_owner') == file_owner(self.files,path,receipt):
                    return self
                break
        session = copy(self)
        session.files = RemovalVolume(self.files, self.root.parent)
        return session

    def preview(self, exclude=False, *, current_preparation=None):
        return self._session()._preview(exclude, current_preparation=current_preparation)

    def _preview(self, exclude, *, current_preparation):
        require(not present(self.journal) and not present(self.held), 'purge-operation-already-used')
        home = self._home()
        with ExitStack() as stack:
            self._locks(home, stack)
            if present(self.root/MARKER):
                current = decode_canonical(self.files.read(self.root/MARKER))
                if isinstance(current, dict) and 'purge' in current:
                    return dict(state='purge-resume-required', receipt=None)
                _, _, prior = Uninstall(home).check_reinstall()
                return dict(state='records-retained-after-uninstall', receipt=None,
                            operation=prior['operation'], next_action='manual-cleanup-or-restore', recommended_action='reinstall-and-preview',
                            message=ui_text('기록은 보존되어 있습니다. 같은 계정에 다시 설치한 뒤 완전 제거를 미리 보거나 매뉴얼의 수동 정리 절차를 확인하세요.',
                                            'Records are retained. Reinstall under the same account to preview complete removal, or see the manual cleanup steps.'))
            plan = self._plan(home, exclude)
        # These paths are informational: enumeration alone grants no ownership.
        previous_preparations = sorted(str(p) for p in self.root.parent.iterdir()
                                       if p.name.startswith(('Colvia-bootstrap-', 'Colvia-preparation-', 'Colvia-local-')) and p != current_preparation)
        # Leave room for detach effects and the notification transaction in
        # the final inventory, before publishing a maintenance fence.
        reserve = 3 if plan['notice'] else 0
        reserve += sum(3 * len(p['managed_paths']) + 2 for p in plan['projects'] if p['state'] == 'connected')
        try:
            size = len(canonical_bytes(plan))
        except RecordError as exc:
            if exc.code not in ('metadata-structure-limit','metadata-size-limit'):
                raise
            raise RecordError('purge-inventory-limit') from None
        require(size + 768 * reserve <= MAX_PLAN, 'purge-inventory-limit')
        blocked = any(p.get('pending_work') for p in plan['projects'])
        ready = not blocked and all(p['state'] != 'unavailable' for p in plan['projects'])
        state = 'purge-preview' if ready else 'purge-active-work' if blocked else 'purge-unavailable-folders'
        groups = {'project_databases': 0, 'backups': 0, 'runtime_files': 0, 'protected_tool_files': 0,
                  'dedicated_login_files': 0, 'other_account_files': 0}
        special = dict(links=0, read_only_files=0, read_only_directories=0)
        public_items = []
        additional = []
        scopes = {}
        managed_folder_counts = {}
        projects = {p['project'] for p in plan['projects']}
        for path, item in plan['nodes'].items():
            if item.get('additional'):
                if item['kind'] != 'directory':
                    groups['other_account_files'] += 1
                # A protected editing path can contain a real person's name.
                # Bind every descendant in the private plan, but show only
                # the directory and file count, including abandoned copies.
                # Group new directories under a registered project by
                # location, independently of which agent or checker made them.
                parts = path.split('/', 3)
                folder = '/'.join(parts[:3])
                parent = plan['nodes'][folder]
                if (len(parts) >= 3 and parts[0] == 'authorities' and parts[1] in projects
                        and parent.get('additional') and parent['kind'] == 'directory'):
                    scopes[folder] = scopes.get(folder, 0) + int(item['kind'] != 'directory')
                    if path != folder:
                        continue
                additional.append(path)
                public_items.append(path)
                continue
            top = path.split('/',1)[0]
            if top == 'authorities' and '/pseudonym-work/' in path + '/':
                if item['kind'] != 'directory' and not path.endswith('.lock'):
                    groups['pseudonym_files'] = groups.get('pseudonym_files', 0) + 1
                continue
            if path.startswith('knowledge-') and path.endswith('.json'):
                groups['knowledge_profiles'] = groups.get('knowledge_profiles', 0) + 1
                continue
            if top in DEDICATED_PROVIDER_HOMES and item['kind'] == 'directory' and item.get('read_only'):
                special['read_only_directories'] += 1
            parts = path.split('/', 3)
            folder = None
            if top == 'operations' and len(parts) > 1:
                folder = top
            elif top == 'authorities' and len(parts) == 4 and parts[2] == 'effects':
                folder = '/'.join(parts[:3])
            if folder is not None:
                managed_folder_counts[folder] = (managed_folder_counts.get(folder, 0)
                                                 + int(item['kind'] != 'directory'))
            elif top not in DEDICATED_PROVIDER_HOMES or path == top:
                public_items.append(path)
            if item['kind'] == 'directory':
                continue
            if top in DEDICATED_PROVIDER_HOMES:
                group = 'dedicated_login_files'
                special['links'] += int(item['kind'] == 'provider-link')
                special['read_only_files'] += int(item['kind'] == 'provider-read-only')
            elif top == PROTECTED_TOOL_CACHE:
                group = 'protected_tool_files'
            elif path.startswith('authorities/') and path.endswith('/state.sqlite3'):
                group = 'project_databases'
            elif path.startswith('backups/'):
                group = 'backups'
            elif path.startswith('runtime/slots/'):
                group = 'runtime_files'
            else:
                group = 'other_account_files'
            groups[group] += 1
        result = dict(state=state, operation=self.operation, projects=plan['projects'], account_file_counts=groups,
                      retained_preparation_paths=previous_preparations, permanent_account_items=sorted(public_items),
                      receipt=digest(plan) if ready else None)
        if managed_folder_counts:
            result['managed_folder_file_counts'] = dict(sorted(managed_folder_counts.items()))
            result['managed_folders_message'] = ui_text(
                'Colvia가 만든 파일은 이 폴더별로 개수를 표시합니다.',
                'The preview counts files created by Colvia in each of these folders.')
        if any(special.values()):
            result['dedicated_items'] = special
            result['dedicated_warning'] = ui_text(
                '전용 로그인 폴더의 읽기 전용 파일·폴더와 링크도 삭제합니다. 링크가 가리키는 곳은 따라가지 않습니다.',
                'Read-only files, folders and links in dedicated sign-in folders will also be removed. Link targets are not followed.')
        if additional:
            result['unrecorded_items'] = sorted(additional)
            result['unrecorded_warning'] = ui_text(
                '기타 항목도 삭제됩니다. 직접 넣은 파일이 포함될 수 있습니다. 필요한 항목은 승인 전에 관리 폴더 밖으로 옮기고 다시 미리 보세요.',
                'Other items will also be deleted, including any files you added. Move anything you need outside the management folder and preview again before approving.')
        if scopes:
            result['protected_folders'] = dict(sorted(scopes.items()))
            result['scope_warning'] = ui_text(
                '프로젝트 내부 사본은 폴더별 파일 수만 표시합니다. 수락하지 않은 편집 사본을 포함해 안의 파일을 모두 삭제합니다. 필요한 사본은 승인 전에 밖으로 보관하세요.',
                'Only file counts are shown for internal project copy folders. All contents, including unaccepted edits, will be deleted. Save any copies you need elsewhere before approving.')
        if plan.get('agent_skills') is not None:
            from ..agent_skills import removed_paths

            result['remove_agent_skills'] = removed_paths(plan['agent_skills'])
        if groups.get('pseudonym_files') or groups.get('knowledge_profiles'):
            copies = groups.get('pseudonym_files', 0)
            profiles = groups.get('knowledge_profiles', 0)
            result['removal_warning'] = ui_text(
                f'가명 관련 파일 {copies}개와 지식 검색 설정 {profiles}개가 삭제됩니다. 대응표와 기기 내 원복본은 기록 백업으로 복원할 수 없습니다. 필요한 원복본을 먼저 다른 곳에 저장하세요.',
                f'This removes {copies} pseudonym files and {profiles} knowledge profiles. Record backups cannot restore mappings or local restored copies. Save needed copies elsewhere first.')
        if blocked:
            from ..presentation import failure

            result.update(reason='uninstall-active-work', message=failure('uninstall-active-work'))
        return result

    def apply(self, receipt, *, resume=False, exclude=False, checkpoint=lambda _: None):
        require(type(receipt) is str and re.fullmatch('[a-f0-9]{64}', receipt), 'purge-receipt-invalid')
        return self._session(receipt if resume else None)._apply(receipt, resume, exclude, checkpoint)

    def _apply(self, receipt, resume, exclude, checkpoint):
        f, journal = self.files, self.journal
        approved = journal/'approved.json'
        done = journal.with_name(journal.name+'-'+receipt+'.done')
        if resume and present(done):
            return self._close(done, receipt)
        if not resume or not present(approved):
            self._initialize(receipt, resume, exclude, checkpoint)
        f.private_directory(journal)
        # The approved plan is also the operation lock. No anonymous empty lock
        # file can strand a half-created journal. Read its bytes before taking
        # the Windows lock because NTFS enforces byte-range locks for reads.
        proof = fingerprint(f, approved)
        plan = decode_canonical(read_record(f, approved, receipt))
        require(plan['version'] == 1 and plan['operation'] == self.operation and digest(plan) == receipt,
                'purge-review-changed')
        with f.exclusion(approved, timeout=1):
            from ..platforms.owned_install_files import _info
            require(_info(f, approved)['identity'] == live(f, proof['identity']), 'purge-journal-changed')
            result = self._continue(plan, receipt, checkpoint, resume)
            names = ('approved.json','final.json','retired.json')
            draft = pending_path(journal, receipt, 'completion')
            entries = {p.name for p in journal.iterdir()}
            require(entries - {draft.name} == set(names), 'purge-journal-changed')
            terminal = dict(receipt=receipt, result=result, directory=fingerprint(f, journal),
                            files={n:proof if n == 'approved.json' else fingerprint(f, journal/n) for n in names})
            publish(f, done, canonical_bytes(terminal), draft, checkpoint, 'completion', receipt)
        return self._close(done, receipt)

    def _initialize(self, receipt, resume, exclude, checkpoint):
        f, home = self.files, self._home()
        fence = self.root/MARKER
        marker = canonical_bytes(dict(purge=receipt, operation=self.operation))
        pending = pending_path(self.root, receipt, 'fence')
        approved = self.journal/'approved.json'
        require(not present(self.held), 'purge-installation-replaced')
        with ExitStack() as locks:
            self._locks(home, locks)
            require(not present(self.held), 'purge-installation-replaced')
            startup = {}
            for path in (pending, fence):
                if present(path):
                    require(resume and read_record(f, path, receipt) == marker, 'purge-other-operation')
                    startup[path.name] = fingerprint(f, path)
            require(len(startup) <= 1, 'purge-preparation-changed')
            require(not resume or bool(startup), 'purge-operation-not-started')
            fenced = MARKER in startup
            if present(self.journal):
                require(resume and fenced, 'purge-unconfirmed-journal')
                f.private_directory(self.journal)
                if present(approved):
                    return
                draft = pending_path(self.journal, receipt, 'approval')
                require(all(p == draft for p in self.journal.iterdir()), 'purge-journal-changed')
            # Before the first plan copy is durable, recover the missing exclude
            # choice solely by reproducing the receipt from the live account.
            plan = self._plan(home, True if resume else exclude, startup=startup)
            if resume and digest(plan) != receipt and all(p['state'] != 'excluded' for p in plan['projects']):
                plan['exclude_unavailable'] = False
            raw = canonical_bytes(plan)
            require(not any(p.get('pending_work') for p in plan['projects']), 'uninstall-active-work')
            require(digest(plan) == receipt and all(p['state'] != 'unavailable' for p in plan['projects']),
                    'purge-review-changed')
            require(len(raw) <= MAX_PLAN, 'purge-inventory-limit')
            if not fenced:
                publish(f, fence, marker, pending, checkpoint, 'fence', receipt)
                checkpoint('fenced')
            if not present(self.journal):
                f.create_directory(self.journal)
                checkpoint('journal-created')
            publish(f, approved, raw, pending_path(self.journal, receipt, 'approval'), checkpoint, 'approval', receipt)

    def _continue(self, plan, receipt, checkpoint, resume):
        f = self.files
        marker = canonical_bytes(dict(purge=receipt, operation=self.operation))
        final = self.journal/'final.json'
        retained_skills = []
        if not present(final) or (not present(self.held) and not present(self.journal/'retired.json')
                                      and present(self.root/MARKER) and read_record(f, self.root/MARKER, receipt) == marker):
            require(fingerprint(f, self.root) == plan['installation'] and not present(self.held),
                    'purge-installation-replaced')
            home = self._home()
            with ExitStack() as locks:
                self._locks(home, locks)
                fence = self.root/MARKER
                require(read_record(f, fence, receipt) == marker, 'purge-other-operation')
                if self.os_name == 'windows' or 'winget_registration' in plan:
                    require(registration_snapshot(self.root) == plan.get('winget_registration'),
                            'winget-registration-review-changed')
                setup = ProjectSetup(home, _registered_git_locked(home))
                additions = set()
                for n, row in enumerate(plan['projects']):
                    if row['state'] == 'connected':
                        additions.update(detach_approved(home, setup, row, 'purge-'+receipt[:24]+'-'+str(n), checkpoint))
                recorder = _recorder(home)
                if recorder:
                    recorder.disable_for_uninstall(self.operation, plan['notice'])
                nodes = inventory(home)
                # Carry only the original approval. check_tree reopens and
                # verifies every item before sealing the final inventory.
                for name, item in plan['nodes'].items():
                    if item.get('additional'):
                        require(name not in nodes, 'purge-account-item-changed')
                        nodes[name] = item
                mutable_dbs = set()
                for n, row in enumerate(plan['projects']):
                    if row['state'] != 'connected':
                        continue
                    authority = home.authority(row['project'])
                    base = 'authorities/'+row['project']
                    mutable_dbs.add(base+'/stores/'+authority.pointer_value()['generation']+'/state.sqlite3')
                if plan['notice']:
                    suffix = hashlib.sha256(('uninstall:'+self.operation).encode()).hexdigest()[:32]
                    area = 'operations/notice-'+suffix
                    additions.update((area, area+'/intent.json', area+'/completed.json'))
                unexpected = nodes.keys() - plan['nodes'].keys() - additions
                if unexpected:
                    with removal_item(min(unexpected)):
                        raise RecordError('purge-unapproved-new-item')
                for name, old in plan['nodes'].items():
                    now = nodes.get(name)
                    if name in mutable_dbs or (plan['notice'] and name == 'notice-registration.json'):
                        require(now is not None and (name == 'notice-registration.json' or
                                now['identity'] == old['identity']), 'purge-records-replaced')
                    else:
                        with removal_item(name):
                            require(old == now, 'purge-account-item-changed')
                check_tree(self.root, f, dict(nodes, **{MARKER:fingerprint(f, fence)}), resume=resume)
                raw = canonical_bytes(dict(receipt=receipt, nodes=nodes))
                require(len(raw) <= MAX_PLAN, 'purge-inventory-limit')
                if present(final):
                    require(read_record(f, final, receipt) == raw, 'purge-final-list-changed')
                else:
                    publish(f, final, raw, pending_path(self.journal, receipt, 'inventory'), checkpoint, 'inventory', receipt)
                    checkpoint('inventory-saved')
                from ..agent_skills import remove_reviewed

                retained_skills = remove_reviewed(home, plan.get('agent_skills'))
                publish(f, fence, canonical_bytes(dict(purge=receipt, inventory=digest(decode_canonical(raw)))),
                        pending_path(self.journal, receipt, 'seal'), checkpoint, 'seal', receipt, replace=marker)
        saved = decode_canonical(read_record(f, final, receipt))
        require(saved['receipt'] == receipt, 'purge-final-list-changed')
        seal = canonical_bytes(dict(purge=receipt, inventory=digest(saved)))
        retired = self.journal/'retired.json'
        if not present(retired):
            base = self.held if present(self.held) else self.root
            require(fingerprint(f, base) == plan['installation'] and read_record(f, base/MARKER, receipt) == seal,
                    'purge-final-list-changed')
            fence_node = fingerprint(f, base/MARKER)
        else:
            retirement = decode_canonical(read_record(f, retired, receipt))
            require(retirement['inventory'] == digest(saved) and retirement['receipt'] == receipt,
                    'purge-final-list-changed')
            fence_node = retirement['fence']
        nodes = dict(saved['nodes'], **{MARKER:fence_node})
        if not present(self.held) and not present(retired):
            parked = {self._claim_path(n).name for n in _WINDOWS_LOCKS
                      if self.os_name == 'windows' and n in nodes}
            require({p.name for p in self.journal.iterdir()} - parked == {'approved.json','final.json'},
                    'purge-journal-changed')
            with ExitStack() as locks:
                if self.os_name == 'windows':
                    self._park_windows_locks(nodes, locks, checkpoint)
                else:
                    self._locks(self._home(), locks)
                require(fingerprint(f, self.root) == plan['installation'] and read_record(f, self.root/MARKER, receipt) == seal,
                        'purge-installation-replaced')
                visible = dict(nodes)
                if self.os_name == 'windows':
                    for name in _WINDOWS_LOCKS:
                        visible.pop(name, None)
                check_tree(self.root, f, visible, resume=resume)
                identity = plan['installation']['identity']
                if 'winget_registration' in plan:
                    remove_registration(self.root, plan.get('winget_registration'))
                    checkpoint('winget-registration-removed')
                f.publish_directory(self.root, self.held, identity if self.os_name=='windows' else live(f, identity[:2]))
                f.sync_directory(self.root.parent)
            checkpoint('retired')
        seal = canonical_bytes(dict(receipt=receipt, inventory=digest(saved), fence=fence_node))
        if not present(retired):
            require(fingerprint(f, self.held) == plan['installation'], 'purge-installation-replaced')
            visible = dict(nodes)
            if self.os_name == 'windows':
                for name in _WINDOWS_LOCKS:
                    if name in visible:
                        require(fingerprint(f,self._claim_path(name)) == visible.pop(name), 'purge-lock-replaced')
            check_tree(self.held, f, visible, resume=resume)
            publish(f, retired, seal, pending_path(self.journal, receipt, 'retirement'), checkpoint, 'retirement', receipt)
        require(read_record(f, retired, receipt) == seal, 'purge-retirement-changed')
        if present(self.held):
            require(fingerprint(f, self.held) == plan['installation'], 'purge-installation-replaced')
            remaining = check_tree(self.held, f, nodes, partial=True)
            def order(name):
                # Keep project DBs, backups, then the admission fence until last.
                return (name == MARKER, name.split('/')[0] in ('authorities','backups'),
                        -name.count('/'), name)
            # Claim each exact object in the owner's private operation directory.
            # Recheck its identity and bytes *after* the exclusive move, before
            # deleting, so a swapped-in path cannot authorize erasing a new file.
            journal_identity = f.directory_identity(self.journal)
            for name in sorted(nodes, key=order):
                with removal_item(name,self.held):
                    path = self.held/name
                    claimed = self._claim_path(name)
                    if name in remaining:
                        require(not present(claimed) and fingerprint(f, path, nodes[name]) == nodes[name],
                                'purge-account-item-changed')
                        if self.os_name == 'windows':
                            from ..storage.windows import local_path
                            with f.api.ancestors(path), f.api.ancestors(claimed):
                                f.api.ok(f.api.MoveFileExW(local_path(path), local_path(claimed), 8))
                        else:
                            from ..platforms.exclusive import rename
                            with ExitStack() as handles:
                                descriptors = []
                                for parent in (path.parent,self.journal):
                                    fd = os.open(parent, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                                    handles.callback(os.close, fd)
                                    if parent == self.journal:
                                        expected = journal_identity
                                    elif parent == self.held:
                                        expected = live(f, plan['installation']['identity'][:2])
                                    else:
                                        expected = live(f, nodes[parent.relative_to(self.held).as_posix()]['identity'][:2])
                                    require([os.fstat(fd).st_dev,os.fstat(fd).st_ino] == expected,
                                            'purge-parent-changed')
                                    descriptors.append(fd)
                                rename(descriptors[0],path.name,descriptors[1],claimed.name)
                        checkpoint('claimed')
                with removal_item(claimed.name,self.journal):
                    if present(claimed):
                        kind = nodes[name]['kind']
                        if self.os_name == 'windows' and (kind == 'provider-link' or nodes[name].get('read_only')):
                            require(name.split('/',1)[0] in DEDICATED_PROVIDER_HOMES and '/' in name,
                                    'purge-account-item-changed')
                            windows_provider_leaf(f,claimed,kind,delete=nodes[name],journal=journal_identity)
                        else:
                            require(fingerprint(f, claimed, nodes[name]) == nodes[name], 'purge-account-item-changed')
                            if kind == 'directory':
                                claimed.rmdir()
                            else:
                                claimed.unlink()
                        f.sync_directory(self.journal)
                        if name.endswith('/state.sqlite3'):
                            checkpoint('after-db')
            with removal_item('.',self.held):
                self.held.rmdir()
            f.sync_directory(self.held.parent)
        result = dict(state='account-removed', excluded=[p for p in plan['projects'] if p['state']=='excluded'])
        if retained_skills:
            result['retained_agent_skills'] = retained_skills
        return result

    def _close(self, done, receipt):
        f, journal = self.files, self.journal
        terminal = decode_canonical(read_record(f, done, receipt))
        require(terminal['receipt'] == receipt, 'purge-completion-changed')
        if present(journal):
            require(fingerprint(f, journal) == terminal['directory'], 'purge-journal-changed')
            names = ('final.json','retired.json','approved.json')
            require(set(names) == set(terminal['files']) and
                    {p.name for p in journal.iterdir()} <= set(names), 'purge-journal-changed')
            for name in names:
                path = journal/name
                if present(path):
                    require(fingerprint(f, path) == terminal['files'][name], 'purge-journal-changed')
                    path.unlink()
                    f.sync_directory(journal)
            journal.rmdir()
            f.sync_directory(journal.parent)
        done.unlink()
        f.sync_directory(done.parent)
        return terminal['result']
