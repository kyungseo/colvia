"""Stored records for the explicit source-only scoped Git candidate."""

import json
import ntpath
import re
import unicodedata

from .codec import Edge, encode_envelope, require
from .graph import Schema
from .records import fields, link, one, text
from .storage.sqlite import _token
from .tree import logical_path, validate_entry
from .worker_records import native_identity_kind

MODE = 'scoped-git:enrollment'
PREFIX = 'scoped-git:work:'
LIMIT = 4 * 1024 * 1024
TARGET_LIMIT = 8
INPUT_LIMIT = 8
# A Codex thread/start frame has a 16 KiB wire ceiling. Keep room for its
# fixed tool schema and the other approved inputs by budgeting reference labels.
WINDOWS_REFERENCE_METADATA_BYTES = 8 * 1024
CHANGE_LIMIT = 64
TOTAL_LIMIT = 32 * 1024 * 1024
REVISION_STATEMENT_LIMIT = 4096


def revision_goal(title, statement):
    return f'Owner revision request: {statement}\nOriginal Work: {title[:2048]}'
NODE_INPUT_MANIFEST = 'colvia-node-inputs.json'
NODE_INPUT_ENV = 'sealed-inputs/no-network/scratch-only/prettier-v1'
CODEX_PROVIDER_POLICY_STATES = ('confirmed', 'unconfirmed')
WINDOWS_AUDITED_PROFILE = 'windows-x64-direct-mxc-1.1.0-node-fixed-env-v2'
WINDOWS_EXPANDED_AUDITED_PROFILE = 'windows-x64-direct-mxc-1.1.0-node-fixed-env-v3-expanded'
WINDOWS_ARM64_EXPANDED_AUDITED_PROFILE = 'windows-arm64-direct-mxc-1.1.0-node-fixed-env-v3-expanded'
WINDOWS_EXPANDED_AUDITED_PROFILES = {
    'x64': WINDOWS_EXPANDED_AUDITED_PROFILE,
    'arm64': WINDOWS_ARM64_EXPANDED_AUDITED_PROFILE,
}
_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'{p}{i}' for p in ('COM','LPT') for i in range(10))}


def filename(value):
    require(type(value) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,126}', value)
            and not ntpath.isreserved(value) and value.split('.')[0].upper() not in _RESERVED,
            'scoped-git-unsupported-filename')
    return value


def digest(value):
    require(type(value) is str and re.fullmatch('[0-9a-f]{64}', value), 'scoped-git-invalid-digest')


def tool(value):
    require(type(value) is dict and set(value) == {'path', 'sha256', 'identity'},
            'scoped-git-tool-unavailable')
    text(value['path'], 8192)
    digest(value['sha256'])
    require(isinstance(value['identity'], (dict, list)), 'scoped-git-tool-unavailable')


WINDOWS_CLAUDE_INSTALLED = 'windows-claude-installed-v1'
WINDOWS_CLAUDE_FLAT_PLAN = 7
WINDOWS_CLAUDE_EXPANDED_PLAN = 8
PSEUDONYM_NEW_TARGET_PLAN = 9
PSEUDONYM_PLANS = (6,PSEUDONYM_NEW_TARGET_PLAN)
PSEUDONYM_ADMISSIONS = frozenset({
    ('windows','x64','codex'),
    ('windows','arm64','codex'),
    ('macos','arm64','claude-code'),
})
PSEUDONYM_HOSTS = frozenset(row[:2] for row in PSEUDONYM_ADMISSIONS)


def installed_claude_tool(value):
    return type(value) is dict and value.get('policy') == WINDOWS_CLAUDE_INSTALLED


def validate_installed_claude_tool(value):
    require(installed_claude_tool(value) and set(value) ==
            {'policy','minimum_version','authenticode_signer_sha256'} and
            type(value['minimum_version']) is str and
            re.fullmatch(r'[0-9]{1,6}(?:[.][0-9]{1,6}){2}',value['minimum_version']),
            'scoped-git-release-tools-changed')
    digest(value['authenticode_signer_sha256'])


