"""Project-wide external-effect barrier shared by application writers.

A durable pending effect is independent of an OS process lock. Reading None
through ValidationView is intentional: reservation racing publication must CAS
fail, not slip past the guard. Read-only queries do not call this function.
"""
from .codec import RecordError

PENDING='effect:pending'


class ExternalEffectPending(RecordError):
    def __init__(self, pending):
        super().__init__('external-effect-pending')
        self.pending = pending


def guard(view, *, expected_effect=None):
    pending = view.head(PENDING)
    if pending != expected_effect:
        raise ExternalEffectPending(pending)
