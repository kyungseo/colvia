"""Portable, bounded observations. Never use diagnostic data to authorize an effect."""

MODERATION_FAILURES = frozenset('scoped-git-codex-moderation-' + suffix for suffix in (
    'envelope', 'binding', 'order', 'restricted', 'shape', 'conflict', 'final',
    'metadata-limit', 'unclassified-notice', 'mixed-notice', 'decision-format', 'misplaced',
))
FAILURES = MODERATION_FAILURES | frozenset('scoped-git-codex-' + suffix for suffix in (
    'startup-unproven', 'file-callback-unproven', 'unexpected-notice',
    'descriptor-limit', 'protocol-refused', 'login-required', 'workspace-routing-failed',
    'account-unverified', 'helper-missing', 'helper-group', 'helper-parent', 'helper-count',
    'helper-image', 'helper-birth', 'helper-policy', 'helper-starting', 'root-exited',
    'channel-close-failed', 'result-unverified', 'runtime-changed', 'ca-changed',
    'turn-failed', 'event-order', 'parallel-call', 'final-read-required', 'subscription-unsupported',
))
STEPS = frozenset((
    'launch-prepared', 'root-verified', 'initialized', 'account-verified', 'config-verified',
    'thread-verified', 'turn-requested', 'turn-started', 'helper-verified', 'copy-delivered',
    'edit-verified', 'result-read', 'turn-completed', 'provider-exited', 'closure-verified',
))


# A diagnostic vocabulary, never a protocol allow list. Only the first refused
# notification is classified, with no provider strings, identifiers or payloads.
NOTICE_KINDS = frozenset((
    'error', 'warning', 'guardianWarning', 'configWarning', 'deprecationNotice',
    'thread/name/updated', 'thread/readState/changed', 'turn/moderationMetadata',
    'model/rerouted', 'model/verification', 'model/safetyBuffering/updated',
    'modelProvider/authRecoveryStarted', 'modelProvider/authRecoveryCompleted', 'other',
))
ERROR_KINDS = frozenset((
    'quota', 'auth', 'capacity', 'model', 'context', 'policy', 'request', 'internal', 'transport', 'other',
))
_BASE = frozenset(('last_passed_step','live','known','verified'))
UNEXPECTED_NOTICE = 'scoped-git-codex-unexpected-notice'


def codex_diagnostics(value):
    data = value.get('codex_diagnostic') if type(value) is dict else None
    if (type(data) is not dict or not _BASE <= data.keys()
            or type(data['last_passed_step']) is not str or data['last_passed_step'] not in STEPS
            or not all(type(data[k]) is int and 0 <= data[k] <= 258 for k in ('live','known','verified'))
            or max(data['live'],data['verified']) > data['known']):
        return {}
    extra = data.keys() - _BASE
    if extra:
        kind = data.get('notice_kind')
        if (value.get('first_failure',UNEXPECTED_NOTICE) != UNEXPECTED_NOTICE or
                type(kind) is not str or kind not in NOTICE_KINDS):
            return {}
        if kind == 'error':
            if (extra != {'notice_kind','error_kind'} or type(data['error_kind']) is not str or
                    data['error_kind'] not in ERROR_KINDS):
                return {}
        elif extra != {'notice_kind'}:
            return {}
    return {'codex_diagnostic':dict(data)}