def validate_claude_launch(value):
    require(type(value) is dict and set(value) == {'path','sha256','version','config_sha256'} and
            type(value['version']) is str and
            re.fullmatch(r'[0-9]{1,6}(?:[.][0-9]{1,6}){2} [(]Claude Code[)]',value['version']),
            'scoped-git-agent-launch-unproven')
    text(value['path'],8192)
    digest(value['sha256'])
    digest(value['config_sha256'])


def validate_codex_launch(value):
    required = {'path','sha256','version','portable_sha256','launch_sha256'}
    require(type(value) is dict and set(value) in (required,required | {'search_identity_sha256'}) and
            type(value['version']) is str and
            re.fullmatch(r'[0-9]{1,6}(?:[.][0-9]{1,6}){2}',value['version']),
            'scoped-git-codex-runtime-image-unproven')
    text(value['path'],8192)
    for name in ('sha256','portable_sha256','launch_sha256'):
        digest(value[name])
    if 'search_identity_sha256' in value:
        digest(value['search_identity_sha256'])


_LEGACY_EDIT_SUFFIXES = ('.ts', '.js', '.cjs', '.mjs')


def uses_expanded_paths(targets, inputs, add, delete, rename, *, expand_multiple=False):
    return bool(add or delete or rename or len(targets)>TARGET_LIMIT or
                (expand_multiple and len(targets)>1) or
                any('/' in name or not name.endswith(_LEGACY_EDIT_SUFFIXES) for name in targets) or
                any('/' in name for name in inputs))


def editable_names(names):
    values = [filename(name) for name in names]
    require(1 <= len(values) <= TARGET_LIMIT, 'scoped-git-target-limit')
    require(all(name.endswith(_LEGACY_EDIT_SUFFIXES) for name in values), 'scoped-git-unsupported-target')
    require(len({name.casefold() for name in values}) == len(values), 'scoped-git-overlapping-input')
    return sorted(values)


def scoped_path(value):
    require(logical_path(value) == value, 'scoped-git-unsupported-filename')
    parts = value.split('/')
    require(len(parts) <= 32 and len(value.encode('utf-8')) <= 1024,
            'scoped-git-unsupported-filename')
    for part in parts:
        folded = part.casefold()
        require(not ntpath.isreserved(part) and
                part.split('.')[0].upper() not in _RESERVED and
                folded not in ('.git', '.gitignore', '.gitattributes', '.gitmodules', '.hrn') and
                not folded.startswith('.colvia'), 'scoped-git-unsupported-filename')
    require(parts[0].casefold() not in ('colvia', 'colvia.cmd', 'colvia.exe', 'colvia-manage.exe'),
            'scoped-git-unsupported-filename')
    return value


def namespace_key(path):
    return unicodedata.normalize('NFC',logical_path(path).casefold())


def scoped_paths(names):
    paths = [scoped_path(name) for name in names]
    require(len(set(paths)) == len(paths), 'scoped-git-overlapping-input')
    seen = {}
    for path in paths:
        parts = path.split('/')
        for index in range(1, len(parts)+1):
            prefix = '/'.join(parts[:index])
            key = namespace_key(prefix)
            require(seen.setdefault(key,prefix) == prefix,'scoped-git-overlapping-input')
    leaves = {namespace_key(path) for path in paths}
    require(not any(namespace_key(p.rpartition('/')[0]) in leaves for p in seen.values() if '/' in p),
            'scoped-git-overlapping-input')
    return paths


def validate_changes(changes, renames):
    require(type(changes) is dict and 1 <= len(changes) <= CHANGE_LIMIT,
            'scoped-git-target-limit')
    scoped_paths(changes)
    require(all(action in ('modify','add','delete') for action in changes.values()),
            'scoped-git-invalid-change')
    require(type(renames) is dict, 'scoped-git-invalid-rename')
    scoped_paths([*renames,*renames.values()])
    require(all(changes.get(source)=='delete' and changes.get(destination)=='add'
                for source,destination in renames.items()), 'scoped-git-invalid-rename')


