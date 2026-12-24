"""Private, versioned evidence for observed, mixed-use project configuration.

Only *known display fields* may disappear from the comparison. Unknown data is
opaque and significant. No values, field names or parser messages in receipts.
"""
import hashlib
import json
import re
from xml.etree import ElementTree as ET

from .codec import RecordError, require


def family(path):
    if path == '.idea/workspace.xml':
        return 'project'
    if path == '.vscode/settings.json':
        return 'editor'
    if path.endswith('.code-workspace') and not any(p.startswith('.') for p in path.split('/')):
        return 'workspace'
    return None


class _Number(str):
    """Retain spelling. False, 0, 0.0 and '0' are different settings."""


def _invalid(*_):
    raise ValueError()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError()
    return obj


def _jsonc(text):
    # Never strip comments inside strings or join tokens across comments.
    pieces = []
    start = i = 0
    while i < len(text):
        if text[i] == '"':
            _, i = json.decoder.scanstring(text, i + 1)
        elif text.startswith(('//', '/*'), i):
            pieces.append(text[start:i])
            pieces.append(' ')
            if text[i+1] == '*':
                i = text.index('*/', i + 2) + 2
            else:
                while i < len(text) and text[i] not in '\r\n':
                    i += 1
            start = i
        else:
            i += 1
    text = ''.join(pieces) + text[start:]
    chars = list(text)
    i = 0
    last = ''
    while i < len(text):
        c = text[i]
        if c == '"':
            _, i = json.decoder.scanstring(text, i + 1)
        else:
            if c == ',' and last and last not in '[{,:':
                j = i + 1
                while j < len(text) and text[j] in ' \t\r\n':
                    j += 1
                if j < len(text) and text[j] in ']}':
                    chars[i] = ' '
            i += 1
        if c not in ' \t\r\n':
            last = c
    obj = json.loads(''.join(chars), object_pairs_hook=_unique, parse_int=_Number,
                     parse_float=_Number, parse_constant=_invalid)
    if type(obj) is not dict:
        raise ValueError()
    return obj


def _number(value):
    return type(value) is _Number and re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?', value)


def _display(key, value):
    if key in ('editor.fontSize', 'editor.lineHeight', 'editor.tabSize', 'editor.letterSpacing'):
        return _number(value)
    if key in ('editor.minimap.enabled', 'editor.renderControlCharacters', 'editor.folding',
               'editor.guides.indentation', 'workbench.statusBar.visible'):
        return type(value) is bool
    if key == 'editor.rulers':
        return type(value) is list and all(_number(n) for n in value)
    choices = {'editor.wordWrap': ('on', 'off', 'bounded', 'wordWrapColumn'),
               'editor.renderWhitespace': ('none', 'all', 'boundary', 'trailing', 'selection'),
               'editor.lineNumbers': ('on', 'off', 'relative', 'interval'),
               'workbench.sideBar.location': ('left', 'right')}
    return type(value) is str and value in choices.get(key, ())


def _settings(obj, *, languages=True):
    result = {}
    for key, value in obj.items():
        if languages and re.fullmatch(r'(?:\[[a-zA-Z0-9_+.-]+\])+', key) and type(value) is dict:
            value = _settings(value, languages=False)
            if not value:
                continue
        if not _display(key, value):
            result[key] = value
    return result


def _typed(value, depth=0):
    if depth > 96:
        raise ValueError()
    if type(value) is dict:
        return ['object', [(k, _typed(v, depth+1)) for k, v in value.items()]]
    if type(value) is list:
        return ['array', [_typed(v, depth+1) for v in value]]
    return ['number' if type(value) is _Number else 'scalar', value]


def _window(node):
    if node.tag not in ('state', 'screen', 'location', 'size') or (node.text or '').strip():
        return False
    for k, v in node.attrib.items():
        if k in ('x','y','width','height','timestamp'):
            if not re.fullmatch(r'-?[0-9]+', v):
                return False
        elif k in ('maximized','full-screen'):
            if v not in ('true','false'):
                return False
        elif k != 'key' or node.tag != 'state':
            return False
    return all(child.tag != 'state' and _window(child) and not (child.tail or '').strip()
               for child in node)


def _inert(component):
    if component.tag != 'component' or set(component.attrib) != {'name'}:
        return False
    name = component.get('name')
    if name == 'PropertiesComponent' and not len(component):
        try:
            data = json.loads(component.text or '{}', object_pairs_hook=_unique)
        except ValueError:
            return False
        return type(data) is dict and set(data) <= {'selected'} and all(type(v) is str for v in data.values())
    if (component.text or '').strip() or any((node.tail or '').strip() for node in component):
        return False
    if name == 'WindowStateProjectService':
        return all(_window(node) for node in component)
    if name == 'ProjectViewState':
        return all(node.tag == 'option' and set(node.attrib) == {'name','value'}
                   and node.get('name') in ('hideEmptyMiddlePackages','showLibraryContents','flattenPackages')
                   and node.get('value') in ('true','false') and not len(node) and not node.text
                   for node in component)
    if name == 'ProjectView':
        return all(node.tag == 'path' and not node.attrib and not (node.text or '').strip()
                   and all(item.tag == 'item' and set(item.attrib) <= {'type','name'}
                           and not len(item) and not item.text and not (item.tail or '').strip()
                           for item in node) for node in component)
    if name == 'FileEditorManager':
        return all(node.tag == 'provider' and set(node.attrib) <= {'selected'}
                   and node.get('selected') in (None,'true','false') and not len(node) and not node.text
                   for node in component)
    if name == 'ChangeListManager':
        return all(node.tag == 'change' and set(node.attrib) <= {'beforePath','afterPath'}
                   and not len(node) and not node.text for node in component)
    return False


