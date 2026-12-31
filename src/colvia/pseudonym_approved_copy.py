"""Private, immutable inputs to replay one owner-approved Work copy.

The Word reading stays beside the original. Only the approved text can be
delivered, and only after current name, masking and Work checks pass again.
"""
from hashlib import sha256

from .codec import METADATA_LIMIT, RecordError, canonical_bytes, decode_canonical, require
from .pseudonym_limits import COPY_LIMIT


APPROVED = 'approved.txt'
WORD = 'approved-word.json'
CHANGED = 'scoped-git-pseudonym-preview-changed'
_SECTION_KINDS = ('word-paragraph', 'table', 'block', 'footnote', 'endnote')


def _sha(data):
    return sha256(data).hexdigest()


def encode_word(driver):
    if driver.source_type != '.docx':
        return None
    text, kind, notes, _, notices, sections = driver._extracted
    require(kind == 'txt' and not notes, CHANGED)
    # A compact line map stays within the existing metadata budget even
    # when a short paragraph begins on almost every line.
    locations = ''.join(f'{line}:{_SECTION_KINDS.index(tag)}:{number}\n'
                        for line, (tag, number) in sorted(sections.items()))
    return canonical_bytes({
        'source_sha256': _sha(driver.source), 'language': driver.language,
        'text': text, 'locations': locations,
        'notices': [[key, count, list(where)] for key, count, where in notices],
    })


def decode_word(raw, source_sha256):
    from ._copydesk.engine.copy_names import validate_text
    from ._copydesk.engine.copy_office import EXTRACTED_TEXT_LIMIT, LABELS, VISIBLE_OMISSIONS

    obj = decode_canonical(raw)
    require(type(obj) is dict and obj.keys() ==
            {'source_sha256', 'language', 'text', 'locations', 'notices'}
            and obj['source_sha256'] == source_sha256 and obj['language'] in ('ko', 'en')
            and type(obj['text']) is str and 0 < len(obj['text'].encode()) <= EXTRACTED_TEXT_LIMIT
            and type(obj['locations']) is str and type(obj['notices']) is list, CHANGED)
    text = obj['text']
    validate_text(text)
    line_count = text.count('\n') + 1
    sections = {}
    previous = 0
    for location in obj['locations'].splitlines():
        fields = location.split(':')
        require(len(fields) == 3 and all(v.isascii() and v.isdigit() and len(v) <= 10 for v in fields), CHANGED)
        line, kind, number = map(int, fields)
        require(previous < line <= line_count and kind < len(_SECTION_KINDS), CHANGED)
        sections[line] = _SECTION_KINDS[kind], number
        previous = line
    notices = []
    for item in obj['notices']:
        require(type(item) is list and len(item) == 3, CHANGED)
        key, count, where = item
        require(type(key) is str and key in LABELS and type(count) is int and count > 0
                and type(where) is list and len(where) <= 30, CHANGED)
        for label in where:
            require(type(label) is str, CHANGED)
            validate_text(label)
        notices.append((key, count, tuple(where)))
    omissions = any(key in VISIBLE_OMISSIONS for key, _, _ in notices)
    return obj['language'], (text, 'txt', {}, omissions, tuple(notices), sections)


def bind(grant, approval):
    """Attach the exact bytes to the immutable grant before publication."""
    require(type(approval.preview) is str, CHANGED)
    preview = approval.preview.encode()
    require(0 < len(preview) <= COPY_LIMIT, CHANGED)
    grant.update(approved_copy_version=1, preview_sha256=_sha(preview))
    if grant.get('source_type') == '.docx':
        require(type(approval.word) is bytes, CHANGED)
        decode_word(approval.word, grant['source_sha256'])
        grant['approved_word_sha256'] = _sha(approval.word)
    else:
        require(approval.word is None, CHANGED)
    return preview, approval.word


def read_approved(files, root, grant):
    """A missing or altered file is never a reason to fall back to a new reading."""
    if 'approved_copy_version' not in grant:
        return None, None
    try:
        preview = files.read(root / APPROVED, COPY_LIMIT)
        require(0 < len(preview) <= COPY_LIMIT and _sha(preview) == grant['preview_sha256'], CHANGED)
        word = None
        if 'approved_word_sha256' in grant:
            word = files.read(root / WORD, METADATA_LIMIT)
            require(_sha(word) == grant['approved_word_sha256'], CHANGED)
        return preview, word
    except FileNotFoundError:
        raise RecordError(CHANGED) from None
