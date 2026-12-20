"""Account-local, explicitly chosen registration of the verified connection Skill."""
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4

from .codec import RecordError, canonical_bytes, decode_canonical, require
from .platforms.owned_install_files import checked_capture, move, present, saved_capture
from .ui_language import ui_text

ASSET = 'agent-skills/colvia-connect/SKILL.md'
RECORD = 'agent-skills.json'
DESTINATIONS = ('.agents', '.claude')
LIMIT = 16384
_STAGE = re.compile(r'\.colvia-connect-[0-9a-f]{32}\Z')
_FILE_STAGE = re.compile(r'\.colvia-skill-[0-9a-f]{32}\Z')
_ERROR = 'agent-skills-ownership-unverified'


def profile_for(home):
    from .updates.purge import standard_account

    standard_account(home.root, home.os_name)
    if home.os_name == 'windows':
        from .platforms.windows_paths import user_profile

        return Path(user_profile())
    import pwd

    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def verified_skill(home, pointer):
    from .storage.sqlite import _token

    _token(pointer['slot'])
    folder = home.slots.root/'slots'/pointer['slot']
    raw = home.files.read(folder/'manifest.json', 4*1024*1024)
    require(sha256(raw).hexdigest() == pointer['manifest_sha256'], 'slot-manifest-mismatch')
    manifest = decode_canonical(raw)
    found = [item for item in manifest['inventory'] if item['path'] == ASSET]
    if not found:
        return None
    require(len(found) == 1, _ERROR)
    item = found[0]
    body = home.files.read(folder/ASSET, LIMIT)
    require(item['kind'] == 'regular' and item['mode'] == '100644' and
            item['size'] == len(body) and sha256(body).hexdigest() == item['sha256'] and
            body.startswith(b'---\nname: colvia-connect\n'),_ERROR)
    return body


