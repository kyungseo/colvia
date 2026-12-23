"""Bounded, display-only observations outside the Work's execution protocol."""

import re

from ..codec import require
from .notice_fields import extension_key, check_extensions

_LIMIT = 32
_ERROR = 'scoped-git-codex-notice-report-invalid'
_POLICY_FIELD = re.compile('[A-Za-z][A-Za-z0-9_]{0,63}')
_ENVELOPE = {'method','params','jsonrpc','emittedAtMs'}

# Existing messages that carry informational payloads as well as known bindings.
# Item events, security state, moderation, and RPC results have their own gates.
_INFORMATION_FIELDS = {
    'account/rateLimits/updated': {'rateLimits','threadId','turnId'},
    'thread/tokenUsage/updated': {'threadId','turnId','tokenUsage'},
    'turn/plan/updated': {'threadId','turnId','explanation','plan'},
    'turn/diff/updated': {'threadId','turnId','diff'},
    'item/completed': {'threadId','turnId','completedAtMs','item'},
    'item/started': {'threadId','turnId','startedAtMs','item'},
}
_RATE_LIMIT_FIELDS = {'credits','individualLimit','limitId','limitName','normalModelSlug','planType',
                      'primary','rateLimitReachedType','secondary','spendControlReached'}
_TOKEN_COUNTS = {'cachedInputTokens','inputTokens','outputTokens','reasoningOutputTokens','totalTokens'}


# Keep operational notifications on their original validators, including
# when they are sent out of order. A notification never establishes a binding.
_RESERVED = {
    'account','app','command','externalAgentConfig','fs','hook','item','mcpServer',
    'model','modelProvider','process','project','remoteControl','serverRequest',
    'skills','turn','windows','windowsSandbox','autoApprovalReview',
}
_THREAD_STATE = {
    'started','status','tokenUsage','closed','compacted','deleted','archived','unarchived',
    'realtime','environment','goal','project','settings','reverted','queue','readState',
}


def _information_method(method):
    if not extension_key(method, event=True):
        return False
    parts = method.split('/')
    return parts[0] not in _RESERVED and not (
        parts[0] == 'thread' and (len(parts) < 2 or parts[1] in _THREAD_STATE))


def _set(channel, name):
    values = getattr(channel,name,None)
    if type(values) is not set:
        values = set()
        setattr(channel,name,values)
    return values


def policy_notice_fields(channel):
    return _set(channel,'policy_notice_fields')


def validate_notice_audit(audit):
    require(type(audit) is dict and set(audit) == {'methods','fields','policy_null_fields'},_ERROR)
    patterns = {
        'methods': lambda value: _information_method(value) or
                                 (type(value) is str and value in _INFORMATION_FIELDS and not value.startswith('item/')),
        'fields': extension_key,
        'policy_null_fields': lambda value: type(value) is str and _POLICY_FIELD.fullmatch(value) is not None,
    }
    for name, valid in patterns.items():
        values = audit[name]
        require(type(values) is list and len(values) <= _LIMIT and all(valid(value) for value in values)
                and values == sorted(set(values)),_ERROR)


def notice_audit(channel):
    audit = {'methods':sorted(_set(channel,'information_notice_methods')),
             'fields':sorted(_set(channel,'information_notice_fields')),
             'policy_null_fields':sorted(policy_notice_fields(channel))}
    validate_notice_audit(audit)
    if any(audit.values()):
        progress = getattr(channel,'work_progress',None)
        if type(progress) is dict:
            progress['codex_notice_audit'] = audit
        return audit
    return None


def _remember(channel, method, fields, error):
    methods = _set(channel,'information_notice_methods')
    observed = _set(channel,'information_notice_fields')
    if method is not None and len(methods) < _LIMIT:
        methods.add(method)
    observed.update(sorted(fields - observed)[:_LIMIT-len(observed)])
    notice_audit(channel)


def _text(value, *, required=False):
    return (type(value) is str and len(value) <= 4096 and
            (not required or bool(value.strip())))


def _extra_fields(value, known, error):
    return check_extensions(value, known, error, limit=8)


def _envelope(frame, error):
    require(type(frame) is dict and 'method' in frame and type(frame.get('params')) is dict and
            frame.get('jsonrpc','2.0') == '2.0',error)
    if 'emittedAtMs' in frame:
        stamp = frame['emittedAtMs']
        require(type(stamp) is int and 0 <= stamp < 2**63,error)
    return _extra_fields(frame,_ENVELOPE,error)


def _binding(params, thread, turn, error):
    if 'threadId' in params:
        require(type(thread) is str and bool(thread) and params['threadId'] == thread,error)
    if 'turnId' in params:
        require('threadId' in params and type(turn) is str and bool(turn) and params['turnId'] == turn,error)


