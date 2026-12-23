"""Recognize shared instructions without claiming them as a local installation."""
from hashlib import sha256
import os
import stat

from .adapters.git import read_file
from .codec import require
from .platforms.project_launcher import project_block
from .ui_language import ui_text

LIMIT = 1024 * 1024
MARK = b'<!-- colvia:managed:'
START = MARK + b'start -->'
END = MARK + b'end -->'
BOM = b'\xef\xbb\xbf'


def read_guide(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and
            not getattr(st, 'st_file_attributes', 0) & 1024, 'guide-needs-regular-file')
    require(st.st_size <= LIMIT, 'guide-size-limit')
    data = read_file(path, LIMIT)
    require(b'\0' not in data, 'guide-encoding')
    return data


def suffix(before, block, os_name):
    before = before or b''
    data = project_block(block, os_name)
    if START + b'\n\n' not in data:  # existing guide versions
        return (b'\n' if before and not before.endswith(b'\n') else b'') + data
    newline = b'\r\n' if before.endswith(b'\r\n') or b'\n' not in before.replace(b'\r\n', b'') and b'\r\n' in before else b'\n'
    prior = before.replace(b'\r\n', b'\n')
    count = 0 if not prior or prior.endswith(b'\n\n') else 1 if prior.endswith(b'\n') else 2
    return newline * count + data.replace(b'\n', newline)


def _section(data):
    if data.count(MARK) != 2 or data.count(START) != 1 or data.count(END) != 1:
        return None
    first = data.index(START)
    last = data.index(END) + len(END)
    left = data.rfind(b'\n', 0, first) + 1
    if not left and data.startswith(BOM):
        left = len(BOM)
    indent = data[left:first]
    if indent not in (b'', b'  ') or last <= first:
        return None
    tail = data[last:]
    nl = b'\r\n' if tail.startswith(b'\r\n') else b'\n'
    if tail and not tail.startswith(nl):
        return None
    lines = data[left:last].replace(b'\r\n', b'\n').split(b'\n')
    if not all(line.startswith(indent) for line in lines if line):
        return None
    lines = [line[len(indent):] for line in lines]
    if lines[1:2] == [b''] and lines[-2:-1] == [b'']:
        lines = [lines[0], *lines[2:-2], lines[-1]]
    return data[:left], b'\n'.join(lines), tail[len(nl):], nl


def recognized(data: bytes) -> bool:
    from .project_setup import LEGACY_BLOCK, PORTAL_BLOCK, PREVIOUS_BLOCK, SIGNED_BLOCK, BLOCK
    section = _section(data)
    return section is not None and any(
        section[1] == _section(project_block(block, platform))[1]
        for block in (LEGACY_BLOCK, PORTAL_BLOCK, PREVIOUS_BLOCK, SIGNED_BLOCK, BLOCK)
        for platform in ('macos', 'windows'))


def remove_formatted(current, installed):
    code = 'detach-entry-edited-or-ambiguous'
    seen, expected = _section(current), _section(installed)
    require(seen and expected and seen[1] == expected[1] and recognized(installed), code)
    prefix, _, rest, nl = seen
    # Only reclaim the exact separator we inserted. Never normalize team text.
    separator = expected[0]
    if separator:
        count = separator.count(b'\n')
        for ending in (b'\r\n', b'\n'):
            gap = ending * count
            if gap and prefix.endswith(gap) and not (ending == b'\n' and prefix[:-len(gap)].endswith(b'\r')):
                prefix = prefix[:-len(gap)]
                break
    if prefix and rest and not prefix.endswith((b'\n', b'\r')) and not rest.startswith((b'\n', b'\r')):
        prefix += nl
    return prefix + rest


def verify_shared(plan):
    from pathlib import Path
    for name, digest in plan.get('shared', {}).items():
        require(name in ('AGENTS.md', 'CLAUDE.md'), 'connect-review-changed')
        data = read_guide(Path(plan['root']) / name)
        require(data and sha256(data).hexdigest() == digest, 'connect-review-changed')


def notices(root, shared, long_guide, git):
    notes = []
    if shared:
        notes.append(ui_text('기존 공유 안내를 그대로 쓰고 연결을 해제해도 남겨 둡니다.',
                             'Existing shared instructions will stay in place, including after disconnection.'))
    if long_guide or os.path.lexists(root / 'AGENTS.override.md'):
        notes.append(ui_text('별도 지침이나 긴 파일 때문에 Codex가 안내를 읽지 못할 수 있습니다. 연결 후 프로젝트 최상위에서 Colvia 사용을 요청하세요.',
                             'An override or a long file may hide instructions from Codex. Ask to use Colvia at the project root after connecting.'))
    if git:
        notes.append(ui_text('이 기기용 실행 파일(colvia 또는 colvia.cmd)은 커밋 대상에서 빼세요.',
                             'Leave the local launcher (colvia or colvia.cmd) out of commits.'))
    return ' '.join(notes)