class AgentSkills:
    def __init__(self, home, *, profile=None):
        self.home, self.files = home, home.files
        self.profile = profile_for(home) if profile is None else profile
        self.record = home.root/RECORD

    def directory(self, target):
        require(target in DESTINATIONS, _ERROR)
        return self.profile/target/'skills'/'colvia-connect'

    def _read(self):
        try:
            raw = self.files.read(self.record,LIMIT)
        except FileNotFoundError:
            return None, {'version':1,'choice':'unset','targets':{}}
        state = decode_canonical(raw)
        require(type(state) is dict and set(state) == {'version','choice','targets'} and
                state['version']==1 and state['choice'] in ('enabled','declined') and
                type(state['targets']) is dict and state['targets'].keys() <= set(DESTINATIONS),_ERROR)
        for entry in state['targets'].values():
            require(type(entry) is dict and set(entry) <= {'directory','file','publish','next'} and
                    {'directory','file'} <= set(entry) and
                    not ('next' in entry and 'publish' in entry),_ERROR)
            require(type(entry['directory']) is dict and entry['directory'].get('kind') == 'directory' and
                    (entry['file'] is None or type(entry['file']) is dict and
                     entry['file'].get('kind') == 'file'), _ERROR)
            if 'publish' in entry:
                require(type(entry['publish']) is str and _STAGE.fullmatch(entry['publish']),_ERROR)
            if entry.get('next') is not None:
                pending=entry['next']
                require(type(pending) is dict and set(pending)=={'stage','file'} and
                        type(pending['stage']) is str and _FILE_STAGE.fullmatch(pending['stage']) and
                        type(pending['file']) is dict and pending['file'].get('kind') == 'file', _ERROR)
        return raw,state

    def _save(self, raw, state):
        new=canonical_bytes(state)
        if raw is None:
            self.files.create(self.record,new)
        elif new!=raw:
            self.files.replace(self.record,new,raw,limit=LIMIT)
        return new

    def _capture(self, path, *previous):
        try:
            info = path.lstat()
            require(not stat.S_ISREG(info.st_mode) or info.st_size <= LIMIT, _ERROR)
            return saved_capture(self.files, path, *previous)
        except FileNotFoundError:
            return None

    def _safe_parent(self, path):
        if hasattr(self.files,'api'):
            from .platforms.windows_codex_search import observe_acl
            api=self.files.api
            with api.ancestors(path),api.opened(path) as handle:
                require(api.state(handle,path)['directory'],_ERROR)
                observe_acl(api,handle)
        else:
            for parent in (path,*path.parents):
                require(not parent.is_symlink(),_ERROR)
            info=path.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid() and
                    not info.st_mode & 0o022,_ERROR)

    def _parents(self, target, *, create=False):
        folder=self.directory(target)
        for parent in (self.profile/target,folder.parent):
            if create and not present(parent):
                self.files.create_directory(parent)
            self._safe_parent(parent)

    def _remove_file(self, path, node, directory):
        raw=self.files.read(path,LIMIT)
        require(node['kind']=='file' and len(raw)==node['size'] and
                sha256(raw).hexdigest()==node['sha256'],_ERROR)
        directory = checked_capture(self.files, path.parent, directory, _ERROR)
        node = checked_capture(self.files, path, node, _ERROR)
        self.files.remove_failed_check_input(path,raw,node['identity'],
                                            directory['identity'] if hasattr(self.files,'api') else directory['identity'][:2])

    def _status(self, state):
        rows=[]
        for name in DESTINATIONS:
            directory=self.directory(name)
            item=state['targets'].get(name)
            try:
                for parent in (self.profile/name, directory.parent):
                    if present(parent):
                        self._safe_parent(parent)
                exists=present(directory)
                if item is None:
                    status='conflict' if exists else 'absent'
                elif 'publish' in item or 'next' in item:
                    status='pending'
                elif not exists:
                    status='absent'
                elif self._capture(directory, item['directory'])!=item['directory']:
                    status='preserved'
                else:
                    file=self._capture(directory/'SKILL.md', item['file'])
                    status='absent' if file is None else 'registered' if file==item['file'] else 'preserved'
            except (OSError,RecordError):
                status='preserved'
            rows.append({'path':str(directory/'SKILL.md'),'state':status})
        return {'choice':state['choice'],'locations':rows}

    def status(self):
        return self._status(self._read()[1])

    def _publish(self, folder, row):
        prepared=folder.with_name(row['publish'])
        if not present(folder):
            require(self._capture(prepared, row['directory'])==row['directory'] and
                    self._capture(prepared/'SKILL.md', row['file'])==row['file'],_ERROR)
            identity = checked_capture(self.files, prepared, row['directory'], _ERROR)['identity']
            self.files.publish_directory(prepared, folder, identity if hasattr(self.files, 'api') else identity[:2])
            self.files.sync_directory(folder.parent)
        require(not present(prepared) and self._capture(folder, row['directory'])==row['directory'] and
                self._capture(folder/'SKILL.md', row['file'])==row['file'],_ERROR)
        del row['publish']

    def _finish_change(self,folder,row):
        require(self._capture(folder, row['directory'])==row['directory'],_ERROR)
        leaf=folder/'SKILL.md'
        pending=row['next']
        desired=None if pending is None else pending['file']
        live=self._capture(leaf, row['file'], desired)
        stage=None if pending is None else folder/pending['stage']
        if live!=desired:
            require(live is None or live==row['file'],_ERROR)
            if stage is not None:
                require(self._capture(stage, desired)==desired,_ERROR)
            if live is not None:
                self._remove_file(leaf, live, row['directory'])
            if stage is not None:
                identity = checked_capture(self.files, folder, row['directory'], _ERROR)['identity']
                move(self.files, stage, leaf, checked_capture(self.files, stage, desired, _ERROR),
                     parent_identities={folder: identity if hasattr(self.files, 'api') else identity[:2]})
        require(self._capture(leaf, desired)==desired and (stage is None or not present(stage)),_ERROR)
        row['file']=desired
        del row['next']

    def _sync_one(self, target, state, raw, body, checkpoint, *, explicit):
        folder=self.directory(target)
        row=state['targets'].get(target)
        if row is not None and explicit and not present(folder) and 'publish' not in row:
            # Explicit enable can restore a removed directory. An automatic
            # refresh leaves a directory removed by the account owner alone.
            del state['targets'][target]
            raw = self._save(raw, state)
            row = None
        if row is not None:
            self._parents(target)
            if 'publish' in row:
                stage = folder.with_name(row['publish'])
                if (not present(folder) and self._capture(stage, row['directory']) == row['directory']
                        and not any(stage.iterdir())):
                    # Approved removal may already have deleted the staged file.
                    self._remove_empty_stage(stage, row['directory'])
                    del state['targets'][target]
                    row = None
                else:
                    self._publish(folder, row)
                raw = self._save(raw, state)
            if row is not None and 'next' in row:
                pending = row['next']
                live = self._capture(folder/'SKILL.md', row['file'])
                if (pending is not None and not present(folder/pending['stage'])
                        and live in (None, row['file'])):
                    # A removed stage contains no bytes to publish. Rebuild only
                    # after the live directory is rechecked below.
                    del row['next']
                else:
                    self._finish_change(folder, row)
                raw = self._save(raw, state)
        if row is None:
            self._parents(target, create=True)
            # An empty private folder can be reused after complete removal.
            # Never claim a pre-existing file or a directory with other contents.
            if present(folder):
                directory = self._capture(folder)
                require(directory['kind'] == 'directory' and not any(folder.iterdir()), _ERROR)
                row = {'directory': directory, 'file': None}
                state['targets'][target] = row
                raw = self._save(raw, state)
            else:
                stage = folder.with_name('.colvia-connect-' + uuid4().hex)
                self.files.create_directory(stage)
                self.files.create(stage/'SKILL.md', body)
                row = {'publish': stage.name, 'directory': self._capture(stage),
                       'file': self._capture(stage/'SKILL.md')}
                state['targets'][target] = row
                raw = self._save(raw, state)
                checkpoint(target, 'prepare')
                self._publish(folder, row)
                return self._save(raw, state)
        require(self._capture(folder, row['directory'])==row['directory'],_ERROR)
        leaf=folder/'SKILL.md'
        live=self._capture(leaf, row['file'])
        require(live is None or live==row['file'],_ERROR)
        if live is not None and live['sha256'] == sha256(body).hexdigest():
            return raw
        stage = folder/('.colvia-skill-' + uuid4().hex)
        self.files.create(stage, body)
        row['next'] = {'stage': stage.name, 'file': self._capture(stage)}
        raw=self._save(raw,state)
        checkpoint(target,'prepare')
        self._finish_change(folder,row)
        return self._save(raw,state)

    def reconcile(self, body, *, choice=None, checkpoint=lambda *_:None):
        """Caller holds management and runtime locks. Each target can resume separately."""
        raw,state=self._read()
        if choice is not None:
            require(choice in ('enabled','declined'),_ERROR)
            state['choice']=choice
            raw=self._save(raw,state)
        if state['choice']=='unset':
            return self._status(state)
        if state['choice'] == 'declined' or body is None:
            plan = self.removal_plan()
            if plan is not None:
                self.remove_reviewed(plan)
                for target, entry in tuple(state['targets'].items()):
                    try:
                        self._parents(target)
                        folder = self.directory(target)
                        parent = folder.with_name(entry['publish']) if 'publish' in entry else folder
                        if self._capture(parent, entry['directory']) != entry['directory']:
                            continue
                        stage = entry.get('next')
                        if present(parent/'SKILL.md') or (stage and present(folder/stage['stage'])):
                            continue
                        if 'publish' in entry:
                            self._remove_empty_stage(parent, entry['directory'])
                            del state['targets'][target]
                        else:
                            state['targets'][target] = {'directory': entry['directory'], 'file': None}
                        raw = self._save(raw, state)
                    except (OSError, RecordError):
                        raw, state = self._read()
            return self._status(state)
        errors=set()
        for target in DESTINATIONS:
            try:
                raw = self._sync_one(target, state, raw, body, checkpoint, explicit=choice == 'enabled')
            except (OSError,RecordError):
                errors.add(target)
                raw,state=self._read()
        value=self._status(state)
        for name,row in zip(DESTINATIONS,value['locations'],strict=True):
            if name in errors:
                row['state']='preserved'
        return value

    def _remove_empty_stage(self, path, directory):
        # Only an unpublished, identity-bound directory uses this path.
        if any(path.iterdir()):
            return
        if hasattr(self.files, 'api'):
            from .storage.windows import local_path

            api = self.files.api
            with api.ancestors(path):
                require(self._capture(path, directory) == directory, _ERROR)
                api.ok(api.RemoveDirectoryW(local_path(path)))
        else:
            from .platforms.posix import open_directory

            parent = open_directory(path.parent)
            try:
                require(self._capture(path, directory) == directory, _ERROR)
                os.rmdir(path.name, dir_fd=parent)
            finally:
                os.close(parent)
        self.files.sync_directory(path.parent)

    def removal_plan(self):
        raw, state = self._read()
        if not state['targets']:
            return None
        planned = []
        for target, entry in state['targets'].items():
            folder = self.directory(target)
            candidates = [(folder/'SKILL.md', entry['file'])]
            if 'publish' in entry:
                candidates.append((folder.with_name(entry['publish'])/'SKILL.md', entry['file']))
            if pending := entry.get('next'):
                candidates.extend(((folder/pending['stage'], pending['file']),
                                   (folder/'SKILL.md', pending['file'])))
            try:
                self._parents(target)
            except (OSError, RecordError):
                continue
            for path, node in candidates:
                try:
                    if (node is not None and self._capture(path.parent, entry['directory']) == entry['directory']
                            and self._capture(path, node) == node):
                        planned.append({'target': target, 'directory': path.parent.name,
                                        'file': path.name, 'parent': entry['directory'], 'node': node})
                except (OSError, RecordError):
                    continue
        return {'profile': str(self.profile), 'record_sha256': sha256(raw).hexdigest(), 'entries': planned}

    def remove_reviewed(self, plan):
        require(plan['profile'] == str(self.profile), _ERROR)
        try:
            raw, _ = self._read()
            current = raw is not None and sha256(raw).hexdigest() == plan['record_sha256']
        except (OSError, RecordError):
            current = False
        if not current:
            return removed_paths(plan)
        retained = []
        for item in plan['entries']:
            folder = self.directory(item['target'])
            parent, name = item['directory'], item['file']
            require(type(parent) is str and type(name) is str and
                    ((parent == folder.name and (name == 'SKILL.md' or _FILE_STAGE.fullmatch(name))) or
                     (_STAGE.fullmatch(parent) and name == 'SKILL.md')), _ERROR)
            path = folder.with_name(parent)/name
            try:
                if not present(path):
                    continue
                self._parents(item['target'])
                require(self._capture(path.parent, item['parent']) == item['parent'] and self._capture(path, item['node']) == item['node'], _ERROR)
                self._remove_file(path, item['node'], item['parent'])
            except (OSError, RecordError):
                retained.append(str(path))
        return retained


