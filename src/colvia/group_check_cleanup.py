"""Current invocation only. An inspection result and disposal are separate."""
from contextvars import ContextVar
from functools import wraps
import os
import select
import stat

from .codec import RecordError, require
from .ui_language import ui_text

_notices = ContextVar('group_check_copies', default=None)


def report(fn):
    @wraps(fn)
    def measured(*args, **kwargs):
        notices = []
        token = _notices.set(notices)
        try:
            result = fn(*args, **kwargs)
            return dict(result, retained_check_copies=notices) if notices else result
        except (RecordError, OSError) as exc:
            if notices:
                exc.retained_check_copies = notices
            raise
        finally:
            _notices.reset(token)
    return measured


def retained(root, reason):
    reports = _notices.get()
    if reports is not None:
        reports[:] = [entry for entry in reports if entry['copy'] != root.name]
        if reason:
            reports.append(dict(copy=root.name, reason=reason))


def message(items):
    reasons = {item['reason'] for item in items}
    if 'incomplete' in reasons:
        why = ui_text('임시 검사 사본 정리를 마치지 못했습니다.', 'Cleanup of a temporary check copy was incomplete.')
    elif 'changed' in reasons:
        why = ui_text('내용이나 위치가 달라진 검사 사본을 남겼습니다.', 'A check copy was kept because its contents or location changed.')
    else:
        why = ui_text('모든 하위 작업의 종료를 확인할 수 없어 검사 사본을 남겼습니다.',
                      'A check copy was kept because not all child processes could be confirmed closed.')
    return why + ' ' + ui_text('검사 결과를 따로 확인하세요. 작업이 끝났는지 확실하지 않다면 사본을 지우지 마세요. 반영 중인 파일과 복구용 원본은 그대로 두세요.',
                               'Check the result separately. Keep the copy if a task may still be using it. Leave staged files and recovery originals in place.')


class ExitWatch:
    """Subscribe before sandbox-exec can read its policy and start the check."""
    def __init__(self):
        self.queue = None

    def arm(self, pid):
        try:
            self.queue = select.kqueue()
            event = select.kevent(pid, filter=select.KQ_FILTER_PROC,
                                  flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                  fflags=select.KQ_NOTE_FORK | select.KQ_NOTE_EXIT)
            if self.queue.control([event], 1, 0):
                self.close()
        except (OSError, ValueError, AttributeError):
            self.close()

    def close(self):
        if self.queue is not None:
            self.queue.close()
            self.queue = None

    def drained(self, pid):
        if self.queue is None:
            return False
        try:
            events = self.queue.control([], 2, 0)
            if len(events) != 1:
                return False
            item = events[0]
            if (item.ident != pid or item.filter != select.KQ_FILTER_PROC or
                    item.flags & select.KQ_EV_ERROR or not item.fflags & select.KQ_NOTE_EXIT
                    or item.fflags & select.KQ_NOTE_FORK or self.queue.control([], 1, 0)):
                return False
            try:
                os.killpg(pid, 0)
            except ProcessLookupError:
                return True
        except (OSError, ValueError):
            pass
        return False


def _stamp(info):
    if stat.S_ISDIR(info.st_mode):
        return info.st_dev, info.st_ino, info.st_mode, info.st_uid
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'group-check-directory-changed')
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def mac_snapshot(root, parts):
    from .platforms.posix import open_directory
    directories = {'.', '.colvia-check-tmp'}
    files = set()
    for entry in parts[5]:
        if entry['kind'] == 'regular':
            files.add(entry['path'])
            directories.update(p.as_posix() for p in (root / entry['path']).relative_to(root).parents)
    tree = {}
    fd = open_directory(root)
    try:
        for rel, dirs, names, current in os.fwalk('.', dir_fd=fd, follow_symlinks=False):
            name = os.path.normpath(rel)
            require(name in directories, 'group-check-directory-changed')
            tree[name] = _stamp(os.fstat(current))
            for item in names:
                path = os.path.normpath(os.path.join(rel, item))
                require(path in files, 'group-check-directory-changed')
                tree[path] = _stamp(os.stat(item, dir_fd=current, follow_symlinks=False))
            for item in dirs:
                path = os.path.normpath(os.path.join(rel, item))
                require(path in directories and stat.S_ISDIR(os.stat(item, dir_fd=current, follow_symlinks=False).st_mode),
                        'group-check-directory-changed')
        require(tree.keys() == directories | files, 'group-check-directory-changed')
        return tree
    finally:
        os.close(fd)


def mac_remove(root, before):
    """Walk only the recorded entries. Never recursively delete a new subtree."""
    from .platforms.posix import open_directory
    parent = open_directory(root.parent)
    try:
        def remove(fd, name, key):
            stamp = before[key]
            def verify():
                require(_stamp(os.stat(name, dir_fd=fd, follow_symlinks=False)) == stamp,
                        'group-check-directory-changed')
            verify()
            if not stat.S_ISDIR(stamp[2]):
                os.unlink(name, dir_fd=fd)
                return
            current = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=fd)
            try:
                require(_stamp(os.fstat(current)) == stamp, 'group-check-directory-changed')
                for child in children.get(key, ()):
                    remove(current, os.path.basename(child), child)
                verify()
                os.rmdir(name, dir_fd=fd)
            finally:
                os.close(current)
        children = {}
        for key in before:
            if key != '.':
                children.setdefault(os.path.dirname(key) or '.', []).append(key)
        remove(parent, root.name, '.')
    finally:
        os.close(parent)
