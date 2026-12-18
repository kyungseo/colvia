"""Match one private MXC execution receipt to every recorded shell call."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

from ..codec import RecordError, canonical_bytes, canonical_list_digest, require
from ..scoped_git_records import CHANGE_LIMIT, WINDOWS_EXPANDED_AUDITED_PROFILES, scoped_paths
from .windows_claude_events import PRINT_FRAME_LIMIT, check_rate_notice, same_session

_ID = re.compile('[0-9a-f]{32}')
_TOOL = re.compile('[A-Za-z0-9_-]{1,192}')
_TRACE_PATH_LIMIT = 1024
_PROOF_ERROR = 'scoped-git-shell-proof-unavailable'
_ROW_ERROR = 'scoped-git-windows-claude-audit-frame-limit'


def _hash(raw):
    return sha256(raw).hexdigest()


def register(files, audit, session, tool, payload, request_id):
    require(type(tool) is str and _TOOL.fullmatch(tool) and _ID.fullmatch(request_id),_PROOF_ERROR)
    data = {'session':session,'tool':tool,'id':request_id,'payload':_hash(payload)}
    files.create(audit/(request_id+'.request'),canonical_bytes(data))


def claim(files, audit, session, request_id, payload):
    require(_ID.fullmatch(request_id) is not None,_PROOF_ERROR)
    req = files.read(audit/(request_id+'.request'),4096)
    entry = json.loads(req)
    require(entry['session']==session and entry['id']==request_id and entry['payload']==_hash(payload),_PROOF_ERROR)
    fingerprint = _hash(req)
    files.create(audit/(request_id+'.claim'),fingerprint.encode('ascii'))
    return fingerprint


def complete(files, audit, request_id, request_hash, policy_hash, exit_code):
    receipt = {'request':request_hash,'policy':policy_hash,'exit':exit_code}
    files.create(audit/(request_id+'.receipt'),canonical_bytes(receipt))


def capture_transcript(files, audit, config, source):
    trace = Path(source)
    base = Path(config['auth_root'])/'projects'
    require(trace.is_absolute() and trace.name==config['session']+'.jsonl' and
            trace.parent.parent==base and trace.resolve(strict=False)==trace,_PROOF_ERROR)
    raw = canonical_bytes(str(trace))
    try:
        files.create(audit/'transcript',raw)
    except FileExistsError:
        require(files.read(audit/'transcript',16384)==raw,_PROOF_ERROR)


def _file_receipt(session, ident, tool, path):
    require(type(ident) is str and _TOOL.fullmatch(ident),_PROOF_ERROR)
    return canonical_bytes({'session':session,'id':ident,'tool':tool,'path':path})


def record_file_call(files, config, ident, tool, path):
    receipt = _file_receipt(config['session'],ident,tool,path)
    name = _hash(ident.encode('ascii'))+'.json'
    create_output = getattr(files,'create_private_output',files.create)
    create_output(Path(config['file_audit'])/name,receipt)


def _lines(stream, size):
    used = 0
    while line := stream.readline(PRINT_FRAME_LIMIT+2):
        require(len(line)<=PRINT_FRAME_LIMIT+1,_ROW_ERROR)
        used += len(line)
        require(used<=size and line.endswith(b'\n'),_PROOF_ERROR)
        yield line
    require(used==size,_PROOF_ERROR)


def _trace_calls(lines, session, file_access=None, file_calls=None, file_names=()):
    observed_session = False
    seen = set()
    results = {}
    for line in lines:
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            raise RecordError(_PROOF_ERROR) from None
        require(type(obj) is dict,_PROOF_ERROR)
        kind = obj.get('type')
        if kind == 'rate_limit_event':
            check_rate_notice(obj,session,_PROOF_ERROR,transcript=True)
        elif kind == 'result':
            require(same_session(obj,session) and obj.get('subtype')=='success'
                    and obj.get('is_error') is False,_PROOF_ERROR)
        elif kind in ('assistant','user'):
            require(same_session(obj,session),_PROOF_ERROR)
            observed_session = True
        if file_calls is not None and kind=='user':
            message = obj.get('message',{})
            require(type(message) is dict,_PROOF_ERROR)
            content = message.get('content')
            if type(content) is list:
                for item in content:
                    require(type(item) is dict,_PROOF_ERROR)
                    if item.get('type')=='tool_result':
                        ident = item.get('tool_use_id')
                        require(type(ident) is str and _TOOL.fullmatch(ident),_PROOF_ERROR)
                        if _hash(ident.encode('ascii'))+'.json' in file_names:
                            results[ident] = results.get(ident,0)+1
        if kind != 'assistant':
            continue
        require(obj.get('isApiErrorMessage',False) is False,_PROOF_ERROR)
        content = obj['message']['content']
        if type(content) is not list:
            continue
        for item in content:
            require(type(item) is dict,_PROOF_ERROR)
            if item.get('type')!='tool_use':
                continue
            require(item['name'] in ('Read','Write','Edit','PowerShell'),_PROOF_ERROR)
            if file_calls is not None:
                ident = item.get('id')
                require(type(ident) is str and _TOOL.fullmatch(ident) and ident not in seen,_PROOF_ERROR)
                seen.add(ident)
            if item['name']=='PowerShell':
                ident = item['id']
                require(type(ident) is str and _TOOL.fullmatch(ident),_PROOF_ERROR)
                yield ident, item['input']['command']
            elif file_access is not None:
                path = item['input']['file_path']
                require(path in file_access[item['name']],_PROOF_ERROR)
                if file_calls is not None:
                    file_calls[ident] = _file_receipt(session,ident,item['name'],path)
    if file_calls is not None:
        require(all(results.get(ident)==1 for ident in file_calls),_PROOF_ERROR)
    require(observed_session,_PROOF_ERROR)


def _verified_receipts(files, audit, requests_dir, session, trace, wrapper, *, file_access=None,
                       policy_matches=None, file_calls=None, file_names=()):
    pending = {}
    expected_names = {'transcript'}
    expected_policies = set()
    for request in audit.glob('*.request'):
        ident = request.stem
        data = files.read(request,4096)
        req = json.loads(data)
        tool = req['tool']
        require(_ID.fullmatch(ident) and req['id']==ident and req['session']==session and
                type(tool) is str and _TOOL.fullmatch(tool) and tool not in pending,_PROOF_ERROR)
        pending[tool] = (ident, req['payload'], _hash(data))
        expected_names.update((request.name,ident+'.claim',ident+'.receipt'))
        expected_policies.add(ident+'.json')
    confirmed = {}
    for tool, command in _trace_calls(trace,session,file_access,file_calls,file_names):
        binding = pending.pop(tool,None)
        require(binding is not None,_PROOF_ERROR)
        ident, payload, fingerprint = binding
        require(type(command) is str and (_hash(command.encode('utf-16-le'))==payload or
                wrapper(command,ident,payload)),_PROOF_ERROR)
        require(files.read(audit/(ident+'.claim'),64)==fingerprint.encode('ascii'),_PROOF_ERROR)
        receipt = files.read(audit/(ident+'.receipt'),4096)
        end = json.loads(receipt)
        policy = files.read(requests_dir/(ident+'.json'),65536)
        require(end['request']==fingerprint and type(end['exit']) is int and
                end['policy']==_hash(policy) and
                (policy_matches is None or policy_matches(policy,payload)),_PROOF_ERROR)
        confirmed[ident] = [ident,fingerprint,_hash(receipt)]
    require(not pending and {path.name for path in audit.iterdir()}==expected_names and
            {path.name for path in requests_dir.iterdir()}==expected_policies,_PROOF_ERROR)
    return {'count':len(confirmed),'sha256':canonical_list_digest(confirmed[ident] for ident in sorted(confirmed))}


def write_paths(config):
    if 'target' in config:
        require('writes' not in config, _PROOF_ERROR)
        return (config['target'],)
    require(config.get('profile') in WINDOWS_EXPANDED_AUDITED_PROFILES.values(), _PROOF_ERROR)
    reads, writes = config.get('reads'), config.get('writes')
    require(type(reads) is list and type(writes) is list and
            len(writes) <= CHANGE_LIMIT and 1 <= len(reads) <= CHANGE_LIMIT+8, _PROOF_ERROR)
    require(all(type(path) is str for path in reads+writes), _PROOF_ERROR)
    edit = Path(config['edit'])
    relative_reads = []
    for raw in reads:
        path = Path(raw)
        require(path.is_absolute() and str(path)==raw and path!=edit and
                path.is_relative_to(edit), _PROOF_ERROR)
        relative_reads.append(path.relative_to(edit).as_posix())
    scoped_paths(relative_reads)
    require(len(set(writes))==len(writes) and set(writes)<=set(reads), _PROOF_ERROR)
    return tuple(writes)


def transcript_spelling(path):
    from ..storage.windows import _path_spelling

    # Claude adds the projected working directory to the private transcript
    # path. Only this bound, read-only input may exceed the general path budget.
    return _path_spelling(str(path),limit=_TRACE_PATH_LIMIT)


@contextmanager
def _open_transcript(files, trace):
    if sys.platform == 'win32':
        from .windows_observation import Observer

        # The same NTFS handle pins the path and file state until verification ends.
        with Observer(files=files).opened(
                trace,read=True,spellings=transcript_spelling,extended=True) as (handle,info):
            require(not info['directory'] and info['links']==1,_PROOF_ERROR)
            with files._stream_handle(handle) as stream:
                yield stream,info['size']
    else:
        require(trace.resolve(strict=True)==trace,_PROOF_ERROR)
        with files.read_stream(trace,sys.maxsize) as stream:
            yield stream,os.fstat(stream.fileno()).st_size


def verify(files, audit, config, wrapper, policy_matches=None, *, file_proof=None):
    trace = Path(json.loads(files.read(audit/'transcript',16384)))
    require(trace.name==config['session']+'.jsonl' and
            trace.parent.parent==Path(config['auth_root'])/'projects',_PROOF_ERROR)
    writable = set(write_paths(config))
    access = {'Read':set(config['reads']),'Edit':writable,'Write':writable}
    file_calls = {} if file_proof is not None else None
    folder = Path(config['file_audit']) if file_calls is not None else None
    file_names = {path.name for path in folder.iterdir()} if folder is not None else ()
    with _open_transcript(files,trace) as (stream,size):
        shell = _verified_receipts(files,audit,Path(config['requests']),config['session'],
            _lines(stream,size),wrapper,file_access=access,policy_matches=policy_matches,
            file_calls=file_calls,file_names=file_names)
    if folder is not None:
        expected = {_hash(ident.encode('ascii'))+'.json':raw for ident,raw in file_calls.items()}
        require(file_names==expected.keys()=={path.name for path in folder.iterdir()},_PROOF_ERROR)
        for name, raw in expected.items():
            require(files.read(folder/name,len(raw))==raw,_PROOF_ERROR)
        file_proof.append(canonical_list_digest(_hash(expected[name]) for name in sorted(expected)))
    return shell