def first_connection_intro():
    return (
        ui_text('채팅에서 바로 연결하기(권장)', 'Connect from chat (recommended)'),
        ui_text('한 번 등록하면 새 폴더의 채팅에서 “이 폴더를 Colvia에 연결해 줘”라고 말할 수 있습니다. '
                '매번 설치 위치를 설명할 필요가 줄어듭니다.',
                'Register once, then ask “Connect this folder to Colvia” from a new folder’s chat. '
                'You can spend less time explaining where Colvia is installed.'),
        ui_text('같은 연결 Skill을 이 계정의 Codex와 Claude Code 두 위치에 추가합니다. '
                '폴더 연결은 매번 미리보기와 승인을 거칩니다.',
                'Adds the same connection Skill to the two account locations for Codex and Claude Code. '
                'Every folder connection still requires a preview and approval.'),
    )


def manage(entry, args):
    from .presentation import display_path

    home = entry.home
    service = AgentSkills(home)
    status = service.status()
    action = args.action
    if action == 'offer':
        if status['choice'] != 'unset' or args.json or not sys.stdin.isatty() or not sys.stdout.isatty():
            return status
        print(*first_connection_intro(), sep='\n')
        for row in status['locations']:
            print(display_path(row['path']))
        prompt = ui_text('이 계정에 추가할까요? [y/n, Enter로 나중에 선택] ',
                         'Add it for this account? [y/n, Enter to decide later] ')
        while True:
            try:
                answer = input(prompt).strip().lower()
            except (EOFError, KeyboardInterrupt):
                return dict(status, offered=True)
            if not answer:
                return dict(status, offered=True)
            if answer in ('y', 'n'):
                break
            print(ui_text('응답을 읽을 수 없습니다. 영문 키보드로 y 또는 n을 입력하세요. Enter를 누르면 나중에 선택합니다.',
                          'Enter y or n on an English keyboard. Press Enter to decide later.'))
        action = 'enable' if answer == 'y' else 'disable'
    if action == 'status':
        return status
    with home.files.exclusion(home.root/'management.lock'), entry.lease.hold():
        # Another installer may have saved the choice while the prompt was open.
        if args.action == 'offer' and (status := service.status())['choice'] != 'unset':
            return status
        if action == 'disable':
            return service.reconcile(None, choice='declined')
        body = verified_skill(home, entry.lease.selection['selected'])
        require(body is not None, 'agent-skill-unavailable')
        return service.reconcile(body, choice='enabled')