def change_intent(targets, additions, deletions, renames):
    sources = [source for source,_ in renames]
    destinations = [destination for _,destination in renames]
    names = [*targets,*additions,*deletions,*sources,*destinations]
    scoped_paths(names)
    changes = {**dict.fromkeys(targets,'modify'),**dict.fromkeys([*additions,*destinations],'add'),
               **dict.fromkeys([*deletions,*sources],'delete')}
    pairs = dict(renames)
    validate_changes(changes,pairs)
    return changes,pairs


def file_record(kind, payload, links, field, files, *, version=2):
    # The names in canonical order bind the same positions in the integrity edge list.
    edges = [Edge(role, ref) for role,ref in links.values()]
    indices = {name:[index] for index,name in enumerate(links)}
    indices[field] = list(range(len(edges),len(edges)+len(files)))
    edges.extend(Edge('integrity',files[name]) for name in sorted(files))
    return encode_envelope(kind,version,{**payload,'links':indices},tuple(edges))


def linked_files(obj, field, names):
    return {name:obj.edges[index].ref for name,index in zip(sorted(names),obj.payload['links'][field],strict=True)}


def pseudonym_target(names):
    names = list(names)
    require(len(names) == 1 and filename(names[0]).endswith('.md'), 'scoped-git-pseudonym-copy-unproven')
    return names


def pseudonym_receipt(value):
    require(type(value) is dict and value.keys() == {'grant_sha256', 'copy_sha256', 'edit_sha256'},
            'scoped-git-pseudonym-copy-unproven')
    for item in value.values():
        digest(item)


def check_reference_metadata(paths):
    labels = {f'approved-reference-{i}': path for i, path in enumerate(paths, 1)}
    # IDs occur in both the tool enum and the path-to-ID instructions.
    wire = json.dumps(labels, ensure_ascii=False)
    ids = json.dumps(list(labels), ensure_ascii=False)
    require(len(json.dumps(wire, ensure_ascii=False).encode()) + len(ids.encode())
            <= WINDOWS_REFERENCE_METADATA_BYTES, 'scoped-git-reference-metadata-limit')


def check_input_count(inputs, *, admission=None, pseudonym=False):
    windows_work = (not pseudonym and type(admission) is dict and
                    admission.get('os') == 'windows' and admission.get('agent') in ('claude-code', 'codex'))
    require(bool(inputs) and (windows_work or len(inputs) <= INPUT_LIMIT), 'scoped-git-input-limit')


def plan(p, *, multiple=False, minimum=2, pseudonym=False):
    _token(p['work'])
    if multiple:
        require(type(p['preimages']) is dict and len(p['preimages']) >= minimum, 'scoped-git-invalid-context')
        targets = (pseudonym_target if pseudonym else editable_names)(p['preimages'])
        require(len(p['links']['original']) == len(targets), 'scoped-git-original-count')
    else:
        targets = editable_names([p['target']])
    text(p['title'])
    require(type(p['inputs']) is dict, 'scoped-git-input-limit')
    check_input_count(p['inputs'], admission=p.get('admission'), pseudonym=pseudonym)
    names = [filename(name).casefold() for name in p['inputs']]
    names += [name.casefold() for name in targets]
    require(len(set(names)) == len(names), 'scoped-git-overlapping-input')
    for value in p['inputs'].values():
        require(type(value) is str and re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', value),
                'scoped-git-invalid-oid')
    key = 'stages' if multiple else 'stage'
    require(type(p['git']) is dict and set(p['git'])=={'base',key,'policy'}, 'scoped-git-invalid-context')
    require(type(p['git']['base']) is str and re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',p['git']['base']),
            'scoped-git-invalid-oid')
    digest(p['git']['policy'])
    if multiple:
        stages = p['git']['stages']
        require(type(stages) is dict and set(stages)==set(targets), 'scoped-git-invalid-context')
        for value in stages.values():
            text(value,4096)
        for name,pin in p['preimages'].items():
            preimage(pin)
            require(type(pin['entry']) is dict and pin['entry'].get('path')==name, 'scoped-git-invalid-context')
    else:
        text(p['git']['stage'],4096)
        preimage(p['preimage'])
    check_plan(p)


