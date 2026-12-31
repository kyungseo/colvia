"""Policy signals and final-message display checks for both Codex receivers."""
from ..codec import require

MAX_MODERATION_VALUES = 1024
_POLICY_FIELDS = ('moderation', 'metadata', 'moderationMetadata', 'moderation_metadata',
                  'final_answer_moderation', 'promptWellbeingResults', 'display', 'presentation',
                  'safety', 'policy')

_DISPLAY = {'version': 1, 'mode': 'show', 'trustedContacts': 'skip'}
_REQUIRED = frozenset(('moderated', 'display'))


def _restricted(value, *, unclassified_notice):
    display = value.get('display')
    return ('safety_block' in value or 'safety_recourse' in value or value.get('moderated') is True
            or (not unclassified_notice and value.get('presentation') in ('hide', 'block'))
            or (type(display) is dict and display.get('mode') in ('hide', 'block')))


def has_moderation_restriction(*records, error, unclassified_notice=False):
    """Inspect protocol fields only. Never traverse messages, tool arguments or output."""
    for record in records:
        if type(record) is not dict:
            continue
        if _restricted(record, unclassified_notice=unclassified_notice):
            return True
        pending = [record[key] for key in _POLICY_FIELDS if key in record]
        remaining = MAX_MODERATION_VALUES - len(pending)
        while pending:
            value = pending.pop()
            if type(value) is dict:
                if _restricted(value, unclassified_notice=unclassified_notice):
                    return True
                children = value.values()
            elif type(value) is list:
                children = value
            else:
                continue
            # Charge every metadata value before growing the stack, including scalar leaves.
            remaining -= len(children)
            require(remaining >= 0, error)
            pending.extend(children)
    return False


def is_show_display(display):
    return type(display) is dict and type(display.get('version')) is int and display == _DISPLAY


def is_final_show_decision(decision):
    # Only the App Server's final message can add the empty optional field.
    # Do not normalize it away: the original item and summary must still match.
    return (type(decision) is dict
            and decision.keys() in (_REQUIRED, _REQUIRED | {'promptWellbeingResults'})
            and decision.get('promptWellbeingResults') is None
            and decision['moderated'] is False and is_show_display(decision['display']))