def _project(text):
    if ('<!DOCTYPE' in text or '<!ENTITY' in text or '\x00' in text or 'xmlns' in text
            or '<?' in re.sub(r'^<\?xml\s+[^?]*\?>', '', text)
            or re.match(r'^<\?xml[^?]*encoding\s*=', text, re.I)
            and not re.match(r'''^<\?xml[^?]*encoding\s*=\s*['"]utf-8['"]''', text, re.I)):
        raise ValueError()
    root = ET.fromstring(text)
    if root.tag != 'project' or set(root.attrib) - {'version'} or (root.text or '').strip():
        raise ValueError()
    kept = []
    for node in root:
        if (node.tail or '').strip():
            raise ValueError()
        if not _inert(node):
            node.tail = None
            kept.append(ET.tostring(node, encoding='unicode'))
    return [root.get('version'), kept] if kept or root.get('version') not in ('4', None) else []


def projection(path, raw):
    """None means no separation proof. Only the original bytes remain valid."""
    from .bodies import BATCH_BYTES
    if len(raw) > BATCH_BYTES:
        return None
    try:
        text = raw.decode('utf-8-sig')
        kind = family(path)
        if kind == 'project':
            body = _project(text)
        elif kind in ('workspace', 'editor'):
            obj = _jsonc(text)
            if kind == 'editor':
                obj = _settings(obj)
            elif type(obj.get('settings')) is dict:
                obj['settings'] = _settings(obj['settings'])
                if not obj['settings']:
                    del obj['settings']
            body = _typed(obj) if obj else []
        else:
            return None
        return json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode()
    except (ValueError, RecursionError, OverflowError, ET.ParseError):
        return None


def _read(root, entry):
    import errno
    from .bodies import BATCH_BYTES
    from .adapters.git import read_file
    if entry['kind'] != 'regular' or entry['mode'] != '100644' or entry['size'] > BATCH_BYTES:
        return None
    try:
        raw = read_file(root / entry['path'], entry['size'])
    except OSError as exc:
        if not isinstance(exc, (FileNotFoundError, NotADirectoryError)) and exc.errno != errno.ELOOP:
            raise
        raise RecordError('workspace-observation-changed') from exc
    except RecordError as exc:
        if exc.code not in ('unsafe-metadata-file', 'metadata-file-limit','metadata-file-changed'):
            raise
        raise RecordError('workspace-observation-changed') from exc
    require(hashlib.sha256(raw).hexdigest() == entry['sha256'], 'workspace-observation-changed')
    return projection(entry['path'], raw)


def _fingerprint(path, original, body):
    # Domain separation, not encryption. The baseline already holds the full
    # file hash. Do not derive independent hashes for low-entropy fields.
    prefix = b'configuration-v1\0' + path.encode() + b'\0' + bytes.fromhex(original)
    return hashlib.sha256(prefix + body).hexdigest()


def capture(root, entries, scope):
    evidence = {}
    for entry in entries:
        path = entry['path']
        if family(path) and entry['kind'] == 'regular' and path not in scope:
            body = _read(root, entry)
            if body is not None:
                digest = entry['sha256']
                evidence[path] = [digest, _fingerprint(path, digest, body)]
    return evidence


def validate(evidence):
    require(type(evidence) is dict and evidence, 'invalid-typed-payload')
    for path, pair in evidence.items():
        require(type(path) is str and family(path) and type(pair) is list and len(pair) == 2
                and all(type(x) is str and re.fullmatch('[0-9a-f]{64}', x) for x in pair),
                'invalid-typed-payload')


def compare(root, path, old, new, evidence):
    if old == new:
        return
    require(all(e is None or e['kind'] == 'regular' and e['mode'] == '100644'
                for e in (old,new)), 'outside-scope-change')
    previous = evidence.get(path)
    if old is not None:
        require(previous and previous[0] == old.get('sha256'), 'outside-scope-change')
    # Absence is equivalent only to a purely presentational file.
    body = _read(root, new) if new is not None else b'[]'
    require(body is not None, 'outside-scope-change')
    if old is None:
        require(body == b'[]', 'outside-scope-change')
    else:
        require(_fingerprint(path, previous[0], body) == previous[1], 'outside-scope-change')
