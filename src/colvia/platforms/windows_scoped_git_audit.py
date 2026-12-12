"""Match one private MXC execution receipt to every recorded shell call."""

from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from ..codec import canonical_bytes, require
from ..scoped_git_records import CHANGE_LIMIT, WINDOWS_EXPANDED_AUDITED_PROFILES, scoped_paths
from .windows_claude_events import check_rate_notice, same_session

_ID = re.compile('[0-9a-f]{32}')
_TOOL = re.compile('[A-Za-z0-9_-]{1,192}')
_LIMIT = 128
_TRACE_LIMIT = 16 * 1024 * 1024
_TRACE_PATH_LIMIT = 1024
_PROOF_ERROR = 'scoped-git-shell-proof-unavailable'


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


def _trace_calls(raw, session, file_access=None):
    require(raw.endswith(b'\n'),_PROOF_ERROR)
    calls = {}
    observed_session = False
    for line in raw.splitlines():
        obj = json.loads(line)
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
        if kind != 'assistant':
            continue
        require(obj.get('isApiErrorMessage',False) is False,_PROOF_ERROR)
        content = obj['message']['content']
        if type(content) is not list:
            continue
        for item in content:
            if item.get('type')!='tool_use':
                continue
            require(item['name'] in ('Read','Write','Edit','PowerShell'),_PROOF_ERROR)
            if item['name']=='PowerShell':
                ident = item['id']
                require(type(ident) is str and _TOOL.fullmatch(ident) and ident not in calls,_PROOF_ERROR)
                calls[ident] = item['input']['command']
                require(len(calls)<=_LIMIT,_PROOF_ERROR)
            elif file_access is not None:
                require(item['input']['file_path'] in file_access[item['name']],_PROOF_ERROR)
    require(observed_session,_PROOF_ERROR)
    return calls


def _verified_receipts(files, audit, requests_dir, session, trace, wrapper, *, file_access=None, policy_matches=None):
    requests = sorted(audit.glob('*.request'))
    calls = _trace_calls(trace,session,file_access)
    require(len(requests)==len(calls),_PROOF_ERROR)
    confirmed = []
    expected_names = {'transcript'}
    expected_policies = set()
    for request in requests:
        ident = request.stem
        data = files.read(request,4096)
        req = json.loads(data)
        require(_ID.fullmatch(ident) and req['id']==ident and req['session']==session
                and req['tool'] in calls,_PROOF_ERROR)
        command = calls.pop(req['tool'])
        require(type(command) is str and (_hash(command.encode('utf-16-le'))==req['payload'] or
                wrapper(command,ident,req['payload'])),_PROOF_ERROR)
        fingerprint = _hash(data)
        require(files.read(audit/(ident+'.claim'),64)==fingerprint.encode('ascii'),_PROOF_ERROR)
        receipt = files.read(audit/(ident+'.receipt'),4096)
        end = json.loads(receipt)
        policy = files.read(requests_dir/(ident+'.json'),65536)
        require(end['request']==fingerprint and type(end['exit']) is int and
                end['policy']==_hash(policy) and
                (policy_matches is None or policy_matches(policy,req['payload'])),_PROOF_ERROR)
        confirmed.append([ident,fingerprint,_hash(receipt)])
        expected_names.update((request.name,ident+'.claim',ident+'.receipt'))
        expected_policies.add(ident+'.json')
    require(not calls and {path.name for path in audit.iterdir()}==expected_names and
            {path.name for path in requests_dir.iterdir()}==expected_policies,_PROOF_ERROR)
    return {'count':len(confirmed),'sha256':_hash(canonical_bytes(confirmed))}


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


def _read_transcript(files, trace):
    if sys.platform == 'win32':
        from .windows_observation import Observer

        # Keep NTFS, canonical-path, stable-handle, reparse and hardlink checks.
        return Observer(files=files).read_file(
            trace,_TRACE_LIMIT,spellings=transcript_spelling,extended=True)
    from ..adapters.git import read_file

    require(trace.resolve(strict=True)==trace,_PROOF_ERROR)
    return read_file(trace,_TRACE_LIMIT)


def verify(files, audit, config, wrapper, policy_matches=None):
    trace = Path(json.loads(files.read(audit/'transcript',16384)))
    require(trace.name==config['session']+'.jsonl' and
            trace.parent.parent==Path(config['auth_root'])/'projects',_PROOF_ERROR)
    writable = set(write_paths(config))
    access = {'Read':set(config['reads']),'Edit':writable,'Write':writable}
    return _verified_receipts(files,audit,Path(config['requests']),config['session'],
        _read_transcript(files,trace),wrapper,file_access=access,policy_matches=policy_matches)