def check_plan(p):
    args=p['argv']
    require(type(args) is list and 0 < len(args) <= 16 and type(args[-1]) is str and args[-1] in p['inputs'], 'scoped-git-invalid-check')
    admission = p.get('admission')
    if type(admission) is dict and (admission.get('os'), admission.get('agent')) == ('windows', 'codex'):
        check_reference_metadata(name for name in sorted(p['inputs']) if name != args[-1])
    for arg in args:
        text(arg, 4096)
    require(all(arg in ('--no-warnings','--disable-warning=ExperimentalWarning') for arg in args[:-1]),
            'scoped-git-unsupported-check-option')
    environment = p['check_environment']
    if environment == NODE_INPUT_ENV:
        admission = p.get('admission')
        require(type(admission) is dict and admission.get('os')=='windows' and admission.get('agent')=='claude-code' and
                NODE_INPUT_MANIFEST in p['inputs'] and args[-1]!=NODE_INPUT_MANIFEST,'scoped-git-invalid-check')
    else:
        require(environment=='sealed-inputs/no-network/scratch-only/v1','scoped-git-invalid-check')
    tools=p['tools']
    require(type(tools) is dict and set(tools)=={'mxc','agent','checker'}, 'scoped-git-tool-unavailable')
    for name,value in tools.items():
        if name == 'agent' and installed_claude_tool(value):
            admission = p.get('admission', {})
            require(type(admission) is dict and
                    (admission.get('os'),admission.get('agent')) == ('windows','claude-code'),
                    'scoped-git-release-tools-changed')
            validate_installed_claude_tool(value)
        else:
            tool(value)


def parent_paths(name):
    return (name.rsplit('/',n)[0] for n in range(1,name.count('/')+1))


def namespace_only(changes, renames):
    destinations = set(renames.values())
    return bool(changes) and all(action == 'delete' or (action == 'add' and path in destinations)
                                 for path, action in changes.items())


def new_parents(ancestors):
    return sorted((name for name,value in ancestors.items() if value is None),
                  key=lambda name:(name.count('/'),name))


def validate_ancestors(changes, ancestors, kind, *, allow_missing=False):
    expected = {parent for name in changes for parent in parent_paths(name)}
    require(type(ancestors) is dict and set(ancestors)==expected,'scoped-git-invalid-context')
    missing = set(new_parents(ancestors))
    require(allow_missing or not missing,'scoped-git-existing-ancestor-required')
    require(all(native_identity_kind(value)==kind for value in ancestors.values() if value is not None),
            'scoped-git-invalid-context')
    require(all(not missing.intersection(parent_paths(name)) for name in expected-missing),
            'scoped-git-invalid-context')
    require(all(changes[name]=='add' or not missing.intersection(parent_paths(name)) for name in changes),
            'scoped-git-existing-ancestor-required')


def installed_admission(value):
    require(type(value) is dict and set(value)=={'agent','os','architecture','profile','runtime_manifest_sha256'},
            'scoped-git-release-approval-changed')
    require(value['agent'] in ('claude-code','codex') and (value['os'],value['architecture']) in
            (('windows','x64'),('windows','arm64'),('macos','arm64')),'scoped-git-release-approval-changed')
    text(value['profile'],128)
    digest(value['runtime_manifest_sha256'])


def installed_flat_plan(p, *, live_claude=False):
    plan(p,multiple=True,minimum=1)
    installed_admission(p['admission'])
    require(installed_claude_tool(p['tools']['agent']) is live_claude,'scoped-git-release-tools-changed')


def installed_pseudonym_plan(p):
    plan(p,multiple=True,minimum=1,pseudonym=True)
    installed_admission(p['admission'])
    require(tuple(p['admission'][key] for key in ('os','architecture','agent')) in PSEUDONYM_ADMISSIONS,
            'scoped-git-pseudonym-copy-unproven')
    digest(p['pseudonym_grant'])


def new_pseudonym_plan(p):
    target, = pseudonym_target(p['preimages'])
    require(p['changes'] in ({target:'add'},{target:'modify'}) and p['renames']=={} and p['ancestors']=={},
            'scoped-git-pseudonym-copy-unproven')
    installed_admission(p['admission'])
    require(tuple(p['admission'][key] for key in ('os','architecture','agent')) in PSEUDONYM_ADMISSIONS,
            'scoped-git-pseudonym-copy-unproven')
    check_input_count(p['inputs'],pseudonym=True)
    for path in p['inputs']:
        filename(path)
    digest(p['pseudonym_grant'])
    expanded_plan(p,extended=True,untracked=True)