def after_activation(home, result, *, locked=False):
    from contextlib import nullcontext

    management=nullcontext() if locked else home.files.exclusion(home.root/'management.lock')
    runtime=nullcontext() if locked else home.files.exclusion(home.slots.root/'runtime.lock',shared=True)
    try:
        if not present(home.root/RECORD):
            return
        with management, runtime:
            service=AgentSkills(home)
            pointer=home.slots.selection()[1]['selected']
            result['agent_skills']=service.reconcile(verified_skill(home,pointer))
    except (OSError,RecordError):
        result['agent_skills']={'state':'preserved'}


def removal_plan(home):
    return AgentSkills(home).removal_plan() if present(home.root/RECORD) else None


def remove_reviewed(home, plan):
    return AgentSkills(home).remove_reviewed(plan) if plan is not None else []


def removed_paths(plan):
    if plan is None:
        return []
    service_path=Path(plan['profile'])
    return [str(service_path/row['target']/'skills'/row['directory']/row['file']) for row in plan['entries']]


def render_status(value, home):
    states={
        'registered':('등록됨','Registered'), 'absent':('비어 있음','Absent'),
        'conflict':('기존 Skill 보존','Existing Skill kept'),
        'pending':('재시도 필요','Pending; retry'),
        'preserved':('변경 또는 소유권 확인 필요','Kept. Check ownership or changes.'),
    }
    choice={'unset':('선택 대기','Choice available'),'enabled':('사용 선택','Enabled'),
            'declined':('사용 안 함','Disabled')}
    if value['choice'] == 'unset' and not value.get('offered'):
        yield from first_connection_intro()
    yield ui_text(*choice[value['choice']])
    from .presentation import display_path

    if not value.get('offered'):
        for row in value['locations']:
            yield f"{ui_text(*states[row['state']])} · {display_path(row['path'])}"
    if value['choice'] != 'enabled':
        yield ui_text('Colvia 설치는 완료됐습니다. 이 선택을 건너뛰고 설치된 도구로 직접 연결할 수 있습니다.',
                      'Colvia is installed. You can skip this choice and connect using the installed tools.')
        yield ui_text('나중에 첫 연결 Skill을 사용하려면 아래 명령을 실행하세요.',
                      'Run the command below to use the connection Skill later.')
        action = 'offer' if value['choice'] == 'unset' else 'enable'
        if home.os_name == 'windows':
            executable = str(home.root/'bin'/'colvia-manage.exe').replace("'", "''")
            yield f"& '{executable}' agent-skills {action}"
        else:
            from shlex import quote

            yield f"{quote(str(home.root/'bin'/'colvia-manage'))} agent-skills {action}"
