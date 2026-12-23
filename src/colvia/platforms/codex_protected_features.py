"""Closed-set Codex restrictions and separate, bounded configuration observations."""
import re

from ..codec import require

DENIED_FEATURES = (
    'apps','plugins','remote_plugin','hooks','multi_agent','multi_agent_v2',
    'code_mode','code_mode_host','memories','browser_use','browser_use_external',
    'computer_use','tool_suggest','skill_search','skill_mcp_dependency_install',
    'workspace_dependencies','daemon_auto_start','request_permissions_tool',
)
MAC_LEGACY = ('codex_hooks','shell_snapshot')
# An instruction file is a path, not a text field. It must be absent in the
# isolated profile. Passing an empty path would resolve to a directory.
NEUTRAL = (('model_provider','openai'),('model_providers',{}),('developer_instructions',''))
METHOD = 'experimentalFeature/list'
NAME = re.compile('[a-z][a-z0-9_]{0,63}')
LIMIT = 128


def neutral(config):
    return (config.get('model_provider') in (None,'openai') and
            all(config.get(k) in (None,'') for k in
                ('model_instructions_file','instructions','developer_instructions')) and
            config.get('model_providers') in (None,{}))


def exact_feature(actual, expected):
    if type(expected) is bool:
        return actual is expected
    return (type(actual) is dict and actual.keys()==expected.keys() and
            all(actual[k] is v if type(v) is bool else actual[k]==v for k,v in expected.items()))


def feature_page(params):
    return (type(params) is dict and params.keys() in ({'limit'},{'limit','cursor'})
            and type(params['limit']) is int and params['limit']==64
            and ('cursor' not in params or type(params['cursor']) is str and 0<len(params['cursor'])<=512))


def unavailable(frame, ident):
    # An older provider can decline this read. Never ignore lost framing,
    # unrelated replies, transport failures or a failure of a required check.
    return (type(frame) is dict and frame.keys() in ({'id','error'},{'jsonrpc','id','error'})
            and frame.get('jsonrpc','2.0')=='2.0' and type(frame['id']) is int and frame['id']==ident
            and type(frame['error']) is dict and type(frame['error'].get('code')) is int
            and frame['error']['code'] in (-32601,-32602))


def feature_audit(configs, call, *, additional=()):
    """Read-only discovery. No configuration values, paths or descriptions are stored."""
    known=set(DENIED_FEATURES)|{'skip_host_skill_discovery'}|set(additional)
    seen=set()
    partial=False

    def add(name,enabled):
        nonlocal partial
        if enabled is not True:
            return
        if type(name) is not str or not NAME.fullmatch(name):
            partial=True
        elif name not in known:
            seen.add(name)

    for features in configs:
        for key, value in features.items():
            add(key,value.get('enabled') if type(value) is dict else value)
    params={'limit':64}
    cursors=set()
    for page in range(5):
        reply=call(page,params)
        rows=reply.get('data') if type(reply) is dict else None
        if type(rows) is not list or len(rows)>64:
            partial=True
            break
        for row in rows:
            if type(row) is dict and type(row.get('enabled')) is bool:
                add(row.get('name'),row['enabled'])
            else:
                partial=True
        cursor=reply.get('nextCursor')
        if cursor is None:
            partial |= 'nextCursor' not in reply
            break
        params={'limit':64,'cursor':cursor}
        if not feature_page(params) or cursor in cursors:
            partial=True
            break
        cursors.add(cursor)
    else:
        partial=True
    return {'names':sorted(seen)[:LIMIT],'partial':partial or len(seen)>LIMIT}


def validate_audit(audit):
    names=audit.get('names') if type(audit) is dict else None
    require(type(names) is list and len(names)<=LIMIT and set(audit)=={'names','partial'}
            and type(audit['partial']) is bool
            and all(type(name) is str and NAME.fullmatch(name) for name in names)
            and sorted(set(names))==names,'scoped-git-codex-feature-report-invalid')