def expanded_plan(p, *, extended=False, live_claude=False, untracked=False):
    require(installed_claude_tool(p['tools']['agent']) is live_claude,'scoped-git-release-tools-changed')
    changes,renames = p['changes'],p['renames']
    validate_changes(changes,renames)
    preimages = p['preimages']
    require(type(preimages) is dict and set(preimages)==set(changes),'scoped-git-invalid-context')
    bytes_total = 0
    kind = None
    native_root = None
    for name,pin in preimages.items():
        preimage(pin)
        observed = native_identity_kind(pin['root'])
        require(native_root is None or pin['root']==native_root,'scoped-git-invalid-context')
        native_root = pin['root']
        kind = observed
        entry = pin['entry']
        if changes[name]=='add':
            require(entry is None and pin['native'] is None and pin['metadata'] is None,
                    'scoped-git-invalid-context')
        else:
            validate_entry(entry)
            require(entry['path']==name and entry['kind']=='regular' and entry['mode']=='100644' and
                    entry['size']<=LIMIT and native_identity_kind(pin['native'])==kind and
                    type(pin['metadata']) is dict, 'scoped-git-invalid-context')
            bytes_total += entry['size']
    require(bytes_total<=TOTAL_LIMIT,'scoped-git-total-bytes')
    validate_ancestors(changes,p['ancestors'],kind,allow_missing=extended)
    if extended and p['admission'] is not None:
        installed_admission(p['admission'])
    require(len(p['links']['original'])==sum(action!='add' for action in changes.values()),
            'scoped-git-original-count')
    # Reuse the check's narrow invocation contract and the Git base/policy
    # validation without interpreting a tracked edit as required for an add.
    _token(p['work'])
    text(p['title'])
    require(type(p['inputs']) is dict, 'scoped-git-input-limit')
    check_input_count(p['inputs'], admission=p.get('admission') if extended else None)
    scoped_paths([*changes,*p['inputs']])
    git = p['git']
    require(type(git) is dict and set(git)=={'base','stages','policy'} and
            type(git['stages']) is dict and set(git['stages'])==set(changes),'scoped-git-invalid-context')
    for oid in [git['base'],*p['inputs'].values()]:
        require(type(oid) is str and re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',oid),
                'scoped-git-invalid-oid')
    digest(git['policy'])
    for name,action in changes.items():
        stage = git['stages'][name]
        if action=='add' or untracked:
            require(stage is None,'scoped-git-invalid-context')
        else:
            text(stage,4096)
    check_plan(p)


def preimage(value):
    require(type(value) is dict and set(value)=={'entry','native','metadata','root'}, 'scoped-git-invalid-context')


_LEGACY_SHELL_PROOF_COUNT = 128


def session_proof_version(session):
    profile = session.get('profile')
    if profile in (WINDOWS_AUDITED_PROFILE,*WINDOWS_EXPANDED_AUDITED_PROFILES.values()):
        calls = session.get('shell_calls')
        if type(calls) is dict and type(calls.get('count')) is int and calls['count']>_LEGACY_SHELL_PROOF_COUNT:
            return 2
    if profile == 'colvia-scoped-windows':
        job = session.get('codex_job')
        if type(job) is dict and any(type(job.get(name)) is int and job[name]>128
                                    for name in ('other_observed_children','unobserved_children')):
            return 2
    return 1