def informational_notice(channel, frame, *, thread, turn, error):
    """Discard a one-way extension only after excluding requests and controls."""
    method = frame.get('method')
    if not _information_method(method):
        return False
    # Attachment updates report a persisted mutation of thread state.
    # Keep historical diagnostic names readable without admitting the event.
    if method.split('/')[:2] == ['thread', 'attachment']:
        return False
    fields = _envelope(frame,error)
    params = frame['params']
    _binding(params,thread,turn,error)
    known = {'threadId','turnId'}
    if method == 'deprecationNotice':
        known |= {'summary','details'}
        require(_text(params.get('summary'),required=True) and
                (params.get('details') is None or _text(params['details'])),error)
    elif method == 'thread/name/updated':
        known.add('threadName')
        require('threadId' in params and
                (params.get('threadName') is None or _text(params['threadName'])),error)
    elif method in ('thread/search/partial','thread/sample/textDelta'):
        # requestId correlates a read-only stream. An RPC id on the envelope
        # is always a request; it is never accepted here, even if null.
        correlation = params.get('requestId')
        require(type(correlation) is int or _text(correlation,required=True),error)
        known.add('requestId')
        if method == 'thread/search/partial':
            require(type(params.get('data')) is list,error)
            known.add('data')
        else:
            require(type(params.get('delta')) is str,error)
            known.add('delta')
    elif method == 'thread/section/changed':
        require({'threadId','sectionId'} <= params.keys()
                and (params['sectionId'] is None or _text(params['sectionId'])),error)
        known.add('sectionId')
    fields |= _extra_fields(params,known,error)
    _remember(channel,method,fields,error)
    return True


def observe_information_fields(channel, frame, *, thread, turn, error, new_phase=False, completed=False):
    """Validate display-only additions to existing informational messages."""
    method = frame.get('method')
    if method not in _INFORMATION_FIELDS:
        return
    fields = _envelope(frame,error)
    params = frame['params']
    _binding(params,thread,turn,error)
    fields |= _extra_fields(params,_INFORMATION_FIELDS[method],error)
    if method in ('item/started','item/completed'):
        # Item and effect validation continues in the turn reader.
        if 'contentTokenCount' in params:
            count = params['contentTokenCount']
            require(method == 'item/completed' and
                    (count is None or type(count) is int and 0 <= count < 2**64),error)
        if fields:
            _remember(channel,None,fields,error)
        return
    if method == 'account/rateLimits/updated' and (new_phase or 'rateLimits' in params):
        limits = params.get('rateLimits')
        # A reported personal quota after a completed turn applies to the next
        # turn. Never relax workspace restrictions, spending controls or errors.
        require(type(limits) is dict and (limits.get('rateLimitReachedType') is None or
                (completed and limits.get('rateLimitReachedType') == 'rate_limit_reached')) and
                (limits.get('spendControlReached') is None or limits['spendControlReached'] is False),error)
        if limits.get('rateLimitReachedType') is not None:
            _remember(channel,method,set(),error)
        fields |= _extra_fields(limits,_RATE_LIMIT_FIELDS,error)
    if method == 'thread/tokenUsage/updated' and new_phase:
        usage = params.get('tokenUsage')
        require(type(usage) is dict and {'last','total'} <= usage.keys() and
                (usage.get('modelContextWindow') is None or
                 type(usage['modelContextWindow']) is int and usage['modelContextWindow'] >= 0),error)
        fields |= _extra_fields(usage,{'last','total','modelContextWindow'},error)
        for label in ('last','total'):
            count = usage[label]
            require(type(count) is dict and _TOKEN_COUNTS <= count.keys() and
                    all(type(count[name]) is int and 0 <= count[name] < 2**63 for name in _TOKEN_COUNTS)
                    and (count.get('cacheWriteInputTokens') is None or
                         type(count['cacheWriteInputTokens']) is int and 0 <= count['cacheWriteInputTokens'] < 2**63),error)
            fields |= _extra_fields(count,_TOKEN_COUNTS | {'cacheWriteInputTokens'},error)
    if fields or new_phase:
        _remember(channel,method,fields,error)

# An item notification cannot grant a capability. Accept a new display type
# only through an explicit informational envelope, never by guessing from text.
_RESTRICTED_ITEMS = frozenset({
    'collabAgentToolCall', 'mcpToolCall', 'webSearch', 'imageGeneration', 'imageView',
    'sleep', 'subAgentActivity', 'functionCallOutput', 'hookPrompt',
    'enteredReviewMode', 'exitedReviewMode', 'dynamicToolCall',
})
_OPERATION = re.compile(
    r'arguments?|parameters?|payload|changes?|paths?|cwd|diff|server|uri|input|output|'
    r'questions?|answers?|reply|response|send|invoke|run|write|read|delete|spawn|'
    r'collab|agent|call|shell|search|process|network|attachment|binding|delivery|phase',
    re.I)
_PARTS = re.compile(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|[./_-]+')


def _operational(name):
    return any(_OPERATION.fullmatch(part) for part in _PARTS.split(name))


def observation_fields(item, known, error):
    """Only scalar metadata may extend a passive item. Return names, not values."""
    fields = check_extensions(item, known, error)
    require(all(not _operational(key) and type(item[key]) not in (dict, list)
                for key in fields), error)
    return fields


def display_item(item, error):
    kind = item['type']
    require(extension_key(kind, event=True) and kind not in _RESTRICTED_ITEMS
            and not _operational(kind) and item.get('level') == 'info', error)
    return observation_fields(item, {'type', 'id'}, error)


def remember_item(channel, names, error):
    if names:
        _remember(channel, None, names, error)
