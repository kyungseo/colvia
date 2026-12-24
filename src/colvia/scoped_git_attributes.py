"""Narrow attribute evidence for scoped Git's raw-byte file effects."""

from hashlib import sha256
import os
from pathlib import Path
import re

from .adapters.git import read_file
from .codec import RecordError, require

_REFUSED = 'scoped-git-attribute-or-ignore-unsupported'
_POLICY_LIMIT = 4 * 1024 * 1024
_STAGE = re.compile(rb'100644 ([0-9a-f]{40}|[0-9a-f]{64}) 0\t([^\0]+)')
_ATTRIBUTE = re.compile(rb'[A-Za-z0-9_.-]{1,128}')
_LINGUIST = {'linguist-language', 'linguist-generated', 'linguist-vendored'}
# Git's text heuristic counts BS, HT, FF and ESC as printable. CR and
# LF are checked independently, including a trailing bare CR.
_NONPRINTING = bytes((*range(8),11,*range(14,27),*range(28,32),127))
_TEXT_CONTROL = re.compile(b'['+re.escape(_NONPRINTING)+b']')


class AttributeRefusal(RecordError):
    def __init__(self, path, attribute, *, code=_REFUSED, expected_eol=None):
        super().__init__(code)
        self.path = path
        self.attribute = attribute
        self.expected_eol = expected_eol


class UnsupportedAttribute(AttributeRefusal):
    """An effective unsupported setting, not a failed or inconsistent query."""


def _attribute_rows(raw, names, *, effective_query=False):
    rows = raw.split(b'\0')
    require(rows[-1:] == [b''] and (len(rows)-1) % 3 == 0, _REFUSED)
    selected = {name.encode('utf-8'):name for name in names}
    effective = {}
    unsupported = None
    for path, raw_name, raw_value in zip(rows[:-1:3], rows[1:-1:3], rows[2:-1:3], strict=True):
        require(path in selected and _ATTRIBUTE.fullmatch(raw_name) is not None, _REFUSED)
        name = raw_name.decode('ascii')
        attrs = effective.setdefault(selected[path],{})
        require(name not in attrs,_REFUSED)
        if name == 'text':
            supported = raw_value in (b'auto',b'set')
        elif name == 'eol':
            supported = raw_value in (b'lf',b'crlf')
        else:
            supported = name in _LINGUIST
        if not supported and unsupported is None:
            unsupported = selected[path],name
        try:
            attrs[name] = raw_value.decode('utf-8')
        except UnicodeDecodeError:
            raise AttributeRefusal(selected[path],name) from None
    for path, attrs in effective.items():
        # Git prints the boolean set and string value "set" identically.
        # Explicit eol gives both forms the same conversion action.
        if attrs.get('text') == 'set' and 'eol' not in attrs:
            unsupported = unsupported or (path,'text')
    if unsupported:
        refusal = UnsupportedAttribute if effective_query else AttributeRefusal
        raise refusal(*unsupported)
    return effective


def _attribute_paths(names):
    paths = {'.gitattributes'}
    for name in names:
        parts = name.split('/')[:-1]
        paths.update('/'.join([*parts[:length],'.gitattributes']) for length in range(1,len(parts)+1))
    return sorted(paths)


def _worktree_sources(root, names):
    result = {}
    remaining = _POLICY_LIMIT
    for name in names:
        try:
            raw = read_file(root/name,remaining)
        except FileNotFoundError:
            result[name] = None
        else:
            remaining -= len(raw)
            result[name] = sha256(raw).hexdigest()
    return result


def _index_sources(git, names, *, literal_paths):
    options = ('--literal-pathspecs',) if literal_paths else ()
    raw = git(*options,'ls-files','--stage','-z','--',*names,limit=_POLICY_LIMIT)
    rows = raw.split(b'\0')
    require(rows[-1:] == [b''], _REFUSED)
    wanted = {name.encode('utf-8'):name for name in names}
    known = {}
    for row in rows[:-1]:
        match = _STAGE.fullmatch(row)
        require(match is not None and match[2] in wanted and wanted[match[2]] not in known, _REFUSED)
        known[wanted[match[2]]] = match[1].decode('ascii')
    return known


def attribute_sources(topology, names):
    # A directory in place of this file can be silently ignored by Git.
    info_dirs = {Path(topology.common.path),Path(topology.gitdir.path)}
    overrides = [bool(read_file(folder/'info'/'attributes',_POLICY_LIMIT,missing=b'')) for folder in info_dirs]
    working = _worktree_sources(Path(topology.root.path),_attribute_paths(names))
    return any(overrides),working


def attribute_evidence(git, topology, base, names):
    """Bind the allowed effective attributes without invoking Git conversion."""
    options = ('check-attr','-z','--all')
    raw = git(*options,'--',*names,limit=_POLICY_LIMIT)
    overrides,working = attribute_sources(topology,names)
    effective = _attribute_rows(raw,names,effective_query=True)
    if not effective:
        return None

    # Git's tree view can still see info/attributes.
    require(not overrides, _REFUSED)
    source_names = sorted(working)
    extended = any(attrs != {'text':'auto'} for attrs in effective.values())
    staged = _index_sources(git,source_names,literal_paths=extended)
    local_options = ('-c','core.attributesFile='+os.devnull,*options)

    def isolated(*source):
        raw = git(*local_options,*source,'--',*names,limit=_POLICY_LIMIT,isolate_attributes=True)
        return _attribute_rows(raw,names)

    def compare(actual):
        for path in sorted(effective.keys() | actual.keys()):
            expected, observed = effective.get(path,{}), actual.get(path,{})
            for attribute in sorted(expected.keys() | observed.keys()):
                if expected.get(attribute) != observed.get(attribute):
                    raise AttributeRefusal(path,attribute)

    compare(isolated('--source='+base))
    if extended:
        compare(isolated())
        compare(isolated('--cached'))
        require(_index_sources(git,source_names,literal_paths=True) == staged,_REFUSED)
    require(attribute_sources(topology,names) == (False,working), _REFUSED)
    # Leave the original version 1 evidence bytes intact for existing plans.
    if not extended:
        return {'version':1,'paths':sorted(effective),'checkout_sources':working,'index_sources':staged}
    return {'version':2,'paths':effective,'checkout_sources':working,'index_sources':staged}


def explicit_line_endings(evidence):
    if evidence is None or evidence['version'] == 1:
        return {}
    return {path:attrs['eol'] for path,attrs in evidence['paths'].items() if 'eol' in attrs}


def require_line_endings(changed, expected, *, preimage=False):
    for name in sorted(changed.keys() & expected.keys()):
        raw, ending = changed[name], expected[name]
        remainder = raw.replace(b'\r\n',b'') if ending == 'crlf' else raw
        if b'\r' in remainder or (ending == 'crlf' and b'\n' in remainder):
            code = 'scoped-git-eol-preimage-mismatch' if preimage else 'scoped-git-eol-mismatch'
            raise AttributeRefusal(name,'eol',code=code,expected_eol=ending)
        if _TEXT_CONTROL.search(raw):
            num_control = len(raw)-len(raw.translate(None,_NONPRINTING))
            printable = len(raw)-raw.count(b'\r')-raw.count(b'\n')-num_control
            if b'\0' in raw or (printable >> 7) < num_control-raw.endswith(b'\x1a'):
                raise AttributeRefusal(name,'eol',code='scoped-git-eol-text-required',expected_eol=ending)
