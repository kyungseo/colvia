"""Version and release highlights from the selected, signed runtime slot."""
from hashlib import sha256
import re
from unicodedata import category

from ..codec import RecordError, decode_canonical, require
from ..storage.sqlite import _token


HIGHLIGHTS_PATH = 'lib/colvia/release-highlights.json'
NOTES = 'https://github.com/colvia/downloads/releases'
VERSION = re.compile(r'[0-9]+[.][0-9]+[.][0-9]+(?:-[0-9A-Za-z-]+(?:[.][0-9A-Za-z-]+)*)?')
COMMON_070 = (
    ('기존 프로젝트 연결과 Work·검토판을 이어서 사용할 수 있습니다.',
     'Continue using your existing project connections, Works and reviews.'),
    ('중단된 Work를 열어 파일 상태, 검토판과 다음 행동을 확인할 수 있습니다.',
     'Reopen a stopped Work to see file status, available reviews and the next action.'),
)
PLATFORM_070 = {
    'macos': ('연결 폴더에서 프로젝트 실행기의 knowledge open으로 기본 브라우저에 포털을 열 수 있습니다.',
              'Run knowledge open from the connected project to open the portal in your default browser.'),
    'windows': ('같은 설치 경로와 공급자가 확인되면 다음 Work 전에 업데이트된 Git을 다시 검증합니다. 공급을 확인할 수 없으면 교체 등록 안내를 따르세요.',
                'Before the next Work, Colvia verifies an updated Git from the same provider at the same path. Follow the replacement registration steps if the source cannot be verified.'),
}


def package_highlights(release, os_name, architecture):
    """Short bilingual excerpts of the release notes for this package."""
    if release != '0.7.0':
        return None
    rows = COMMON_070 + (PLATFORM_070[os_name],)
    return dict(release=release, os=os_name, architecture=architecture,
                highlights={tag: [row[i] for row in rows] for i, tag in enumerate(('ko', 'en'))})


def _manifest(home, pointer):
    slot = pointer['slot']
    _token(slot)
    folder = home.slots.root / 'slots' / slot
    home.files.private_directory(folder)
    raw = home.files.read(folder / 'manifest.json', 4 * 1024 * 1024)
    require(sha256(raw).hexdigest() == pointer['manifest_sha256'], 'slot-manifest-mismatch')
    value = decode_canonical(raw)
    require((value['os'], value['architecture']) == (home.os_name, home.architecture),
            'slot-platform-unavailable')
    return folder, value


def _version(manifest):
    value = manifest['release']
    require(type(value) is str and VERSION.fullmatch(value) is not None
            and type(manifest['sequence']) is int and manifest['sequence'] > 0,
            'release-display-version-unavailable')
    return dict(release=value, sequence=manifest['sequence'])


def _highlights(home, folder, manifest):
    entry = next((row for row in manifest['inventory'] if row['path'] == HIGHLIGHTS_PATH), None)
    if entry is None:
        return {}
    raw = home.files.read(folder / HIGHLIGHTS_PATH, 8192)
    require(len(raw) == entry['size'] and sha256(raw).hexdigest() == entry['sha256'],
            'release-highlights-mismatch')
    value = decode_canonical(raw)
    require(type(value) is dict and set(value) == {'release', 'os', 'architecture', 'highlights'}
            and all(value[k] == manifest[k] for k in ('release', 'os', 'architecture')),
            'release-highlights-mismatch')
    lines = value['highlights']
    require(type(lines) is dict and set(lines) == {'ko', 'en'}
            and all(type(items) is list and 2 <= len(items) <= 3
                    and all(type(item) is str and 0 < len(item) <= 240
                            and not any(category(ch).startswith('C') for ch in item) for item in items)
                    for items in lines.values())
            and len(lines['ko']) == len(lines['en']), 'release-highlights-invalid')
    return lines


def read_completion(home, plan):
    """Read the confirmed result without contacting the release server."""
    with home.files.exclusion(home.slots.root / 'runtime.lock', shared=True):
        _, selection = home.slots.selection()
        if (selection['selected'] != plan['target'] or home.files.exists(home.root / 'native-update.json')
                or home.files.exists(home.root / 'notice-app.pending')):
            return None
        try:
            folder, manifest = _manifest(home, selection['selected'])
            installed = _version(manifest)
        except (OSError, RecordError, KeyError, TypeError):
            return None
        try:
            _, old_manifest = _manifest(home, plan['before']['selected'])
            previous = _version(old_manifest)
        except (OSError, RecordError, KeyError, TypeError):
            previous = None
        try:
            highlights = _highlights(home, folder, manifest)
        except (OSError, RecordError, KeyError, TypeError):
            highlights = {}
        return dict(previous=previous, installed=installed, highlights=highlights,
                    release_notes_url=NOTES + '/tag/v' + installed['release'])


def print_completion(completion):
    installed = completion['installed']['release']
    previous = completion['previous']
    print(f"{previous['release']} → {installed} 업데이트 완료"
          if previous is not None else f"Colvia {installed} 업데이트 완료")
    for item in completion['highlights'].get('ko', ()):
        print(f"• {item}")
    print("공식 릴리스 노트 " + completion['release_notes_url'])
