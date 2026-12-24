"""Approval-bound snapshot of explicitly named, existing Windows Prettier inputs."""
import json
from hashlib import sha256
from pathlib import Path

from ..codec import RecordError, require
from ..scoped_git_records import LIMIT, TOTAL_LIMIT, scoped_paths

_ERROR = 'scoped-git-node-inputs-invalid'
_PREFIX = 'node_modules/prettier/'
_SHIM = 'node_modules/.bin/prettier.cmd'
_MANIFEST_LIMIT = 32*1024
_FILES_LIMIT = 128
_REQUIRED = {_PREFIX+'package.json', _PREFIX+'bin/prettier.cjs'}


def _unique(items):
    fields = dict(items)
    require(len(fields)==len(items),_ERROR)
    return fields


def declared(raw):
    require(len(raw)<=_MANIFEST_LIMIT,_ERROR)
    try:
        document = json.loads(raw,object_pairs_hook=_unique)
    except (UnicodeError,ValueError,RecursionError):
        raise RecordError(_ERROR) from None
    require(type(document) is dict and set(document)=={'version','files'} and
            type(document['version']) is int and document['version']==1,_ERROR)
    data = document['files']
    require(type(data) is dict and len(data)<=_FILES_LIMIT and _REQUIRED<=set(data),_ERROR)
    scoped_paths(data)
    require(all(path == _SHIM or path.startswith(_PREFIX) for path in data),_ERROR)
    require(all(type(value) is str and len(value)==64 and
                all(character in '0123456789abcdef' for character in value)
                for value in data.values()),_ERROR)
    return data


def collect(declared_files, read):
    projected = {}
    total = 0
    for name,expected in declared_files.items():
        remaining = min(LIMIT,TOTAL_LIMIT-total)
        raw = read(name,remaining)
        require(len(raw)<=remaining,'scoped-git-total-bytes')
        require(sha256(raw).hexdigest()==expected,'scoped-git-node-inputs-changed')
        total += len(raw)
        projected[name] = raw
    try:
        package = json.loads(projected[_PREFIX+'package.json'],object_pairs_hook=_unique)
    except (UnicodeError,ValueError,RecursionError):
        raise RecordError(_ERROR) from None
    require(type(package) is dict and package.get('name')=='prettier' and
            package.get('bin') in ('./bin/prettier.cjs',{'prettier':'./bin/prettier.cjs'}),_ERROR)
    return projected


def collect_windows(root, declared_files, *, files=None):
    from .windows_observation import Observer

    observer = Observer(files=files)
    api = observer.api
    root = Path(root)
    # Pin the project, node_modules and chosen package before opening any
    # listed file. Native opened() refuses reparse points in every ancestor.
    with (observer.opened(root) as (parent,project),
          observer.opened(root/'node_modules') as (mount,modules),
          observer.opened(root/'node_modules/prettier') as (package,installation)):
        for handle, info, path in ((parent,project,root),(mount,modules,root/'node_modules'),
                                   (package,installation,root/'node_modules/prettier')):
            require(info['directory'] and info['identity'][0]==project['identity'][0],_ERROR)
            api.check_final_path(handle,path,exact=True)
        def read(name, limit):
            path = root/name
            with observer.opened(path,read=True) as (handle,info):
                require(not info['directory'] and info['links']==1 and
                        0<=info['size']<=limit and info['identity'][0]==project['identity'][0],_ERROR)
                api.check_final_path(handle,path,exact=True)
                with observer.files._stream_handle(handle) as stream:
                    raw = stream.read(limit+1)
                require(len(raw)==info['size'],'scoped-git-node-inputs-changed')
                return raw
        return collect(declared_files,read)
