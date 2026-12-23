"""Keep provider extensions inert. Never project their payloads into Work records."""
import re

from ..codec import require

_IDENTIFIER = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,63}')
_NESTED_KEY = re.compile(r'[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*')
_BOUNDARY = re.compile(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|[./_-]+')
_EVENT = re.compile(r'[A-Za-z][A-Za-z0-9_]*(?:[./-][A-Za-z0-9_]+)*')
# Control vocabulary is reserved even on a one-way channel. A new display
# identifier need not contain any specific words to be admitted.
_CONTROL = frozenset("""
    approve approved approval approvals deny denied denial permissions permission
    account accountid login logout auth oauth authorization authentication credentials
    command control confirmation policy policies safety sandbox security restriction
    execution execute exec action request grant tool tools work task error errors
    failed failure fatal halt blocked blocking limit quota moderation guardian
    cancel canceled cancelled cancellation warning warnings commands workspace password secret
    abort aborted interrupt interrupted interruption reject rejected rejection incomplete
    unsuccessful refused timedout timeout terminated stopped stop errored failures
    tasks actions requests credential accounts mcp hook hooks
    spend exhausted violation violations restrictions approvalrequired
    success outcome exception exceptions refusal granted revoke revoked expired
""".split())


def extension_key(key, *, event=False, nested=False):
    # Nested map keys (e.g. model names) are discarded, never used as audit names.
    pattern = _EVENT if event else (_NESTED_KEY if nested else _IDENTIFIER)
    if type(key) is not str or len(key) > 96 or not pattern.fullmatch(key):
        return False
    # Reserve the actual wire keys as well as snake_case and camelCase variants.
    parts = {part.lower() for part in _BOUNDARY.split(key)}
    return not _CONTROL.intersection(parts) and key not in {
        'id','result','method','jsonrpc','params','item','items','turn','thread','session_id',
        'sessionId','thread_id','threadId','turn_id','turnId','command_uuid',
        'request_id','requestId','subtype','type','status','state','is_error','isError',
        'spendControlReached','rateLimitReachedType','requiresConfirmation',
    }


def check_extensions(payload, known, error, *, limit=16):
    """Bound discarded data and refuse controls at every nesting level."""
    extras = payload.keys() - known
    require(len(extras) <= limit, error)
    pending = [(k, payload[k], 0) for k in extras]
    remaining = 1024
    while pending:
        name, value, depth = pending.pop()
        remaining -= 1
        require(depth <= 8 and remaining >= 0, error)
        if name is not None:
            require(extension_key(name, nested=depth > 0), error)
            if name in ('level','severity'):
                require(value == 'info', error)
        if type(value) in (dict, list):
            require(len(value) + len(pending) <= remaining, error)
            if type(value) is dict:
                pending.extend((k,v,depth+1) for k,v in value.items())
            else:
                pending.extend((None,v,depth+1) for v in value)
        else:
            require(value is None or type(value) is bool or
                    (type(value) is int and 0 <= value < 2**64) or
                    (type(value) is str and len(value) <= 4096), error)
    return extras
