"""Validate known Claude notices without treating telemetry as Work effects."""

from ..codec import require


def same_session(event, session):
    identity = [event[key] for key in ('session_id', 'sessionId') if key in event]
    return bool(identity) and all(value == session for value in identity)


def check_rate_notice(event, session, error, *, transcript=False):
    require(same_session(event, session), error)
    if transcript and 'rate_limit_info' not in event:
        # The persisted status-only row can carry just a utilization sample.
        utilization = event.get('utilization')
        require(type(utilization) in (int, float) and 0 <= utilization < 2**64
                and 'status' not in event, error)
        return

    info = event.get('rate_limit_info')
    require(type(info) is dict and info.get('status') in ('allowed', 'allowed_warning'), error)
    for field in ('utilization', 'surpassedThreshold'):
        if field in info:
            ratio = info[field]
            require(type(ratio) in (int, float) and 0 <= ratio < 2**64, error)
    # A separate overage state can be rejected while included usage is allowed.
    require('overageStatus' not in info or
            info['overageStatus'] in ('allowed', 'allowed_warning', 'rejected'), error)
