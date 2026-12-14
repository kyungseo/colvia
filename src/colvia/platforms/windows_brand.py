"""Pinned copies of the existing Colvia Windows brand assets."""
from hashlib import sha256
from pathlib import Path

NOTICE_ICON_SHA256 = '7a61eea1f03fdccb583483ece7fe6e54686787972215c7cbc423c3cfdbfdeecd'
NOTICE_ICON = NOTICE_ICON_SHA256 + '.png'
NOTICE_ICON_MEMBER = 'lib/colvia/_brand/notice.png'
WINDOW_ICON_SHA256 = 'c6b6bbb4d68a272b3bcf3e0dc02c8352fdfbdd34b6526b5a4fbeba0ed8b2afe0'
WINDOW_ICON_MEMBER = 'lib/colvia/_brand/colvia.ico'


def window_icon():
    path = Path(__file__).resolve().parents[1] / '_brand' / 'colvia.ico'
    try:
        with path.open('rb') as stream:
            raw = stream.read(16 * 1024)
    except OSError:
        return ''
    return str(path) if sha256(raw).hexdigest() == WINDOW_ICON_SHA256 else ''
