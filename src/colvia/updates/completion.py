"""Version and release highlights from the selected, signed runtime slot."""
from hashlib import sha256
import re
from unicodedata import category

from ..codec import RecordError, decode_canonical, require
from ..storage.sqlite import _token
from ..ui_language import ui_language


HIGHLIGHTS_PATH = 'lib/colvia/release-highlights.json'
NOTES = 'https://github.com/colvia/downloads/releases'
VERSION = re.compile(r'[0-9]+[.][0-9]+[.][0-9]+(?:-[0-9A-Za-z-]+(?:[.][0-9A-Za-z-]+)*)?')
WORK_070 = {
    'macos': ('Codex와 Claude Code에서 같은 프로젝트를 열고, 새 대화에서도 진행 중인 Work와 검토판을 이어서 볼 수 있습니다.',
              'Open the same project in Codex or Claude Code to pick up an ongoing Work and its review in a new chat.'),
    'windows': ('Codex와 Claude Code의 보호 Work는 승인된 범위에서 별도 사본으로 작업합니다. 검토하고 수락한 변경만 원본 Git 프로젝트에 반영됩니다.',
                'Protected Work in Codex and Claude Code edits a separate copy within the approved scope. Only changes you review and accept are applied to your Git project.'),
}
PSEUDONYM_070 = {
    'macos': ('Claude Code에 문서를 맡기기 전에 가명과 가림을 확인하세요. 원하는 결과판 하나를 골라 이 기기에 원복본을 저장할 수 있습니다.',
              'Review pseudonyms and masks before sharing a document with Claude Code. Choose a reviewed version and save its restored copy on this device.'),
    'windows': ('Codex에 문서를 맡기기 전에 가명과 가림을 확인하세요. 원하는 결과판 하나를 골라 이 기기에 원복본을 저장할 수 있습니다.',
                'Review pseudonyms and masks before sharing a document with Codex. Choose a reviewed version and save its restored copy on this device.'),
}
KNOWLEDGE_070 = (
    '지식 포털에서 프로젝트 문서의 본문을 검색하고, 일치한 원문과 수락한 검토판, 다음 Work를 찾아보세요.',
    'Search the full text of project documents in the knowledge portal, open the matching source, and find accepted reviews and follow-up Works.',
)


READINESS_071 = (
    '폴더를 연결하기 전에 각 도구가 일반 보호 Work와 가명 사본을 지원하는지 미리보기에서 따로 확인할 수 있습니다.',
    'Before connecting a folder, check which tools support standard protected Work and which support pseudonymized copies.',
)
MASKS_071 = (
    '사본에서 일부 비밀번호와 토큰을 자동으로 가립니다. 값의 범위가 모호하면 ‘가림 추천’에서 가릴 곳을 선택하세요.',
    'Colvia masks some passwords and tokens in copies. When a value is unclear, choose what to hide under “Suggested masks”.',
)
WINDOWS_WORK_071 = (
    'Windows에서 새 작업의 기본 방식이 0.7.0의 보호 Work에서 일반 Work로 바뀌었습니다. 일반 Work는 수락 전에 프로젝트 파일을 직접 편집합니다. 원본을 유지하려면 편집 전에 보호 Work를 요청하세요.',
    'On Windows, the default for new edits has changed from protected Work in 0.7.0 to ordinary Work. Ordinary Work edits project files directly before you accept. To keep originals unchanged, request protected Work before editing starts.',
)
WINDOWS_COPY_071 = (
    '이제 Claude Code에도 가명 사본을 맡길 수 있습니다. 연결 미리보기에서 도구별로 일반 보호 Work와 가명 사본의 준비 상태를 각각 확인하세요. Claude Code 로그인이 필요하면 Claude Pro 또는 Max 개인 계정을 사용하세요.',
    'Claude Code now supports pseudonymized copies. In the connection preview, check each tool’s readiness for standard protected Work and copies separately. If prompted, sign in to Claude Code with a personal Claude Pro or Max account.',
)
MAC_STARTUP_071 = (
    'Mac에서 재시동 후에도 가명 Work를 시작할 수 있도록 Claude Code가 각 Work의 전용 임시 폴더를 사용합니다.',
    'On Mac, Claude Code now uses a separate temporary folder for each pseudonymized Work so it can start after a restart.',
)


TRANSITION_072 = (
    '이제 새 버전의 설치 파일을 다른 저장소에서도 받을 수 있습니다. Colvia가 서명된 다운로드 주소와 파일을 확인합니다.',
    'Colvia can now get updates from another storage location. It verifies the signed download address and the package.',
)
NEXT_072 = (
    '0.7.0이나 0.7.1에서 갱신했다면 업데이트를 한 번 더 확인하세요. 0.7.2보다 새 버전이 있으면 이어서 설치할 수 있습니다.',
    'If you updated from 0.7.0 or 0.7.1, check for updates again. You can then install a newer version if one is available.',
)


def package_highlights(release, os_name, architecture):
    """Short bilingual excerpts of the release notes for this package."""
    if release == '0.7.0':
        rows = (WORK_070[os_name], PSEUDONYM_070[os_name], KNOWLEDGE_070)
    elif release == '0.7.1':
        rows = (WINDOWS_WORK_071 if os_name == 'windows' else READINESS_071, MASKS_071)
        if os_name == 'macos':
            rows += (MAC_STARTUP_071,)
        elif os_name == 'windows':
            rows += (WINDOWS_COPY_071,)
    elif release == '0.7.2':
        rows = (TRANSITION_072, NEXT_072)
    else:
        return None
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
    version = f"{previous['release']} → {installed}" if previous is not None else f"Colvia {installed}"
    language = ui_language()
    print(f"{version} 업데이트 완료" if language == "ko" else f"{version} update complete")
    for item in completion['highlights'].get(language, ()):
        print(f"• {item}")
    label = "공식 릴리스 노트 " if language == "ko" else "Official release notes "
    print(label + completion['release_notes_url'])