def schemas():
    def schema(kind, names, edges, check=lambda p: None, *, version=1, many=None, optional=()):
        def validate(payload):
            fields(payload, set(names) | (payload.keys() & optional))
            for name in edges:
                if name != many:
                    one(payload,name)
            check(payload)
        return Schema('scoped-git.'+kind,version,{k:r for k,(r,_) in edges.items()},validate,
                      {k:frozenset({t if '.' in t else 'scoped-git.'+t}) for k,(_,t) in edges.items()})

    def approved(p):
        text(p['statement'])

    def revised(p):
        text(p['statement'], REVISION_STATEMENT_LIMIT)
        require(type(p['number']) is int and p['number'] > 1,'scoped-git-invalid-chain')

    def started(p):
        text(p['folder'], 64)
        require(p['folder'].startswith('scope-') and re.fullmatch('scope-[a-f0-9]{32}',p['folder']),
                'scoped-git-edit-identity')
        require(isinstance(p['identity'],(dict,list)),'scoped-git-edit-identity')

    def completed(p, version=1):
        require(type(p['session']) is dict and p['session'].get('closed') is True and
                p['session'].get('protected') is True,
                'scoped-git-session-closure-unproven')

        digest(p['session'].get('probe_sha256'))
        if p['session'].get('profile') in (WINDOWS_AUDITED_PROFILE, *WINDOWS_EXPANDED_AUDITED_PROFILES.values()):
            require(p['session'].get('child')=='closed' and 'shell_calls' in p['session'],
                    'scoped-git-shell-proof-unavailable')
        if 'claude_launch' in p['session']:
            require(p['session'].get('profile') in WINDOWS_EXPANDED_AUDITED_PROFILES.values(),
                    'scoped-git-agent-launch-unproven')
            validate_claude_launch(p['session']['claude_launch'])
        if 'pseudonym' in p['session']:
            pseudonym_receipt(p['session']['pseudonym'])
        if 'claude_headless' in p['session']:
            proof = p['session']['claude_headless']
            require(p['session'].get('profile') in (WINDOWS_AUDITED_PROFILE,*WINDOWS_EXPANDED_AUDITED_PROFILES.values())
                    and type(proof) is dict and set(proof)=={'result_sha256','file_hooks_sha256'},
                    'scoped-git-windows-claude-print-result-unproven')
            digest(proof['result_sha256'])
            digest(proof['file_hooks_sha256'])
        if 'codex_launch' in p['session']:
            require(p['session'].get('profile')=='colvia-scoped-windows','scoped-git-codex-runtime-image-unproven')
            validate_codex_launch(p['session']['codex_launch'])
        if 'codex_job' in p['session']:
            require('codex_launch' in p['session'],'scoped-git-codex-runtime-image-unproven')
            observed = p['session']['codex_job']
            names = observed.get('observed_package_executables') if type(observed) is dict else None
            require(type(names) is list and names and all(type(name) is str for name in names) and
                    set(observed)=={'observed_package_executables','other_observed_children','unobserved_children'} and
                    all(type(observed[key]) is int and 0<=observed[key]<=0xffffffff and
                        (version==2 or observed[key]<=128)
                        for key in ('other_observed_children','unobserved_children')),
                    'scoped-git-codex-runtime-image-unproven')
            from .platforms.windows_protected_tool_sources import _CODEX_EXECUTABLES, _CODEX_VOICE

            allowed = {*_CODEX_EXECUTABLES, _CODEX_VOICE}
            require(names==sorted(set(names)) and 'bin/codex.exe' in names and set(names)<=allowed,
                    'scoped-git-codex-runtime-image-unproven')
        if 'provider_policy_status' in p['session']:
            require(p['session']['provider_policy_status'] in CODEX_PROVIDER_POLICY_STATES,
                    'scoped-git-invalid-provider-policy-status')
        if 'namespace_proof_sha256' in p['session']:
            require(p['session'].get('profile') == 'colvia-scoped-windows' and
                    p['session'].get('child') == 'closed' and 'pseudonym' not in p['session'] and
                    p['session'].get('provider_policy_status') in CODEX_PROVIDER_POLICY_STATES,
                    'scoped-git-codex-namespace-plan-unproven')
            digest(p['session']['namespace_proof_sha256'])
        if 'shell_calls' in p['session']:
            calls = p['session']['shell_calls']
            require(type(calls) is dict and set(calls)=={'count','sha256'} and
                    type(calls['count']) is int and 0<=calls['count'],
                    'scoped-git-shell-proof-unavailable')
            digest(calls['sha256'])
        require(version==session_proof_version(p['session']) and
                (version!=1 or 'shell_calls' not in p['session'] or
                 p['session']['shell_calls']['count']<=_LEGACY_SHELL_PROOF_COUNT),
                'scoped-git-shell-proof-unavailable')

    def abandoned(p):
        require(p['reason'] in ('policy-unproven','process-error','timeout-or-child-active',
                 'preparation-failed','launch-preflight-failed','launch-failed','interrupted-publication'),
                'scoped-git-invalid-session-abandonment')

    def submitted(p):
        require(type(p['check']) is dict and p['check'].get('exit') == 0,'scoped-git-check-failed')
        require(p['check'].get('meaning')=='observed-exit-and-output-for-bound-inputs','scoped-git-invalid-check')
        digest(p['check'].get('input'))
        digest(p['check'].get('output'))

    def submitted_multiple(p):
        submitted(p)
        paths = p['paths']
        require(type(paths) is list and editable_names(paths)==paths and
                len(p['links']['body'])==len(paths),'scoped-git-invalid-reviewed-paths')

    def submitted_expanded(p):
        submitted(p)
        changes = p['changes']
        require(type(changes) is dict, 'scoped-git-invalid-reviewed-paths')
        validate_changes(changes,{})
        require(len(p['links']['body'])==sum(action!='delete' for action in changes.values()),
                'scoped-git-invalid-reviewed-paths')

    def submitted_v4(p):
        submitted(p)
        paths = p['paths']
        require(type(paths) is list and len(paths) == 1 and filename(paths[0]) == paths[0] and
                len(p['links']['body']) == 1, 'scoped-git-invalid-reviewed-paths')
        if 'pseudonym' in p:
            pseudonym_target(paths)
            pseudonym_receipt(p['pseudonym'])

    def released(p):
        text(p['statement'])
        digest(p['receipt'])

    def effect(p):
        text(p['statement'])
        require(p['windows_recovery'] is None or type(p['windows_recovery']) is dict,'scoped-git-reservation-invalid')

    def effect_batch(p):
        effect(p)
        expected = p['post_metadata']
        require(type(expected) is dict and len(expected)<=CHANGE_LIMIT and
                all(type(value) is dict for value in expected.values()),'scoped-git-reservation-invalid')
        scoped_paths(expected)
        recovery = p['windows_recovery']
        if recovery is not None:
            require(len(recovery)<=CHANGE_LIMIT and all(type(value) is dict for value in recovery.values()),
                    'scoped-git-reservation-invalid')
            scoped_paths(recovery)

    return [
        schema('enrollment',(),{'registration':('decision','workspace.registration')}),
        schema('plan',('work','target','title','inputs','git','preimage','argv','tools','check_environment'),
               {'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},plan),
        schema('plan',('work','preimages','title','inputs','git','argv','tools','check_environment'),
               {'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},
               lambda p:plan(p,multiple=True),version=2,many='original'),
        schema('plan',('work','changes','renames','preimages','ancestors','title','inputs','git','argv','tools','check_environment'),
               {'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},
               expanded_plan,version=3,many='original'),
        schema('plan',('work','preimages','title','inputs','git','argv','tools','check_environment','admission'),
               {'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},
               installed_flat_plan,version=4,many='original'),
        schema('plan',('work','changes','renames','preimages','ancestors','title','inputs','git','argv','tools',
                       'check_environment','admission'),
               {'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},
               lambda p:expanded_plan(p,extended=True),version=5,many='original'),
        schema('plan',('work','preimages','title','inputs','git','argv','tools','check_environment','admission',
                       'pseudonym_grant'),{'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},
               installed_pseudonym_plan,version=6,many='original'),
        schema('plan',('work','changes','renames','preimages','ancestors','title','inputs','git','argv','tools',
                       'check_environment','admission','pseudonym_grant'),
               {'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},
               new_pseudonym_plan,version=PSEUDONYM_NEW_TARGET_PLAN,many='original'),
        schema('plan',('work','preimages','title','inputs','git','argv','tools','check_environment','admission'),
               {'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},
               lambda p:installed_flat_plan(p,live_claude=True),version=WINDOWS_CLAUDE_FLAT_PLAN,many='original'),
        schema('plan',('work','changes','renames','preimages','ancestors','title','inputs','git','argv','tools',
                       'check_environment','admission'),
               {'enrollment':('decision','enrollment'),'original':('integrity','body.complete')},
               lambda p:expanded_plan(p,extended=True,live_claude=True),
               version=WINDOWS_CLAUDE_EXPANDED_PLAN,many='original'),
        schema('approval',('statement',),{'previous':('decision','plan')},approved),
        schema('revision',('statement','number'),{'approval':('decision','approval'),
               'previous':('provenance','submission')},revised),
        schema('start',('folder','identity'),{'previous':('decision','approval')},started),
        schema('start',('folder','identity'),{'previous':('decision','revision')},started,version=2),
        schema('abandoned',('reason',),{'previous':('decision','start')},abandoned),
        schema('session',('session',),{'previous':('decision','start')},completed),
        schema('session',('session',),{'previous':('decision','start')},lambda p:completed(p,2),version=2),
        schema('submission',('check',),{'previous':('decision','session'),'body':('integrity','body.complete'),
              'output':('integrity','body.complete')},submitted),
        schema('submission',('check','paths'),{'previous':('decision','session'),'body':('integrity','body.complete'),
              'output':('integrity','body.complete')},submitted_multiple,version=2,many='body'),
        schema('submission',('check','changes'),{'previous':('decision','session'),'body':('integrity','body.complete'),
               'output':('integrity','body.complete')},submitted_expanded,version=3,many='body'),
        schema('submission',('check','paths'),
               {'previous':('decision','session'),'body':('integrity','body.complete'),'output':('integrity','body.complete')},
               submitted_v4,version=4,many='body',optional=('pseudonym',)),
        schema('effect',('statement','windows_recovery'),{'previous':('decision','submission'),
               'manifest':('integrity','worker.manifest')},effect),
        schema('effect',('statement','windows_recovery','post_metadata'),{'previous':('decision','submission'),
               'manifest':('integrity','worker.manifest')},effect_batch,version=2),
        schema('effect',('statement','windows_recovery','post_metadata'),{'previous':('decision','submission'),
               'manifest':('integrity','worker.manifest')},effect_batch,version=3),
        schema('effect',('statement','windows_recovery','post_metadata'),{'previous':('decision','submission'),
               'manifest':('integrity','worker.manifest'),'preparation':('integrity','effect')},effect_batch,version=4),
        schema('acceptance',(),{'previous':('decision','effect')}),
        schema('released',('statement','receipt'),{'previous':('decision','effect')}),
    ]



WORK_HEAD_KINDS = frozenset('scoped-git.' + name for name in (
    'plan', 'approval', 'revision', 'start', 'abandoned', 'session',
    'submission', 'effect', 'acceptance', 'released',
))


def revision_predecessor(revision, approval, inspect):
    submitted = inspect(link(revision,'previous'))
    session = inspect(link(submitted,'previous'))
    started = inspect(link(session,'previous'))
    previous = link(started,'previous')
    if started.ref.version==1:
        require(previous==approval.ref and revision.payload['number']==2,'scoped-git-invalid-chain')
        return submitted,None
    parent = inspect(previous)
    require(link(parent,'approval')==approval.ref and
            parent.payload['number']+1==revision.payload['number'],'scoped-git-invalid-chain')
    return submitted,parent



def read_work_chain(ref, work, inspect):
    chain = {}
    while ref is not None:
        kind = ref.kind.removeprefix('scoped-git.')
        require(ref.kind in WORK_HEAD_KINDS and kind not in chain, 'scoped-git-invalid-chain')
        current = inspect(ref)
        chain[kind] = current
        if kind == 'plan':
            break
        ref = link(current, 'approval' if kind == 'revision' else 'previous')
    plan = chain.get('plan')
    require(plan is not None and plan.payload['work'] == work, 'scoped-git-invalid-chain')
    return chain


def select_work_head(head, work):
    ordinary = 'work:' + work
    protected = PREFIX + work
    current, scoped = head(ordinary), head(protected)
    require(current is None or scoped is None, 'work-selection-ambiguous')
    return (protected, scoped) if scoped is not None else (ordinary, current)
